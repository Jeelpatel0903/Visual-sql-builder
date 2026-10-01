"""Best-effort data previews for SP/View flow-diagram steps.

The preview endpoint intentionally does not run stored procedures or reuse raw
statement text as a batch. It only builds small SELECT queries for safe cases
where a node points at a real table/view and the preview can be capped.
"""
import datetime
import decimal
import re
import time
import uuid
from typing import Any

import pyodbc

from config import get_settings
from models.schemas import FlowStepPreviewRequest, FlowStepPreviewResponse

_IDENT_PART_RE = re.compile(r"^[\w@$# \-]+$")
_BLOCKED_SQL_RE = re.compile(
    r"(;|--|/\*|\*/|\b(?:"
    r"alter|backup|create|delete|deny|drop|exec|execute|grant|insert|merge|"
    r"openquery|openrowset|restore|revoke|set|truncate|update|waitfor|xp_"
    r")\b)",
    re.IGNORECASE,
)
_TEMP_OR_VARIABLE_RE = re.compile(r"^\s*(?:#|@)")
_PARAM_REF_RE = re.compile(r"@\w+")

_NO_PREVIEW_TYPES = {
    "start",
    "end",
    "params",
    "decision",
    "loop",
    "try",
    "catch",
    "temp_table",
    "cte",
    "join",
    "insert",
    "update",
    "delete",
    "merge",
    "exec",
    "message",
    "transaction",
}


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


def _clean_identifier_part(part: str) -> str | None:
    clean = part.strip().strip("[]").strip()
    if not clean or not _IDENT_PART_RE.fullmatch(clean):
        return None
    return clean


def _quote_identifier_path(name: str) -> str | None:
    cleaned = name.strip().replace("].[", ".")
    if not cleaned or _TEMP_OR_VARIABLE_RE.match(cleaned):
        return None

    parts = [_clean_identifier_part(p) for p in cleaned.split(".") if p.strip()]
    if not parts or any(p is None for p in parts) or len(parts) > 3:
        return None

    return ".".join(f"[{p.replace(']', ']]')}]" for p in parts if p is not None)


def _first_real_table(tables: list[str]) -> str | None:
    for table in tables:
        quoted = _quote_identifier_path(table)
        if quoted:
            return quoted
    return None


def _safe_clause(clause: str) -> bool:
    text = clause.strip()
    return bool(text) and len(text) <= 1000 and not _BLOCKED_SQL_RE.search(text)


def _not_previewable(message: str, warnings: list[str] | None = None) -> FlowStepPreviewResponse:
    return FlowStepPreviewResponse(
        success=False,
        previewable=False,
        message=message,
        warnings=warnings or [],
    )


def _run_preview_sql(conn: pyodbc.Connection, sql: str, limit: int) -> FlowStepPreviewResponse:
    settings = get_settings()
    cursor = conn.cursor()
    try:
        try:
            cursor.timeout = min(settings.query_timeout_seconds, 10)
        except (AttributeError, pyodbc.Error):
            pass

        started = time.perf_counter()
        cursor.execute(sql)
        if cursor.description is None:
            return FlowStepPreviewResponse(
                success=False,
                previewable=True,
                message="This preview query did not return rows.",
                sql=sql,
            )

        columns = [d[0] for d in cursor.description]
        raw_rows = cursor.fetchmany(limit)
        elapsed_ms = (time.perf_counter() - started) * 1000
        rows = [[_jsonable(value) for value in row] for row in raw_rows]

        return FlowStepPreviewResponse(
            success=True,
            previewable=True,
            message=f"Showing up to {limit} sample row(s).",
            columns=columns,
            rows=rows,
            row_count=len(rows),
            elapsed_ms=round(elapsed_ms, 1),
            sql=sql,
        )
    except pyodbc.Error as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        return FlowStepPreviewResponse(
            success=False,
            previewable=True,
            message=f"Could not preview this step: {exc}",
            sql=sql,
        )
    finally:
        try:
            cursor.close()
        except pyodbc.Error:
            pass


def preview_flow_step(
    conn: pyodbc.Connection,
    req: FlowStepPreviewRequest,
) -> FlowStepPreviewResponse:
    node_type = req.node_type.strip().lower()
    limit = max(1, min(req.limit, 100))
    warnings: list[str] = []

    if node_type in _NO_PREVIEW_TYPES:
        return _not_previewable(
            "This step depends on procedure control flow or temporary state, so it needs trace mode before real rows can be shown.",
        )

    if req.object_kind == "view" and node_type in {"output", "select"}:
        view_name = _quote_identifier_path(req.object_name)
        if not view_name:
            return _not_previewable("The selected view name is not safe to preview.")
        return _run_preview_sql(conn, f"SELECT TOP ({limit}) * FROM {view_name}", limit)

    table_name = _first_real_table(req.tables)
    if not table_name:
        if req.object_kind == "view":
            view_name = _quote_identifier_path(req.object_name)
            if view_name:
                warnings.append("No base table was detected for this step, so the view output is sampled instead.")
                result = _run_preview_sql(conn, f"SELECT TOP ({limit}) * FROM {view_name}", limit)
                result.warnings.extend(warnings)
                return result
        return _not_previewable("No real table or view was detected for this step.")

    if len(req.tables) > 1:
        warnings.append("This step touches multiple sources; the preview samples the first detected source.")

    if node_type in {"source", "select"}:
        result = _run_preview_sql(conn, f"SELECT TOP ({limit}) * FROM {table_name}", limit)
        result.warnings.extend(warnings)
        return result

    if node_type == "filter":
        condition = req.detail.strip()
        if not _safe_clause(condition):
            return _not_previewable("This filter is too complex to preview safely from a single step.")
        if _PARAM_REF_RE.search(condition):
            return _not_previewable(
                "This filter uses procedure parameters, so it needs trace mode with input values before rows can be shown.",
            )
        result = _run_preview_sql(
            conn,
            f"SELECT TOP ({limit}) * FROM {table_name} WHERE {condition}",
            limit,
        )
        result.warnings.extend(warnings)
        return result

    if node_type == "sort":
        order_by = req.detail.strip()
        if not _safe_clause(order_by):
            return _not_previewable("This sort expression is too complex to preview safely.")
        result = _run_preview_sql(
            conn,
            f"SELECT TOP ({limit}) * FROM {table_name} ORDER BY {order_by}",
            limit,
        )
        result.warnings.extend(warnings)
        return result

    if node_type == "aggregate":
        group_by = req.detail.strip()
        if not _safe_clause(group_by):
            return _not_previewable("This group expression is too complex to preview safely.")
        result = _run_preview_sql(
            conn,
            f"SELECT TOP ({limit}) {group_by}, COUNT_BIG(*) AS [row_count] "
            f"FROM {table_name} GROUP BY {group_by}",
            limit,
        )
        result.warnings.extend(warnings)
        return result

    if node_type == "output":
        warnings.append("Procedure output usually requires execution; this samples the first detected source only.")
        result = _run_preview_sql(conn, f"SELECT TOP ({limit}) * FROM {table_name}", limit)
        result.warnings.extend(warnings)
        return result

    return _not_previewable("This diagram step is not previewable yet.")
