"""Encrypted, revisioned persistence for Daily Workspace V3.

Only searchable tab metadata is stored in plaintext. Exact SQL, document,
canvas, and editor state are authenticated together inside one Fernet-encrypted
versioned envelope.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, TypeVar

from config import get_settings
from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import retry_locked, transaction

T = TypeVar("T")
_APP_VERSION = "1.0.0"
_CIPHER_VERSION = 1
_KEY_ID = "installation-fernet-v1"
_IDEMPOTENCY_TTL_HOURS = 24

_MIGRATIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "roadmap_001_core_identity_jobs",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_installation (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                installation_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS roadmap_jobs (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL CHECK (
                    kind IN (
                        'export', 'accuracy_analysis', 'plan_capture',
                        'query_store_analysis', 'automation_run',
                        'history_maintenance', 'navigation_index',
                        'regression_run'
                    )
                ),
                owner_principal_key TEXT NOT NULL,
                installation_id TEXT NOT NULL,
                server_key TEXT NOT NULL,
                database_key TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN (
                        'queued', 'running', 'cancelling', 'cancelled',
                        'succeeded', 'partial', 'failed', 'expired'
                    )
                ),
                phase TEXT NOT NULL,
                progress INTEGER CHECK (progress BETWEEN 0 AND 100),
                message TEXT NOT NULL DEFAULT '',
                artifact_id TEXT,
                artifact_revision INTEGER,
                source_hash TEXT,
                created_at TEXT NOT NULL,
                started_at TEXT,
                updated_at TEXT NOT NULL,
                finished_at TEXT,
                expires_at TEXT NOT NULL,
                correlation_id TEXT NOT NULL,
                error_code TEXT,
                retryable INTEGER NOT NULL DEFAULT 0
                    CHECK (retryable IN (0, 1)),
                FOREIGN KEY (installation_id)
                    REFERENCES roadmap_installation(installation_id)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_jobs_owner_status
            ON roadmap_jobs(owner_principal_key, status, updated_at DESC)
            """,
            """
            CREATE TABLE IF NOT EXISTS roadmap_idempotency_keys (
                principal_key TEXT NOT NULL,
                operation TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                response_workspace_id TEXT NOT NULL,
                response_revision INTEGER,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY (principal_key, operation, idempotency_key)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_idempotency_expiry
            ON roadmap_idempotency_keys(expires_at)
            """,
        ),
    ),
    (
        "roadmap_002_workspaces_revisions",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_workspaces (
                id TEXT PRIMARY KEY,
                installation_id TEXT NOT NULL,
                principal_key TEXT NOT NULL,
                server_key TEXT NOT NULL,
                database_key TEXT NOT NULL,
                server_name TEXT NOT NULL,
                database_name TEXT NOT NULL,
                permission_fingerprint TEXT,
                catalog_stamp TEXT,
                name TEXT NOT NULL,
                active_revision INTEGER NOT NULL CHECK (active_revision >= 1),
                source_hash TEXT NOT NULL,
                state TEXT NOT NULL CHECK (
                    state IN (
                        'empty', 'loading', 'clean', 'dirty', 'saving',
                        'conflict', 'unavailable', 'recoverable'
                    )
                ),
                pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
                display_order INTEGER NOT NULL DEFAULT 0,
                environment TEXT NOT NULL CHECK (
                    environment IN (
                        'development', 'test', 'staging',
                        'production', 'unclassified'
                    )
                ),
                context_generation INTEGER NOT NULL
                    CHECK (context_generation >= 1),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_opened_at TEXT NOT NULL,
                deleted_at TEXT,
                FOREIGN KEY (installation_id)
                    REFERENCES roadmap_installation(installation_id)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_workspaces_principal_updated
            ON roadmap_workspaces(principal_key, updated_at DESC)
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_workspaces_scope_order
            ON roadmap_workspaces(
                principal_key, server_key, database_key, display_order
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS roadmap_workspace_revisions (
                workspace_id TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK (revision >= 1),
                payload_encrypted TEXT NOT NULL,
                source_hash TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                reason TEXT NOT NULL CHECK (
                    reason IN (
                        'autosave', 'explicit_save', 'recovery',
                        'import', 'restore'
                    )
                ),
                created_at TEXT NOT NULL,
                PRIMARY KEY (workspace_id, revision),
                FOREIGN KEY (workspace_id)
                    REFERENCES roadmap_workspaces(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_workspace_revisions_reason
            ON roadmap_workspace_revisions(workspace_id, reason, revision DESC)
            """,
        ),
    ),
    (
        "roadmap_002a_workspace_snippets",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_snippets (
                id TEXT PRIMARY KEY,
                installation_id TEXT NOT NULL,
                principal_key TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                revision INTEGER NOT NULL CHECK (revision >= 1),
                payload_encrypted TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (principal_key, name COLLATE NOCASE),
                FOREIGN KEY (installation_id)
                    REFERENCES roadmap_installation(installation_id)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_snippets_principal_updated
            ON roadmap_snippets(principal_key, updated_at DESC)
            """,
        ),
    ),
    (
        "roadmap_003_parameters_history",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_artifact_registry (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                owner_scope TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                principal_key TEXT NOT NULL,
                server_key TEXT NOT NULL,
                database_key TEXT,
                revision INTEGER NOT NULL CHECK (revision >= 1),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_artifact_registry_owner
            ON roadmap_artifact_registry(
                principal_key, server_key, kind, updated_at DESC
            )
            """,
        ),
    ),
    (
        "roadmap_004_evidence_performance",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_evidence_runs (
                id TEXT PRIMARY KEY,
                principal_key TEXT NOT NULL,
                installation_id TEXT NOT NULL,
                server_key TEXT NOT NULL,
                database_key TEXT NOT NULL,
                feature_kind TEXT NOT NULL,
                source_hash TEXT,
                snapshot_id TEXT,
                evidence_status TEXT NOT NULL,
                coverage_json TEXT NOT NULL DEFAULT '{}',
                diagnostic_counts_json TEXT NOT NULL DEFAULT '{}',
                detail_encrypted TEXT,
                detail_hash TEXT,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (installation_id)
                    REFERENCES roadmap_installation(installation_id)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_evidence_owner_expiry
            ON roadmap_evidence_runs(principal_key, feature_kind, expires_at)
            """,
        ),
    ),
    (
        "roadmap_005_automations",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_feature_contracts (
                feature_key TEXT PRIMARY KEY,
                contract_version TEXT NOT NULL,
                payload_version INTEGER NOT NULL CHECK (payload_version >= 1),
                updated_at TEXT NOT NULL
            )
            """,
        ),
    ),
    (
        "roadmap_006_navigation_index",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_navigation_index (
                id TEXT PRIMARY KEY,
                principal_key TEXT NOT NULL,
                server_key TEXT NOT NULL,
                database_key TEXT NOT NULL,
                target_kind TEXT NOT NULL,
                target_id TEXT NOT NULL,
                permission_fingerprint TEXT,
                catalog_stamp TEXT,
                payload_encrypted TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_roadmap_navigation_scope_kind
            ON roadmap_navigation_index(
                principal_key, server_key, database_key, target_kind, updated_at
            )
            """,
        ),
    ),
    (
        "roadmap_007_team_library",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_team_contract_state (
                team_id TEXT PRIMARY KEY,
                membership_version INTEGER NOT NULL DEFAULT 1,
                last_authorization_audit_at TEXT,
                updated_at TEXT NOT NULL
            )
            """,
        ),
    ),
    (
        "roadmap_008_visual_sql_extensions",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_parser_contracts (
                parser_kind TEXT PRIMARY KEY,
                parser_version TEXT NOT NULL,
                document_version INTEGER NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        ),
    ),
    (
        "roadmap_009_sp_regression",
        (
            """
            CREATE TABLE IF NOT EXISTS roadmap_regression_contract_state (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                assertion_version INTEGER NOT NULL,
                coverage_version INTEGER NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        ),
    ),
)


class WorkspaceStoreError(RuntimeError):
    """Base exception that never includes classified workspace content."""


class MigrationChecksumMismatch(WorkspaceStoreError):
    pass


class WorkspaceRevisionConflict(WorkspaceStoreError):
    def __init__(self, current_revision: int) -> None:
        self.current_revision = current_revision
        super().__init__("Workspace revision is stale.")


class WorkspaceContextMismatch(WorkspaceStoreError):
    pass


class IdempotencyConflict(WorkspaceStoreError):
    pass


class WorkspacePayloadCorrupt(WorkspaceStoreError):
    pass


class WorkspaceLimitReached(WorkspaceStoreError):
    pass


class SnippetRevisionConflict(WorkspaceStoreError):
    def __init__(self, current_revision: int) -> None:
        self.current_revision = current_revision
        super().__init__("Snippet revision is stale.")


class SnippetLimitReached(WorkspaceStoreError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _checksum(statements: tuple[str, ...]) -> str:
    canonical = "\n".join(" ".join(statement.split()) for statement in statements)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _keyed_hash(value: bytes, purpose: str) -> str:
    key = get_settings().encryption_key.encode("utf-8")
    return hmac.new(key, purpose.encode("utf-8") + b"\0" + value, hashlib.sha256).hexdigest()


def _request_hash(request: Any) -> str:
    return _keyed_hash(_canonical_bytes(request), "workspace-idempotency-v1")


def _source_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(str(payload.get("sql", "")).encode("utf-8")).hexdigest()


def _payload_hash(payload: dict[str, Any]) -> str:
    return _keyed_hash(_canonical_bytes(payload), "workspace-payload-v1")


def _envelope_context(
    *,
    workspace_id: str,
    revision: int,
    installation_id: str,
    principal_key: str,
    server_key: str,
    database_key: str,
) -> dict[str, Any]:
    return {
        "workspace_id": workspace_id,
        "revision": revision,
        "installation_id": installation_id,
        "principal_key": principal_key,
        "server_key": server_key,
        "database_key": database_key,
    }


def _encrypt_payload(payload: dict[str, Any], context: dict[str, Any]) -> str:
    envelope = {
        "cipher_version": _CIPHER_VERSION,
        "key_id": _KEY_ID,
        "context": context,
        "payload": payload,
    }
    return encrypt_secret(_canonical_bytes(envelope).decode("utf-8"))


def _decrypt_payload(
    encrypted: str,
    *,
    expected_context: dict[str, Any],
    expected_payload_hash: str,
) -> dict[str, Any]:
    try:
        envelope = json.loads(decrypt_secret(encrypted))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise WorkspacePayloadCorrupt("Workspace payload cannot be decrypted.") from exc
    if not isinstance(envelope, dict):
        raise WorkspacePayloadCorrupt("Workspace payload envelope is invalid.")
    if (
        envelope.get("cipher_version") != _CIPHER_VERSION
        or envelope.get("key_id") != _KEY_ID
        or envelope.get("context") != expected_context
        or not isinstance(envelope.get("payload"), dict)
    ):
        raise WorkspacePayloadCorrupt("Workspace payload context is invalid.")
    payload = dict(envelope["payload"])
    if not hmac.compare_digest(_payload_hash(payload), expected_payload_hash):
        raise WorkspacePayloadCorrupt("Workspace payload integrity check failed.")
    return payload


def _snippet_context(
    *,
    snippet_id: str,
    revision: int,
    installation_id: str,
    principal_key: str,
) -> dict[str, Any]:
    return {
        "snippet_id": snippet_id,
        "revision": revision,
        "installation_id": installation_id,
        "principal_key": principal_key,
    }


def _encrypt_snippet_payload(
    payload: dict[str, Any], context: dict[str, Any]
) -> tuple[str, str]:
    payload_hash = _keyed_hash(
        _canonical_bytes(payload), "workspace-snippet-payload-v1"
    )
    envelope = {
        "cipher_version": _CIPHER_VERSION,
        "key_id": _KEY_ID,
        "context": context,
        "payload": payload,
    }
    return encrypt_secret(_canonical_bytes(envelope).decode("utf-8")), payload_hash


def _decrypt_snippet_payload(
    encrypted: str,
    *,
    expected_context: dict[str, Any],
    expected_payload_hash: str,
) -> dict[str, Any]:
    try:
        envelope = json.loads(decrypt_secret(encrypted))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise WorkspacePayloadCorrupt(
            "Snippet payload cannot be decrypted."
        ) from exc
    if (
        not isinstance(envelope, dict)
        or envelope.get("cipher_version") != _CIPHER_VERSION
        or envelope.get("key_id") != _KEY_ID
        or envelope.get("context") != expected_context
        or not isinstance(envelope.get("payload"), dict)
    ):
        raise WorkspacePayloadCorrupt("Snippet payload context is invalid.")
    payload = dict(envelope["payload"])
    actual_hash = _keyed_hash(
        _canonical_bytes(payload), "workspace-snippet-payload-v1"
    )
    if not hmac.compare_digest(actual_hash, expected_payload_hash):
        raise WorkspacePayloadCorrupt(
            "Snippet payload integrity check failed."
        )
    return payload


def init_db() -> None:
    """Apply additive, checksummed roadmap migrations."""
    with transaction() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS roadmap_schema_migrations (
                name TEXT PRIMARY KEY,
                checksum TEXT NOT NULL,
                applied_at TEXT NOT NULL,
                app_version TEXT NOT NULL,
                duration_ms INTEGER NOT NULL
            )
            """
        )

    for name, statements in _MIGRATIONS:
        expected_checksum = _checksum(statements)
        with transaction() as connection:
            applied = connection.execute(
                """
                SELECT checksum
                FROM roadmap_schema_migrations
                WHERE name = ?
                """,
                (name,),
            ).fetchone()
            if applied is not None:
                if not hmac.compare_digest(
                    str(applied["checksum"]), expected_checksum
                ):
                    raise MigrationChecksumMismatch(
                        f"Roadmap migration checksum mismatch: {name}"
                    )
                continue

            started = time.perf_counter()
            for statement in statements:
                connection.execute(statement)
            duration_ms = max(0, round((time.perf_counter() - started) * 1000))
            connection.execute(
                """
                INSERT INTO roadmap_schema_migrations
                    (name, checksum, applied_at, app_version, duration_ms)
                VALUES (?, ?, ?, ?, ?)
                """,
                (name, expected_checksum, _now(), _APP_VERSION, duration_ms),
            )

    with transaction() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO roadmap_installation
                (singleton, installation_id, created_at)
            VALUES (1, ?, ?)
            """,
            (str(uuid.uuid4()), _now()),
        )


def get_installation_id() -> str:
    with transaction() as connection:
        row = connection.execute(
            "SELECT installation_id FROM roadmap_installation WHERE singleton = 1"
        ).fetchone()
    if row is None:
        raise WorkspaceStoreError("Roadmap installation identity is unavailable.")
    return str(row["installation_id"])


def _scope_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "installation_id": str(row["installation_id"]),
        "principal_key": str(row["principal_key"]),
        "server_key": str(row["server_key"]),
        "database_key": str(row["database_key"]),
        "server_name": str(row["server_name"]),
        "database_name": str(row["database_name"]),
        "permission_fingerprint": row["permission_fingerprint"],
        "catalog_stamp": row["catalog_stamp"],
        "environment": str(row["environment"]),
    }


def _summary_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "revision": int(row["active_revision"]),
        "source_hash": str(row["source_hash"]),
        "state": str(row["state"]),
        "pinned": bool(row["pinned"]),
        "display_order": int(row["display_order"]),
        "context_generation": int(row["context_generation"]),
        "binding": _scope_from_row(row),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "last_opened_at": str(row["last_opened_at"]),
    }


def _context_from_row(row: sqlite3.Row, revision: int) -> dict[str, Any]:
    return _envelope_context(
        workspace_id=str(row["id"]),
        revision=revision,
        installation_id=str(row["installation_id"]),
        principal_key=str(row["principal_key"]),
        server_key=str(row["server_key"]),
        database_key=str(row["database_key"]),
    )


def _revision_payload(
    workspace: sqlite3.Row, revision_row: sqlite3.Row
) -> dict[str, Any]:
    revision = int(revision_row["revision"])
    payload = _decrypt_payload(
        str(revision_row["payload_encrypted"]),
        expected_context=_context_from_row(workspace, revision),
        expected_payload_hash=str(revision_row["payload_hash"]),
    )
    source_hash = _source_hash(payload)
    if not hmac.compare_digest(source_hash, str(revision_row["source_hash"])):
        raise WorkspacePayloadCorrupt("Workspace source identity is invalid.")
    if (
        revision == int(workspace["active_revision"])
        and not hmac.compare_digest(source_hash, str(workspace["source_hash"]))
    ):
        raise WorkspacePayloadCorrupt("Active workspace source identity is invalid.")
    return payload


def _idempotency_result(
    connection: sqlite3.Connection,
    *,
    principal_key: str,
    operation: str,
    idempotency_key: str,
    request_hash: str,
) -> tuple[str, int | None] | None:
    connection.execute(
        "DELETE FROM roadmap_idempotency_keys WHERE expires_at < ?",
        (_now(),),
    )
    row = connection.execute(
        """
        SELECT request_hash, response_workspace_id, response_revision
        FROM roadmap_idempotency_keys
        WHERE principal_key = ? AND operation = ? AND idempotency_key = ?
        """,
        (principal_key, operation, idempotency_key),
    ).fetchone()
    if row is None:
        return None
    if not hmac.compare_digest(str(row["request_hash"]), request_hash):
        raise IdempotencyConflict(
            "An idempotency key was reused for a different workspace request."
        )
    revision = row["response_revision"]
    return str(row["response_workspace_id"]), (
        int(revision) if revision is not None else None
    )


def _record_idempotency(
    connection: sqlite3.Connection,
    *,
    principal_key: str,
    operation: str,
    idempotency_key: str,
    request_hash: str,
    workspace_id: str,
    revision: int | None,
) -> None:
    created_at = datetime.now(timezone.utc)
    connection.execute(
        """
        INSERT INTO roadmap_idempotency_keys
            (principal_key, operation, idempotency_key, request_hash,
             response_workspace_id, response_revision, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            principal_key,
            operation,
            idempotency_key,
            request_hash,
            workspace_id,
            revision,
            created_at.isoformat(),
            (created_at + timedelta(hours=_IDEMPOTENCY_TTL_HOURS)).isoformat(),
        ),
    )


def _load_owned_row(
    connection: sqlite3.Connection,
    *,
    workspace_id: str,
    principal_key: str,
    server_key: str,
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT *
        FROM roadmap_workspaces
        WHERE id = ? AND principal_key = ? AND server_key = ?
          AND deleted_at IS NULL
        """,
        (workspace_id, principal_key, server_key),
    ).fetchone()


def list_workspaces(principal_key: str, server_key: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM roadmap_workspaces
            WHERE principal_key = ? AND server_key = ? AND deleted_at IS NULL
            ORDER BY pinned DESC, display_order ASC, updated_at DESC
            LIMIT 500
            """,
            (principal_key, server_key),
        ).fetchall()
    return [_summary_from_row(row) for row in rows]


def get_workspace(
    workspace_id: str,
    principal_key: str,
    server_key: str,
    *,
    touch: bool = True,
) -> dict[str, Any] | None:
    with transaction() as connection:
        workspace = _load_owned_row(
            connection,
            workspace_id=workspace_id,
            principal_key=principal_key,
            server_key=server_key,
        )
        if workspace is None:
            return None
        revision = connection.execute(
            """
            SELECT *
            FROM roadmap_workspace_revisions
            WHERE workspace_id = ? AND revision = ?
            """,
            (workspace_id, int(workspace["active_revision"])),
        ).fetchone()
        if revision is None:
            raise WorkspacePayloadCorrupt(
                "The active workspace revision is missing."
            )
        if touch:
            opened_at = _now()
            connection.execute(
                """
                UPDATE roadmap_workspaces
                SET last_opened_at = ?
                WHERE id = ?
                """,
                (opened_at, workspace_id),
            )
        else:
            opened_at = str(workspace["last_opened_at"])
    payload = _revision_payload(workspace, revision)
    result = _summary_from_row(workspace)
    result["last_opened_at"] = opened_at
    result["payload"] = payload
    return result


def _run_locked(operation: Callable[[], T]) -> T:
    return retry_locked(operation)


def create_workspace(
    *,
    scope: dict[str, Any],
    name: str,
    pinned: bool,
    display_order: int,
    context_generation: int,
    payload: dict[str, Any],
    idempotency_key: str,
    reason: str = "explicit_save",
) -> tuple[str, int]:
    workspace_id = str(uuid.uuid4())
    revision = 1
    request = {
        "scope": scope,
        "name": name,
        "pinned": pinned,
        "display_order": display_order,
        "context_generation": context_generation,
        "payload": payload,
        "reason": reason,
    }
    request_hash = _request_hash(request)
    context = _envelope_context(
        workspace_id=workspace_id,
        revision=revision,
        installation_id=str(scope["installation_id"]),
        principal_key=str(scope["principal_key"]),
        server_key=str(scope["server_key"]),
        database_key=str(scope["database_key"]),
    )
    encrypted = _encrypt_payload(payload, context)
    source_hash = _source_hash(payload)
    payload_hash = _payload_hash(payload)

    def write() -> tuple[str, int]:
        with transaction() as connection:
            replay = _idempotency_result(
                connection,
                principal_key=str(scope["principal_key"]),
                operation="workspace:create",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return replay[0], int(replay[1] or 1)

            count = int(
                connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM roadmap_workspaces
                    WHERE principal_key = ? AND deleted_at IS NULL
                    """,
                    (str(scope["principal_key"]),),
                ).fetchone()[0]
            )
            if count >= get_settings().workspace_max_retained:
                raise WorkspaceLimitReached(
                    "The retained workspace limit has been reached."
                )

            now = _now()
            state = (
                "recoverable"
                if reason in {"import", "recovery"}
                else ("empty" if not str(payload.get("sql", "")) else "clean")
            )
            connection.execute(
                """
                INSERT INTO roadmap_workspaces
                    (id, installation_id, principal_key, server_key,
                     database_key, server_name, database_name,
                     permission_fingerprint, catalog_stamp, name,
                     active_revision, source_hash, state, pinned, display_order,
                     environment, context_generation, created_at, updated_at,
                     last_opened_at, deleted_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, NULL)
                """,
                (
                    workspace_id,
                    scope["installation_id"],
                    scope["principal_key"],
                    scope["server_key"],
                    scope["database_key"],
                    scope["server_name"],
                    scope["database_name"],
                    scope.get("permission_fingerprint"),
                    scope.get("catalog_stamp"),
                    name,
                    revision,
                    source_hash,
                    state,
                    int(pinned),
                    display_order,
                    scope["environment"],
                    context_generation,
                    now,
                    now,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO roadmap_workspace_revisions
                    (workspace_id, revision, payload_encrypted, source_hash,
                     payload_hash, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    workspace_id,
                    revision,
                    encrypted,
                    source_hash,
                    payload_hash,
                    reason,
                    now,
                ),
            )
            _record_idempotency(
                connection,
                principal_key=str(scope["principal_key"]),
                operation="workspace:create",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                workspace_id=workspace_id,
                revision=revision,
            )
            return workspace_id, revision

    return _run_locked(write)


def update_workspace(
    *,
    workspace_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
    context_generation: int,
    payload: dict[str, Any],
    idempotency_key: str,
    reason: str,
    name: str | None = None,
    pinned: bool | None = None,
    display_order: int | None = None,
    idempotency_discriminator: Any = None,
) -> tuple[str, int]:
    request = {
        "workspace_id": workspace_id,
        "expected_revision": expected_revision,
        "context_generation": context_generation,
        "payload": payload,
        "reason": reason,
        "name": name,
        "pinned": pinned,
        "display_order": display_order,
        "idempotency_discriminator": idempotency_discriminator,
    }
    request_hash = _request_hash(request)
    operation = f"workspace:{reason}:{workspace_id}"

    # Resolve the immutable encryption context and build the potentially large
    # ciphertext before opening the write transaction. The revision/context
    # checks are repeated during commit to close the race.
    with transaction() as connection:
        replay = _idempotency_result(
            connection,
            principal_key=principal_key,
            operation=operation,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        if replay is not None:
            return replay[0], int(replay[1] or expected_revision)
        prepared_workspace = _load_owned_row(
            connection,
            workspace_id=workspace_id,
            principal_key=principal_key,
            server_key=server_key,
        )
        if prepared_workspace is None:
            raise KeyError("Workspace not found.")
        prepared_current_revision = int(
            prepared_workspace["active_revision"]
        )
        if prepared_current_revision != expected_revision:
            raise WorkspaceRevisionConflict(prepared_current_revision)
        if (
            int(prepared_workspace["context_generation"])
            != context_generation
        ):
            raise WorkspaceContextMismatch(
                "Workspace context generation changed."
            )

    prepared_revision = expected_revision + 1
    prepared_context = _context_from_row(
        prepared_workspace, prepared_revision
    )
    prepared_encrypted = _encrypt_payload(payload, prepared_context)
    prepared_source_hash = _source_hash(payload)
    prepared_payload_hash = _payload_hash(payload)

    def write() -> tuple[str, int]:
        with transaction() as connection:
            replay = _idempotency_result(
                connection,
                principal_key=principal_key,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return replay[0], int(replay[1] or expected_revision)

            workspace = _load_owned_row(
                connection,
                workspace_id=workspace_id,
                principal_key=principal_key,
                server_key=server_key,
            )
            if workspace is None:
                raise KeyError("Workspace not found.")
            current_revision = int(workspace["active_revision"])
            if current_revision != expected_revision:
                raise WorkspaceRevisionConflict(current_revision)
            if int(workspace["context_generation"]) != context_generation:
                raise WorkspaceContextMismatch(
                    "Workspace context generation changed."
                )

            revision = prepared_revision
            if _context_from_row(workspace, revision) != prepared_context:
                raise WorkspaceContextMismatch(
                    "Workspace binding changed before the revision commit."
                )
            now = _now()
            state = (
                "recoverable"
                if reason in {"autosave", "recovery", "restore"}
                else ("empty" if not str(payload.get("sql", "")) else "clean")
            )
            connection.execute(
                """
                INSERT INTO roadmap_workspace_revisions
                    (workspace_id, revision, payload_encrypted, source_hash,
                     payload_hash, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    workspace_id,
                    revision,
                    prepared_encrypted,
                    prepared_source_hash,
                    prepared_payload_hash,
                    reason,
                    now,
                ),
            )
            connection.execute(
                """
                UPDATE roadmap_workspaces
                SET name = ?, pinned = ?, display_order = ?,
                    active_revision = ?, source_hash = ?, state = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    name if name is not None else str(workspace["name"]),
                    int(pinned) if pinned is not None else int(workspace["pinned"]),
                    (
                        display_order
                        if display_order is not None
                        else int(workspace["display_order"])
                    ),
                    revision,
                    prepared_source_hash,
                    state,
                    now,
                    workspace_id,
                ),
            )
            if reason == "autosave":
                connection.execute(
                    """
                    DELETE FROM roadmap_workspace_revisions
                    WHERE workspace_id = ? AND reason = 'autosave'
                      AND revision NOT IN (
                          SELECT revision
                          FROM roadmap_workspace_revisions
                          WHERE workspace_id = ? AND reason = 'autosave'
                          ORDER BY revision DESC
                          LIMIT ?
                      )
                    """,
                    (
                        workspace_id,
                        workspace_id,
                        get_settings().workspace_checkpoint_retention,
                    ),
                )
            _record_idempotency(
                connection,
                principal_key=principal_key,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                workspace_id=workspace_id,
                revision=revision,
            )
            return workspace_id, revision

    return _run_locked(write)


def list_revisions(
    workspace_id: str, principal_key: str, server_key: str
) -> list[dict[str, Any]] | None:
    with transaction() as connection:
        workspace = _load_owned_row(
            connection,
            workspace_id=workspace_id,
            principal_key=principal_key,
            server_key=server_key,
        )
        if workspace is None:
            return None
        rows = connection.execute(
            """
            SELECT workspace_id, revision, source_hash, reason, created_at
            FROM roadmap_workspace_revisions
            WHERE workspace_id = ?
            ORDER BY revision DESC
            LIMIT 200
            """,
            (workspace_id,),
        ).fetchall()
    return [
        {
            "workspace_id": str(row["workspace_id"]),
            "revision": int(row["revision"]),
            "source_hash": str(row["source_hash"]),
            "reason": str(row["reason"]),
            "created_at": str(row["created_at"]),
        }
        for row in rows
    ]


def get_revision(
    workspace_id: str,
    revision: int,
    principal_key: str,
    server_key: str,
) -> dict[str, Any] | None:
    with transaction() as connection:
        workspace = _load_owned_row(
            connection,
            workspace_id=workspace_id,
            principal_key=principal_key,
            server_key=server_key,
        )
        if workspace is None:
            return None
        row = connection.execute(
            """
            SELECT *
            FROM roadmap_workspace_revisions
            WHERE workspace_id = ? AND revision = ?
            """,
            (workspace_id, revision),
        ).fetchone()
        if row is None:
            return None
    payload = _revision_payload(workspace, row)
    return {
        "workspace_id": workspace_id,
        "revision": revision,
        "source_hash": str(row["source_hash"]),
        "reason": str(row["reason"]),
        "created_at": str(row["created_at"]),
        "payload": payload,
    }


def delete_workspace(
    *,
    workspace_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
    idempotency_key: str,
) -> bool:
    request_hash = _request_hash(
        {
            "workspace_id": workspace_id,
            "expected_revision": expected_revision,
        }
    )
    operation = f"workspace:delete:{workspace_id}"

    def write() -> bool:
        with transaction() as connection:
            replay = _idempotency_result(
                connection,
                principal_key=principal_key,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return True
            workspace = _load_owned_row(
                connection,
                workspace_id=workspace_id,
                principal_key=principal_key,
                server_key=server_key,
            )
            if workspace is None:
                return False
            current_revision = int(workspace["active_revision"])
            if current_revision != expected_revision:
                raise WorkspaceRevisionConflict(current_revision)
            _record_idempotency(
                connection,
                principal_key=principal_key,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                workspace_id=workspace_id,
                revision=None,
            )
            connection.execute(
                "DELETE FROM roadmap_workspaces WHERE id = ?",
                (workspace_id,),
            )
            return True

    return _run_locked(write)


def _snippet_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "description": str(row["description"]),
        "revision": int(row["revision"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _snippet_detail(row: sqlite3.Row) -> dict[str, Any]:
    result = _snippet_summary(row)
    context = _snippet_context(
        snippet_id=str(row["id"]),
        revision=int(row["revision"]),
        installation_id=str(row["installation_id"]),
        principal_key=str(row["principal_key"]),
    )
    result["payload"] = _decrypt_snippet_payload(
        str(row["payload_encrypted"]),
        expected_context=context,
        expected_payload_hash=str(row["payload_hash"]),
    )
    return result


def list_snippets(
    principal_key: str, *, query: str = ""
) -> list[dict[str, Any]]:
    normalized_query = query.strip().casefold()
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM roadmap_snippets
            WHERE principal_key = ?
            ORDER BY name COLLATE NOCASE ASC
            LIMIT 500
            """,
            (principal_key,),
        ).fetchall()
    summaries = [_snippet_summary(row) for row in rows]
    if not normalized_query:
        return summaries
    return [
        item
        for item in summaries
        if normalized_query
        in f"{item['name']} {item['description']}".casefold()
    ][:100]


def get_snippet(
    snippet_id: str, principal_key: str
) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM roadmap_snippets
            WHERE id = ? AND principal_key = ?
            """,
            (snippet_id, principal_key),
        ).fetchone()
    return _snippet_detail(row) if row is not None else None


def create_snippet(
    *,
    principal_key: str,
    name: str,
    description: str,
    payload: dict[str, Any],
    idempotency_key: str,
) -> tuple[str, int]:
    snippet_id = str(uuid.uuid4())
    revision = 1
    installation_id = get_installation_id()
    request_hash = _request_hash(
        {
            "name": name,
            "description": description,
            "payload": payload,
        }
    )
    encrypted, payload_hash = _encrypt_snippet_payload(
        payload,
        _snippet_context(
            snippet_id=snippet_id,
            revision=revision,
            installation_id=installation_id,
            principal_key=principal_key,
        ),
    )

    def write() -> tuple[str, int]:
        with transaction() as connection:
            replay = _idempotency_result(
                connection,
                principal_key=principal_key,
                operation="snippet:create",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return replay[0], int(replay[1] or 1)
            count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM roadmap_snippets WHERE principal_key = ?",
                    (principal_key,),
                ).fetchone()[0]
            )
            if count >= 500:
                raise SnippetLimitReached(
                    "The personal snippet limit has been reached."
                )
            now = _now()
            connection.execute(
                """
                INSERT INTO roadmap_snippets
                    (id, installation_id, principal_key, name, description,
                     revision, payload_encrypted, payload_hash, created_at,
                     updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snippet_id,
                    installation_id,
                    principal_key,
                    name,
                    description,
                    revision,
                    encrypted,
                    payload_hash,
                    now,
                    now,
                ),
            )
            _record_idempotency(
                connection,
                principal_key=principal_key,
                operation="snippet:create",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                workspace_id=snippet_id,
                revision=revision,
            )
            return snippet_id, revision

    return _run_locked(write)


def update_snippet(
    *,
    snippet_id: str,
    principal_key: str,
    expected_revision: int,
    name: str,
    description: str,
    payload: dict[str, Any],
    idempotency_key: str,
) -> tuple[str, int]:
    operation = f"snippet:update:{snippet_id}"
    request_hash = _request_hash(
        {
            "snippet_id": snippet_id,
            "expected_revision": expected_revision,
            "name": name,
            "description": description,
            "payload": payload,
        }
    )
    with transaction() as connection:
        replay = _idempotency_result(
            connection,
            principal_key=principal_key,
            operation=operation,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        if replay is not None:
            return replay[0], int(replay[1] or expected_revision)
        row = connection.execute(
            """
            SELECT *
            FROM roadmap_snippets
            WHERE id = ? AND principal_key = ?
            """,
            (snippet_id, principal_key),
        ).fetchone()
        if row is None:
            raise KeyError(snippet_id)
        current_revision = int(row["revision"])
        if current_revision != expected_revision:
            raise SnippetRevisionConflict(current_revision)
        installation_id = str(row["installation_id"])

    revision = expected_revision + 1
    encrypted, payload_hash = _encrypt_snippet_payload(
        payload,
        _snippet_context(
            snippet_id=snippet_id,
            revision=revision,
            installation_id=installation_id,
            principal_key=principal_key,
        ),
    )

    def write() -> tuple[str, int]:
        with transaction() as connection:
            replay = _idempotency_result(
                connection,
                principal_key=principal_key,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return replay[0], int(replay[1] or expected_revision)
            row = connection.execute(
                """
                SELECT revision, installation_id
                FROM roadmap_snippets
                WHERE id = ? AND principal_key = ?
                """,
                (snippet_id, principal_key),
            ).fetchone()
            if row is None:
                raise KeyError(snippet_id)
            current_revision = int(row["revision"])
            if current_revision != expected_revision:
                raise SnippetRevisionConflict(current_revision)
            if str(row["installation_id"]) != installation_id:
                raise WorkspacePayloadCorrupt(
                    "Snippet installation context changed."
                )
            connection.execute(
                """
                UPDATE roadmap_snippets
                SET name = ?, description = ?, revision = ?,
                    payload_encrypted = ?, payload_hash = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    name,
                    description,
                    revision,
                    encrypted,
                    payload_hash,
                    _now(),
                    snippet_id,
                ),
            )
            _record_idempotency(
                connection,
                principal_key=principal_key,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                workspace_id=snippet_id,
                revision=revision,
            )
            return snippet_id, revision

    return _run_locked(write)


def delete_snippet(
    *,
    snippet_id: str,
    principal_key: str,
    expected_revision: int,
    idempotency_key: str,
) -> bool:
    operation = f"snippet:delete:{snippet_id}"
    request_hash = _request_hash(
        {
            "snippet_id": snippet_id,
            "expected_revision": expected_revision,
        }
    )

    def write() -> bool:
        with transaction() as connection:
            replay = _idempotency_result(
                connection,
                principal_key=principal_key,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return True
            row = connection.execute(
                """
                SELECT revision
                FROM roadmap_snippets
                WHERE id = ? AND principal_key = ?
                """,
                (snippet_id, principal_key),
            ).fetchone()
            if row is None:
                return False
            current_revision = int(row["revision"])
            if current_revision != expected_revision:
                raise SnippetRevisionConflict(current_revision)
            _record_idempotency(
                connection,
                principal_key=principal_key,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                workspace_id=snippet_id,
                revision=None,
            )
            connection.execute(
                "DELETE FROM roadmap_snippets WHERE id = ?",
                (snippet_id,),
            )
            return True

    return _run_locked(write)
