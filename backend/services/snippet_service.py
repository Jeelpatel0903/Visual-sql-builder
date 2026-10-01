"""Daily Workspace V3 personal snippet policy and encrypted persistence."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from database import workspace_store
from models.snippets import (
    SnippetCreate,
    SnippetExport,
    SnippetImport,
    SnippetImportResult,
    SnippetUpdate,
)
from services import feature_access_service
from services.connection_service import sessions
from services.workspace_service import WorkspaceError


def _principal(session_id: str) -> str:
    try:
        feature_access_service.require_feature(
            session_id, "daily_workspace_v3"
        )
        sessions.get(session_id)
        return str(feature_access_service.resolve_identity(session_id)["key"])
    except PermissionError as exc:
        raise WorkspaceError(
            403,
            "DAILY_WORKSPACE_V3_DISABLED",
            "Daily Workspace V3 snippets are disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise WorkspaceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc


def _payload(body: SnippetCreate | SnippetUpdate) -> dict[str, Any]:
    payload = body.payload.model_dump(mode="json")
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if len(encoded) > 600_000:
        raise WorkspaceError(
            413,
            "SNIPPET_PAYLOAD_TOO_LARGE",
            "The snippet exceeds the encrypted payload limit.",
        )
    return payload


def _map_error(exc: Exception) -> WorkspaceError:
    if isinstance(exc, workspace_store.SnippetRevisionConflict):
        return WorkspaceError(
            409,
            "STALE_ARTIFACT_REVISION",
            "This snippet changed after it was opened. Reload before saving.",
            details={"current_revision": exc.current_revision},
        )
    if isinstance(exc, workspace_store.IdempotencyConflict):
        return WorkspaceError(
            409,
            "IDEMPOTENCY_KEY_REUSED",
            "The idempotency key was already used for a different request.",
        )
    if isinstance(exc, workspace_store.SnippetLimitReached):
        return WorkspaceError(
            409,
            "SNIPPET_LIMIT_REACHED",
            "The personal snippet limit has been reached.",
        )
    if isinstance(exc, workspace_store.WorkspacePayloadCorrupt):
        return WorkspaceError(
            409,
            "SNIPPET_PAYLOAD_CORRUPT",
            "The encrypted snippet payload failed its integrity check.",
        )
    if isinstance(exc, sqlite3.IntegrityError):
        return WorkspaceError(
            409,
            "SNIPPET_NAME_CONFLICT",
            "A personal snippet with this name already exists.",
        )
    if isinstance(exc, KeyError):
        return WorkspaceError(
            404,
            "SNIPPET_NOT_FOUND",
            "The snippet was not found in this principal scope.",
        )
    return WorkspaceError(
        500,
        "SNIPPET_STORAGE_ERROR",
        "The snippet operation could not be completed safely.",
    )


def list_snippets(session_id: str, query: str = "") -> list[dict[str, Any]]:
    principal_key = _principal(session_id)
    try:
        return workspace_store.list_snippets(principal_key, query=query)
    except Exception as exc:
        raise _map_error(exc) from exc


def get_snippet(session_id: str, snippet_id: str) -> dict[str, Any]:
    principal_key = _principal(session_id)
    try:
        result = workspace_store.get_snippet(snippet_id, principal_key)
        if result is None:
            raise KeyError(snippet_id)
        return result
    except Exception as exc:
        raise _map_error(exc) from exc


def create_snippet(
    session_id: str, body: SnippetCreate, idempotency_key: str
) -> dict[str, Any]:
    principal_key = _principal(session_id)
    try:
        snippet_id, _ = workspace_store.create_snippet(
            principal_key=principal_key,
            name=body.name,
            description=body.description,
            payload=_payload(body),
            idempotency_key=idempotency_key,
        )
        result = workspace_store.get_snippet(snippet_id, principal_key)
        if result is None:
            raise KeyError(snippet_id)
        return result
    except Exception as exc:
        raise _map_error(exc) from exc


def update_snippet(
    session_id: str,
    snippet_id: str,
    body: SnippetUpdate,
    idempotency_key: str,
) -> dict[str, Any]:
    principal_key = _principal(session_id)
    try:
        workspace_store.update_snippet(
            snippet_id=snippet_id,
            principal_key=principal_key,
            expected_revision=body.expected_revision,
            name=body.name,
            description=body.description,
            payload=_payload(body),
            idempotency_key=idempotency_key,
        )
        result = workspace_store.get_snippet(snippet_id, principal_key)
        if result is None:
            raise KeyError(snippet_id)
        return result
    except Exception as exc:
        raise _map_error(exc) from exc


def delete_snippet(
    session_id: str,
    snippet_id: str,
    expected_revision: int,
    idempotency_key: str,
) -> None:
    principal_key = _principal(session_id)
    try:
        if not workspace_store.delete_snippet(
            snippet_id=snippet_id,
            principal_key=principal_key,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
        ):
            raise KeyError(snippet_id)
    except Exception as exc:
        raise _map_error(exc) from exc


def export_snippets(session_id: str) -> SnippetExport:
    principal_key = _principal(session_id)
    try:
        summaries = workspace_store.list_snippets(principal_key)
        snippets: list[SnippetCreate] = []
        for summary in summaries:
            detail = workspace_store.get_snippet(
                str(summary["id"]), principal_key
            )
            if detail is None:
                continue
            snippets.append(SnippetCreate(
                name=str(detail["name"]),
                description=str(detail["description"]),
                payload=detail["payload"],
            ))
        return SnippetExport(
            exported_at=datetime.now(timezone.utc),
            snippets=snippets,
        )
    except Exception as exc:
        raise _map_error(exc) from exc


def import_snippets(
    session_id: str,
    body: SnippetImport,
    idempotency_key: str,
) -> SnippetImportResult:
    principal_key = _principal(session_id)
    existing = {
        str(item["name"]).casefold()
        for item in workspace_store.list_snippets(principal_key)
    }
    created: list[dict[str, Any]] = []
    skipped: list[str] = []
    for index, snippet in enumerate(body.snippets):
        requested_name = snippet.name
        name = requested_name
        if name.casefold() in existing:
            if body.conflict_mode == "skip":
                skipped.append(requested_name)
                continue
            suffix = 2
            while f"{requested_name} ({suffix})".casefold() in existing:
                suffix += 1
            name = f"{requested_name} ({suffix})"
        try:
            snippet_id, _ = workspace_store.create_snippet(
                principal_key=principal_key,
                name=name,
                description=snippet.description,
                payload=snippet.payload.model_dump(mode="json"),
                idempotency_key=f"{idempotency_key}:{index}",
            )
            detail = workspace_store.get_snippet(snippet_id, principal_key)
            if detail is None:
                raise KeyError(snippet_id)
            created.append({
                key: value
                for key, value in detail.items()
                if key != "payload"
            })
            existing.add(name.casefold())
        except Exception as exc:
            raise _map_error(exc) from exc
    return SnippetImportResult(created=created, skipped_names=skipped)
