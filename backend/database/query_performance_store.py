"""Encrypted, principal/database-scoped Query Performance history."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any

from config import get_settings
from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import transaction


_SCHEMA = """
CREATE TABLE IF NOT EXISTS query_performance_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS query_performance_runs (
    id TEXT PRIMARY KEY,
    principal_key TEXT NOT NULL,
    server_key TEXT NOT NULL,
    database_key TEXT NOT NULL,
    environment TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    consistency_mode TEXT NOT NULL,
    workspace_fingerprint TEXT,
    query_revision INTEGER,
    plan_fingerprint TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('complete','partial')),
    partial INTEGER NOT NULL CHECK(partial IN (0,1)),
    operator_count INTEGER NOT NULL,
    warning_count INTEGER NOT NULL,
    source_encrypted TEXT NOT NULL,
    capture_encrypted TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_query_performance_runs_owner_created
    ON query_performance_runs(
        principal_key, database_key, created_at DESC, id DESC
    );
CREATE INDEX IF NOT EXISTS ix_query_performance_runs_expiry
    ON query_performance_runs(expires_at);
CREATE INDEX IF NOT EXISTS ix_query_performance_runs_lineage
    ON query_performance_runs(
        principal_key, database_key, workspace_fingerprint, query_revision
    );
"""


class PerformanceHistoryCursorError(ValueError):
    pass


class PerformanceHistoryCorruptionError(ValueError):
    pass


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now() -> str:
    return _now_dt().isoformat()


def _pack_text(value: str) -> str:
    compressed = zlib.compress(value.encode("utf-8"), level=6)
    encoded = base64.b64encode(compressed).decode("ascii")
    return encrypt_secret(encoded)


def _unpack_text(value: str) -> str:
    try:
        encoded = decrypt_secret(value)
        compressed = base64.b64decode(encoded.encode("ascii"), validate=True)
        return zlib.decompress(compressed).decode("utf-8")
    except (
        ValueError,
        UnicodeDecodeError,
        zlib.error,
        binascii.Error,
    ) as exc:
        raise PerformanceHistoryCorruptionError(
            "Stored Query Performance history cannot be decrypted."
        ) from exc


def _pack_json(value: Any) -> str:
    return _pack_text(json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ))


def _unpack_json(value: str) -> dict[str, Any]:
    try:
        payload = json.loads(_unpack_text(value))
    except json.JSONDecodeError as exc:
        raise PerformanceHistoryCorruptionError(
            "Stored Query Performance history is invalid."
        ) from exc
    if not isinstance(payload, dict):
        raise PerformanceHistoryCorruptionError(
            "Stored Query Performance history is invalid."
        )
    return payload


def _workspace_fingerprint(workspace_id: str | None) -> str | None:
    if not workspace_id:
        return None
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        b"query-performance-workspace-v1\0"
        + workspace_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _cursor_token(
    *,
    principal_key: str,
    database_key: str,
    created_at: str,
    capture_id: str,
) -> str:
    return encrypt_secret(json.dumps({
        "v": 1,
        "p": principal_key,
        "d": database_key,
        "t": created_at,
        "i": capture_id,
    }, separators=(",", ":"), sort_keys=True))


def _decode_cursor(
    token: str,
    *,
    principal_key: str,
    database_key: str,
) -> tuple[str, str]:
    try:
        payload = json.loads(decrypt_secret(token))
    except (ValueError, json.JSONDecodeError) as exc:
        raise PerformanceHistoryCursorError(
            "The Query Performance history cursor is invalid."
        ) from exc
    if (
        not isinstance(payload, dict)
        or payload.get("v") != 1
        or not hmac.compare_digest(str(payload.get("p", "")), principal_key)
        or not hmac.compare_digest(str(payload.get("d", "")), database_key)
        or not isinstance(payload.get("t"), str)
        or not isinstance(payload.get("i"), str)
    ):
        raise PerformanceHistoryCursorError(
            "The Query Performance history cursor is invalid."
        )
    return str(payload["t"]), str(payload["i"])


def init_db() -> None:
    with transaction() as connection:
        connection.executescript(_SCHEMA)
        connection.execute(
            """INSERT OR IGNORE INTO query_performance_schema_migrations(
                   name, applied_at
               ) VALUES ('query_performance_001', ?)""",
            (_now(),),
        )


def _cleanup_connection(connection) -> int:
    settings = get_settings()
    cutoff = (
        _now_dt()
        - timedelta(days=settings.query_performance_history_retention_days)
    ).isoformat()
    cursor = connection.execute(
        """DELETE FROM query_performance_runs
           WHERE expires_at < ? OR created_at < ?""",
        (_now(), cutoff),
    )
    removed = cursor.rowcount
    principals = connection.execute(
        "SELECT DISTINCT principal_key FROM query_performance_runs"
    ).fetchall()
    for principal in principals:
        extra = connection.execute(
            """SELECT id FROM query_performance_runs
               WHERE principal_key = ?
               ORDER BY created_at DESC, id DESC
               LIMIT -1 OFFSET ?""",
            (
                principal["principal_key"],
                settings.query_performance_history_max_runs,
            ),
        ).fetchall()
        if extra:
            placeholders = ",".join("?" for _ in extra)
            deleted = connection.execute(
                f"""DELETE FROM query_performance_runs
                    WHERE id IN ({placeholders})""",
                tuple(row["id"] for row in extra),
            )
            removed += deleted.rowcount
    return removed


def cleanup() -> int:
    with transaction() as connection:
        return _cleanup_connection(connection)


def save_capture(
    *,
    response: dict[str, Any],
    preflight: dict[str, Any],
    source: str,
) -> None:
    binding = response["binding"]
    plan = response["plan"]
    operators = list(plan.get("operators") or [])
    warning_count = sum(
        len(operator.get("warnings") or []) for operator in operators
    ) + sum(
        item.get("severity") in {"warning", "error"}
        for item in plan.get("diagnostics") or []
    ) + len(preflight.get("findings") or [])
    envelope = {
        "schema_version": 1,
        "response": response,
        "preflight": {
            "status": preflight["status"],
            "checks": preflight.get("checks", []),
            "findings": preflight.get("findings", []),
            "coverage": preflight["coverage"],
            "limitations": preflight.get("limitations", []),
        },
    }
    with transaction() as connection:
        connection.execute(
            """INSERT INTO query_performance_runs(
                   id, principal_key, server_key, database_key, environment,
                   source_hash, consistency_mode, workspace_fingerprint,
                   query_revision, plan_fingerprint, status, partial,
                   operator_count, warning_count, source_encrypted,
                   capture_encrypted, created_at, expires_at
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                response["capture_id"],
                binding["principal_key"],
                binding["server_key"],
                binding["database_key"],
                binding["environment"],
                response["source_hash"],
                response["consistency_mode"],
                _workspace_fingerprint(response.get("workspace_id")),
                response.get("query_revision"),
                plan["fingerprint"],
                response["status"],
                int(response["status"] == "partial"),
                len(operators),
                warning_count,
                _pack_text(source),
                _pack_json(envelope),
                response["captured_at"],
                response["expires_at"],
            ),
        )
        _cleanup_connection(connection)


def _summary(row, envelope: dict[str, Any]) -> dict[str, Any]:
    response = envelope["response"]
    return {
        "capture_id": row["id"],
        "status": row["status"],
        "evidence_tier": "estimated_plan",
        "source_hash": row["source_hash"],
        "consistency_mode": row["consistency_mode"],
        "workspace_id": response.get("workspace_id"),
        "query_revision": row["query_revision"],
        "environment": row["environment"],
        "plan_fingerprint": row["plan_fingerprint"],
        "complete": not bool(row["partial"]),
        "partial": bool(row["partial"]),
        "operator_count": int(row["operator_count"]),
        "warning_count": int(row["warning_count"]),
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    }


def list_captures(
    *,
    principal_key: str,
    database_key: str,
    limit: int,
    cursor: str | None,
) -> dict[str, Any]:
    cleanup()
    parameters: list[Any] = [principal_key, database_key]
    cursor_clause = ""
    if cursor:
        created_at, capture_id = _decode_cursor(
            cursor,
            principal_key=principal_key,
            database_key=database_key,
        )
        cursor_clause = (
            "AND (created_at < ? OR (created_at = ? AND id < ?))"
        )
        parameters.extend((created_at, created_at, capture_id))
    parameters.append(limit + 1)
    with transaction() as connection:
        rows = connection.execute(
            f"""SELECT * FROM query_performance_runs
                WHERE principal_key = ? AND database_key = ?
                {cursor_clause}
                ORDER BY created_at DESC, id DESC
                LIMIT ?""",
            tuple(parameters),
        ).fetchall()
    has_more = len(rows) > limit
    visible = rows[:limit]
    try:
        summaries = [
            _summary(row, _unpack_json(row["capture_encrypted"]))
            for row in visible
        ]
    except (KeyError, TypeError) as exc:
        raise PerformanceHistoryCorruptionError(
            "Stored Query Performance history is invalid."
        ) from exc
    next_cursor = None
    if has_more and visible:
        last = visible[-1]
        next_cursor = _cursor_token(
            principal_key=principal_key,
            database_key=database_key,
            created_at=last["created_at"],
            capture_id=last["id"],
        )
    return {"items": summaries, "next_cursor": next_cursor}


def get_capture(
    *,
    capture_id: str,
    principal_key: str,
    database_key: str,
) -> dict[str, Any] | None:
    cleanup()
    with transaction() as connection:
        row = connection.execute(
            """SELECT * FROM query_performance_runs
               WHERE id = ? AND principal_key = ? AND database_key = ?""",
            (capture_id, principal_key, database_key),
        ).fetchone()
    if row is None:
        return None
    envelope = _unpack_json(row["capture_encrypted"])
    try:
        return {
            "summary": _summary(row, envelope),
            **envelope,
        }
    except (KeyError, TypeError) as exc:
        raise PerformanceHistoryCorruptionError(
            "Stored Query Performance history is invalid."
        ) from exc


def delete_capture(
    *,
    capture_id: str,
    principal_key: str,
    database_key: str,
) -> bool:
    with transaction() as connection:
        cursor = connection.execute(
            """DELETE FROM query_performance_runs
               WHERE id = ? AND principal_key = ? AND database_key = ?""",
            (capture_id, principal_key, database_key),
        )
        return cursor.rowcount == 1
