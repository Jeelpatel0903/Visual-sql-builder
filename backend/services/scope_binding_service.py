"""Authoritative database-principal scope binding for roadmap artifacts."""
from __future__ import annotations

import hashlib
import hmac
from typing import Any

from config import get_settings
from database import workspace_store
from services import feature_access_service
from services.connection_service import sessions


def _scope_hash(purpose: str, value: str) -> str:
    key = get_settings().encryption_key.encode("utf-8")
    return hmac.new(
        key,
        purpose.encode("utf-8") + b"\0" + value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def resolve_scope(
    session_id: str,
    *,
    info: dict[str, Any] | None = None,
    identity: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve a scope from server-side session and principal state only."""
    resolved_info = info if info is not None else sessions.get(session_id)
    resolved_identity = (
        identity
        if identity is not None
        else feature_access_service.resolve_identity(session_id)
    )
    server_name = str(
        resolved_identity.get("server") or resolved_info.get("server") or ""
    ).strip()
    database_name = str(resolved_info.get("database") or "").strip()
    if not server_name or not database_name:
        raise ValueError("The current server and database binding is unavailable.")

    environment = str(resolved_info.get("environment") or "unclassified")
    if environment not in {
        "development",
        "test",
        "staging",
        "production",
        "unclassified",
    }:
        environment = "unclassified"
    return resolved_info, {
        "installation_id": workspace_store.get_installation_id(),
        "principal_key": str(resolved_identity["key"]),
        "server_key": _scope_hash("workspace-server-v1", server_name.casefold()),
        "database_key": _scope_hash(
            "workspace-database-v1",
            f"{server_name.casefold()}\0{database_name.casefold()}",
        ),
        "server_name": server_name,
        "database_name": database_name,
        "permission_fingerprint": None,
        "catalog_stamp": None,
        "environment": environment,
    }
