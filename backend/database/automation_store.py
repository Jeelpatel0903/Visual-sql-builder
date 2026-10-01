"""Encrypted durable automation definitions and row-free run metadata."""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from config import get_settings
from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import retry_locked, transaction

_CIPHER_VERSION = 1


class AutomationStoreError(RuntimeError):
    pass


class AutomationCorrupt(AutomationStoreError):
    pass


class AutomationConflict(AutomationStoreError):
    def __init__(self, current_revision: int) -> None:
        super().__init__("Automation revision is stale.")
        self.current_revision = current_revision


class AutomationLimitReached(AutomationStoreError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _hash(value: bytes, purpose: str) -> str:
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        purpose.encode("utf-8") + b"\0" + value,
        hashlib.sha256,
    ).hexdigest()


def _seal(kind: str, context: dict[str, Any], payload: Any) -> tuple[str, str]:
    envelope = {
        "version": _CIPHER_VERSION,
        "kind": kind,
        "context": context,
        "payload": payload,
    }
    return (
        encrypt_secret(_canonical(envelope).decode("utf-8")),
        _hash(_canonical(payload), f"automation-{kind}-v1"),
    )


def _open(
    kind: str,
    context: dict[str, Any],
    encrypted: str,
    expected_hash: str,
) -> Any:
    try:
        envelope = json.loads(decrypt_secret(encrypted))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise AutomationCorrupt(
            "The automation payload cannot be decrypted."
        ) from exc
    if (
        not isinstance(envelope, dict)
        or envelope.get("version") != _CIPHER_VERSION
        or envelope.get("kind") != kind
        or envelope.get("context") != context
        or "payload" not in envelope
    ):
        raise AutomationCorrupt(
            "The automation encryption context is invalid."
        )
    payload = envelope["payload"]
    if not hmac.compare_digest(
        _hash(_canonical(payload), f"automation-{kind}-v1"),
        expected_hash,
    ):
        raise AutomationCorrupt(
            "The automation payload integrity check failed."
        )
    return payload


def init_db() -> None:
    with transaction() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS roadmap_automations (
                id TEXT PRIMARY KEY,
                principal_key TEXT NOT NULL,
                server_key TEXT NOT NULL,
                revision INTEGER NOT NULL,
                status TEXT NOT NULL,
                next_run_at TEXT,
                last_preflight_status TEXT NOT NULL DEFAULT 'not_run',
                payload_encrypted TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_automations_owner_updated
            ON roadmap_automations(principal_key, server_key, updated_at DESC);
            CREATE INDEX IF NOT EXISTS ix_automations_due
            ON roadmap_automations(status, next_run_at);

            CREATE TABLE IF NOT EXISTS roadmap_automation_runs (
                id TEXT PRIMARY KEY,
                automation_id TEXT NOT NULL,
                principal_key TEXT NOT NULL,
                automation_revision INTEGER NOT NULL,
                status TEXT NOT NULL,
                scheduled_for TEXT NOT NULL,
                idempotency_hash TEXT NOT NULL,
                snapshot_encrypted TEXT NOT NULL,
                snapshot_hash TEXT NOT NULL,
                artifact_encrypted TEXT,
                artifact_hash TEXT,
                output_bytes INTEGER,
                row_count INTEGER,
                error_code TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                finished_at TEXT,
                FOREIGN KEY(automation_id) REFERENCES roadmap_automations(id)
                    ON DELETE CASCADE,
                UNIQUE(automation_id, scheduled_for),
                UNIQUE(principal_key, idempotency_hash)
            );
            CREATE INDEX IF NOT EXISTS ix_automation_runs_owner_created
            ON roadmap_automation_runs(principal_key, created_at DESC);

            CREATE TABLE IF NOT EXISTS roadmap_automation_pending (
                automation_id TEXT PRIMARY KEY,
                principal_key TEXT NOT NULL,
                scheduled_for TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(automation_id) REFERENCES roadmap_automations(id)
                    ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_automation_pending_created
            ON roadmap_automation_pending(created_at);
            """
        )


def _definition_context(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "automation_id": str(row["id"]),
        "principal_key": str(row["principal_key"]),
        "revision": int(row["revision"]),
    }


def _definition(row: sqlite3.Row) -> dict[str, Any]:
    payload = _open(
        "definition",
        _definition_context(row),
        str(row["payload_encrypted"]),
        str(row["payload_hash"]),
    )
    if not isinstance(payload, dict):
        raise AutomationCorrupt("The automation definition is invalid.")
    return {
        **payload,
        "id": str(row["id"]),
        "revision": int(row["revision"]),
        "status": str(row["status"]),
        "next_run_at": row["next_run_at"],
        "last_preflight_status": str(row["last_preflight_status"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def list_definitions(
    principal_key: str, server_key: str
) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT * FROM roadmap_automations
            WHERE principal_key = ? AND server_key = ?
            ORDER BY updated_at DESC LIMIT 50
            """,
            (principal_key, server_key),
        ).fetchall()
    return [_definition(row) for row in rows]


def list_due(now: str, limit: int = 100) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT * FROM roadmap_automations
            WHERE status = 'enabled' AND next_run_at IS NOT NULL
              AND next_run_at <= ?
            ORDER BY next_run_at ASC, id ASC
            LIMIT ?
            """,
            (now, limit),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = _definition(row)
        item["_principal_key"] = str(row["principal_key"])
        item["_server_key"] = str(row["server_key"])
        result.append(item)
    return result


def list_pending(limit: int = 100) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT a.*, p.scheduled_for AS pending_scheduled_for,
                   p.idempotency_key AS pending_idempotency_key,
                   p.created_at AS pending_created_at
            FROM roadmap_automation_pending p
            JOIN roadmap_automations a ON a.id = p.automation_id
            WHERE a.status = 'enabled'
            ORDER BY p.created_at ASC LIMIT ?
            """,
            (min(max(limit, 1), 100),),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = _definition(row)
        item["_principal_key"] = str(row["principal_key"])
        item["_server_key"] = str(row["server_key"])
        item["_pending_scheduled_for"] = str(row["pending_scheduled_for"])
        item["_pending_idempotency_key"] = str(row["pending_idempotency_key"])
        result.append(item)
    return result


def enqueue_pending(
    automation_id: str,
    principal_key: str,
    scheduled_for: str,
    idempotency_key: str,
) -> bool:
    with transaction() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO roadmap_automation_pending
                (automation_id, principal_key, scheduled_for, idempotency_key,
                 created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                automation_id,
                principal_key,
                scheduled_for,
                idempotency_key,
                _now(),
            ),
        )
        return cursor.rowcount == 1


def delete_pending(automation_id: str, principal_key: str) -> None:
    with transaction() as connection:
        connection.execute(
            """
            DELETE FROM roadmap_automation_pending
            WHERE automation_id = ? AND principal_key = ?
            """,
            (automation_id, principal_key),
        )


def advance_schedule(
    automation_id: str,
    principal_key: str,
    *,
    next_run_at: str | None,
    status: str | None = None,
) -> None:
    def write() -> None:
        with transaction() as connection:
            connection.execute(
                """
                UPDATE roadmap_automations
                SET next_run_at = ?, status = COALESCE(?, status),
                    updated_at = ?
                WHERE id = ? AND principal_key = ?
                """,
                (
                    next_run_at,
                    status,
                    _now(),
                    automation_id,
                    principal_key,
                ),
            )

    retry_locked(write)


def get_definition(
    automation_id: str, principal_key: str, server_key: str
) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT * FROM roadmap_automations
            WHERE id = ? AND principal_key = ? AND server_key = ?
            """,
            (automation_id, principal_key, server_key),
        ).fetchone()
    return _definition(row) if row is not None else None


def create_definition(
    principal_key: str,
    server_key: str,
    payload: dict[str, Any],
    next_run_at: str | None,
) -> dict[str, Any]:
    automation_id = str(uuid.uuid4())
    revision = 1
    context = {
        "automation_id": automation_id,
        "principal_key": principal_key,
        "revision": revision,
    }
    encrypted, payload_hash = _seal("definition", context, payload)
    timestamp = _now()

    def write() -> dict[str, Any]:
        with transaction() as connection:
            count = int(connection.execute(
                """
                SELECT COUNT(*) FROM roadmap_automations
                WHERE principal_key = ? AND server_key = ?
                """,
                (principal_key, server_key),
            ).fetchone()[0])
            if count >= 50:
                raise AutomationLimitReached(
                    "The principal automation limit is reached."
                )
            connection.execute(
                """
                INSERT INTO roadmap_automations
                    (id, principal_key, server_key, revision, status,
                     next_run_at, payload_encrypted, payload_hash,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?)
                """,
                (
                    automation_id,
                    principal_key,
                    server_key,
                    revision,
                    next_run_at,
                    encrypted,
                    payload_hash,
                    timestamp,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_automations WHERE id = ?",
                (automation_id,),
            ).fetchone()
        if row is None:
            raise AutomationStoreError("Automation could not be reloaded.")
        return _definition(row)

    return retry_locked(write)


def update_definition(
    automation_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
    payload: dict[str, Any],
    next_run_at: str | None,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            current = connection.execute(
                """
                SELECT * FROM roadmap_automations
                WHERE id = ? AND principal_key = ? AND server_key = ?
                """,
                (automation_id, principal_key, server_key),
            ).fetchone()
            if current is None:
                return None
            if int(current["revision"]) != expected_revision:
                raise AutomationConflict(int(current["revision"]))
            revision = expected_revision + 1
            context = {
                "automation_id": automation_id,
                "principal_key": principal_key,
                "revision": revision,
            }
            encrypted, payload_hash = _seal(
                "definition", context, payload
            )
            connection.execute(
                """
                UPDATE roadmap_automations
                SET revision = ?, status = 'draft', next_run_at = ?,
                    last_preflight_status = 'not_run',
                    payload_encrypted = ?, payload_hash = ?, updated_at = ?
                WHERE id = ? AND revision = ?
                """,
                (
                    revision,
                    next_run_at,
                    encrypted,
                    payload_hash,
                    _now(),
                    automation_id,
                    expected_revision,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_automations WHERE id = ?",
                (automation_id,),
            ).fetchone()
        if row is None:
            raise AutomationStoreError("Automation could not be reloaded.")
        return _definition(row)

    return retry_locked(write)


def set_state(
    automation_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
    status: str,
    *,
    preflight_status: str | None = None,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            current = connection.execute(
                """
                SELECT revision FROM roadmap_automations
                WHERE id = ? AND principal_key = ? AND server_key = ?
                """,
                (automation_id, principal_key, server_key),
            ).fetchone()
            if current is None:
                return None
            if int(current["revision"]) != expected_revision:
                raise AutomationConflict(int(current["revision"]))
            revision = expected_revision + 1
            # The encrypted definition is revision-bound, so state changes
            # rewrap it even though its business payload is unchanged.
            row = connection.execute(
                "SELECT * FROM roadmap_automations WHERE id = ?",
                (automation_id,),
            ).fetchone()
            payload = _open(
                "definition",
                _definition_context(row),
                str(row["payload_encrypted"]),
                str(row["payload_hash"]),
            )
            encrypted, payload_hash = _seal(
                "definition",
                {
                    "automation_id": automation_id,
                    "principal_key": principal_key,
                    "revision": revision,
                },
                payload,
            )
            connection.execute(
                """
                UPDATE roadmap_automations
                SET revision = ?, status = ?, payload_encrypted = ?,
                    payload_hash = ?,
                    last_preflight_status = COALESCE(?, last_preflight_status),
                    updated_at = ?
                WHERE id = ? AND revision = ?
                """,
                (
                    revision,
                    status,
                    encrypted,
                    payload_hash,
                    preflight_status,
                    _now(),
                    automation_id,
                    expected_revision,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_automations WHERE id = ?",
                (automation_id,),
            ).fetchone()
        if updated is None:
            raise AutomationStoreError("Automation could not be reloaded.")
        return _definition(updated)

    return retry_locked(write)


def set_preflight_status(
    automation_id: str,
    principal_key: str,
    preflight_status: str,
) -> None:
    def write() -> None:
        with transaction() as connection:
            connection.execute(
                """
                UPDATE roadmap_automations
                SET last_preflight_status = ?, updated_at = ?
                WHERE id = ? AND principal_key = ?
                """,
                (
                    preflight_status,
                    _now(),
                    automation_id,
                    principal_key,
                ),
            )

    retry_locked(write)


def delete_definition(
    automation_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
) -> bool:
    def write() -> bool:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT revision FROM roadmap_automations
                WHERE id = ? AND principal_key = ? AND server_key = ?
                """,
                (automation_id, principal_key, server_key),
            ).fetchone()
            if row is None:
                return False
            if int(row["revision"]) != expected_revision:
                raise AutomationConflict(int(row["revision"]))
            return connection.execute(
                "DELETE FROM roadmap_automations WHERE id = ?",
                (automation_id,),
            ).rowcount > 0

    return retry_locked(write)


def _run_context(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": str(row["id"]),
        "automation_id": str(row["automation_id"]),
        "principal_key": str(row["principal_key"]),
        "automation_revision": int(row["automation_revision"]),
    }


def _run(row: sqlite3.Row) -> dict[str, Any]:
    snapshot = _open(
        "run-snapshot",
        _run_context(row),
        str(row["snapshot_encrypted"]),
        str(row["snapshot_hash"]),
    )
    if not isinstance(snapshot, dict):
        raise AutomationCorrupt("The automation run snapshot is invalid.")
    filename = None
    if row["artifact_encrypted"]:
        artifact = _open(
            "run-artifact",
            _run_context(row),
            str(row["artifact_encrypted"]),
            str(row["artifact_hash"]),
        )
        if isinstance(artifact, dict):
            filename = artifact.get("filename")
    return {
        "id": str(row["id"]),
        "automation_id": str(row["automation_id"]),
        "automation_revision": int(row["automation_revision"]),
        "status": str(row["status"]),
        "scheduled_for": str(row["scheduled_for"]),
        "query_artifact_id": snapshot["query_artifact_id"],
        "query_revision": snapshot["query_revision"],
        "parameter_profile_id": snapshot.get("parameter_profile_id"),
        "parameter_profile_revision": snapshot.get(
            "parameter_profile_revision"
        ),
        "output_format": snapshot["output_format"],
        "output_filename": filename,
        "output_bytes": row["output_bytes"],
        "row_count": row["row_count"],
        "error_code": str(row["error_code"]),
        "message": str(row["message"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "finished_at": row["finished_at"],
    }


def reserve_run(
    definition: dict[str, Any],
    principal_key: str,
    scheduled_for: str,
    idempotency_key: str,
) -> dict[str, Any]:
    run_id = str(uuid.uuid4())
    snapshot = {
        key: definition[key]
        for key in (
            "query_artifact_id",
            "query_revision",
            "parameter_profile_id",
            "parameter_profile_revision",
            "connection_profile_id",
            "expected_environment",
            "output_format",
            "filename_template",
            "limits",
        )
    }
    context = {
        "run_id": run_id,
        "automation_id": definition["id"],
        "principal_key": principal_key,
        "automation_revision": definition["revision"],
    }
    encrypted, snapshot_hash = _seal(
        "run-snapshot", context, snapshot
    )
    timestamp = _now()
    idempotency_hash = _hash(
        idempotency_key.encode("utf-8"), "automation-idempotency-v1"
    )

    def write() -> dict[str, Any]:
        with transaction() as connection:
            active = int(connection.execute(
                """
                SELECT COUNT(*) FROM roadmap_automation_runs
                WHERE principal_key = ?
                  AND status IN (
                    'reserved','connecting','validating','executing',
                    'exporting','finalizing'
                  )
                """,
                (principal_key,),
            ).fetchone()[0])
            if active >= 1:
                raise AutomationLimitReached(
                    "One automation run is already active for this principal."
                )
            connection.execute(
                """
                INSERT INTO roadmap_automation_runs
                    (id, automation_id, principal_key,
                     automation_revision, status, scheduled_for,
                     idempotency_hash, snapshot_encrypted, snapshot_hash,
                     message, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'reserved', ?, ?, ?, ?,
                        'Run reserved.', ?, ?)
                """,
                (
                    run_id,
                    definition["id"],
                    principal_key,
                    definition["revision"],
                    scheduled_for,
                    idempotency_hash,
                    encrypted,
                    snapshot_hash,
                    timestamp,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_automation_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            raise AutomationStoreError("Automation run could not be reloaded.")
        return _run(row)

    return retry_locked(write)


def update_run(
    run_id: str,
    principal_key: str,
    *,
    status: str,
    message: str,
    error_code: str = "",
    output_filename: str | None = None,
    output_bytes: int | None = None,
    row_count: int | None = None,
    terminal: bool = False,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT * FROM roadmap_automation_runs
                WHERE id = ? AND principal_key = ?
                """,
                (run_id, principal_key),
            ).fetchone()
            if row is None:
                return None
            artifact_encrypted = row["artifact_encrypted"]
            artifact_hash = row["artifact_hash"]
            if output_filename is not None:
                artifact_encrypted, artifact_hash = _seal(
                    "run-artifact",
                    _run_context(row),
                    {"filename": output_filename},
                )
            connection.execute(
                """
                UPDATE roadmap_automation_runs
                SET status = ?, message = ?, error_code = ?,
                    artifact_encrypted = ?, artifact_hash = ?,
                    output_bytes = COALESCE(?, output_bytes),
                    row_count = COALESCE(?, row_count),
                    updated_at = ?, finished_at = ?
                WHERE id = ? AND principal_key = ?
                """,
                (
                    status,
                    message[:500],
                    error_code[:100],
                    artifact_encrypted,
                    artifact_hash,
                    output_bytes,
                    row_count,
                    _now(),
                    _now() if terminal else None,
                    run_id,
                    principal_key,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_automation_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
        return _run(updated) if updated is not None else None

    return retry_locked(write)


def get_run(run_id: str, principal_key: str) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT * FROM roadmap_automation_runs
            WHERE id = ? AND principal_key = ?
            """,
            (run_id, principal_key),
        ).fetchone()
    return _run(row) if row is not None else None


def list_runs(
    automation_id: str, principal_key: str
) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT * FROM roadmap_automation_runs
            WHERE automation_id = ? AND principal_key = ?
            ORDER BY created_at DESC LIMIT 100
            """,
            (automation_id, principal_key),
        ).fetchall()
    return [_run(row) for row in rows]


def expired_artifacts(now: str, limit: int = 100) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT * FROM roadmap_automation_runs
            WHERE artifact_encrypted IS NOT NULL AND finished_at IS NOT NULL
              AND status IN ('succeeded','partial','failed','cancelled')
            ORDER BY finished_at ASC LIMIT ?
            """,
            (min(max(limit, 1), 500),),
        ).fetchall()
    expired: list[dict[str, Any]] = []
    now_value = datetime.fromisoformat(now)
    for row in rows:
        snapshot = _open(
            "run-snapshot",
            _run_context(row),
            str(row["snapshot_encrypted"]),
            str(row["snapshot_hash"]),
        )
        retention = min(
            max(int((snapshot.get("limits") or {}).get("retention_days") or 7), 1),
            90,
        )
        finished = datetime.fromisoformat(str(row["finished_at"]))
        if finished + timedelta(days=retention) > now_value:
            continue
        artifact = _open(
            "run-artifact",
            _run_context(row),
            str(row["artifact_encrypted"]),
            str(row["artifact_hash"]),
        )
        if isinstance(artifact, dict) and artifact.get("filename"):
            expired.append(
                {
                    "run_id": str(row["id"]),
                    "principal_key": str(row["principal_key"]),
                    "filename": str(artifact["filename"]),
                }
            )
    return expired


def clear_artifact(run_id: str, principal_key: str) -> None:
    with transaction() as connection:
        connection.execute(
            """
            UPDATE roadmap_automation_runs
            SET artifact_encrypted = NULL, artifact_hash = NULL,
                updated_at = ?
            WHERE id = ? AND principal_key = ?
            """,
            (_now(), run_id, principal_key),
        )


def cleanup_runs(now: str) -> int:
    cutoff = (
        datetime.fromisoformat(now) - timedelta(days=90)
    ).isoformat()
    with transaction() as connection:
        cursor = connection.execute(
            """
            DELETE FROM roadmap_automation_runs
            WHERE finished_at IS NOT NULL AND finished_at < ?
              AND artifact_encrypted IS NULL
            """,
            (cutoff,),
        )
        connection.execute(
            """
            DELETE FROM roadmap_automation_runs
            WHERE finished_at IS NOT NULL AND artifact_encrypted IS NULL
              AND id IN (
                SELECT old.id FROM roadmap_automation_runs old
                WHERE (
                    SELECT COUNT(*) FROM roadmap_automation_runs newer
                    WHERE newer.automation_id = old.automation_id
                      AND newer.created_at > old.created_at
                ) >= 1000
              )
            """
        )
        return cursor.rowcount
