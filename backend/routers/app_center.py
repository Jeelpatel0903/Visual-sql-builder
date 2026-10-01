"""Productivity, task, privacy, runtime and diagnostic endpoints."""
from __future__ import annotations

import io
import hmac
import json
import zipfile
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import Response

from config import get_settings
from database import runtime_store, schema_explorer_store
from database import maintenance
from models.app_center import (
    ObservabilityEventBatch,
    ObservabilityPreferencesUpdate,
    ProductivityBaselinesUpdate,
    RuntimeIncidentIn,
)
from services import app_center_service
from services.feature_access_service import resolve_identity

router = APIRouter(prefix="/api", tags=["app-center"])
SessionHeader = str


def _service_error(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=401, detail="Database session is no longer available.")
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=500, detail="The local application service could not complete this request.")


@router.get("/observability/preferences")
def observability_preferences(
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return app_center_service.preferences(session_id)
    except Exception as exc:
        raise _service_error(exc) from exc


@router.put("/observability/preferences")
def update_observability_preferences(
    body: ObservabilityPreferencesUpdate,
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return app_center_service.update_preferences(
            session_id,
            enabled=body.enabled,
            notice_acknowledged=body.notice_acknowledged,
            idle_threshold_seconds=body.idle_threshold_seconds,
        )
    except Exception as exc:
        raise _service_error(exc) from exc


@router.post("/observability/events", status_code=202)
def observability_events(
    body: ObservabilityEventBatch,
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return app_center_service.record_events(session_id, body.events)
    except Exception as exc:
        raise _service_error(exc) from exc


@router.delete("/observability/my-data", status_code=204)
def delete_observability_data(
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> Response:
    try:
        app_center_service.delete_my_data(session_id)
    except Exception as exc:
        raise _service_error(exc) from exc
    return Response(status_code=204)


@router.get("/observability/my-data")
def export_observability_data(
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> Response:
    try:
        exported = app_center_service.export_my_data(session_id)
    except Exception as exc:
        raise _service_error(exc) from exc
    return Response(
        content=json.dumps(exported, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="visual-sql-builder-my-data.json"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/productivity/summary")
def productivity_summary(
    days: int = Query(default=7, ge=1, le=400),
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return app_center_service.productivity(
            session_id, days=days, date_from=date_from, date_to=date_to
        )
    except Exception as exc:
        raise _service_error(exc) from exc


@router.get("/productivity/baselines")
def productivity_baselines(
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return {"baselines": app_center_service.baselines(session_id)}
    except Exception as exc:
        raise _service_error(exc) from exc


@router.put("/productivity/baselines")
def update_productivity_baselines(
    body: ProductivityBaselinesUpdate,
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return {
            "baselines": app_center_service.update_baselines(
                session_id, body.baselines
            )
        }
    except Exception as exc:
        raise _service_error(exc) from exc


@router.get("/activity")
def activity(
    days: int = Query(default=7, ge=1, le=400),
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    limit: int = Query(default=100, ge=1, le=200),
    before: Optional[str] = Query(default=None),
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return app_center_service.activity(
            session_id,
            days=days,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            before=before,
        )
    except Exception as exc:
        raise _service_error(exc) from exc


@router.get("/performance/summary")
def performance_summary(
    days: int = Query(default=7, ge=1, le=400),
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return app_center_service.performance(
            session_id, days=days, date_from=date_from, date_to=date_to
        )
    except Exception as exc:
        raise _service_error(exc) from exc


@router.get("/health/details")
def health_details(
    session_id: Optional[str] = Header(default=None, alias="X-Database-Session"),
) -> dict:
    return app_center_service.health_details(session_id)


@router.get("/tasks")
def tasks(
    limit: int = Query(default=100, ge=1, le=200),
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        identity = resolve_identity(session_id)
        return {"items": runtime_store.list_tasks(identity["key"], limit)}
    except Exception as exc:
        raise _service_error(exc) from exc


@router.get("/tasks/{task_id}")
def task(
    task_id: str,
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        identity = resolve_identity(session_id)
        item = runtime_store.get_task(task_id, identity["key"])
        if item is None:
            raise HTTPException(status_code=404, detail="Background task was not found.")
        return item
    except HTTPException:
        raise
    except Exception as exc:
        raise _service_error(exc) from exc


@router.delete("/tasks/{task_id}")
def cancel_task(
    task_id: str,
    session_id: SessionHeader = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        identity = resolve_identity(session_id)
        item = runtime_store.get_task(task_id, identity["key"])
        if item is None:
            raise HTTPException(status_code=404, detail="Background task was not found.")
        if item["status"] not in {"queued", "running"}:
            raise HTTPException(status_code=409, detail="This task is no longer cancellable.")
        runtime_store.update_task(
            task_id, cancel_requested=1, status="cancelling", stage="Cancelling"
        )
        if schema_explorer_store.cancel_job_by_id(task_id):
            explorer_job = schema_explorer_store.get_job(task_id)
            if explorer_job and explorer_job["status"] == "cancelled":
                runtime_store.update_task(
                    task_id,
                    status="cancelled",
                    stage="Cancelled before start",
                    finished_at=datetime.now(timezone.utc).isoformat(),
                )
        return runtime_store.get_task(task_id, identity["key"]) or item
    except HTTPException:
        raise
    except Exception as exc:
        raise _service_error(exc) from exc


@router.post("/runtime/incidents", status_code=202)
def runtime_incident(body: RuntimeIncidentIn, request: Request) -> dict:
    if not get_settings().desktop_token:
        raise HTTPException(status_code=404, detail="Desktop runtime endpoint is unavailable.")
    supplied = request.headers.get("X-VSB-Desktop-Token", "")
    if not supplied or not hmac.compare_digest(supplied, get_settings().desktop_token):
        raise HTTPException(status_code=401, detail="Desktop authorization is required.")
    return {"id": runtime_store.record_incident(body.model_dump())}


@router.post("/maintenance/backup")
def verified_backup(request: Request) -> dict:
    settings = get_settings()
    if not settings.desktop_token:
        raise HTTPException(status_code=404, detail="Desktop maintenance is unavailable.")
    supplied = request.headers.get("X-VSB-Desktop-Token", "")
    if not supplied or not hmac.compare_digest(supplied, settings.desktop_token):
        raise HTTPException(status_code=401, detail="Desktop authorization is required.")
    try:
        backup = maintenance.create_backup("pre-update")
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="A verified pre-update backup could not be created.",
        ) from exc
    return {
        "success": backup is not None,
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/diagnostics/export")
def diagnostics_export(
    session_id: Optional[str] = Header(default=None, alias="X-Database-Session"),
) -> Response:
    manifest = app_center_service.diagnostic_manifest(session_id)
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False)
        )
        archive.writestr(
            "README.txt",
            "This privacy-safe bundle excludes SQL, credentials, drafts, result rows, "
            "mutation values, AI prompts/responses, the application database, encryption "
            "keys and crash dumps.\n",
        )
    return Response(
        content=payload.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="visual-sql-builder-diagnostics.zip"',
            "Cache-Control": "no-store",
        },
    )
