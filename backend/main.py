"""Visual SQL Builder backend entrypoint."""
from contextlib import asynccontextmanager
import asyncio
import contextlib
import hashlib
import hmac
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from config import get_settings
from contracts import API_CONTRACT_VERSION
from database import (
    ai_store,
    automation_store,
    domain_store,
    maintenance,
    parameter_profile_store,
    profiler_store,
    query_history_store,
    query_performance_store,
    runtime_store,
    schema_explorer_store,
    sp_regression_store,
    sqlite_store,
    team_library_store,
    workspace_store,
)
from routers import (
    ai,
    app_center,
    automations,
    connection,
    data_mutations,
    features,
    query,
    query_accuracy,
    query_performance,
    query_parameters,
    platform,
    query_history,
    results,
    schema,
    schema_explorer,
    snippets,
    sp,
    sp_profiler,
    sp_regression,
    team_library,
    visual_sql,
    workspaces,
)
from services.connection_service import sessions
from services.feature_access_service import resolve_identity
from services import query_run_service, result_export_service
from services.schema_explorer.service import ExplorerError
from services.schema_explorer import service as schema_explorer_service
from services.sp_profiler.manager import manager as profiler_run_manager
from services.sp_regression.manager import manager as regression_run_manager
from services.workspace_service import WorkspaceError
from services.result_service import ResultError
from services.query_parameter_service import QueryParameterError
from services.query_accuracy import service as query_accuracy_service
from services.query_accuracy.service import QueryAccuracyError
from services.query_performance.service import QueryPerformanceError
from services.query_history_service import QueryHistoryError
from services.automation.manager import AutomationError
from services.automation import manager as automation_manager
from services.team_library.service import TeamLibraryError
from services.visual_sql_service import VisualSqlError


@asynccontextmanager
async def lifespan(app: FastAPI):
    recovery = maintenance.recover_if_needed()
    if not recovery.get("healthy"):
        raise RuntimeError(
            "The application database failed its integrity check and no verified "
            "backup could be restored."
        )
    if get_settings().managed_backup_enabled:
        maintenance.create_backup("pre-migration")
    sqlite_store.init_db()
    workspace_store.init_db()
    schema_explorer_store.init_db()
    runtime_store.init_db()
    ai_store.init_db()
    profiler_store.init_db()
    query_performance_store.init_db()
    query_history_store.init_db()
    parameter_profile_store.init_db()
    automation_store.init_db()
    team_library_store.init_db()
    sp_regression_store.init_db()
    profiler_store.recover_interrupted()
    sp_regression_store.recover_interrupted()
    domain_store.recover_jobs()
    await asyncio.to_thread(profiler_run_manager.cleanup_stale_resources)
    ai_store.cleanup(get_settings().ai_history_retention_days)
    runtime_store.cleanup()
    profiler_store.cleanup()
    query_performance_store.cleanup()
    query_history_store.cleanup()
    sp_regression_store.cleanup()
    domain_store.cleanup()
    automation_manager.cleanup()
    team_library_store.cleanup()

    async def scheduled_maintenance() -> None:
        await asyncio.sleep(30)
        while True:
            try:
                if get_settings().managed_backup_enabled:
                    await asyncio.to_thread(maintenance.run_scheduled)
                await asyncio.to_thread(
                    ai_store.cleanup, get_settings().ai_history_retention_days
                )
                await asyncio.to_thread(profiler_store.cleanup)
                await asyncio.to_thread(query_performance_store.cleanup)
                await asyncio.to_thread(query_history_store.cleanup)
                await asyncio.to_thread(sp_regression_store.cleanup)
                await asyncio.to_thread(domain_store.cleanup)
                await asyncio.to_thread(automation_manager.cleanup)
                await asyncio.to_thread(team_library_store.cleanup)
            except Exception:
                logger.exception("scheduled_maintenance_failed")
            await asyncio.sleep(60 * 60)

    async def automation_scheduler() -> None:
        await asyncio.sleep(5)
        while True:
            try:
                await asyncio.to_thread(
                    automation_manager.run_due_schedules
                )
            except Exception:
                logger.exception("automation_scheduler_failed")
            await asyncio.sleep(30)

    maintenance_task = asyncio.create_task(scheduled_maintenance())
    automation_task = asyncio.create_task(automation_scheduler())
    try:
        yield
    finally:
        maintenance_task.cancel()
        automation_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await maintenance_task
        with contextlib.suppress(asyncio.CancelledError):
            await automation_task
        schema_explorer_service.shutdown()
        automation_manager.shutdown()
        regression_run_manager.shutdown()
        result_export_service.shutdown()
        query_run_service.shutdown()
        query_accuracy_service.shutdown()
        profiler_run_manager.shutdown()
        sessions.close_all()


app = FastAPI(
    title="Visual SQL Builder API",
    version="1.0.0",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)

logger = logging.getLogger("schema_explorer.http")

_API_ROUTE_FAMILIES = (
    "/api/ai", "/api/schema-explorer", "/api/data-mutations", "/api/observability",
    "/api/productivity", "/api/performance",
    "/api/query-runs", "/api/queries/saved", "/api/query-parameters",
    "/api/query-accuracy",
    "/api/query-performance",
    "/api/query-history",
    "/api/automations",
    "/api/team-library",
    "/api/visual-sql/v3",
    "/api/sp-regression",
    "/api/platform",
    "/api/query", "/api/results",
    "/api/workspaces", "/api/tasks",
    "/api/features", "/api/health", "/api/sp-viewer", "/api/sp-profiler", "/api/sp", "/api/view",
    "/api/catalogue", "/api/connections", "/api/connect", "/api/disconnect",
    "/api/test-connection", "/api/session", "/api/databases", "/api/schema",
    "/api/generate-sql", "/api/run-query", "/api/diagnostics", "/api/flow",
)


def _route_family(path: str) -> str:
    return next(
        (family for family in _API_ROUTE_FAMILIES if path.startswith(family)),
        "/api/other",
    )


def _has_valid_desktop_token(request: Request) -> bool:
    """Authorize packaged-desktop API traffic without changing web mode."""
    if not settings.desktop_token or not request.url.path.startswith("/api"):
        return True
    supplied = request.headers.get("X-VSB-Desktop-Token", "")
    return bool(supplied) and hmac.compare_digest(supplied, settings.desktop_token)


@app.middleware("http")
async def desktop_security(request: Request, call_next):
    if not _has_valid_desktop_token(request):
        return JSONResponse(
            status_code=401,
            content={"detail": "Desktop authorization is required."},
            headers={"Cache-Control": "no-store"},
        )
    client_contract = request.headers.get("X-VSB-Contract-Version")
    if client_contract and not hmac.compare_digest(
        client_contract, API_CONTRACT_VERSION
    ):
        return JSONResponse(
            status_code=409,
            content={
                "code": "CLIENT_SERVER_VERSION_MISMATCH",
                "message": (
                    "This frontend and backend API contract set do not match."
                ),
                "correlation_id": "",
                "retryable": False,
                "remediation": (
                    "Deploy or restart the tested frontend/backend/parser release set."
                ),
                "field_errors": [],
                "details": {
                    "server_contract_version": API_CONTRACT_VERSION,
                },
            },
            headers={"Cache-Control": "no-store"},
        )
    response = await call_next(request)
    if settings.desktop_token:
        response.headers.update({
            "Content-Security-Policy": (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; "
                "font-src 'self' data:; "
                "connect-src 'self'; "
                "worker-src 'self' blob:; "
                "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
            ),
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        })
    return response


def _uses_structured_errors(path: str) -> bool:
    return path.startswith((
        "/api/schema-explorer",
        "/api/ai",
        "/api/query",
        "/api/query-accuracy",
        "/api/query-performance",
        "/api/automations",
        "/api/team-library",
        "/api/visual-sql/v3",
        "/api/queries/saved",
        "/api/run-query",
        "/api/generate-sql",
        "/api/features",
        "/api/data-mutations",
        "/api/observability",
        "/api/productivity",
        "/api/activity",
        "/api/performance",
        "/api/health/details",
        "/api/tasks",
        "/api/query-runs",
        "/api/workspaces",
        "/api/runtime",
        "/api/diagnostics",
        "/api/catalogue",
        "/api/maintenance",
        "/api/sp-profiler",
        "/api/sp-regression",
        "/api/platform",
    ))


@app.middleware("http")
async def request_observability(request: Request, call_next):
    correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    request.state.correlation_id = correlation_id[:128]
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
    except Exception:
        if not _uses_structured_errors(request.url.path):
            raise
        logger.exception(
            "api_unhandled_error path=%s correlation_id=%s",
            request.url.path,
            request.state.correlation_id,
        )
        response = JSONResponse(
            status_code=500,
            content={
                "code": "INTERNAL_ERROR",
                "message": "The server could not complete this request safely.",
                "correlation_id": request.state.correlation_id,
                "retryable": False,
                "remediation": "Open App Center > Health and copy the correlation ID if the problem continues.",
            },
            headers={"Cache-Control": "no-store"},
        )
    finally:
        elapsed = time.perf_counter() - started
        schema_explorer.observe_request(request.method, request.url.path, status, elapsed)
        session_value = request.headers.get("X-Database-Session", "")
        if (
            settings.observability_enabled
            and session_value
            and not request.url.path.startswith("/api/observability")
        ):
            try:
                identity = resolve_identity(session_value)
                if runtime_store.get_preferences(identity["key"])["enabled"]:
                    runtime_store.record_performance(
                        user_key=identity["key"],
                        client_session_id=hashlib.sha256(
                            session_value.encode("utf-8")
                        ).hexdigest()[:32],
                        metric="api_server_ms",
                        component="backend",
                        value=elapsed * 1000,
                        unit="ms",
                        outcome="success" if status < 400 else "failure",
                        route_template=_route_family(request.url.path),
                        response_size_bucket="",
                        correlation_id=request.state.correlation_id,
                    )
            except Exception:
                # Observability is deliberately unable to fail the API request.
                pass
        if request.url.path.startswith("/api/schema-explorer"):
            route = request.scope.get("route")
            route_name = getattr(route, "path", "/api/schema-explorer")
            logger.info(
                "schema_explorer_request method=%s path=%s status=%s elapsed_ms=%.2f correlation_id=%s",
                request.method, request.url.path, status, elapsed * 1000, request.state.correlation_id,
            )
            if request.method != "GET":
                try:
                    session_value = request.headers.get("X-Database-Session", "")
                    schema_explorer_store.audit(
                        request.headers.get("X-Workspace-ID", "")[:128],
                        hashlib.sha256(session_value.encode("utf-8")).hexdigest()[:16] if session_value else "",
                        request.state.correlation_id,
                        f"{request.method} {route_name}",
                        "success" if status < 400 else "failure",
                        duration_ms=elapsed * 1000,
                        detail={"status": status},
                    )
                except Exception:
                    logger.exception("schema_explorer_audit_write_failed correlation_id=%s", request.state.correlation_id)
    response.headers["X-Correlation-ID"] = request.state.correlation_id
    if request.url.path.startswith("/api/workspaces"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ExplorerError)
async def explorer_error_handler(request: Request, exc: ExplorerError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": exc.retryable,
            "remediation": "Retry when the component is healthy, or open App Center > Health.",
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(WorkspaceError)
async def workspace_error_handler(
    request: Request, exc: WorkspaceError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": exc.retryable,
            "remediation": (
                "Reload the workspace and retry."
                if exc.status == 409
                else "Reconnect or open App Center > Health if the problem continues."
            ),
            "details": exc.details,
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(ResultError)
async def result_error_handler(
    request: Request, exc: ResultError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": exc.retryable,
            "remediation": (
                "Reconnect to SQL Server and retry."
                if exc.status == 401
                else "Enable Result Workbench or run the query again."
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(QueryParameterError)
async def query_parameter_error_handler(
    request: Request, exc: QueryParameterError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": exc.retryable,
            "remediation": (
                "Reconnect to SQL Server and retry."
                if exc.status == 401
                else "Enable Typed Query Parameters or retry when the parser is healthy."
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(QueryAccuracyError)
async def query_accuracy_error_handler(
    request: Request, exc: QueryAccuracyError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": exc.retryable,
            "remediation": (
                "Reconnect to SQL Server and retry."
                if exc.status == 401
                else "Enable Query Accuracy Gate, refresh validation, and retry."
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(QueryPerformanceError)
async def query_performance_error_handler(
    request: Request, exc: QueryPerformanceError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": exc.retryable,
            "remediation": (
                exc.remediation
                or (
                    "Reconnect to SQL Server and retry."
                    if exc.status == 401
                    else "Enable Query Performance Lab, refresh validation, and retry."
                )
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(QueryHistoryError)
async def query_history_error_handler(
    request: Request, exc: QueryHistoryError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": exc.retryable,
            "remediation": (
                "Reconnect to SQL Server and retry."
                if exc.status == 401
                else "Enable Semantic Query History and retry with an owned entry."
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(AutomationError)
async def automation_error_handler(
    request: Request, exc: AutomationError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(
                request.state, "correlation_id", ""
            ),
            "retryable": exc.retryable,
            "remediation": (
                "Reconnect to SQL Server and retry."
                if exc.status == 401
                else "Review the frozen revisions, binding, profile, output policy, and preflight."
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(TeamLibraryError)
async def team_library_error_handler(
    request: Request, exc: TeamLibraryError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(
                request.state, "correlation_id", ""
            ),
            "retryable": exc.retryable,
            "remediation": (
                "Reconnect with an individually attributable identity and verify team membership/role."
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(VisualSqlError)
async def visual_sql_error_handler(
    request: Request, exc: VisualSqlError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(
                request.state, "correlation_id", ""
            ),
            "retryable": exc.retryable,
            "remediation": (
                "Keep the exact SQL, reparse the current source, and use only operations advertised by that exact node."
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    if not _uses_structured_errors(request.url.path):
        return await request_validation_exception_handler(request, exc)
    return JSONResponse(
        status_code=422,
        content={
            "code": "VALIDATION_ERROR",
            "message": "One or more request values are invalid.",
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": False,
            "remediation": "Review the highlighted values and submit the request again.",
        },
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(StarletteHTTPException)
async def explorer_http_error_handler(request: Request, exc: StarletteHTTPException):
    if not _uses_structured_errors(request.url.path):
        return await http_exception_handler(request, exc)
    detail = exc.detail
    structured_detail = detail if isinstance(detail, dict) else {}
    code = str(structured_detail.get("code") or ("NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"))
    if request.url.path.startswith("/api/schema-explorer"):
        message = "The requested schema explorer resource was not found." if exc.status_code == 404 else "The request could not be completed."
    else:
        message = str(structured_detail.get("message") or (detail if isinstance(detail, str) else "The request could not be completed."))
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": code,
            "message": message,
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "retryable": bool(structured_detail.get("retryable", exc.status_code >= 500)),
            "remediation": (
                "Reconnect to SQL Server and retry."
                if exc.status_code == 401
                else "Review permissions or open App Center > Health if the problem continues."
            ),
        },
        headers={"Cache-Control": "no-store"},
    )

app.include_router(connection.router)
app.include_router(features.router)
app.include_router(ai.router)
app.include_router(app_center.router)
app.include_router(schema.router)
app.include_router(schema_explorer.router)
app.include_router(query.router)
app.include_router(query_accuracy.router)
app.include_router(query_performance.router)
app.include_router(query_parameters.router)
app.include_router(platform.router)
app.include_router(query_history.router)
app.include_router(automations.router)
app.include_router(team_library.router)
app.include_router(visual_sql.router)
app.include_router(results.router)
app.include_router(data_mutations.router)
app.include_router(sp.router)
app.include_router(sp_profiler.router)
app.include_router(sp_regression.router)
app.include_router(snippets.router)
app.include_router(workspaces.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}
