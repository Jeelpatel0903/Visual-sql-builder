"""Stored Procedure Profiler API.

Every endpoint is session/principal scoped and the existing procedure execution
endpoint is deliberately not reused or changed.
"""
from __future__ import annotations

import asyncio
import base64
import json
from io import BytesIO
from typing import Literal, Optional

import pyodbc
from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from database import profiler_store
from models.profiler import (
    CapabilityReport,
    ComparisonRequest,
    ConfirmationRequest,
    ConfirmationResponse,
    CreateProfilerRunRequest,
    CursorPage,
    PreflightRequest,
    PreflightResult,
    ProfilerFinding,
    ProfilerPlan,
    ProfilerRun,
    ProfilerSettings,
    RoleAssignment,
    RoleAssignmentRequest,
    RunComparison,
    RunHistoryPage,
    UpdateProfilerRunRequest,
)
from services import feature_access_service
from services.connection_service import sessions
from services.sp_profiler import analysis, exports, preflight
from services.sp_profiler.manager import manager

router = APIRouter(prefix="/api/sp-profiler", tags=["stored-procedure-profiler"])
SessionHeader = Header(..., alias="X-Database-Session")
_TERMINAL = {"completed", "failed", "cancelled", "timed_out", "interrupted"}


def _identity(session_id: str) -> dict:
    try:
        sessions.get(session_id)
        return feature_access_service.resolve_identity(session_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=401,
            detail="Session expired. Connect to the database again.",
        ) from exc


def _owned_run(run_id: str, session_id: str) -> tuple[dict, dict]:
    identity = _identity(session_id)
    run = profiler_store.get_run(run_id, identity["key"])
    if run is None:
        raise HTTPException(status_code=404, detail="Profiler run not found.")
    return identity, run


def _translate_error(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(
            status_code=401, detail="Session expired. Connect to the database again."
        )
    if isinstance(exc, preflight.ProfilerPolicyError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, preflight.ProfilerPreflightError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, pyodbc.Error):
        return HTTPException(
            status_code=400,
            detail="SQL Server could not complete profiler capability or preflight checks.",
        )
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=500, detail="The profiler request could not be completed.")


def _offset(cursor: Optional[str]) -> int:
    if not cursor:
        return 0
    try:
        decoded = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        payload = json.loads(decoded.decode("utf-8"))
        value = int(payload["offset"])
        if value < 0:
            raise ValueError
        return value
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=422, detail="The pagination cursor is invalid.") from exc


def _cursor(offset: Optional[int]) -> Optional[str]:
    if offset is None:
        return None
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


@router.get("/capabilities", response_model=CapabilityReport)
def get_capabilities(
    x_database_session: str = SessionHeader,
) -> CapabilityReport:
    try:
        return CapabilityReport.model_validate(
            preflight.capabilities(x_database_session)
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/preflight", response_model=PreflightResult)
def run_preflight(
    body: PreflightRequest,
    x_database_session: str = SessionHeader,
) -> PreflightResult:
    try:
        return preflight.preflight(x_database_session, body)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/confirmations", response_model=ConfirmationResponse)
def create_confirmation(
    body: ConfirmationRequest,
    x_database_session: str = SessionHeader,
) -> ConfirmationResponse:
    try:
        return preflight.confirm(
            x_database_session, body.preflight_id, body.phrase
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/runs", response_model=ProfilerRun, status_code=202)
def create_run(
    body: CreateProfilerRunRequest,
    x_database_session: str = SessionHeader,
) -> ProfilerRun:
    try:
        return manager.create(x_database_session, body)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/runs", response_model=RunHistoryPage)
def run_history(
    x_database_session: str = SessionHeader,
    cursor: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    search: str = Query(default="", max_length=256),
    status: str = Query(default="", max_length=32),
    database: str = Query(default="", max_length=256),
) -> RunHistoryPage:
    identity = _identity(x_database_session)
    items, total, next_offset = profiler_store.list_runs(
        identity["key"],
        cursor=_offset(cursor),
        limit=limit,
        search=search,
        status=status,
        database=database,
    )
    return RunHistoryPage.model_validate(
        {"items": items, "total": total, "next_cursor": _cursor(next_offset)}
    )


@router.get("/runs/{run_id}", response_model=ProfilerRun)
def get_run(
    run_id: str, x_database_session: str = SessionHeader
) -> ProfilerRun:
    _, run = _owned_run(run_id, x_database_session)
    return ProfilerRun.model_validate(run)


@router.delete("/runs/{run_id}", status_code=204)
def delete_run(
    run_id: str, x_database_session: str = SessionHeader
) -> Response:
    try:
        preflight.require_role(
            x_database_session, "profiler_operator", "profiler_admin"
        )
    except Exception as exc:
        raise _translate_error(exc) from exc
    identity, run = _owned_run(run_id, x_database_session)
    if run["status"] not in _TERMINAL:
        raise HTTPException(status_code=409, detail="Cancel the active run before deleting it.")
    if not profiler_store.delete_run(run_id, identity["key"]):
        raise HTTPException(status_code=404, detail="Profiler run not found.")
    profiler_store.audit(
        principal_key=identity["key"],
        principal_display=identity["display_name"],
        server=run["server"],
        database=run["database"],
        environment=run["environment"],
        run_id=run_id,
        action="run_deleted",
        status="completed",
    )
    return Response(status_code=204)


@router.post("/runs/{run_id}/cancel", response_model=ProfilerRun)
def cancel_run(
    run_id: str, x_database_session: str = SessionHeader
) -> ProfilerRun:
    identity, _ = _owned_run(run_id, x_database_session)
    run = manager.cancel(run_id, identity["key"])
    if run is None:
        raise HTTPException(status_code=404, detail="Profiler run not found.")
    return ProfilerRun.model_validate(run)


@router.patch("/runs/{run_id}", response_model=ProfilerRun)
def update_run(
    run_id: str,
    body: UpdateProfilerRunRequest,
    x_database_session: str = SessionHeader,
) -> ProfilerRun:
    identity, _ = _owned_run(run_id, x_database_session)
    if not profiler_store.update_notes_labels(
        run_id, identity["key"], body.notes, body.labels
    ):
        raise HTTPException(status_code=404, detail="Profiler run not found.")
    updated = profiler_store.get_run(run_id, identity["key"])
    assert updated is not None
    return ProfilerRun.model_validate(updated)


@router.get("/runs/{run_id}/events")
async def run_events(
    request: Request,
    run_id: str,
    x_database_session: str = SessionHeader,
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    identity, _ = _owned_run(run_id, x_database_session)
    try:
        sequence = max(0, int(last_event_id or 0))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Last-Event-ID must be an integer.") from exc

    async def stream():
        nonlocal sequence
        quiet_ticks = 0
        while True:
            if await request.is_disconnected():
                return
            events = profiler_store.events_after(
                run_id, identity["key"], sequence, limit=500
            )
            if events:
                quiet_ticks = 0
                for event in events:
                    sequence = event["sequence"]
                    payload = json.dumps(
                        {
                            **event["payload"],
                            "created_at": event["created_at"],
                        },
                        separators=(",", ":"),
                        ensure_ascii=False,
                    )
                    yield (
                        f"id: {sequence}\n"
                        f"event: {event['type']}\n"
                        f"data: {payload}\n\n"
                    )
            else:
                quiet_ticks += 1
                if quiet_ticks % 15 == 0:
                    yield ": keep-alive\n\n"
            current = profiler_store.get_run(run_id, identity["key"])
            if current is None:
                return
            if current["status"] in _TERMINAL and not events:
                return
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/runs/{run_id}/operations", response_model=CursorPage)
def run_operations(
    run_id: str,
    x_database_session: str = SessionHeader,
    cursor: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    search: str = Query(default="", max_length=256),
    kind: str = Query(default="", max_length=64),
    sort: Literal["sequence", "duration_desc", "cpu_desc"] = "sequence",
) -> CursorPage:
    identity, _ = _owned_run(run_id, x_database_session)
    items, total, next_offset = profiler_store.operations(
        run_id,
        identity["key"],
        cursor=_offset(cursor),
        limit=limit,
        search=search,
        kind=kind,
        sort=sort,
    )
    return CursorPage(
        items=items, total=total, next_cursor=_cursor(next_offset)
    )


@router.get("/runs/{run_id}/plans", response_model=CursorPage)
def run_plans(
    run_id: str,
    x_database_session: str = SessionHeader,
    cursor: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> CursorPage:
    identity, _ = _owned_run(run_id, x_database_session)
    all_items = profiler_store.plans(run_id, identity["key"])
    offset = _offset(cursor)
    items = all_items[offset : offset + limit]
    next_offset = offset + limit if offset + limit < len(all_items) else None
    return CursorPage(
        items=[ProfilerPlan.model_validate(item) for item in items],
        total=len(all_items),
        next_cursor=_cursor(next_offset),
    )


@router.get("/runs/{run_id}/findings", response_model=CursorPage)
def run_findings(
    run_id: str,
    x_database_session: str = SessionHeader,
    cursor: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> CursorPage:
    identity, _ = _owned_run(run_id, x_database_session)
    all_items = profiler_store.findings(run_id, identity["key"])
    offset = _offset(cursor)
    items = all_items[offset : offset + limit]
    next_offset = offset + limit if offset + limit < len(all_items) else None
    return CursorPage(
        items=[ProfilerFinding.model_validate(item) for item in items],
        total=len(all_items),
        next_cursor=_cursor(next_offset),
    )


@router.get("/runs/{run_id}/source")
def run_source(
    run_id: str,
    x_database_session: str = SessionHeader,
    cursor: Optional[str] = Query(default=None),
    limit: int = Query(default=100_000, ge=1, le=200_000),
) -> dict:
    identity, _ = _owned_run(run_id, x_database_session)
    source = profiler_store.source_for(run_id, identity["key"])
    if source is None:
        raise HTTPException(status_code=404, detail="Profiler source not found.")
    offset = _offset(cursor)
    next_offset = offset + limit if offset + limit < len(source) else None
    return {
        "text": source[offset : offset + limit],
        "start_offset": offset,
        "total_characters": len(source),
        "next_cursor": _cursor(next_offset),
    }


@router.get("/runs/{run_id}/plans/{plan_id}/sqlplan")
def raw_plan(
    run_id: str,
    plan_id: str,
    x_database_session: str = SessionHeader,
) -> Response:
    try:
        preflight.require_role(
            x_database_session, "profiler_operator", "profiler_admin"
        )
    except Exception as exc:
        raise _translate_error(exc) from exc
    identity, _ = _owned_run(run_id, x_database_session)
    xml = profiler_store.plan_xml(run_id, plan_id, identity["key"])
    if xml is None:
        raise HTTPException(status_code=404, detail="Execution plan not found.")
    return Response(
        content=xml.encode("utf-8"),
        media_type="application/sqlplan+xml",
        headers={
            "Content-Disposition": f'attachment; filename="profile-{run_id[:8]}.sqlplan"'
        },
    )


@router.post("/comparisons", response_model=RunComparison)
def compare_runs(
    body: ComparisonRequest,
    x_database_session: str = SessionHeader,
) -> RunComparison:
    identity, left = _owned_run(body.left_run_id, x_database_session)
    _, right = _owned_run(body.right_run_id, x_database_session)
    left_internal = profiler_store.get_run_internal(body.left_run_id)
    right_internal = profiler_store.get_run_internal(body.right_run_id)
    parameter_equal = (
        left_internal["parameter_fingerprint"]
        == right_internal["parameter_fingerprint"]
        if left_internal and right_internal
        else None
    )
    result = analysis.compare_runs(
        left,
        right,
        profiler_store.all_operations(body.left_run_id, identity["key"]),
        profiler_store.all_operations(body.right_run_id, identity["key"]),
        profiler_store.findings(body.left_run_id, identity["key"]),
        profiler_store.findings(body.right_run_id, identity["key"]),
        parameter_equal,
        profiler_store.plans(body.left_run_id, identity["key"]),
        profiler_store.plans(body.right_run_id, identity["key"]),
    )
    return RunComparison.model_validate(result)


@router.get("/runs/{run_id}/export")
def export_run(
    run_id: str,
    format: Literal["csv", "json", "xlsx", "pdf"] = Query(...),
    x_database_session: str = SessionHeader,
) -> Response:
    try:
        preflight.require_role(
            x_database_session, "profiler_operator", "profiler_admin"
        )
    except Exception as exc:
        raise _translate_error(exc) from exc
    identity, run = _owned_run(run_id, x_database_session)
    operations = profiler_store.all_operations(run_id, identity["key"])
    findings = profiler_store.findings(run_id, identity["key"])
    plans = profiler_store.plans(run_id, identity["key"])
    if format == "csv":
        content, media = exports.csv_export(operations), "text/csv; charset=utf-8"
    elif format == "xlsx":
        content, media = (
            exports.xlsx_export(run, operations, findings),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    elif format == "pdf":
        content, media = exports.pdf_export(run, operations, findings), "application/pdf"
    else:
        content, media = (
            exports.json_export(run, operations, findings, plans),
            "application/json",
        )
    profiler_store.audit(
        principal_key=identity["key"],
        principal_display=identity["display_name"],
        server=run["server"],
        database=run["database"],
        environment=run["environment"],
        run_id=run_id,
        action="run_exported",
        status="completed",
    )
    return StreamingResponse(
        BytesIO(content),
        media_type=media,
        headers={
            "Content-Disposition": (
                f'attachment; filename="profile-{run_id[:8]}.{format}"'
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/settings", response_model=ProfilerSettings)
def get_settings(
    x_database_session: str = SessionHeader,
) -> ProfilerSettings:
    try:
        return preflight.settings_for(x_database_session)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.put("/settings", response_model=ProfilerSettings)
def update_settings(
    body: ProfilerSettings,
    x_database_session: str = SessionHeader,
) -> ProfilerSettings:
    try:
        return preflight.save_settings(x_database_session, body)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/roles", response_model=list[RoleAssignment])
def list_roles(
    x_database_session: str = SessionHeader,
) -> list[RoleAssignment]:
    try:
        preflight.require_role(x_database_session, "profiler_admin")
    except Exception as exc:
        raise _translate_error(exc) from exc
    return [
        RoleAssignment.model_validate(item) for item in profiler_store.list_roles()
    ]


@router.put("/roles/{principal_key}", response_model=RoleAssignment)
def assign_role(
    principal_key: str,
    body: RoleAssignmentRequest,
    x_database_session: str = SessionHeader,
) -> RoleAssignment:
    try:
        preflight.require_role(x_database_session, "profiler_admin")
    except Exception as exc:
        raise _translate_error(exc) from exc
    if principal_key != body.principal_key:
        raise HTTPException(
            status_code=422, detail="The path and body principal keys must match."
        )
    identity = _identity(x_database_session)
    return RoleAssignment.model_validate(
        profiler_store.assign_role(
            body.principal_key,
            body.display_name,
            body.role,
            identity["key"],
        )
    )
