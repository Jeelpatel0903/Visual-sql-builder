"""Production API surface for the Database Schema Explorer."""
from __future__ import annotations

import io
import threading
import time
from collections import defaultdict, deque
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from config import get_settings
from database import schema_explorer_store as store
from models.schema_explorer import (
    ArtifactUpsert,
    CompareRequest,
    ExplorerContextResponse,
    GraphResponse,
    JobResponse,
    LayoutCreate,
    LayoutOut,
    LayoutUpdate,
    ObjectDetailResponse,
    ProfileRequest,
    RelationshipValidationRequest,
    RefreshRequest,
    SearchResponse,
    SqlRequest,
    SqlResponse,
    TelemetryBatch,
)
from services.schema_explorer import service
from services import feature_access_service

try:
    from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

    REQUESTS = Counter(
        "schema_explorer_http_requests_total", "Schema Explorer HTTP requests", ["method", "route", "status"]
    )
    LATENCY = Histogram(
        "schema_explorer_http_request_duration_seconds", "Schema Explorer request latency", ["method", "route"]
    )
except ImportError:  # pragma: no cover - requirements install this in production
    CONTENT_TYPE_LATEST = "text/plain"
    REQUESTS = LATENCY = None


def _require_user_feature(
    x_database_session: Annotated[
        str, Header(alias="X-Database-Session", min_length=1, max_length=256)
    ],
) -> None:
    try:
        feature_access_service.require_feature(x_database_session, "schema_explorer")
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


router = APIRouter(
    prefix="/api/schema-explorer",
    tags=["schema-explorer"],
    dependencies=[Depends(_require_user_feature)],
)
SessionHeader = Annotated[str, Header(alias="X-Database-Session", min_length=1, max_length=256)]
WorkspaceHeader = Annotated[str, Header(alias="X-Workspace-ID", min_length=8, max_length=128)]


class _RateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, key: str, bucket: str, limit: int, window: int) -> None:
        now = time.monotonic()
        with self._lock:
            events = self._events[(key, bucket)]
            while events and now - events[0] > window:
                events.popleft()
            if len(events) >= limit:
                raise service.ExplorerError(429, "RATE_LIMITED", "Too many Explorer requests. Try again shortly.", True)
            events.append(now)


_rate = _RateLimiter()


def _enabled() -> None:
    if not get_settings().schema_explorer_enabled:
        raise service.ExplorerError(503, "FEATURE_DISABLED", "Database Schema Explorer is disabled.")


def observe_request(method: str, route: str, status: int, elapsed_seconds: float) -> None:
    if REQUESTS is not None and route.startswith("/api/schema-explorer"):
        REQUESTS.labels(method=method, route=route, status=str(status)).inc()
        LATENCY.labels(method=method, route=route).observe(elapsed_seconds)


@router.get("/context", response_model=ExplorerContextResponse)
def get_context(session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    _rate.check(session_id, "detail", get_settings().schema_explorer_search_rate_per_minute, 60)
    return service.context_response(session_id, database)


@router.post("/refresh", response_model=JobResponse, status_code=202)
def refresh(body: RefreshRequest, session_id: SessionHeader, workspace_id: WorkspaceHeader) -> dict:
    _enabled()
    if body.force:
        _rate.check(session_id, "refresh", get_settings().schema_explorer_refresh_rate_per_five_minutes, 300)
    return service.start_refresh(session_id, workspace_id, body.database, body.force)


def _typed_job(job_id: str, workspace_id: str, kind: str) -> dict:
    job = service.get_job(job_id, workspace_id)
    if job["kind"] != kind:
        raise service.ExplorerError(404, "JOB_NOT_FOUND", "Explorer job was not found.")
    return job


@router.get("/refresh/{job_id}", response_model=JobResponse)
def get_refresh_job(job_id: str, workspace_id: WorkspaceHeader) -> dict:
    _enabled()
    return _typed_job(job_id, workspace_id, "refresh")


@router.delete("/refresh/{job_id}", response_model=JobResponse)
def cancel_refresh_job(job_id: str, workspace_id: WorkspaceHeader) -> dict:
    _enabled()
    _typed_job(job_id, workspace_id, "refresh")
    return service.cancel_job(job_id, workspace_id)


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(job_id: str, workspace_id: WorkspaceHeader) -> dict:
    _enabled()
    return service.get_job(job_id, workspace_id)


@router.delete("/jobs/{job_id}", response_model=JobResponse)
def cancel_job(job_id: str, workspace_id: WorkspaceHeader) -> dict:
    _enabled()
    return service.cancel_job(job_id, workspace_id)


@router.get("/search", response_model=SearchResponse)
def search(
    session_id: SessionHeader,
    q: str = Query(default="", max_length=300),
    kinds: list[str] = Query(default=[]),
    schemas: list[str] = Query(default=[]),
    mode: str = Query(default="partial", pattern="^(exact|prefix|partial|fuzzy)$"),
    cursor: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    database: Optional[str] = None,
) -> dict:
    _enabled()
    _rate.check(session_id, "search", get_settings().schema_explorer_search_rate_per_minute, 60)
    allowed = {"table", "view", "column", "procedure", "function", "trigger", "constraint", "index", "relationship"}
    if any(kind not in allowed for kind in kinds):
        raise service.ExplorerError(422, "INVALID_SEARCH_TYPE", "One or more search types are invalid.")
    return service.search(session_id, q, kinds, schemas, mode, cursor, limit, database)


@router.get("/objects/{object_id}", response_model=ObjectDetailResponse)
def object_detail(object_id: str, session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    _rate.check(session_id, "detail", get_settings().schema_explorer_search_rate_per_minute, 60)
    return service.object_detail(session_id, object_id, database)


@router.get("/graph", response_model=GraphResponse)
def graph(
    root_id: str,
    session_id: SessionHeader,
    depth: int = Query(default=1, ge=0, le=5),
    direction: str = Query(default="both", pattern="^(both|inbound|outbound)$"),
    include_dependencies: bool = False,
    database: Optional[str] = None,
) -> dict:
    _enabled()
    _rate.check(session_id, "detail", get_settings().schema_explorer_search_rate_per_minute, 60)
    return service.graph(
        session_id, root_id, depth, direction, include_dependencies, database,
        node_limit=get_settings().schema_explorer_initial_graph_nodes,
    )


@router.get("/graph/expand", response_model=GraphResponse)
def graph_expand(
    node_id: str,
    session_id: SessionHeader,
    cursor: int = Query(default=0, ge=0),
    direction: str = Query(default="both", pattern="^(both|inbound|outbound)$"),
    include_dependencies: bool = False,
    database: Optional[str] = None,
) -> dict:
    _enabled()
    _rate.check(session_id, "detail", get_settings().schema_explorer_search_rate_per_minute, 60)
    return service.graph(
        session_id, node_id, 1, direction, include_dependencies, database,
        node_limit=min(
            get_settings().schema_explorer_max_expand_nodes,
            get_settings().schema_explorer_initial_graph_nodes,
        ) + 1,
        neighbor_offset=cursor,
    )


@router.get("/impact/{object_id}", response_model=GraphResponse)
def impact(object_id: str, session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    _rate.check(session_id, "detail", get_settings().schema_explorer_search_rate_per_minute, 60)
    return service.impact(session_id, object_id, database)


@router.post("/profile", response_model=JobResponse, status_code=202)
def profile(body: ProfileRequest, session_id: SessionHeader, workspace_id: WorkspaceHeader,
            database: Optional[str] = None) -> dict:
    _enabled()
    _rate.check(session_id, "profile", get_settings().schema_explorer_profile_rate_per_five_minutes, 300)
    return service.start_profile(session_id, workspace_id, body.column_id, body.include_samples, database)


@router.get("/profile/{job_id}", response_model=JobResponse)
def get_profile_job(job_id: str, workspace_id: WorkspaceHeader) -> dict:
    _enabled()
    return _typed_job(job_id, workspace_id, "profile")


@router.delete("/profile/{job_id}", response_model=JobResponse)
def cancel_profile_job(job_id: str, workspace_id: WorkspaceHeader) -> dict:
    _enabled()
    _typed_job(job_id, workspace_id, "profile")
    return service.cancel_job(job_id, workspace_id)


@router.post("/validate-relationship", response_model=JobResponse, status_code=202)
def validate_relationship(body: RelationshipValidationRequest, session_id: SessionHeader,
                          workspace_id: WorkspaceHeader, database: Optional[str] = None) -> dict:
    _enabled()
    _rate.check(session_id, "profile", get_settings().schema_explorer_profile_rate_per_five_minutes, 300)
    return service.start_relationship_validation(
        session_id, workspace_id, body.relationship_id, database
    )


@router.post("/compare")
def compare(body: CompareRequest, session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    _rate.check(session_id, "detail", get_settings().schema_explorer_search_rate_per_minute, 60)
    return service.compare(session_id, body.kind, body.left_id, body.right_id, database)


@router.get("/history")
def history(session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    return service.history(session_id, database)


@router.get("/changes")
def changes(session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    return service.change_history(session_id, database)


@router.get("/diagnostics")
def diagnostics(session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    _rate.check(session_id, "detail", get_settings().schema_explorer_search_rate_per_minute, 60)
    return service.diagnostics(session_id, database)


@router.post("/sql", response_model=SqlResponse)
def generate_sql(body: SqlRequest, session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    _rate.check(session_id, "detail", get_settings().schema_explorer_search_rate_per_minute, 60)
    return service.generate_sql(session_id, body.kind, body.object_ids, body.max_rows, database)


@router.post("/exports/metadata")
def export_metadata(
    session_id: SessionHeader,
    format: str = Query(pattern="^(json|csv|xlsx|markdown|html)$"),
    object_ids: list[str] = Query(default=[]),
    database: Optional[str] = None,
) -> StreamingResponse:
    _enabled()
    _rate.check(session_id, "export", get_settings().schema_explorer_export_rate_per_minute, 60)
    content, media_type, filename = service.export_metadata(session_id, format, object_ids, database)
    return StreamingResponse(io.BytesIO(content), media_type=media_type,
                             headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                      "Cache-Control": "no-store"})


@router.get("/layouts", response_model=list[LayoutOut])
def layouts(session_id: SessionHeader, workspace_id: WorkspaceHeader,
            database: Optional[str] = None) -> list[dict]:
    _enabled()
    context = service.get_context(session_id, database)
    return store.list_layouts(workspace_id, context.scope_key)


@router.post("/layouts", response_model=LayoutOut, status_code=201)
def create_layout(body: LayoutCreate, session_id: SessionHeader, workspace_id: WorkspaceHeader,
                  database: Optional[str] = None) -> dict:
    _enabled()
    context = service.get_context(session_id, database)
    payload = body.model_dump()
    payload["database_scope"] = context.scope_key
    return store.create_layout(workspace_id, payload)


@router.put("/layouts/{layout_id}", response_model=LayoutOut)
def update_layout(layout_id: str, body: LayoutUpdate, session_id: SessionHeader,
                  workspace_id: WorkspaceHeader, database: Optional[str] = None) -> dict:
    _enabled()
    _layout_in_current_scope(layout_id, workspace_id, session_id, database)
    updated = store.update_layout(layout_id, workspace_id, body.model_dump(exclude_none=True))
    if not updated:
        raise service.ExplorerError(404, "LAYOUT_NOT_FOUND", "Saved layout was not found.")
    return updated


@router.delete("/layouts/{layout_id}", status_code=204)
def delete_layout(layout_id: str, session_id: SessionHeader, workspace_id: WorkspaceHeader,
                  database: Optional[str] = None) -> Response:
    _enabled()
    _layout_in_current_scope(layout_id, workspace_id, session_id, database)
    if not store.delete_layout(layout_id, workspace_id):
        raise service.ExplorerError(404, "LAYOUT_NOT_FOUND", "Saved layout was not found.")
    return Response(status_code=204)


@router.post("/layouts/{layout_id}/share", response_model=LayoutOut)
def share_layout(layout_id: str, session_id: SessionHeader, workspace_id: WorkspaceHeader,
                 database: Optional[str] = None) -> dict:
    _enabled()
    if not get_settings().schema_explorer_sharing_enabled:
        raise service.ExplorerError(403, "SHARING_DISABLED", "Layout sharing is disabled.")
    _layout_in_current_scope(layout_id, workspace_id, session_id, database)
    result = store.share_layout(layout_id, workspace_id)
    if not result:
        raise service.ExplorerError(404, "LAYOUT_NOT_FOUND", "Saved layout was not found.")
    return result


@router.delete("/layouts/{layout_id}/share", response_model=LayoutOut)
def revoke_layout(layout_id: str, session_id: SessionHeader, workspace_id: WorkspaceHeader,
                  database: Optional[str] = None) -> dict:
    _enabled()
    _layout_in_current_scope(layout_id, workspace_id, session_id, database)
    if not store.revoke_layout(layout_id, workspace_id):
        raise service.ExplorerError(404, "LAYOUT_NOT_FOUND", "Saved layout was not found.")
    result = store.get_layout(layout_id, workspace_id)
    assert result is not None
    return result


def _layout_in_current_scope(layout_id: str, workspace_id: str, session_id: str,
                             database: Optional[str]) -> dict:
    layout = store.get_layout(layout_id, workspace_id)
    if not layout:
        raise service.ExplorerError(404, "LAYOUT_NOT_FOUND", "Saved layout was not found.")
    context = service.get_context(session_id, database)
    if layout["database_scope"] != context.scope_key:
        raise service.ExplorerError(409, "DATABASE_MISMATCH", "Connect to the database used by this layout.")
    return layout


@router.get("/shared/{token}", response_model=LayoutOut)
def shared_layout(token: str, session_id: SessionHeader, database: Optional[str] = None) -> dict:
    _enabled()
    layout = store.shared_layout(token)
    if not layout:
        raise service.ExplorerError(404, "SHARE_NOT_FOUND", "Shared layout is unavailable or revoked.")
    return service.permission_filter_layout(session_id, layout, database)


@router.get("/artifacts")
def artifacts(session_id: SessionHeader, workspace_id: WorkspaceHeader,
              kind: Optional[str] = None, database: Optional[str] = None) -> list[dict]:
    _enabled()
    return service.list_artifacts(session_id, workspace_id, kind, database)


@router.post("/artifacts", status_code=201)
def upsert_artifact(body: ArtifactUpsert, session_id: SessionHeader,
                    workspace_id: WorkspaceHeader, database: Optional[str] = None) -> dict:
    _enabled()
    context = service.get_context(session_id, database)
    return store.upsert_artifact(workspace_id, context.scope_key, body.model_dump())


@router.delete("/artifacts/{artifact_id}", status_code=204)
def delete_artifact(artifact_id: str, session_id: SessionHeader, workspace_id: WorkspaceHeader,
                    database: Optional[str] = None) -> Response:
    _enabled()
    artifact = store.get_artifact(artifact_id, workspace_id)
    if not artifact:
        raise service.ExplorerError(404, "ARTIFACT_NOT_FOUND", "Saved item was not found.")
    context = service.get_context(session_id, database)
    if artifact["database_scope"] != context.scope_key:
        raise service.ExplorerError(409, "DATABASE_MISMATCH", "Connect to the database used by this saved item.")
    if not store.delete_artifact(artifact_id, workspace_id):
        raise service.ExplorerError(404, "ARTIFACT_NOT_FOUND", "Saved item was not found.")
    return Response(status_code=204)


@router.post("/telemetry", status_code=204)
def telemetry(
    body: TelemetryBatch,
    session_id: SessionHeader,
    workspace_id: WorkspaceHeader,
) -> Response:
    _enabled()
    service.telemetry(
        session_id,
        workspace_id,
        [event.model_dump() for event in body.events],
    )
    return Response(status_code=204)


@router.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    _enabled()
    if REQUESTS is None:
        raise service.ExplorerError(503, "METRICS_UNAVAILABLE", "Metrics dependency is unavailable.")
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
