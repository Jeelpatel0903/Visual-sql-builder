"""Query Builder API: canvas JSON -> SQL, and query execution."""
import pyodbc
import sqlite3

from fastapi import APIRouter, Header, HTTPException

from models.app_center import QueryRunCreate
from models.schemas import (
    GenerateSqlRequest,
    GenerateSqlResponse,
    QueryDocumentEditRequest,
    QueryDocumentEditResponse,
    QueryFormatRequest,
    QueryFormatResponse,
    QueryDocumentParseRequest,
    QueryDocumentResponse,
    QueryDocumentValidateResponse,
    RunQueryRequest,
    RunQueryResponse,
    SavedQueryCreate,
    SavedQueryOut,
    SavedQueryRevisionOut,
    SavedQueryRevisionSummaryOut,
    SavedQuerySummaryOut,
    SavedQueryUpdate,
)
from database import sqlite_store
from services import (
    feature_access_service,
    query_builder_service,
    query_document_service,
    query_run_service,
    query_history_service,
    query_runner_service,
    scope_binding_service,
)
from services.connection_service import sessions

router = APIRouter(prefix="/api", tags=["query"])


def _require_query_builder(session_id: str) -> None:
    try:
        feature_access_service.require_feature(session_id, "query_builder")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _saved_query_scope(session_id: str, workspace_id: str) -> tuple[str, str]:
    if not workspace_id.strip() or len(workspace_id) > 128:
        raise HTTPException(status_code=422, detail="A valid workspace id is required.")
    try:
        info = sessions.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect to the database again.") from exc
    _require_query_builder(session_id)
    return workspace_id.strip(), str(info.get("database", ""))


@router.get("/queries/saved", response_model=list[SavedQuerySummaryOut])
def list_saved_queries(
    x_database_session: str = Header(..., alias="X-Database-Session"),
    x_workspace_id: str = Header(..., alias="X-Workspace-ID"),
) -> list:
    workspace, database = _saved_query_scope(x_database_session, x_workspace_id)
    return sqlite_store.list_saved_queries(workspace, database)


@router.get("/queries/saved/{query_id}", response_model=SavedQueryOut)
def get_saved_query(
    query_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    x_workspace_id: str = Header(..., alias="X-Workspace-ID"),
) -> dict:
    workspace, database = _saved_query_scope(x_database_session, x_workspace_id)
    saved = sqlite_store.get_saved_query(workspace, database, query_id)
    if saved is None:
        raise HTTPException(status_code=404, detail="Saved query not found.")
    return saved


@router.post("/queries/saved", response_model=SavedQueryOut, status_code=201)
def create_saved_query(
    body: SavedQueryCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    x_workspace_id: str = Header(..., alias="X-Workspace-ID"),
) -> dict:
    workspace, database = _saved_query_scope(x_database_session, x_workspace_id)
    try:
        return sqlite_store.create_saved_query(workspace, database, body.model_dump(mode="json"))
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="A saved query with this name already exists.") from exc


@router.put("/queries/saved/{query_id}", response_model=SavedQueryOut)
def update_saved_query(
    query_id: str,
    body: SavedQueryUpdate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    x_workspace_id: str = Header(..., alias="X-Workspace-ID"),
) -> dict:
    workspace, database = _saved_query_scope(x_database_session, x_workspace_id)
    try:
        updated = sqlite_store.update_saved_query(
            workspace, database, query_id, body.model_dump(mode="json")
        )
    except sqlite_store.SavedQueryRevisionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="A saved query with this name already exists.") from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Saved query not found.")
    return updated


@router.get("/queries/saved/{query_id}/revisions", response_model=list[SavedQueryRevisionSummaryOut])
def saved_query_revisions(
    query_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    x_workspace_id: str = Header(..., alias="X-Workspace-ID"),
) -> list:
    workspace, database = _saved_query_scope(x_database_session, x_workspace_id)
    revisions = sqlite_store.list_saved_query_revisions(workspace, database, query_id)
    if not revisions:
        raise HTTPException(status_code=404, detail="Saved query not found.")
    return revisions


@router.get("/queries/saved/{query_id}/revisions/{revision}", response_model=SavedQueryRevisionOut)
def get_saved_query_revision(
    query_id: str,
    revision: int,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    x_workspace_id: str = Header(..., alias="X-Workspace-ID"),
) -> dict:
    workspace, database = _saved_query_scope(x_database_session, x_workspace_id)
    saved = sqlite_store.get_saved_query_revision(
        workspace, database, query_id, revision
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="Saved query revision not found.")
    return saved


@router.delete("/queries/saved/{query_id}", status_code=204)
def delete_saved_query(
    query_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    x_workspace_id: str = Header(..., alias="X-Workspace-ID"),
) -> None:
    workspace, database = _saved_query_scope(x_database_session, x_workspace_id)
    if not sqlite_store.delete_saved_query(workspace, database, query_id):
        raise HTTPException(status_code=404, detail="Saved query not found.")


@router.post("/query/parse", response_model=QueryDocumentResponse)
def parse_query(req: QueryDocumentParseRequest) -> QueryDocumentResponse:
    try:
        if req.session_id:
            _require_query_builder(req.session_id)
        discover_parameters = bool(
            req.session_id
            and feature_access_service.is_enabled(
                req.session_id, "query_parameters"
            )
        )
        return query_document_service.parse(
            req, discover_parameters=discover_parameters
        )
    except KeyError:
        raise HTTPException(status_code=401, detail="Session expired. Connect to the database again.")
    except query_document_service.QueryParserUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (pyodbc.Error, ValueError) as exc:
        raise HTTPException(status_code=503, detail="SQL Server is temporarily unavailable.") from exc


@router.post("/query/edit", response_model=QueryDocumentEditResponse)
def edit_query(req: QueryDocumentEditRequest):
    try:
        if req.session_id:
            _require_query_builder(req.session_id)
        response = query_document_service.edit(req)
    except KeyError:
        raise HTTPException(status_code=401, detail="Session expired. Connect to the database again.")
    except query_document_service.QueryParserUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (pyodbc.Error, ValueError) as exc:
        raise HTTPException(status_code=503, detail="SQL Server is temporarily unavailable.") from exc
    return response


@router.post("/query/format", response_model=QueryFormatResponse)
def format_query(req: QueryFormatRequest) -> QueryFormatResponse:
    try:
        if req.session_id:
            _require_query_builder(req.session_id)
            feature_access_service.require_feature(
                req.session_id, "daily_workspace_v3"
            )
        return query_document_service.format_query(req)
    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail="Daily Workspace V3 formatting is disabled in Feature Settings.",
        ) from exc
    except KeyError:
        raise HTTPException(
            status_code=401,
            detail="Session expired. Connect to the database again.",
        )
    except query_document_service.QueryParserUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (pyodbc.Error, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="SQL Server is temporarily unavailable.",
        ) from exc


@router.post("/query/validate", response_model=QueryDocumentValidateResponse)
def validate_query(req: QueryDocumentParseRequest) -> QueryDocumentValidateResponse:
    try:
        if req.session_id:
            _require_query_builder(req.session_id)
        discover_parameters = bool(
            req.session_id
            and feature_access_service.is_enabled(
                req.session_id, "query_parameters"
            )
        )
        return query_document_service.validate(
            req, discover_parameters=discover_parameters
        )
    except KeyError:
        raise HTTPException(status_code=401, detail="Session expired. Connect to the database again.")
    except query_document_service.QueryParserUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (pyodbc.Error, ValueError) as exc:
        raise HTTPException(status_code=503, detail="SQL Server is temporarily unavailable.") from exc


@router.post("/generate-sql", response_model=GenerateSqlResponse)
def generate_sql(req: GenerateSqlRequest) -> GenerateSqlResponse:
    warnings: list[str] = []
    try:
        sql = query_builder_service.build_sql_with_warnings(req.canvas, warnings)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return GenerateSqlResponse(sql=sql, warnings=warnings)


@router.post("/run-query", response_model=RunQueryResponse)
def run_query(req: RunQueryRequest) -> RunQueryResponse:
    try:
        _require_query_builder(req.session_id)
        with sessions.connection_scope(req.session_id) as conn:
            query_document_service.assert_safe_read_only(
                req.sql,
                req.session_id,
                req.consistency_mode,
            )
            result = query_runner_service.run_query(
                conn,
                req.sql,
                req.max_rows,
                read_only_verified=True,
            )
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect to the database again.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except pyodbc.Error as exc:
        message = str(exc)
        if "timeout" in message.lower():
            raise HTTPException(status_code=504, detail="Query timed out. Try adding filters or a TOP clause.")
        raise HTTPException(status_code=400, detail=f"Query failed: {message}")
    except query_document_service.QueryParserUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (ConnectionError, OSError) as exc:
        raise HTTPException(status_code=503, detail="SQL Server is temporarily unavailable.") from exc
    return RunQueryResponse(success=True, message="OK", **result)


@router.post("/query-runs", status_code=202)
def create_query_run(
    body: QueryRunCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    x_workspace_id: str | None = Header(
        default=None, alias="X-Workspace-ID", min_length=8, max_length=128
    ),
    x_workspace_revision: int | None = Header(
        default=None, alias="X-Workspace-Revision", ge=1
    ),
) -> dict:
    try:
        _require_query_builder(x_database_session)
        query_document_service.assert_safe_read_only(
            body.sql,
            x_database_session,
            body.consistency_mode,
        )
        descriptor_context = None
        if feature_access_service.is_enabled(
            x_database_session, "result_workbench"
        ):
            validation = query_document_service.validate(
                QueryDocumentParseRequest(
                    session_id=x_database_session,
                    sql=body.sql,
                    consistency_mode=body.consistency_mode,
                )
            )
            if validation.status != "verified":
                diagnostic = next(
                    (
                        item.message
                        for item in validation.diagnostics
                        if item.blocking
                    ),
                    "Database validation did not verify this query.",
                )
                raise ValueError(diagnostic)
            info, binding = scope_binding_service.resolve_scope(
                x_database_session
            )
            descriptor_context = {
                "workspace_id": x_workspace_id,
                "workspace_revision": x_workspace_revision,
                "source_hash": validation.source_hash,
                "binding": binding,
                "context_generation": max(
                    1, int(info.get("context_generation", 1))
                ),
                "output_columns": [
                    column.model_dump(mode="json")
                    for column in validation.output_columns
                ],
                "stale_reason": None,
            }
        history_id = query_history_service.begin_capture(
            x_database_session,
            sql=body.sql,
            consistency_mode=body.consistency_mode,
            workspace_id=x_workspace_id,
            workspace_revision=x_workspace_revision,
        )
        return query_run_service.create(
            session_id=x_database_session,
            sql=body.sql,
            max_rows=body.max_rows,
            read_only_verified=True,
            descriptor_context=descriptor_context,
            history_id=history_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect to the database again.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except query_document_service.QueryParserUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/query-runs/{run_id}")
def get_query_run(
    run_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        result = query_run_service.get(run_id, x_database_session)
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Query run was not found or has expired.")
    return result


@router.get("/query-runs/{run_id}/pages")
def get_query_run_page(
    run_id: str,
    cursor: int = 0,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        result = query_run_service.page(run_id, x_database_session, cursor)
    except RuntimeError as exc:
        if str(exc) == "QUERY_NOT_COMPLETE":
            raise HTTPException(status_code=409, detail="The query is still running.") from exc
        raise
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Query result page was not found.") from exc
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Query run was not found or has expired.")
    return result


@router.delete("/query-runs/{run_id}")
def cancel_query_run(
    run_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        result = query_run_service.cancel(run_id, x_database_session)
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Query run was not found or has expired.")
    return result
