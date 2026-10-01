"""Encrypted, principal-isolated persistence for the AI Assistant."""
from __future__ import annotations

import json
import hashlib
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any

from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import connect, retry_locked, transaction


_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_provider_profiles (
    id TEXT PRIMARY KEY,
    principal_key TEXT NOT NULL,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,
    endpoint TEXT NOT NULL DEFAULT '',
    deployment TEXT NOT NULL DEFAULT '',
    api_version TEXT NOT NULL DEFAULT '',
    encrypted_api_key TEXT NOT NULL DEFAULT '',
    key_suffix TEXT NOT NULL DEFAULT '',
    manual_models_json TEXT NOT NULL DEFAULT '[]',
    tested_models_json TEXT NOT NULL DEFAULT '[]',
    test_status TEXT NOT NULL DEFAULT 'untested',
    tested_at TEXT,
    test_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_profiles_principal
    ON ai_provider_profiles(principal_key, updated_at DESC);

CREATE TABLE IF NOT EXISTS ai_model_capability_tests (
    principal_key TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    grounded_ready INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    tested_at TEXT NOT NULL,
    PRIMARY KEY (principal_key, profile_id, model_id)
);
CREATE INDEX IF NOT EXISTS idx_ai_model_capability_profile
    ON ai_model_capability_tests(principal_key, profile_id, tested_at DESC);

CREATE TABLE IF NOT EXISTS ai_user_preferences (
    principal_key TEXT PRIMARY KEY,
    default_profile_id TEXT NOT NULL DEFAULT '',
    default_model_id TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_conversations (
    id TEXT PRIMARY KEY,
    principal_key TEXT NOT NULL,
    server_name TEXT NOT NULL,
    database_name TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_conversations_scope
    ON ai_conversations(principal_key, server_name, database_name, updated_at DESC);

CREATE TABLE IF NOT EXISTS ai_messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    encrypted_content TEXT NOT NULL,
    encrypted_artifact TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_messages_conversation
    ON ai_messages(conversation_id, created_at, id);

CREATE TABLE IF NOT EXISTS ai_usage_events (
    id TEXT PRIMARY KEY,
    principal_key TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_code TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_usage_principal_time
    ON ai_usage_events(principal_key, created_at DESC);

CREATE TABLE IF NOT EXISTS ai_grounding_runs (
    id TEXT PRIMARY KEY,
    principal_key TEXT NOT NULL,
    conversation_id TEXT,
    snapshot_id TEXT NOT NULL DEFAULT '',
    database_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    evidence_count INTEGER NOT NULL DEFAULT 0,
    tool_calls INTEGER NOT NULL DEFAULT 0,
    character_count INTEGER NOT NULL DEFAULT 0,
    truncation_count INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_grounding_principal_time
    ON ai_grounding_runs(principal_key, created_at DESC);

CREATE TABLE IF NOT EXISTS ai_query_approvals (
    id TEXT PRIMARY KEY,
    principal_key TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    session_hash TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    sql_hash TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    sensitive_result INTEGER NOT NULL DEFAULT 0,
    sharing_allowed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_approvals_principal
    ON ai_query_approvals(principal_key, created_at DESC);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def init_db() -> None:
    with transaction() as conn:
        conn.executescript(_SCHEMA)


def cleanup(retention_days: int) -> None:
    cutoff = _iso(_now() - timedelta(days=retention_days))
    usage_cutoff = _iso(_now() - timedelta(days=max(retention_days, 400)))
    with transaction() as conn:
        conn.execute(
            "DELETE FROM ai_conversations WHERE updated_at < ?",
            (cutoff,),
        )
        conn.execute(
            "DELETE FROM ai_usage_events WHERE created_at < ?",
            (usage_cutoff,),
        )
        conn.execute(
            "DELETE FROM ai_grounding_runs WHERE created_at < ?",
            (usage_cutoff,),
        )
        conn.execute(
            "DELETE FROM ai_query_approvals WHERE expires_at < ?",
            (_iso(_now() - timedelta(days=1)),),
        )


def _profile(row: sqlite3.Row, *, include_key: bool = False) -> dict[str, Any]:
    result = {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "provider": str(row["provider"]),
        "endpoint": str(row["endpoint"]),
        "deployment": str(row["deployment"]),
        "api_version": str(row["api_version"]),
        "key_suffix": str(row["key_suffix"]),
        "manual_model_ids": json.loads(str(row["manual_models_json"]) or "[]"),
        "tested_manual_model_ids": json.loads(str(row["tested_models_json"]) or "[]"),
        "test_status": str(row["test_status"]),
        "tested_at": row["tested_at"],
        "test_message": str(row["test_message"]),
    }
    if include_key:
        result["api_key"] = decrypt_secret(str(row["encrypted_api_key"]))
    return result


def list_profiles(principal_key: str) -> list[dict[str, Any]]:
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT * FROM ai_provider_profiles WHERE principal_key = ? ORDER BY updated_at DESC",
            (principal_key,),
        ).fetchall()
    return [_profile(row) for row in rows]


def get_profile(principal_key: str, profile_id: str, *, include_key: bool = False) -> dict[str, Any] | None:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT * FROM ai_provider_profiles WHERE principal_key = ? AND id = ?",
            (principal_key, profile_id),
        ).fetchone()
    return _profile(row, include_key=include_key) if row else None


def create_profile(principal_key: str, values: dict[str, Any]) -> dict[str, Any]:
    profile_id = str(uuid.uuid4())
    now = _iso()
    api_key = str(values.get("api_key") or "")
    with transaction() as conn:
        conn.execute(
            """INSERT INTO ai_provider_profiles(
                   id, principal_key, name, provider, endpoint, deployment, api_version,
                   encrypted_api_key, key_suffix, manual_models_json, tested_models_json,
                   test_status, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'untested', ?, ?)""",
            (
                profile_id,
                principal_key,
                values["name"],
                values["provider"],
                values.get("endpoint", ""),
                values.get("deployment", ""),
                values.get("api_version", ""),
                encrypt_secret(api_key),
                api_key[-4:] if api_key else "",
                json.dumps(values.get("manual_model_ids", [])),
                now,
                now,
            ),
        )
    result = get_profile(principal_key, profile_id)
    if result is None:
        raise RuntimeError("AI provider profile was not persisted.")
    return result


def update_profile(principal_key: str, profile_id: str, values: dict[str, Any]) -> dict[str, Any] | None:
    current = get_profile(principal_key, profile_id, include_key=True)
    if current is None:
        return None
    api_key = "" if values.get("clear_api_key") else (
        str(values["api_key"]) if values.get("api_key") is not None else str(current["api_key"])
    )
    merged = {
        "name": values.get("name", current["name"]),
        "endpoint": values.get("endpoint", current["endpoint"]),
        "deployment": values.get("deployment", current["deployment"]),
        "api_version": values.get("api_version", current["api_version"]),
        "manual_model_ids": values.get("manual_model_ids", current["manual_model_ids"]),
    }
    with transaction() as conn:
        conn.execute(
            """DELETE FROM ai_model_capability_tests
               WHERE principal_key = ? AND profile_id = ?""",
            (principal_key, profile_id),
        )
        conn.execute(
            """UPDATE ai_provider_profiles
               SET name = ?, endpoint = ?, deployment = ?, api_version = ?,
                   encrypted_api_key = ?, key_suffix = ?, manual_models_json = ?,
                   test_status = 'untested', tested_at = NULL, test_message = '',
                   updated_at = ?
               WHERE principal_key = ? AND id = ?""",
            (
                merged["name"],
                merged["endpoint"],
                merged["deployment"],
                merged["api_version"],
                encrypt_secret(api_key),
                api_key[-4:] if api_key else "",
                json.dumps(merged["manual_model_ids"]),
                _iso(),
                principal_key,
                profile_id,
            ),
        )
    return get_profile(principal_key, profile_id)


def record_profile_test(
    principal_key: str,
    profile_id: str,
    *,
    success: bool,
    message: str,
    tested_model_id: str = "",
) -> None:
    current = get_profile(principal_key, profile_id)
    if current is None:
        return
    tested = list(current["tested_manual_model_ids"])
    if success and tested_model_id and tested_model_id in current["manual_model_ids"] and tested_model_id not in tested:
        tested.append(tested_model_id)
    with transaction() as conn:
        conn.execute(
            """UPDATE ai_provider_profiles
               SET test_status = ?, tested_at = ?, test_message = ?,
                   tested_models_json = ?, updated_at = ?
               WHERE principal_key = ? AND id = ?""",
            (
                "passed" if success else "failed",
                _iso(),
                message[:500],
                json.dumps(tested),
                _iso(),
                principal_key,
                profile_id,
            ),
        )


def record_model_capability_test(
    principal_key: str,
    profile_id: str,
    model_id: str,
    *,
    success: bool,
    message: str,
) -> None:
    with transaction() as conn:
        conn.execute(
            """INSERT INTO ai_model_capability_tests(
                   principal_key, profile_id, model_id, grounded_ready,
                   message, tested_at
               ) VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(principal_key, profile_id, model_id) DO UPDATE SET
                   grounded_ready = excluded.grounded_ready,
                   message = excluded.message,
                   tested_at = excluded.tested_at""",
            (
                principal_key,
                profile_id,
                model_id,
                int(success),
                message[:500],
                _iso(),
            ),
        )


def model_grounded_ready(
    principal_key: str,
    profile_id: str,
    model_id: str,
) -> bool:
    with closing(connect()) as conn:
        row = conn.execute(
            """SELECT grounded_ready FROM ai_model_capability_tests
               WHERE principal_key = ? AND profile_id = ? AND model_id = ?""",
            (principal_key, profile_id, model_id),
        ).fetchone()
    return bool(row and row[0])


def delete_profile(principal_key: str, profile_id: str) -> bool:
    with transaction() as conn:
        conn.execute(
            """DELETE FROM ai_model_capability_tests
               WHERE principal_key = ? AND profile_id = ?""",
            (principal_key, profile_id),
        )
        cursor = conn.execute(
            "DELETE FROM ai_provider_profiles WHERE principal_key = ? AND id = ?",
            (principal_key, profile_id),
        )
    return cursor.rowcount > 0


def get_user_preferences(principal_key: str) -> dict[str, str]:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT default_profile_id, default_model_id FROM ai_user_preferences WHERE principal_key = ?",
            (principal_key,),
        ).fetchone()
    return {
        "default_profile_id": str(row[0]) if row else "",
        "default_model_id": str(row[1]) if row else "",
    }


def set_user_preferences(principal_key: str, profile_id: str, model_id: str) -> None:
    with transaction() as conn:
        conn.execute(
            """INSERT INTO ai_user_preferences(
                   principal_key, default_profile_id, default_model_id, updated_at
               ) VALUES (?, ?, ?, ?)
               ON CONFLICT(principal_key) DO UPDATE SET
                   default_profile_id = excluded.default_profile_id,
                   default_model_id = excluded.default_model_id,
                   updated_at = excluded.updated_at""",
            (principal_key, profile_id, model_id, _iso()),
        )


def _conversation(row: sqlite3.Row) -> dict[str, Any]:
    title_token = str(row["title"])
    try:
        title = decrypt_secret(title_token)
    except ValueError:
        # Compatibility for pre-encryption development databases. Any renamed
        # or newly created title is immediately stored encrypted.
        title = title_token
    return {
        "id": str(row["id"]),
        "title": title,
        "server": str(row["server_name"]),
        "database": str(row["database_name"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "message_count": int(row["message_count"]) if "message_count" in row.keys() else 0,
    }


def create_conversation(principal_key: str, server: str, database: str, title: str) -> dict[str, Any]:
    conversation_id = str(uuid.uuid4())
    now = _iso()
    with transaction() as conn:
        conn.execute(
            """INSERT INTO ai_conversations(
                   id, principal_key, server_name, database_name, title, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                conversation_id,
                principal_key,
                server,
                database,
                encrypt_secret(title[:160]),
                now,
                now,
            ),
        )
    result = get_conversation(principal_key, conversation_id)
    if result is None:
        raise RuntimeError("AI conversation was not persisted.")
    return result


def get_conversation(principal_key: str, conversation_id: str) -> dict[str, Any] | None:
    with closing(connect()) as conn:
        row = conn.execute(
            """SELECT c.*, COUNT(m.id) AS message_count
               FROM ai_conversations c LEFT JOIN ai_messages m ON m.conversation_id = c.id
               WHERE c.principal_key = ? AND c.id = ? GROUP BY c.id""",
            (principal_key, conversation_id),
        ).fetchone()
    return _conversation(row) if row else None


def list_conversations(principal_key: str, server: str, database: str, search: str = "") -> list[dict[str, Any]]:
    query = """
        SELECT c.*, COUNT(m.id) AS message_count
        FROM ai_conversations c LEFT JOIN ai_messages m ON m.conversation_id = c.id
        WHERE c.principal_key = ? AND c.server_name = ? AND c.database_name = ?
    """
    params: list[Any] = [principal_key, server, database]
    query += " GROUP BY c.id ORDER BY c.updated_at DESC LIMIT 200"
    with closing(connect()) as conn:
        rows = conn.execute(query, params).fetchall()
    items = [_conversation(row) for row in rows]
    needle = search.strip().casefold()
    return [
        item for item in items
        if not needle or needle in item["title"].casefold()
    ]


def rename_conversation(principal_key: str, conversation_id: str, title: str) -> dict[str, Any] | None:
    with transaction() as conn:
        conn.execute(
            "UPDATE ai_conversations SET title = ?, updated_at = ? WHERE principal_key = ? AND id = ?",
            (
                encrypt_secret(title.strip()[:160]),
                _iso(),
                principal_key,
                conversation_id,
            ),
        )
    return get_conversation(principal_key, conversation_id)


def delete_conversation(principal_key: str, conversation_id: str) -> bool:
    with transaction() as conn:
        cursor = conn.execute(
            "DELETE FROM ai_conversations WHERE principal_key = ? AND id = ?",
            (principal_key, conversation_id),
        )
    return cursor.rowcount > 0


def clear_history(principal_key: str, server: str, database: str) -> int:
    with transaction() as conn:
        cursor = conn.execute(
            "DELETE FROM ai_conversations WHERE principal_key = ? AND server_name = ? AND database_name = ?",
            (principal_key, server, database),
        )
    return cursor.rowcount


def add_message(
    principal_key: str,
    conversation_id: str,
    role: str,
    content: str,
    artifact: dict[str, Any] | None = None,
    artifacts: list[dict[str, Any]] | None = None,
    grounding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if get_conversation(principal_key, conversation_id) is None:
        raise KeyError("Conversation not found.")
    message_id = str(uuid.uuid4())
    now = _iso()
    normalized_artifacts = list(artifacts or [])
    if artifact and not normalized_artifacts:
        normalized_artifacts = [{**artifact, "kind": artifact.get("kind", "sql")}]
    payload = {
        "version": 2,
        "artifact": artifact,
        "artifacts": normalized_artifacts,
        "grounding": grounding,
    }
    encrypted_artifact = (
        encrypt_secret(json.dumps(payload, separators=(",", ":"), default=str))
        if artifact or normalized_artifacts or grounding
        else ""
    )
    with transaction() as conn:
        conn.execute(
            """INSERT INTO ai_messages(
                   id, conversation_id, role, encrypted_content, encrypted_artifact, created_at
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (message_id, conversation_id, role, encrypt_secret(content), encrypted_artifact, now),
        )
        conn.execute(
            "UPDATE ai_conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
    return {
        "id": message_id,
        "conversation_id": conversation_id,
        "role": role,
        "content": content,
        "artifact": artifact,
        "artifacts": normalized_artifacts,
        "grounding": grounding,
        "created_at": now,
    }


def list_messages(principal_key: str, conversation_id: str, limit: int = 200) -> list[dict[str, Any]]:
    if get_conversation(principal_key, conversation_id) is None:
        raise KeyError("Conversation not found.")
    with closing(connect()) as conn:
        rows = conn.execute(
            """SELECT * FROM ai_messages WHERE conversation_id = ?
               ORDER BY created_at, id LIMIT ?""",
            (conversation_id, limit),
        ).fetchall()
    result = []
    for row in rows:
        artifact_token = str(row["encrypted_artifact"])
        artifact = None
        artifacts: list[dict[str, Any]] = []
        grounding = None
        if artifact_token:
            decoded = json.loads(decrypt_secret(artifact_token))
            if isinstance(decoded, dict) and decoded.get("version") == 2:
                artifact = decoded.get("artifact")
                artifacts = list(decoded.get("artifacts") or [])
                grounding = decoded.get("grounding")
            elif isinstance(decoded, dict):
                artifact = decoded
                artifacts = [{**decoded, "kind": decoded.get("kind", "sql")}]
        result.append({
            "id": str(row["id"]),
            "conversation_id": conversation_id,
            "role": str(row["role"]),
            "content": decrypt_secret(str(row["encrypted_content"])),
            "artifact": artifact,
            "artifacts": artifacts,
            "grounding": grounding,
            "created_at": str(row["created_at"]),
        })
    return result


def recent_messages(principal_key: str, conversation_id: str) -> list[dict[str, Any]]:
    if get_conversation(principal_key, conversation_id) is None:
        raise KeyError("Conversation not found.")
    with closing(connect()) as conn:
        rows = conn.execute(
            """SELECT role, encrypted_content FROM ai_messages
               WHERE conversation_id = ?
               ORDER BY created_at DESC, id DESC LIMIT 20""",
            (conversation_id,),
        ).fetchall()
    selected: list[dict[str, Any]] = []
    characters = 0
    for row in rows:
        content = decrypt_secret(str(row["encrypted_content"]))
        size = len(content)
        if len(selected) >= 20 or characters + size > 60_000:
            break
        selected.append({"role": str(row["role"]), "content": content})
        characters += size
    return list(reversed(selected))


def recent_grounding_objects(
    principal_key: str,
    conversation_id: str,
    limit: int = 3,
) -> list[str]:
    """Return only prior verified object names for follow-up grounding.

    Prompts, answer prose, query-result values, and provider payloads are not
    returned here. The grounding service resolves these names again against
    the current permission-scoped snapshot before they can become evidence.
    """
    if get_conversation(principal_key, conversation_id) is None:
        raise KeyError("Conversation not found.")
    with closing(connect()) as conn:
        rows = conn.execute(
            """SELECT encrypted_artifact FROM ai_messages
               WHERE conversation_id = ? AND role = 'assistant'
                 AND encrypted_artifact <> ''
               ORDER BY created_at DESC, id DESC LIMIT ?""",
            (conversation_id, max(1, min(limit, 10))),
        ).fetchall()
    names: list[str] = []
    for row in rows:
        try:
            decoded = json.loads(decrypt_secret(str(row["encrypted_artifact"])))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        grounding = (
            decoded.get("grounding")
            if isinstance(decoded, dict) and decoded.get("version") == 2
            else None
        )
        if not isinstance(grounding, dict):
            continue
        for item in grounding.get("resolved_objects") or []:
            if not isinstance(item, dict):
                continue
            qualified_name = str(item.get("qualified_name") or "").strip()
            if qualified_name and qualified_name not in names:
                names.append(qualified_name)
                if len(names) >= 20:
                    return names
    return names


def start_grounding_run(
    principal_key: str,
    conversation_id: str | None,
    database_name: str,
) -> str:
    run_id = str(uuid.uuid4())
    with transaction() as conn:
        conn.execute(
            """INSERT INTO ai_grounding_runs(
                   id, principal_key, conversation_id, database_name, status, created_at
               ) VALUES (?, ?, ?, ?, 'started', ?)""",
            (run_id, principal_key, conversation_id, database_name, _iso()),
        )
    return run_id


def complete_grounding_run(
    run_id: str,
    *,
    status: str,
    snapshot_id: str = "",
    evidence_count: int = 0,
    tool_calls: int = 0,
    character_count: int = 0,
    truncation_count: int = 0,
    latency_ms: float = 0,
) -> None:
    with transaction() as conn:
        conn.execute(
            """UPDATE ai_grounding_runs
               SET status = ?, snapshot_id = ?, evidence_count = ?, tool_calls = ?,
                   character_count = ?, truncation_count = ?, latency_ms = ?,
                   completed_at = ?
               WHERE id = ?""",
            (
                status,
                snapshot_id,
                max(0, evidence_count),
                max(0, tool_calls),
                max(0, character_count),
                max(0, truncation_count),
                max(0, latency_ms),
                _iso(),
                run_id,
            ),
        )


def create_query_approval(
    principal_key: str,
    conversation_id: str,
    session_id: str,
    snapshot_id: str,
    sql_hash: str,
    *,
    sensitive_result: bool,
    sharing_allowed: bool,
    ttl_seconds: int,
) -> dict[str, str]:
    proposal_id = str(uuid.uuid4())
    token = secrets.token_urlsafe(32)
    created = _now()
    expires = created + timedelta(seconds=max(30, ttl_seconds))
    with transaction() as conn:
        conn.execute(
            """INSERT INTO ai_query_approvals(
                   id, principal_key, conversation_id, session_hash, snapshot_id,
                   sql_hash, token_hash, sensitive_result, sharing_allowed,
                   status, created_at, expires_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
            (
                proposal_id,
                principal_key,
                conversation_id,
                hashlib.sha256(session_id.encode("utf-8")).hexdigest(),
                snapshot_id,
                sql_hash,
                hashlib.sha256(token.encode("utf-8")).hexdigest(),
                int(sensitive_result),
                int(sharing_allowed),
                _iso(created),
                _iso(expires),
            ),
        )
    return {
        "proposal_id": proposal_id,
        "approval_token": token,
        "expires_at": _iso(expires),
    }


def consume_query_approval(
    principal_key: str,
    conversation_id: str,
    session_id: str,
    proposal_id: str,
    approval_token: str,
    sql_hash: str,
    *,
    share_requested: bool,
) -> dict[str, Any]:
    now = _now()

    def operation() -> dict[str, Any]:
        conn = connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT * FROM ai_query_approvals
                   WHERE id = ? AND principal_key = ? AND conversation_id = ?""",
                (proposal_id, principal_key, conversation_id),
            ).fetchone()
            if row is None:
                raise KeyError("The AI read-query proposal was not found.")
            if str(row["status"]) != "pending":
                raise ValueError("This AI read-query approval was already used or cancelled.")
            if datetime.fromisoformat(str(row["expires_at"])) <= now:
                conn.execute(
                    "UPDATE ai_query_approvals SET status = 'expired' WHERE id = ?",
                    (proposal_id,),
                )
                conn.commit()
                raise ValueError("This AI read-query approval expired. Generate a new proposal.")
            expected_session = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
            expected_token = hashlib.sha256(approval_token.encode("utf-8")).hexdigest()
            if (
                str(row["session_hash"]) != expected_session
                or str(row["token_hash"]) != expected_token
                or str(row["sql_hash"]) != sql_hash
            ):
                raise PermissionError("The AI read-query approval does not match this request.")
            if share_requested and not bool(row["sharing_allowed"]):
                raise PermissionError("This result is not allowed to be shared with the AI provider.")
            conn.execute(
                """UPDATE ai_query_approvals
                   SET status = 'consumed', consumed_at = ?
                   WHERE id = ? AND status = 'pending'""",
                (_iso(now), proposal_id),
            )
            conn.commit()
            return {
                "snapshot_id": str(row["snapshot_id"]),
                "sensitive_result": bool(row["sensitive_result"]),
                "sharing_allowed": bool(row["sharing_allowed"]),
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    return retry_locked(operation)


class AiQuotaError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def reserve_usage(
    principal_key: str,
    provider: str,
    model_id: str,
    *,
    concurrent_limit: int,
    minute_limit: int,
    daily_limit: int,
    timeout_seconds: int,
) -> str:
    event_id = str(uuid.uuid4())
    now = _now()

    def operation() -> str:
        conn = connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            stale = _iso(now - timedelta(seconds=max(60, timeout_seconds * 2)))
            conn.execute(
                """UPDATE ai_usage_events SET status = 'failed', error_code = 'TIMEOUT',
                          completed_at = ?
                   WHERE principal_key = ? AND status = 'started' AND created_at < ?""",
                (_iso(now), principal_key, stale),
            )
            active = int(conn.execute(
                "SELECT COUNT(*) FROM ai_usage_events WHERE principal_key = ? AND status = 'started'",
                (principal_key,),
            ).fetchone()[0])
            minute = int(conn.execute(
                "SELECT COUNT(*) FROM ai_usage_events WHERE principal_key = ? AND created_at >= ?",
                (principal_key, _iso(now - timedelta(minutes=1))),
            ).fetchone()[0])
            daily = int(conn.execute(
                "SELECT COUNT(*) FROM ai_usage_events WHERE principal_key = ? AND created_at >= ?",
                (principal_key, _iso(now - timedelta(days=1))),
            ).fetchone()[0])
            if active >= concurrent_limit:
                raise AiQuotaError("RATE_LIMITED", "Only one AI request can run at a time.")
            if minute >= minute_limit:
                raise AiQuotaError("RATE_LIMITED", "The per-minute AI request limit has been reached.")
            if daily >= daily_limit:
                raise AiQuotaError("QUOTA_EXCEEDED", "The daily AI request limit has been reached.")
            conn.execute(
                """INSERT INTO ai_usage_events(
                       id, principal_key, provider, model_id, status, created_at
                   ) VALUES (?, ?, ?, ?, 'started', ?)""",
                (event_id, principal_key, provider, model_id, _iso(now)),
            )
            conn.commit()
            return event_id
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    return retry_locked(operation)


def complete_usage(
    event_id: str,
    *,
    status: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_ms: float = 0,
    error_code: str = "",
) -> None:
    with transaction() as conn:
        conn.execute(
            """UPDATE ai_usage_events
               SET status = ?, input_tokens = ?, output_tokens = ?, latency_ms = ?,
                   error_code = ?, completed_at = ?
               WHERE id = ?""",
            (
                status,
                max(0, input_tokens),
                max(0, output_tokens),
                max(0, latency_ms),
                error_code[:100],
                _iso(),
                event_id,
            ),
        )


def usage_summary(principal_key: str, days: int, *, daily_limit: int, minute_limit: int) -> dict[str, Any]:
    now = _now()
    cutoff = _iso(now - timedelta(days=days))
    with closing(connect()) as conn:
        row = conn.execute(
            """SELECT COUNT(*) AS requests,
                      SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) AS successful,
                      SUM(CASE WHEN status IN ('failed', 'cancelled') THEN 1 ELSE 0 END) AS failed,
                      COALESCE(SUM(input_tokens), 0) AS input_tokens,
                      COALESCE(SUM(output_tokens), 0) AS output_tokens,
                      COALESCE(AVG(CASE WHEN status != 'started' THEN latency_ms END), 0) AS average_latency_ms
               FROM ai_usage_events WHERE principal_key = ? AND created_at >= ?""",
            (principal_key, cutoff),
        ).fetchone()
        groups = conn.execute(
            """SELECT provider, model_id, COUNT(*) AS requests,
                      COALESCE(SUM(input_tokens), 0) AS input_tokens,
                      COALESCE(SUM(output_tokens), 0) AS output_tokens,
                      COALESCE(AVG(CASE WHEN status != 'started' THEN latency_ms END), 0) AS average_latency_ms,
                      SUM(CASE WHEN status IN ('failed', 'cancelled') THEN 1 ELSE 0 END) AS failures
               FROM ai_usage_events WHERE principal_key = ? AND created_at >= ?
               GROUP BY provider, model_id ORDER BY requests DESC""",
            (principal_key, cutoff),
        ).fetchall()
        minute_count = int(conn.execute(
            "SELECT COUNT(*) FROM ai_usage_events WHERE principal_key = ? AND created_at >= ?",
            (principal_key, _iso(now - timedelta(minutes=1))),
        ).fetchone()[0])
        daily_count = int(conn.execute(
            "SELECT COUNT(*) FROM ai_usage_events WHERE principal_key = ? AND created_at >= ?",
            (principal_key, _iso(now - timedelta(days=1))),
        ).fetchone()[0])
    return {
        "days": days,
        "requests": int(row["requests"] or 0),
        "successful": int(row["successful"] or 0),
        "failed": int(row["failed"] or 0),
        "input_tokens": int(row["input_tokens"] or 0),
        "output_tokens": int(row["output_tokens"] or 0),
        "average_latency_ms": float(row["average_latency_ms"] or 0),
        "by_provider_model": [
            {
                "provider": str(item["provider"]),
                "model_id": str(item["model_id"]),
                "requests": int(item["requests"]),
                "input_tokens": int(item["input_tokens"]),
                "output_tokens": int(item["output_tokens"]),
                "average_latency_ms": float(item["average_latency_ms"] or 0),
                "failures": int(item["failures"] or 0),
            }
            for item in groups
        ],
        "quota": {
            "minute_used": minute_count,
            "minute_limit": minute_limit,
            "daily_used": daily_count,
            "daily_limit": daily_limit,
        },
    }
