"""Provider-neutral AI Assistant HTTP and event-stream API."""
from __future__ import annotations

import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from config import get_settings
from database import ai_store
from models.ai import (
    AiContextPreview,
    AiContextPreviewRequest,
    AiCatalogRefreshRequest,
    AiConversation,
    AiConversationCreate,
    AiConversationPatch,
    AiGraphExpandRequest,
    AiMessage,
    AiModel,
    AiProviderProfile,
    AiProviderProfileCreate,
    AiProviderProfileUpdate,
    AiProviderTestRequest,
    AiProviderTestResult,
    AiReadRunRequest,
    AiRunRequest,
    AiUserPreferences,
    AiUsageSummary,
)
from services import ai_service, feature_access_service
from services.ai_providers import AiProviderError
from services.connection_service import sessions


SessionHeader = Annotated[
    str, Header(alias="X-Database-Session", min_length=1, max_length=256)
]


def _require_ai_feature(session_id: SessionHeader) -> None:
    try:
        feature_access_service.require_feature(session_id, "ai_assistant")
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


router = APIRouter(
    prefix="/api/ai",
    tags=["ai-assistant"],
    dependencies=[Depends(_require_ai_feature)],
)


def _raise_service(exc: Exception) -> None:
    if isinstance(exc, ai_service.AiServiceError):
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "message": str(exc), "retryable": exc.retryable},
        ) from exc
    if isinstance(exc, AiProviderError):
        status = {
            "AUTH_FAILED": 401,
            "RATE_LIMITED": 429,
            "QUOTA_EXCEEDED": 429,
            "MODEL_NOT_FOUND": 404,
            "TIMEOUT": 504,
            "CONTEXT_TOO_LARGE": 422,
            "OUTPUT_INVALID": 502,
        }.get(exc.code, 503)
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": str(exc), "retryable": exc.retryable},
        ) from exc
    if isinstance(exc, KeyError):
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    raise exc


@router.get("/provider-profiles", response_model=list[AiProviderProfile])
def provider_profiles(session_id: SessionHeader) -> list[dict]:
    try:
        return ai_service.list_profiles(session_id)
    except Exception as exc:
        _raise_service(exc)


@router.post("/provider-profiles", response_model=AiProviderProfile, status_code=201)
def create_provider_profile(
    body: AiProviderProfileCreate,
    session_id: SessionHeader,
) -> dict:
    try:
        return ai_service.create_profile(session_id, body)
    except Exception as exc:
        _raise_service(exc)


@router.put("/provider-profiles/{profile_id}", response_model=AiProviderProfile)
def update_provider_profile(
    profile_id: str,
    body: AiProviderProfileUpdate,
    session_id: SessionHeader,
) -> dict:
    try:
        return ai_service.update_profile(session_id, profile_id, body)
    except Exception as exc:
        _raise_service(exc)


@router.delete("/provider-profiles/{profile_id}", status_code=204)
def remove_provider_profile(profile_id: str, session_id: SessionHeader) -> Response:
    try:
        ai_service.delete_profile(session_id, profile_id)
    except Exception as exc:
        _raise_service(exc)
    return Response(status_code=204)


@router.post("/provider-profiles/{profile_id}/test", response_model=AiProviderTestResult)
def test_provider_profile(
    profile_id: str,
    body: AiProviderTestRequest,
    session_id: SessionHeader,
) -> dict:
    try:
        message, profile = ai_service.test_profile(
            session_id, profile_id, body.model_id or ""
        )
        return {"success": True, "message": message, "profile": profile}
    except Exception as exc:
        _raise_service(exc)


@router.get("/provider-profiles/{profile_id}/models", response_model=list[AiModel])
def provider_models(
    profile_id: str,
    session_id: SessionHeader,
    refresh: bool = Query(False),
) -> list[dict]:
    try:
        return ai_service.list_models(session_id, profile_id, refresh=refresh)
    except Exception as exc:
        _raise_service(exc)


@router.get("/preferences", response_model=AiUserPreferences)
def ai_preferences(session_id: SessionHeader) -> dict[str, str]:
    try:
        return ai_service.get_preferences(session_id)
    except Exception as exc:
        _raise_service(exc)


@router.put("/preferences", response_model=AiUserPreferences)
def update_ai_preferences(
    body: AiUserPreferences,
    session_id: SessionHeader,
) -> dict[str, str]:
    try:
        return ai_service.set_preferences(
            session_id,
            body.default_profile_id,
            body.default_model_id,
        )
    except Exception as exc:
        _raise_service(exc)


@router.post("/context-preview", response_model=AiContextPreview)
def preview_context(body: AiContextPreviewRequest, session_id: SessionHeader) -> dict:
    try:
        return ai_service.context_preview(session_id, body)
    except Exception as exc:
        _raise_service(exc)


@router.get("/catalog-status")
def catalog_status(session_id: SessionHeader) -> dict:
    try:
        return ai_service.catalog_status(session_id)
    except Exception as exc:
        _raise_service(exc)


@router.post("/catalog/refresh")
def refresh_catalog(
    body: AiCatalogRefreshRequest,
    session_id: SessionHeader,
) -> dict:
    try:
        # The route remains explicit even though a grounded ask also checks the
        # live catalogue stamp. `force` is reserved for contract compatibility.
        return ai_service.refresh_catalog(session_id)
    except Exception as exc:
        _raise_service(exc)


@router.post("/graph-expand")
def expand_graph(
    body: AiGraphExpandRequest,
    session_id: SessionHeader,
) -> dict:
    try:
        return ai_service.expand_grounding_graph(
            session_id,
            body.node_id,
            body.cursor,
            body.direction,
            body.include_dependencies,
        )
    except Exception as exc:
        _raise_service(exc)


def _scope(session_id: str) -> tuple[dict[str, str], dict]:
    identity = feature_access_service.resolve_identity(session_id)
    return identity, sessions.get(session_id)


@router.get("/conversations", response_model=list[AiConversation])
def conversations(
    session_id: SessionHeader,
    search: str = Query("", max_length=160),
) -> list[dict]:
    try:
        identity, info = _scope(session_id)
        return ai_store.list_conversations(
            identity["key"],
            str(info.get("server", "")),
            str(info.get("database", "")),
            search,
        )
    except Exception as exc:
        _raise_service(exc)


@router.post("/conversations", response_model=AiConversation, status_code=201)
def create_conversation(body: AiConversationCreate, session_id: SessionHeader) -> dict:
    try:
        identity, info = _scope(session_id)
        return ai_store.create_conversation(
            identity["key"],
            str(info.get("server", "")),
            str(info.get("database", "")),
            body.title.strip() or "New conversation",
        )
    except Exception as exc:
        _raise_service(exc)


@router.delete("/conversations", status_code=204)
def clear_conversations(session_id: SessionHeader) -> Response:
    try:
        identity, info = _scope(session_id)
        ai_store.clear_history(
            identity["key"],
            str(info.get("server", "")),
            str(info.get("database", "")),
        )
    except Exception as exc:
        _raise_service(exc)
    return Response(status_code=204)


@router.patch("/conversations/{conversation_id}", response_model=AiConversation)
def rename_conversation(
    conversation_id: str,
    body: AiConversationPatch,
    session_id: SessionHeader,
) -> dict:
    try:
        identity, _ = _scope(session_id)
        result = ai_store.rename_conversation(identity["key"], conversation_id, body.title)
        if result is None:
            raise ai_service.AiServiceError("NOT_FOUND", "Conversation not found.", status=404)
        return result
    except Exception as exc:
        _raise_service(exc)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, session_id: SessionHeader) -> Response:
    try:
        identity, _ = _scope(session_id)
        if not ai_store.delete_conversation(identity["key"], conversation_id):
            raise ai_service.AiServiceError("NOT_FOUND", "Conversation not found.", status=404)
    except Exception as exc:
        _raise_service(exc)
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages", response_model=list[AiMessage])
def conversation_messages(conversation_id: str, session_id: SessionHeader) -> list[dict]:
    try:
        identity, _ = _scope(session_id)
        return ai_store.list_messages(identity["key"], conversation_id)
    except Exception as exc:
        if isinstance(exc, KeyError):
            raise HTTPException(status_code=404, detail="Conversation not found.") from exc
        _raise_service(exc)


@router.post("/runs")
def create_run(body: AiRunRequest, session_id: SessionHeader) -> StreamingResponse:
    run_id = str(uuid.uuid4())

    async def events():
        async for event in ai_service.stream_run(session_id, body, run_id):
            event_type = event["type"]
            payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
            yield f"event: {event_type}\ndata: {payload}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.delete("/runs/{run_id}", status_code=204)
def cancel_run(run_id: str, session_id: SessionHeader) -> Response:
    if not ai_service.cancel_run(session_id, run_id):
        raise HTTPException(status_code=404, detail="AI run not found.")
    return Response(status_code=204)


@router.post("/read-runs")
def create_read_run(
    body: AiReadRunRequest,
    session_id: SessionHeader,
) -> StreamingResponse:
    run_id = str(uuid.uuid4())

    async def events():
        async for event in ai_service.stream_read_run(
            session_id, body, run_id
        ):
            event_type = event["type"]
            payload = json.dumps(
                event, ensure_ascii=False, separators=(",", ":")
            )
            yield f"event: {event_type}\ndata: {payload}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.delete("/read-runs/{run_id}", status_code=204)
def cancel_read_run(run_id: str, session_id: SessionHeader) -> Response:
    if not ai_service.cancel_read_run(session_id, run_id):
        raise HTTPException(status_code=404, detail="AI read run not found.")
    return Response(status_code=204)


@router.get("/usage", response_model=AiUsageSummary)
def usage(
    session_id: SessionHeader,
    days: int = Query(30, ge=1, le=400),
) -> dict:
    try:
        identity, _ = _scope(session_id)
        settings = get_settings()
        return ai_store.usage_summary(
            identity["key"],
            days,
            daily_limit=settings.ai_daily_request_limit,
            minute_limit=settings.ai_rate_limit_per_minute,
        )
    except Exception as exc:
        _raise_service(exc)
