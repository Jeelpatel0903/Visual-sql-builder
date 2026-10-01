"""Daily Workspace V3 scope, policy, validation, and persistence service."""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from pydantic import ValidationError

from config import get_settings
from database import workspace_store
from models.workspace import (
    WorkspaceCheckpoint,
    WorkspaceCreate,
    WorkspacePayloadV1,
    WorkspaceRebindPreview,
    WorkspaceRebindRequest,
    WorkspaceRebindResult,
    WorkspaceRestore,
    WorkspaceUpdate,
)
from services import feature_access_service, scope_binding_service
from services import query_document_service
from services.connection_service import sessions
from models.schemas import QueryDocumentParseRequest


class WorkspaceError(RuntimeError):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details or {}


def _require_session(session_id: str) -> tuple[dict[str, Any], dict[str, str]]:
    try:
        feature_access_service.require_feature(session_id, "daily_workspace_v3")
        info = sessions.get(session_id)
        identity = feature_access_service.resolve_identity(session_id)
    except PermissionError as exc:
        raise WorkspaceError(
            403,
            "DAILY_WORKSPACE_V3_DISABLED",
            "Daily Workspace V3 is disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise WorkspaceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    return info, identity


def _scope(session_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    info, identity = _require_session(session_id)
    try:
        return scope_binding_service.resolve_scope(
            session_id, info=info, identity=identity
        )
    except ValueError as exc:
        raise WorkspaceError(
            409,
            "WORKSPACE_BINDING_UNAVAILABLE",
            "The current server and database binding is unavailable.",
            retryable=True,
        ) from exc


def _owner_scope(session_id: str) -> dict[str, Any]:
    _info, scope = _scope(session_id)
    return scope


def _require_current_generation(
    info: dict[str, Any], requested_generation: int
) -> None:
    if int(info.get("context_generation", 1)) != requested_generation:
        raise WorkspaceError(
            409,
            "STALE_WORKSPACE_CONTEXT",
            "The database context changed before this workspace operation completed.",
        )


def _payload_dict(
    payload: WorkspacePayloadV1, expected_source_hash: str
) -> dict[str, Any]:
    value = payload.model_dump(mode="json")
    source_hash = hashlib.sha256(value["sql"].encode("utf-8")).hexdigest()
    if not hmac.compare_digest(source_hash, expected_source_hash):
        raise WorkspaceError(
            409,
            "WORKSPACE_SOURCE_HASH_MISMATCH",
            "The workspace source changed before this save request was sent.",
        )
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if len(encoded) > get_settings().workspace_max_payload_bytes:
        raise WorkspaceError(
            413,
            "WORKSPACE_PAYLOAD_TOO_LARGE",
            "The workspace checkpoint exceeds the configured payload limit.",
        )
    return value


def _validate_stored_payload(value: dict[str, Any]) -> WorkspacePayloadV1:
    version = value.get("payload_version")
    if version != 1:
        raise WorkspaceError(
            409,
            "WORKSPACE_PAYLOAD_VERSION_UNSUPPORTED",
            "This workspace was saved by an unsupported workspace version.",
        )
    try:
        return WorkspacePayloadV1.model_validate(value)
    except ValidationError as exc:
        raise WorkspaceError(
            409,
            "WORKSPACE_PAYLOAD_CORRUPT",
            "The encrypted workspace payload is invalid and was not rewritten.",
        ) from exc


def _validated_result(result: dict[str, Any]) -> dict[str, Any]:
    result = dict(result)
    result["payload"] = _validate_stored_payload(
        dict(result.get("payload") or {})
    ).model_dump(mode="json")
    return result


def _map_store_error(exc: Exception) -> WorkspaceError:
    if isinstance(exc, workspace_store.WorkspaceRevisionConflict):
        return WorkspaceError(
            409,
            "STALE_ARTIFACT_REVISION",
            "This workspace changed after it was opened. Reload before saving.",
            details={"current_revision": exc.current_revision},
        )
    if isinstance(exc, workspace_store.WorkspaceContextMismatch):
        return WorkspaceError(
            409,
            "STALE_WORKSPACE_CONTEXT",
            "This workspace belongs to an older database context.",
        )
    if isinstance(exc, workspace_store.IdempotencyConflict):
        return WorkspaceError(
            409,
            "IDEMPOTENCY_KEY_REUSED",
            "The idempotency key was already used for a different request.",
        )
    if isinstance(exc, workspace_store.WorkspacePayloadCorrupt):
        return WorkspaceError(
            409,
            "WORKSPACE_PAYLOAD_CORRUPT",
            "The encrypted workspace payload failed its integrity check.",
        )
    if isinstance(exc, workspace_store.WorkspaceLimitReached):
        return WorkspaceError(
            409,
            "WORKSPACE_LIMIT_REACHED",
            "The retained workspace limit has been reached. Delete a workspace before creating another.",
        )
    if isinstance(exc, KeyError):
        return WorkspaceError(
            404,
            "WORKSPACE_NOT_FOUND",
            "The workspace was not found in this principal scope.",
        )
    if isinstance(exc, (ValueError, TypeError)):
        return WorkspaceError(
            503,
            "WORKSPACE_STORAGE_UNAVAILABLE",
            "Encrypted workspace storage is temporarily unavailable.",
            retryable=True,
        )
    return WorkspaceError(
        500,
        "WORKSPACE_STORAGE_ERROR",
        "The workspace operation could not be completed safely.",
        retryable=False,
    )


def list_workspaces(session_id: str) -> list[dict[str, Any]]:
    scope = _owner_scope(session_id)
    try:
        return workspace_store.list_workspaces(
            str(scope["principal_key"]), str(scope["server_key"])
        )
    except Exception as exc:
        raise _map_store_error(exc) from exc


def get_workspace(session_id: str, workspace_id: str) -> dict[str, Any]:
    scope = _owner_scope(session_id)
    try:
        result = workspace_store.get_workspace(
            workspace_id,
            str(scope["principal_key"]),
            str(scope["server_key"]),
        )
        if result is None:
            raise KeyError(workspace_id)
        return _validated_result(result)
    except WorkspaceError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def create_workspace(
    session_id: str, body: WorkspaceCreate, idempotency_key: str
) -> dict[str, Any]:
    info, scope = _scope(session_id)
    current_generation = int(info.get("context_generation", 1))
    if body.context_generation != current_generation:
        raise WorkspaceError(
            409,
            "STALE_WORKSPACE_CONTEXT",
            "The database context changed before the workspace was created.",
        )
    payload = _payload_dict(body.payload, body.source_hash)
    try:
        workspace_id, _revision = workspace_store.create_workspace(
            scope=scope,
            name=body.name,
            pinned=body.pinned,
            display_order=body.display_order,
            context_generation=body.context_generation,
            payload=payload,
            idempotency_key=idempotency_key,
        )
        result = workspace_store.get_workspace(
            workspace_id,
            str(scope["principal_key"]),
            str(scope["server_key"]),
            touch=False,
        )
        if result is None:
            raise KeyError(workspace_id)
        return _validated_result(result)
    except WorkspaceError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def update_workspace(
    session_id: str,
    workspace_id: str,
    body: WorkspaceUpdate,
    idempotency_key: str,
) -> dict[str, Any]:
    info, scope = _scope(session_id)
    _require_current_generation(info, body.context_generation)
    payload = _payload_dict(body.payload, body.source_hash)
    try:
        workspace_store.update_workspace(
            workspace_id=workspace_id,
            principal_key=str(scope["principal_key"]),
            server_key=str(scope["server_key"]),
            expected_revision=body.expected_revision,
            context_generation=body.context_generation,
            payload=payload,
            idempotency_key=idempotency_key,
            reason="explicit_save",
            name=body.name,
            pinned=body.pinned,
            display_order=body.display_order,
        )
        result = workspace_store.get_workspace(
            workspace_id,
            str(scope["principal_key"]),
            str(scope["server_key"]),
            touch=False,
        )
        if result is None:
            raise KeyError(workspace_id)
        return _validated_result(result)
    except WorkspaceError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def checkpoint_workspace(
    session_id: str,
    workspace_id: str,
    body: WorkspaceCheckpoint,
    idempotency_key: str,
) -> dict[str, Any]:
    info, scope = _scope(session_id)
    _require_current_generation(info, body.context_generation)
    payload = _payload_dict(body.payload, body.source_hash)
    try:
        workspace_store.update_workspace(
            workspace_id=workspace_id,
            principal_key=str(scope["principal_key"]),
            server_key=str(scope["server_key"]),
            expected_revision=body.expected_revision,
            context_generation=body.context_generation,
            payload=payload,
            idempotency_key=idempotency_key,
            reason="autosave",
        )
        result = workspace_store.get_workspace(
            workspace_id,
            str(scope["principal_key"]),
            str(scope["server_key"]),
            touch=False,
        )
        if result is None:
            raise KeyError(workspace_id)
        return _validated_result(result)
    except WorkspaceError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_revisions(
    session_id: str, workspace_id: str
) -> list[dict[str, Any]]:
    scope = _owner_scope(session_id)
    try:
        result = workspace_store.list_revisions(
            workspace_id,
            str(scope["principal_key"]),
            str(scope["server_key"]),
        )
        if result is None:
            raise KeyError(workspace_id)
        return result
    except Exception as exc:
        raise _map_store_error(exc) from exc


def get_revision(
    session_id: str, workspace_id: str, revision: int
) -> dict[str, Any]:
    scope = _owner_scope(session_id)
    try:
        result = workspace_store.get_revision(
            workspace_id,
            revision,
            str(scope["principal_key"]),
            str(scope["server_key"]),
        )
        if result is None:
            raise KeyError(workspace_id)
        return _validated_result(result)
    except WorkspaceError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def restore_workspace(
    session_id: str,
    workspace_id: str,
    body: WorkspaceRestore,
    idempotency_key: str,
) -> dict[str, Any]:
    info, scope = _scope(session_id)
    _require_current_generation(info, body.context_generation)
    try:
        target = workspace_store.get_revision(
            workspace_id,
            body.revision,
            str(scope["principal_key"]),
            str(scope["server_key"]),
        )
        if target is None:
            raise KeyError(workspace_id)
        payload = _validate_stored_payload(dict(target["payload"])).model_dump(
            mode="json"
        )
        workspace_store.update_workspace(
            workspace_id=workspace_id,
            principal_key=str(scope["principal_key"]),
            server_key=str(scope["server_key"]),
            expected_revision=body.expected_revision,
            context_generation=body.context_generation,
            payload=payload,
            idempotency_key=idempotency_key,
            reason="restore",
            idempotency_discriminator={"target_revision": body.revision},
        )
        result = workspace_store.get_workspace(
            workspace_id,
            str(scope["principal_key"]),
            str(scope["server_key"]),
            touch=False,
        )
        if result is None:
            raise KeyError(workspace_id)
        return _validated_result(result)
    except WorkspaceError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def delete_workspace(
    session_id: str,
    workspace_id: str,
    expected_revision: int,
    idempotency_key: str,
) -> None:
    scope = _owner_scope(session_id)
    try:
        deleted = workspace_store.delete_workspace(
            workspace_id=workspace_id,
            principal_key=str(scope["principal_key"]),
            server_key=str(scope["server_key"]),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
        )
        if not deleted:
            raise KeyError(workspace_id)
    except Exception as exc:
        raise _map_store_error(exc) from exc


def _rebind_preview(
    session_id: str,
    workspace_id: str,
    body: WorkspaceRebindRequest,
) -> tuple[WorkspaceRebindPreview, dict[str, Any], dict[str, Any]]:
    info, target_scope = _scope(session_id)
    _require_current_generation(info, body.context_generation)
    try:
        source = workspace_store.get_workspace(
            workspace_id,
            str(target_scope["principal_key"]),
            str(target_scope["server_key"]),
            touch=False,
        )
        if source is None:
            raise KeyError(workspace_id)
        if int(source["revision"]) != body.expected_revision:
            raise workspace_store.WorkspaceRevisionConflict(
                int(source["revision"])
            )
        payload_model = _validate_stored_payload(dict(source["payload"]))
        sql = payload_model.sql
        if str(source["binding"]["database_key"]) == str(
            target_scope["database_key"]
        ):
            return (
                WorkspaceRebindPreview(
                    source_workspace_id=workspace_id,
                    source_revision=int(source["revision"]),
                    source_hash=str(source["source_hash"]),
                    source_binding=source["binding"],
                    target_binding=target_scope,
                    target_context_generation=body.context_generation,
                    status="same_binding",
                    limitations=[
                        "The workspace is already bound to the current database."
                    ],
                ),
                source,
                target_scope,
            )
        if not sql.strip():
            return (
                WorkspaceRebindPreview(
                    source_workspace_id=workspace_id,
                    source_revision=int(source["revision"]),
                    source_hash=str(source["source_hash"]),
                    source_binding=source["binding"],
                    target_binding=target_scope,
                    target_context_generation=body.context_generation,
                    status="empty",
                    limitations=[
                        "The empty copy still requires an explicit Apply before a later Run."
                    ],
                ),
                source,
                target_scope,
            )
        validation = query_document_service.validate(QueryDocumentParseRequest(
            session_id=session_id,
            sql=sql,
            consistency_mode=payload_model.consistency_mode,
        ))
        ready = (
            validation.status == "verified"
            and validation.server_validated
            and not any(item.blocking for item in validation.diagnostics)
        )
        limitations = [
            "Rebind creates a separate copy and never executes the SQL.",
            "The rebound copy must still be explicitly applied before Run.",
        ]
        if not ready:
            limitations.append(
                "Current parser or database validation found unresolved or blocking items."
            )
        return (
            WorkspaceRebindPreview(
                source_workspace_id=workspace_id,
                source_revision=int(source["revision"]),
                source_hash=str(source["source_hash"]),
                source_binding=source["binding"],
                target_binding=target_scope,
                target_context_generation=body.context_generation,
                status="ready" if ready else "blocked",
                validation=validation,
                limitations=limitations,
            ),
            source,
            target_scope,
        )
    except WorkspaceError:
        raise
    except query_document_service.QueryParserUnavailableError as exc:
        raise WorkspaceError(
            503,
            "WORKSPACE_REBIND_PARSER_UNAVAILABLE",
            "The T-SQL parser is unavailable; the workspace was not rebound.",
            retryable=True,
        ) from exc
    except Exception as exc:
        raise _map_store_error(exc) from exc


def preview_rebind(
    session_id: str,
    workspace_id: str,
    body: WorkspaceRebindRequest,
) -> WorkspaceRebindPreview:
    preview, _source, _target_scope = _rebind_preview(
        session_id, workspace_id, body
    )
    return preview


def rebind_workspace(
    session_id: str,
    workspace_id: str,
    body: WorkspaceRebindRequest,
    idempotency_key: str,
) -> WorkspaceRebindResult:
    preview, source, target_scope = _rebind_preview(
        session_id, workspace_id, body
    )
    if preview.status == "same_binding":
        raise WorkspaceError(
            409,
            "WORKSPACE_ALREADY_BOUND",
            "This workspace is already bound to the current database.",
        )
    payload_model = _validate_stored_payload(dict(source["payload"]))
    payload = payload_model.model_dump(mode="json")
    payload["document"] = {
        "analyzer_version": (
            preview.validation.analyzer_version
            if preview.validation is not None
            else ""
        ),
        "source_hash": str(source["source_hash"]),
    }
    # Old canvas object identities may not exist in the target database. Keep
    # the exact source but clear bound canvas state and transient UI resources.
    payload["canvas"] = {"version": 3, "state": {}, "positions": {}}
    payload["active_parameter_profile_id"] = None
    name = body.name or (
        f"{source['name']} ({target_scope['database_name']})"
    )
    try:
        new_id, _ = workspace_store.create_workspace(
            scope=target_scope,
            name=name,
            pinned=False,
            display_order=0,
            context_generation=body.context_generation,
            payload=payload,
            idempotency_key=idempotency_key,
            reason="import",
        )
        result = workspace_store.get_workspace(
            new_id,
            str(target_scope["principal_key"]),
            str(target_scope["server_key"]),
            touch=False,
        )
        if result is None:
            raise KeyError(new_id)
        return WorkspaceRebindResult(
            workspace=_validated_result(result),
            preview=preview,
        )
    except WorkspaceError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc
