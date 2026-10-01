"""Stored procedure source fetch, parse-to-flow, and execute API."""
import datetime
import decimal
import re
import uuid
from typing import Any, Literal

import pyodbc
from fastapi import APIRouter, HTTPException, Query

from models.schemas import (
    FlowStepPreviewRequest,
    FlowStepPreviewResponse,
    ParseSpRequest,
    SpExecuteRequest,
    SpExecuteResponse,
    SpFlowResponse,
    SpSourceResponse,
    SpViewerAnalysisResponse,
    SpViewerAnalyzeRequest,
)
from services import (
    feature_access_service,
    flow_preview_service,
    schema_service,
    sp_parser_service,
    sp_viewer_service,
)
from config import get_settings
from services.connection_service import sessions

router = APIRouter(prefix="/api", tags=["stored-procedures"])


def _require_feature(session_id: str, feature: str) -> None:
    try:
        sessions.get(session_id)
    except KeyError:
        # The route's normal connection scope maps the missing session to 401.
        return
    try:
        feature_access_service.require_feature(session_id, feature)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _fetch_definition(session_id: str, name: str) -> dict[str, str]:
    try:
        sessions.get(session_id)
    except KeyError:
        raise HTTPException(status_code=401, detail="Session not found. Connect to a database first.")
    try:
        with sessions.connection_scope(session_id) as conn:
            return schema_service.fetch_sp_definition(conn, name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except pyodbc.Error as exc:
        raise HTTPException(status_code=400, detail=f"Could not read procedure: {exc}")


def _fetch_view_definition(session_id: str, name: str) -> dict[str, str]:
    try:
        sessions.get(session_id)
    except KeyError:
        raise HTTPException(status_code=401, detail="Session not found. Connect to a database first.")
    try:
        with sessions.connection_scope(session_id) as conn:
            return schema_service.fetch_view_definition(conn, name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except pyodbc.Error as exc:
        raise HTTPException(status_code=400, detail=f"Could not read view: {exc}")


@router.get("/sp/{sp_name}", response_model=SpSourceResponse)
def get_sp_source(
    sp_name: str,
    session_id: str = Query(...),
    feature: Literal["sp_diagram", "sp_viewer", "sp_builder", "insights"] = "sp_diagram",
) -> SpSourceResponse:
    _require_feature(session_id, feature)
    info = _fetch_definition(session_id, sp_name)
    return SpSourceResponse(**info)


@router.get("/view/{view_name}", response_model=SpSourceResponse)
def get_view_source(
    view_name: str,
    session_id: str = Query(...),
    feature: Literal["sp_diagram", "sp_viewer", "sp_builder", "insights"] = "sp_diagram",
) -> SpSourceResponse:
    _require_feature(session_id, feature)
    info = _fetch_view_definition(session_id, view_name)
    return SpSourceResponse(**info)


@router.post("/parse-sp", response_model=SpFlowResponse)
def parse_sp(req: ParseSpRequest) -> SpFlowResponse:
    source = req.source
    name = req.name or "procedure"
    if req.session_id:
        _require_feature(req.session_id, "sp_diagram")

    if not source:
        if not req.session_id or not req.name:
            raise HTTPException(
                status_code=422,
                detail="Provide either raw source, or a session_id + name so the procedure can be fetched.",
            )
        info = _fetch_definition(req.session_id, req.name)
        source = info["definition"]
        name = f"{info['schema']}.{info['name']}"

    try:
        flow = sp_parser_service.parse_procedure(name, source)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not parse this procedure: {exc}")
    return SpFlowResponse(**flow)


@router.post("/parse-view", response_model=SpFlowResponse)
def parse_view(req: ParseSpRequest) -> SpFlowResponse:
    source = req.source
    name = req.name or "view"
    if req.session_id:
        _require_feature(req.session_id, "sp_diagram")

    if not source:
        if not req.session_id or not req.name:
            raise HTTPException(
                status_code=422,
                detail="Provide either raw source, or a session_id + name so the view can be fetched.",
            )
        info = _fetch_view_definition(req.session_id, req.name)
        source = info["definition"]
        name = f"{info['schema']}.{info['name']}"

    try:
        flow = sp_parser_service.parse_view(name, source)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not parse this view: {exc}")
    return SpFlowResponse(**flow)


@router.post("/flow-step-preview", response_model=FlowStepPreviewResponse)
def preview_flow_step(req: FlowStepPreviewRequest) -> FlowStepPreviewResponse:
    try:
        _require_feature(req.session_id, "sp_diagram")
        with sessions.connection_scope(req.session_id) as conn:
            return flow_preview_service.preview_flow_step(conn, req)
    except KeyError:
        raise HTTPException(status_code=401, detail="Session not found. Connect to a database first.")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/sp-viewer/analyze", response_model=SpViewerAnalysisResponse)
def analyze_sp_viewer(req: SpViewerAnalyzeRequest) -> SpViewerAnalysisResponse:
    """Analyze a procedure/view without executing it.

    Script structure comes from the ScriptDOM service and every database claim is
    bound or corroborated with read-only SQL Server metadata.
    """
    settings = get_settings()
    if not settings.sp_viewer_v2_enabled:
        raise HTTPException(status_code=503, detail="SP Viewer v2 is disabled by feature flag.")
    try:
        _require_feature(req.session_id, "sp_viewer")
        with sessions.connection_scope(req.session_id) as conn:
            return sp_viewer_service.analyze(conn, req)
    except KeyError:
        raise HTTPException(status_code=401, detail="Session not found. Connect to a database first.")
    except sp_viewer_service.ParserUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except sp_viewer_service.ObjectChangedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except sp_viewer_service.InvalidDraftError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except sp_viewer_service.ObjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except sp_viewer_service.DefinitionPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except pyodbc.Error as exc:
        raise HTTPException(status_code=500, detail=f"SP Viewer metadata analysis failed: {exc}") from exc


_NAME_RE = re.compile(r"^[\w.\-\[\]]+$")


def _quote_ident(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def _split_proc_name(name: str) -> tuple[str, str]:
    bare = name.replace("[", "").replace("]", "").strip()
    parts = [p for p in bare.split(".") if p]
    if len(parts) == 1:
        return "dbo", parts[0]
    if len(parts) == 2:
        return parts[0], parts[1]
    raise HTTPException(status_code=422, detail="Use procedure name as schema.name.")


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _fetch_tvp_metadata(conn: pyodbc.Connection, schema: str, proc: str) -> dict[str, dict[str, Any]]:
    """Return table-valued parameter metadata keyed by bare parameter name."""
    cur = conn.cursor()
    try:
        rows = cur.execute(
            """
            SELECT
                p.name,
                SCHEMA_NAME(t.schema_id) AS type_schema,
                t.name AS type_name,
                tt.type_table_object_id
            FROM sys.parameters p
            JOIN sys.procedures pr ON pr.object_id = p.object_id
            JOIN sys.schemas s ON s.schema_id = pr.schema_id
            JOIN sys.types t ON t.user_type_id = p.user_type_id
            LEFT JOIN sys.table_types tt ON tt.user_type_id = t.user_type_id
            WHERE s.name = ? AND pr.name = ?
            """,
            (schema, proc),
        ).fetchall()
    
        tvps: dict[str, dict[str, Any]] = {}
        for row in rows:
            table_object_id = row[3]
            if not table_object_id:
                continue
            col_rows = cur.execute(
                """
                SELECT c.name
                FROM sys.columns c
                WHERE c.object_id = ?
                ORDER BY c.column_id
                """,
                (table_object_id,),
            ).fetchall()
            bare_name = str(row[0]).lstrip("@")
            tvps[bare_name.lower()] = {
                "type_schema": row[1],
                "type_name": row[2],
                "columns": [c[0] for c in col_rows],
            }
        return tvps
    finally:
        cur.close()


def _split_scalar_list(value: str) -> list[str]:
    return [v.strip() for v in re.split(r"[\s,;\r\n]+", value) if v.strip()]


def _normalise_scalar(value: Any) -> Any:
    if value == "":
        return None
    if isinstance(value, list):
        return ",".join(str(v).strip() for v in value if str(v).strip())
    return value


def _tvp_rows(value: Any, columns: list[str]) -> list[list[Any]]:
    if value in (None, ""):
        return []
    raw_values = _split_scalar_list(value) if isinstance(value, str) else value
    if not isinstance(raw_values, list):
        raw_values = [raw_values]

    rows: list[list[Any]] = []
    for item in raw_values:
        if item in (None, ""):
            continue
        if isinstance(item, dict):
            rows.append([item.get(col) for col in columns])
        elif isinstance(item, (list, tuple)):
            padded = list(item) + [None] * max(0, len(columns) - len(item))
            rows.append(padded[: len(columns)])
        else:
            rows.append([item] + [None] * max(0, len(columns) - 1))
    return rows


def _execute_sp_on_connection(
    conn: pyodbc.Connection, req: SpExecuteRequest
) -> SpExecuteResponse:
    sp_name = req.name.strip()
    bare = sp_name.replace("[", "").replace("]", "")
    if not _NAME_RE.match(bare):
        raise HTTPException(status_code=422, detail="Invalid stored procedure name.")

    schema, proc = _split_proc_name(sp_name)
    exec_target = f"{_quote_ident(schema)}.{_quote_ident(proc)}"
    tvp_metadata = _fetch_tvp_metadata(conn, schema, proc)

    declarations: list[str] = []
    inserts: list[str] = []
    insert_values: list[Any] = []
    exec_clauses: list[str] = []
    exec_values: list[Any] = []

    for pname, pval in req.params.items():
        bare_pname = pname.lstrip("@")
        if not re.match(r"^\w+$", bare_pname):
            raise HTTPException(status_code=422, detail=f"Invalid parameter name: {pname!r}")

        tvp = tvp_metadata.get(bare_pname.lower())
        if tvp:
            columns = tvp["columns"]
            if not columns:
                raise HTTPException(
                    status_code=422,
                    detail=f"Table-valued parameter {pname} has no columns.",
                )
            var_name = f"@__tvp_{bare_pname}"
            declarations.append(
                f"DECLARE {var_name} {_quote_ident(tvp['type_schema'])}.{_quote_ident(tvp['type_name'])};"
            )

            rows = _tvp_rows(pval, columns)
            if rows:
                quoted_cols = ", ".join(_quote_ident(c) for c in columns)
                placeholders = "(" + ", ".join("?" for _ in columns) + ")"
                inserts.append(
                    f"INSERT INTO {var_name} ({quoted_cols}) VALUES "
                    + ", ".join(placeholders for _ in rows)
                    + ";"
                )
                for row in rows:
                    insert_values.extend(row)
            exec_clauses.append(f"@{bare_pname} = {var_name}")
        else:
            exec_clauses.append(f"@{bare_pname} = ?")
            exec_values.append(_normalise_scalar(pval))

    if exec_clauses:
        exec_sql = "\n".join(
            declarations + inserts + [f"EXEC {exec_target} {', '.join(exec_clauses)}"]
        )
    else:
        exec_sql = f"EXEC {exec_target}"
    param_values = insert_values + exec_values

    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute(exec_sql, param_values)

        columns: list[str] = []
        rows: list[list[Any]] = []
        truncated = False

        while True:
            if cursor.description:
                columns = [d[0] for d in cursor.description]
                raw_rows = cursor.fetchmany(2001)
                truncated = len(raw_rows) > 2000
                rows = [[_jsonable(v) for v in r] for r in raw_rows[:2000]]
                break
            if not cursor.nextset():
                break

        rowcount = max(cursor.rowcount, 0) if cursor.rowcount is not None else len(rows)
        conn.commit()

        return SpExecuteResponse(
            success=True,
            message=f"Executed successfully. {len(rows)} row(s) returned.",
            columns=columns,
            rows=rows,
            rowcount=rowcount,
            truncated=truncated,
        )
    except pyodbc.Error as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        return SpExecuteResponse(success=False, message=str(exc))
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except pyodbc.Error:
                pass


@router.post("/sp/execute", response_model=SpExecuteResponse)
def execute_sp(req: SpExecuteRequest) -> SpExecuteResponse:
    """Execute a stored procedure with scalar params and simple table-valued params."""
    try:
        _require_feature(req.session_id, "sp_diagram")
        with sessions.connection_scope(req.session_id) as conn:
            return _execute_sp_on_connection(conn, req)
    except KeyError:
        raise HTTPException(status_code=401, detail="Session not found. Reconnect first.")
