"""Encrypted owner-scoped query history; never stores rows or parameter values."""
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
_KEY_ID = "installation-fernet-v1"


class QueryHistoryCorrupt(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _keyed_hash(value: bytes, purpose: str) -> str:
    key = get_settings().encryption_key.encode("utf-8")
    return hmac.new(
        key, purpose.encode("utf-8") + b"\0" + value, hashlib.sha256
    ).hexdigest()


def _context(
    entry_id: str, principal_key: str, source_hash: str
) -> dict[str, str]:
    return {
        "entry_id": entry_id,
        "principal_key": principal_key,
        "source_hash": source_hash,
    }


def _encrypt_source(
    sql: str, context: dict[str, str]
) -> tuple[str, str]:
    payload = {"sql": sql}
    envelope = {
        "cipher_version": _CIPHER_VERSION,
        "key_id": _KEY_ID,
        "context": context,
        "payload": payload,
    }
    return (
        encrypt_secret(_canonical(envelope).decode("utf-8")),
        _keyed_hash(_canonical(payload), "query-history-source-v1"),
    )


def _decrypt_source(
    encrypted: str,
    expected_hash: str,
    expected_context: dict[str, str],
) -> str:
    try:
        envelope = json.loads(decrypt_secret(encrypted))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise QueryHistoryCorrupt("Query history source cannot be decrypted.") from exc
    if (
        not isinstance(envelope, dict)
        or envelope.get("cipher_version") != _CIPHER_VERSION
        or envelope.get("key_id") != _KEY_ID
        or envelope.get("context") != expected_context
        or not isinstance(envelope.get("payload"), dict)
    ):
        raise QueryHistoryCorrupt("Query history source context is invalid.")
    payload = dict(envelope["payload"])
    actual = _keyed_hash(_canonical(payload), "query-history-source-v1")
    if not hmac.compare_digest(actual, expected_hash):
        raise QueryHistoryCorrupt("Query history source integrity check failed.")
    sql = payload.get("sql")
    if not isinstance(sql, str):
        raise QueryHistoryCorrupt("Query history source payload is invalid.")
    return sql


def init_db() -> None:
    with transaction() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS roadmap_query_history (
                id TEXT PRIMARY KEY,
                principal_key TEXT NOT NULL,
                installation_id TEXT NOT NULL,
                server_key TEXT NOT NULL,
                database_key TEXT NOT NULL,
                server_name TEXT NOT NULL,
                database_name TEXT NOT NULL,
                environment TEXT NOT NULL,
                permission_fingerprint TEXT,
                catalog_stamp TEXT,
                status TEXT NOT NULL,
                source_hash TEXT NOT NULL,
                shape_hash TEXT NOT NULL,
                consistency_mode TEXT NOT NULL,
                workspace_id TEXT,
                workspace_revision INTEGER,
                parameter_profile_id TEXT,
                parameter_profile_revision INTEGER,
                sql_encrypted TEXT,
                sql_hash TEXT,
                row_count INTEGER,
                truncated INTEGER NOT NULL DEFAULT 0,
                truncation_reason TEXT,
                duration_ms REAL,
                error_code TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                finished_at TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_query_history_owner_created
            ON roadmap_query_history(principal_key, created_at DESC, id DESC);
            CREATE INDEX IF NOT EXISTS ix_query_history_scope_shape
            ON roadmap_query_history(
                principal_key, server_key, database_key, shape_hash, created_at DESC
            );
            """
        )
        columns = {
            str(row["name"])
            for row in connection.execute(
                "PRAGMA table_info(roadmap_query_history)"
            ).fetchall()
        }
        if "parameter_profile_revision" not in columns:
            connection.execute(
                """
                ALTER TABLE roadmap_query_history
                ADD COLUMN parameter_profile_revision INTEGER
                """
            )


def _summary(row: sqlite3.Row) -> dict[str, Any]:
    duration = (
        float(row["duration_ms"]) if row["duration_ms"] is not None else None
    )
    row_count = int(row["row_count"]) if row["row_count"] is not None else None
    if duration is None:
        duration_bucket = "unknown"
    elif duration < 100:
        duration_bucket = "under_100ms"
    elif duration < 1_000:
        duration_bucket = "100ms_to_1s"
    elif duration < 10_000:
        duration_bucket = "1s_to_10s"
    else:
        duration_bucket = "10s_or_more"
    if row_count is None:
        row_bucket = "unknown"
    elif row_count == 0:
        row_bucket = "zero"
    elif row_count <= 100:
        row_bucket = "1_to_100"
    elif row_count <= 1_000:
        row_bucket = "101_to_1000"
    else:
        row_bucket = "over_1000"
    return {
        "id": str(row["id"]),
        "status": str(row["status"]),
        "source_hash": str(row["source_hash"]),
        "shape_hash": str(row["shape_hash"]),
        "binding": {
            "installation_id": str(row["installation_id"]),
            "principal_key": str(row["principal_key"]),
            "server_key": str(row["server_key"]),
            "database_key": str(row["database_key"]),
            "server_name": str(row["server_name"]),
            "database_name": str(row["database_name"]),
            "environment": str(row["environment"]),
            "permission_fingerprint": row["permission_fingerprint"],
            "catalog_stamp": row["catalog_stamp"],
        },
        "consistency_mode": str(row["consistency_mode"]),
        "workspace_id": row["workspace_id"],
        "workspace_revision": row["workspace_revision"],
        "parameter_profile_id": row["parameter_profile_id"],
        "parameter_profile_revision": row["parameter_profile_revision"],
        "row_count": row_count,
        "truncated": bool(row["truncated"]),
        "truncation_reason": row["truncation_reason"],
        "duration_ms": duration,
        "duration_bucket": duration_bucket,
        "row_bucket": row_bucket,
        "error_code": str(row["error_code"]),
        "exact_source_available": bool(row["sql_encrypted"]),
        "created_at": str(row["created_at"]),
        "finished_at": row["finished_at"],
    }


def create(
    *,
    principal_key: str,
    binding: dict[str, Any],
    status: str,
    sql: str | None,
    source_hash: str,
    shape_hash: str,
    consistency_mode: str,
    workspace_id: str | None,
    workspace_revision: int | None,
    parameter_profile_id: str | None,
    parameter_profile_revision: int | None = None,
    created_at: str | None = None,
) -> str:
    entry_id = str(uuid.uuid4())
    encrypted = None
    source_payload_hash = None
    if sql is not None:
        encrypted, source_payload_hash = _encrypt_source(
            sql, _context(entry_id, principal_key, source_hash)
        )

    def write() -> str:
        with transaction() as connection:
            connection.execute(
                """
                INSERT INTO roadmap_query_history
                    (id, principal_key, installation_id, server_key, database_key,
                     server_name, database_name, environment,
                     permission_fingerprint, catalog_stamp, status, source_hash,
                     shape_hash, consistency_mode, workspace_id,
                     workspace_revision, parameter_profile_id,
                     parameter_profile_revision, sql_encrypted,
                     sql_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    principal_key,
                    binding["installation_id"],
                    binding["server_key"],
                    binding["database_key"],
                    binding["server_name"],
                    binding["database_name"],
                    binding["environment"],
                    binding.get("permission_fingerprint"),
                    binding.get("catalog_stamp"),
                    status,
                    source_hash,
                    shape_hash,
                    consistency_mode,
                    workspace_id,
                    workspace_revision,
                    parameter_profile_id,
                    parameter_profile_revision,
                    encrypted,
                    source_payload_hash,
                    created_at or _now(),
                ),
            )
        return entry_id

    return retry_locked(write)


def finish(
    entry_id: str,
    principal_key: str,
    *,
    status: str,
    row_count: int | None,
    truncated: bool,
    truncation_reason: str | None,
    duration_ms: float | None,
    error_code: str,
) -> None:
    def write() -> None:
        with transaction() as connection:
            connection.execute(
                """
                UPDATE roadmap_query_history
                SET status = ?, row_count = ?, truncated = ?,
                    truncation_reason = ?, duration_ms = ?, error_code = ?,
                    finished_at = ?
                WHERE id = ? AND principal_key = ?
                """,
                (
                    status,
                    row_count,
                    int(truncated),
                    truncation_reason,
                    duration_ms,
                    error_code[:100],
                    _now(),
                    entry_id,
                    principal_key,
                ),
            )
    retry_locked(write)


def get(entry_id: str, principal_key: str) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            "SELECT * FROM roadmap_query_history WHERE id = ? AND principal_key = ?",
            (entry_id, principal_key),
        ).fetchone()
    if row is None:
        return None
    result = _summary(row)
    if row["sql_encrypted"]:
        result["sql"] = _decrypt_source(
            str(row["sql_encrypted"]),
            str(row["sql_hash"]),
            _context(entry_id, principal_key, str(row["source_hash"])),
        )
    else:
        result["sql"] = None
    return result


def list_entries(
    principal_key: str,
    *,
    limit: int,
    cursor: str | None,
    status: str | None,
    query: str,
) -> tuple[list[dict[str, Any]], str | None]:
    cursor_created = None
    cursor_id = None
    if cursor:
        try:
            decoded = json.loads(decrypt_secret(cursor))
            if decoded.get("principal_key") != principal_key:
                raise ValueError
            cursor_created = decoded["created_at"]
            cursor_id = decoded["id"]
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            raise ValueError("History cursor is invalid.") from exc
    clauses = ["principal_key = ?"]
    parameters: list[Any] = [principal_key]
    if status:
        clauses.append("status = ?")
        parameters.append(status)
    if cursor_created and cursor_id:
        clauses.append("(created_at < ? OR (created_at = ? AND id < ?))")
        parameters.extend([cursor_created, cursor_created, cursor_id])
    fetch_limit = min(500, max(limit + 1, 100 if query else limit + 1))
    with transaction() as connection:
        rows = connection.execute(
            f"""
            SELECT * FROM roadmap_query_history
            WHERE {' AND '.join(clauses)}
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (*parameters, fetch_limit),
        ).fetchall()
    if query:
        needle = query.casefold()
        matched: list[sqlite3.Row] = []
        for row in rows:
            if not row["sql_encrypted"]:
                continue
            sql = _decrypt_source(
                str(row["sql_encrypted"]),
                str(row["sql_hash"]),
                _context(str(row["id"]), principal_key, str(row["source_hash"])),
            )
            if needle in sql.casefold():
                matched.append(row)
            if len(matched) > limit:
                break
        rows = matched
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = None
    if has_more and page_rows:
        last = page_rows[-1]
        next_cursor = encrypt_secret(json.dumps({
            "principal_key": principal_key,
            "created_at": str(last["created_at"]),
            "id": str(last["id"]),
        }, separators=(",", ":")))
    return [_summary(row) for row in page_rows], next_cursor


def delete(entry_id: str, principal_key: str) -> bool:
    def write() -> bool:
        with transaction() as connection:
            result = connection.execute(
                "DELETE FROM roadmap_query_history WHERE id = ? AND principal_key = ?",
                (entry_id, principal_key),
            )
            return result.rowcount > 0
    return retry_locked(write)


def delete_range(
    principal_key: str,
    *,
    before: str | None,
    after: str | None,
    statuses: list[str],
) -> int:
    clauses = ["principal_key = ?"]
    parameters: list[Any] = [principal_key]
    if before:
        clauses.append("created_at < ?")
        parameters.append(before)
    if after:
        clauses.append("created_at >= ?")
        parameters.append(after)
    if statuses:
        clauses.append(f"status IN ({','.join('?' for _ in statuses)})")
        parameters.extend(statuses)

    def write() -> int:
        with transaction() as connection:
            result = connection.execute(
                f"DELETE FROM roadmap_query_history WHERE {' AND '.join(clauses)}",
                parameters,
            )
            return max(0, int(result.rowcount))
    return retry_locked(write)


def cleanup(retention_days: int = 90, max_entries: int = 10_000) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat()
    with transaction() as connection:
        connection.execute(
            "DELETE FROM roadmap_query_history WHERE created_at < ?",
            (cutoff,),
        )
        principals = connection.execute(
            "SELECT DISTINCT principal_key FROM roadmap_query_history"
        ).fetchall()
        for principal in principals:
            connection.execute(
                """
                DELETE FROM roadmap_query_history
                WHERE principal_key = ? AND id NOT IN (
                    SELECT id FROM roadmap_query_history
                    WHERE principal_key = ?
                    ORDER BY created_at DESC, id DESC LIMIT ?
                )
                """,
                (principal[0], principal[0], max_entries),
            )
