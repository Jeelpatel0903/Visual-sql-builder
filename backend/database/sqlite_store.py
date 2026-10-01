"""SQLite persistence for connection profiles and durable database sessions."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

from config import get_settings
from database.crypto import decrypt_password, encrypt_password
from database.sqlite_connection import transaction

_SCHEMA = """
CREATE TABLE IF NOT EXISTS connections (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    server TEXT NOT NULL,
    database_name TEXT NOT NULL DEFAULT '',
    auth_type TEXT NOT NULL CHECK (auth_type IN ('sql', 'windows')),
    username TEXT NOT NULL DEFAULT '',
    password_encrypted TEXT NOT NULL DEFAULT '',
    driver TEXT NOT NULL DEFAULT '',
    trust_server_certificate INTEGER NOT NULL DEFAULT 1,
    environment TEXT NOT NULL DEFAULT 'unclassified',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS active_database_sessions (
    session_hash TEXT PRIMARY KEY,
    connection_encrypted TEXT NOT NULL,
    database_name TEXT NOT NULL DEFAULT '',
    server_name TEXT NOT NULL,
    context_generation INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_active_database_sessions_last_used
    ON active_database_sessions(last_used_at);

CREATE TABLE IF NOT EXISTS saved_queries (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    database_name TEXT NOT NULL,
    name TEXT NOT NULL COLLATE NOCASE,
    sql_encrypted TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    consistency_mode TEXT NOT NULL CHECK (consistency_mode IN ('client_nolock', 'exact')),
    layout_json TEXT NOT NULL DEFAULT '{}',
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(workspace_id, database_name, name)
);

CREATE INDEX IF NOT EXISTS idx_saved_queries_workspace_database
    ON saved_queries(workspace_id, database_name, updated_at DESC);

CREATE TABLE IF NOT EXISTS saved_query_revisions (
    query_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    sql_encrypted TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    consistency_mode TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(query_id, revision),
    FOREIGN KEY(query_id) REFERENCES saved_queries(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_feature_preferences (
    user_key TEXT NOT NULL,
    feature_key TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(user_key, feature_key)
);

CREATE INDEX IF NOT EXISTS idx_user_feature_preferences_user
    ON user_feature_preferences(user_key);

CREATE TABLE IF NOT EXISTS feature_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mutation_confirmations (
    token TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    session_hash TEXT NOT NULL,
    database_name TEXT NOT NULL DEFAULT '',
    request_hash TEXT NOT NULL,
    expected_count INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_mutation_confirmations_expiry
    ON mutation_confirmations(expires_at, used_at);

CREATE TABLE IF NOT EXISTS data_mutation_audit (
    id TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    user_display TEXT NOT NULL,
    server_name TEXT NOT NULL,
    database_name TEXT NOT NULL,
    schema_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    operation TEXT NOT NULL CHECK (operation IN ('update', 'delete')),
    status TEXT NOT NULL,
    affected_count INTEGER NOT NULL DEFAULT 0,
    correlation_id TEXT NOT NULL DEFAULT '',
    error_code TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_data_mutation_audit_user_time
    ON data_mutation_audit(user_key, occurred_at DESC);
"""


@contextmanager
def _conn() -> Iterator[Any]:
    with transaction() as conn:
        yield conn


def init_db() -> None:
    with _conn() as c:
        c.executescript(_SCHEMA)
        connection_columns = {
            str(row["name"])
            for row in c.execute("PRAGMA table_info(connections)").fetchall()
        }
        if "environment" not in connection_columns:
            c.execute(
                "ALTER TABLE connections ADD COLUMN environment "
                "TEXT NOT NULL DEFAULT 'unclassified'"
            )
        session_columns = {
            str(row["name"])
            for row in c.execute(
                "PRAGMA table_info(active_database_sessions)"
            ).fetchall()
        }
        if "context_generation" not in session_columns:
            c.execute(
                "ALTER TABLE active_database_sessions "
                "ADD COLUMN context_generation INTEGER NOT NULL DEFAULT 1"
            )
        confirmation_columns = {
            str(row["name"])
            for row in c.execute("PRAGMA table_info(mutation_confirmations)").fetchall()
        }
        if "database_name" not in confirmation_columns:
            c.execute(
                "ALTER TABLE mutation_confirmations "
                "ADD COLUMN database_name TEXT NOT NULL DEFAULT ''"
            )
        profiler_default_migrated = c.execute(
            "SELECT 1 FROM feature_schema_migrations WHERE name = ?",
            ("sp-profiler-enabled-default-v1",),
        ).fetchone()
        if not profiler_default_migrated:
            now = datetime.now(timezone.utc).isoformat()
            # The profiler originally shipped behind an opt-in default. Promote
            # those legacy stored defaults once, while preserving any choice a
            # principal makes after this migration has run.
            c.execute(
                """UPDATE user_feature_preferences
                   SET enabled = 1, updated_at = ?
                   WHERE feature_key = 'sp_profiler' AND enabled = 0""",
                (now,),
            )
            c.execute(
                """INSERT INTO feature_schema_migrations(name, applied_at)
                   VALUES (?, ?)""",
                ("sp-profiler-enabled-default-v1", now),
            )


def _row_to_profile(row: sqlite3.Row, include_password: bool = False) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "id": row["id"],
        "name": row["name"],
        "server": row["server"],
        "database": row["database_name"],
        "auth_type": row["auth_type"],
        "username": row["username"],
        "driver": row["driver"],
        "trust_server_certificate": bool(row["trust_server_certificate"]),
        "environment": str(row["environment"] or "unclassified"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_password:
        profile["password"] = decrypt_password(row["password_encrypted"])
    return profile


def list_profiles() -> list[dict[str, Any]]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM connections ORDER BY name").fetchall()
    return [_row_to_profile(r) for r in rows]


def get_profile(profile_id: str, include_password: bool = False) -> Optional[dict[str, Any]]:
    with _conn() as c:
        row = c.execute("SELECT * FROM connections WHERE id = ?", (profile_id,)).fetchone()
    return _row_to_profile(row, include_password) if row else None


def create_profile(data: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    profile_id = str(uuid.uuid4())
    with _conn() as c:
        c.execute(
            """INSERT INTO connections
               (id, name, server, database_name, auth_type, username,
                password_encrypted, driver, trust_server_certificate, environment,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                profile_id,
                data["name"],
                data["server"],
                data.get("database", ""),
                data["auth_type"],
                data.get("username", ""),
                encrypt_password(data.get("password", "")),
                data.get("driver", ""),
                int(data.get("trust_server_certificate", True)),
                data.get("environment", "unclassified"),
                now,
                now,
            ),
        )
    profile = get_profile(profile_id)
    assert profile is not None
    return profile


def update_profile(profile_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    existing = get_profile(profile_id, include_password=True)
    if existing is None:
        return None
    now = datetime.now(timezone.utc).isoformat()
    # Keep old password when the client does not send a new one.
    password = data.get("password")
    if password is None or password == "":
        password = existing["password"]
    with _conn() as c:
        c.execute(
            """UPDATE connections SET
               name = ?, server = ?, database_name = ?, auth_type = ?, username = ?,
               password_encrypted = ?, driver = ?, trust_server_certificate = ?,
               environment = ?, updated_at = ?
               WHERE id = ?""",
            (
                data.get("name", existing["name"]),
                data.get("server", existing["server"]),
                data.get("database", existing["database"]),
                data.get("auth_type", existing["auth_type"]),
                data.get("username", existing["username"]),
                encrypt_password(password),
                data.get("driver", existing["driver"]),
                int(data.get("trust_server_certificate", existing["trust_server_certificate"])),
                data.get("environment", existing.get("environment", "unclassified")),
                now,
                profile_id,
            ),
        )
    return get_profile(profile_id)


def delete_profile(profile_id: str) -> bool:
    with _conn() as c:
        cur = c.execute("DELETE FROM connections WHERE id = ?", (profile_id,))
        return cur.rowcount > 0


def _session_hash(session_id: str) -> str:
    """Return a non-reversible lookup key; bearer session ids are never persisted."""
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def save_active_session(
    session_id: str,
    connection_params: dict[str, Any],
    database: str,
    server: str,
) -> None:
    """Persist a resumable session with every connection parameter encrypted at rest."""
    now = datetime.now(timezone.utc).isoformat()
    encrypted = encrypt_password(json.dumps(connection_params, separators=(",", ":")))
    with _conn() as c:
        c.execute(
            """INSERT OR REPLACE INTO active_database_sessions
               (session_hash, connection_encrypted, database_name, server_name,
                context_generation, created_at, last_used_at)
               VALUES (?, ?, ?, ?, 1, ?, ?)""",
            (_session_hash(session_id), encrypted, database, server, now, now),
        )


def get_active_session(session_id: str) -> Optional[dict[str, Any]]:
    """Load and decrypt a durable session addressed by its bearer token."""
    session_hash = _session_hash(session_id)
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM active_database_sessions WHERE session_hash = ?",
            (session_hash,),
        ).fetchone()
        if row is None:
            return None
        c.execute(
            "UPDATE active_database_sessions SET last_used_at = ? WHERE session_hash = ?",
            (datetime.now(timezone.utc).isoformat(), session_hash),
        )
    try:
        params = json.loads(decrypt_password(row["connection_encrypted"]))
    except (ValueError, json.JSONDecodeError, TypeError):
        # An encryption-key rotation or corrupt row cannot be resumed safely.
        delete_active_session(session_id)
        return None
    if not isinstance(params, dict):
        delete_active_session(session_id)
        return None
    return {
        "params": params,
        "database": row["database_name"],
        "server": row["server_name"],
        "context_generation": int(row["context_generation"]),
        "created_at": row["created_at"],
        "last_used_at": row["last_used_at"],
    }


def update_active_session_database(session_id: str, database: str) -> bool:
    """Atomically update the database context without rotating the bearer session."""
    with _conn() as c:
        cursor = c.execute(
            """UPDATE active_database_sessions
               SET database_name = ?,
                   context_generation = context_generation + 1,
                   last_used_at = ?
               WHERE session_hash = ?""",
            (
                database,
                datetime.now(timezone.utc).isoformat(),
                _session_hash(session_id),
            ),
        )
        return cursor.rowcount > 0


def delete_active_session(session_id: str) -> bool:
    """Permanently revoke a durable session."""
    with _conn() as c:
        cur = c.execute(
            "DELETE FROM active_database_sessions WHERE session_hash = ?",
            (_session_hash(session_id),),
        )
        return cur.rowcount > 0


# ------------------------------------------------------- feature preferences


def get_feature_preferences(user_key: str) -> dict[str, bool]:
    with _conn() as c:
        rows = c.execute(
            "SELECT feature_key, enabled FROM user_feature_preferences WHERE user_key = ?",
            (user_key,),
        ).fetchall()
    return {str(row["feature_key"]): bool(row["enabled"]) for row in rows}


def replace_feature_preferences(user_key: str, preferences: dict[str, bool]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute("DELETE FROM user_feature_preferences WHERE user_key = ?", (user_key,))
        c.executemany(
            """INSERT INTO user_feature_preferences
               (user_key, feature_key, enabled, updated_at)
               VALUES (?, ?, ?, ?)""",
            [
                (user_key, feature_key, int(enabled), now)
                for feature_key, enabled in preferences.items()
            ],
        )


# ------------------------------------------------------- mutation safeguards


def create_mutation_confirmation(
    user_key: str,
    session_id: str,
    database: str,
    request_hash: str,
    expected_count: int,
    expires_at: str,
) -> str:
    token = str(uuid.uuid4())
    with _conn() as c:
        c.execute(
            """INSERT INTO mutation_confirmations
               (token, user_key, session_hash, database_name, request_hash,
                expected_count, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                token,
                user_key,
                _session_hash(session_id),
                database,
                request_hash,
                expected_count,
                expires_at,
            ),
        )
        c.execute(
            "DELETE FROM mutation_confirmations WHERE expires_at < ?",
            (datetime.now(timezone.utc).isoformat(),),
        )
    return token


def get_mutation_confirmation(token: str) -> Optional[dict[str, Any]]:
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM mutation_confirmations WHERE token = ?",
            (token,),
        ).fetchone()
    return dict(row) if row else None


def consume_mutation_confirmation(
    token: str,
    user_key: str,
    session_id: str,
    database: str,
    request_hash: str,
) -> bool:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        cursor = c.execute(
            """UPDATE mutation_confirmations
               SET used_at = ?
               WHERE token = ?
                 AND user_key = ?
                 AND session_hash = ?
                 AND database_name = ?
                 AND request_hash = ?
                 AND used_at IS NULL
                 AND expires_at >= ?""",
            (
                now,
                token,
                user_key,
                _session_hash(session_id),
                database,
                request_hash,
                now,
            ),
        )
        return cursor.rowcount == 1


def audit_data_mutation(
    *,
    user_key: str,
    user_display: str,
    server: str,
    database: str,
    schema: str,
    table: str,
    operation: str,
    status: str,
    affected_count: int = 0,
    correlation_id: str = "",
    error_code: str = "",
) -> str:
    audit_id = str(uuid.uuid4())
    with _conn() as c:
        c.execute(
            """INSERT INTO data_mutation_audit
               (id, user_key, user_display, server_name, database_name,
                schema_name, table_name, operation, status, affected_count,
                correlation_id, error_code, occurred_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                audit_id,
                user_key,
                user_display,
                server,
                database,
                schema,
                table,
                operation,
                status,
                affected_count,
                correlation_id,
                error_code,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
    return audit_id


class SavedQueryRevisionConflict(RuntimeError):
    pass


def _row_to_saved_query(row: sqlite3.Row) -> dict[str, Any]:
    try:
        layout = json.loads(row["layout_json"] or "{}")
    except (json.JSONDecodeError, TypeError):
        layout = {}
    return {
        "id": row["id"],
        "name": row["name"],
        "database": row["database_name"],
        "sql": decrypt_password(row["sql_encrypted"]),
        "source_hash": row["source_hash"],
        "consistency_mode": row["consistency_mode"],
        "layout": layout if isinstance(layout, dict) else {},
        "revision": int(row["revision"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_saved_query_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "database": row["database_name"],
        "source_hash": row["source_hash"],
        "consistency_mode": row["consistency_mode"],
        "revision": int(row["revision"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_saved_queries(workspace_id: str, database: str) -> list[dict[str, Any]]:
    with _conn() as c:
        rows = c.execute(
            """SELECT * FROM saved_queries
               WHERE workspace_id = ? AND database_name = ?
               ORDER BY updated_at DESC, name""",
            (workspace_id, database),
        ).fetchall()
    return [_row_to_saved_query_summary(row) for row in rows]


def get_saved_query(workspace_id: str, database: str, query_id: str) -> Optional[dict[str, Any]]:
    with _conn() as c:
        row = c.execute(
            """SELECT * FROM saved_queries
               WHERE id = ? AND workspace_id = ? AND database_name = ?""",
            (query_id, workspace_id, database),
        ).fetchone()
    return _row_to_saved_query(row) if row else None


def create_saved_query(
    workspace_id: str,
    database: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    query_id = str(uuid.uuid4())
    sql = str(data["sql"])
    source_hash = hashlib.sha256(sql.encode("utf-8")).hexdigest()
    encrypted = encrypt_password(sql)
    consistency_mode = str(data.get("consistency_mode", "client_nolock"))
    layout_json = json.dumps(data.get("layout", {}), separators=(",", ":"))
    with _conn() as c:
        c.execute(
            """INSERT INTO saved_queries
               (id, workspace_id, database_name, name, sql_encrypted, source_hash,
                consistency_mode, layout_json, revision, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                query_id, workspace_id, database, str(data["name"]).strip(), encrypted,
                source_hash, consistency_mode, layout_json, now, now,
            ),
        )
        c.execute(
            """INSERT INTO saved_query_revisions
               (query_id, revision, sql_encrypted, source_hash, consistency_mode, created_at)
               VALUES (?, 1, ?, ?, ?, ?)""",
            (query_id, encrypted, source_hash, consistency_mode, now),
        )
    saved = get_saved_query(workspace_id, database, query_id)
    assert saved is not None
    return saved


def update_saved_query(
    workspace_id: str,
    database: str,
    query_id: str,
    data: dict[str, Any],
) -> Optional[dict[str, Any]]:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        row = c.execute(
            """SELECT * FROM saved_queries
               WHERE id = ? AND workspace_id = ? AND database_name = ?""",
            (query_id, workspace_id, database),
        ).fetchone()
        if row is None:
            return None
        current_revision = int(row["revision"])
        if current_revision != int(data["expected_revision"]):
            raise SavedQueryRevisionConflict(
                f"Saved query is at revision {current_revision}; reload before saving."
            )
        sql = str(data.get("sql", decrypt_password(row["sql_encrypted"])))
        encrypted = encrypt_password(sql)
        source_hash = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        consistency_mode = str(data.get("consistency_mode", row["consistency_mode"]))
        layout_json = json.dumps(data.get("layout", json.loads(row["layout_json"] or "{}")), separators=(",", ":"))
        revision = current_revision + 1
        c.execute(
            """UPDATE saved_queries SET
               name = ?, sql_encrypted = ?, source_hash = ?, consistency_mode = ?,
               layout_json = ?, revision = ?, updated_at = ?
               WHERE id = ?""",
            (
                str(data.get("name", row["name"])).strip(), encrypted, source_hash,
                consistency_mode, layout_json, revision, now, query_id,
            ),
        )
        c.execute(
            """INSERT INTO saved_query_revisions
               (query_id, revision, sql_encrypted, source_hash, consistency_mode, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (query_id, revision, encrypted, source_hash, consistency_mode, now),
        )
    return get_saved_query(workspace_id, database, query_id)


def delete_saved_query(workspace_id: str, database: str, query_id: str) -> bool:
    with _conn() as c:
        c.execute("DELETE FROM saved_query_revisions WHERE query_id = ?", (query_id,))
        cursor = c.execute(
            """DELETE FROM saved_queries
               WHERE id = ? AND workspace_id = ? AND database_name = ?""",
            (query_id, workspace_id, database),
        )
        return cursor.rowcount > 0


def list_saved_query_revisions(
    workspace_id: str,
    database: str,
    query_id: str,
) -> list[dict[str, Any]]:
    if get_saved_query(workspace_id, database, query_id) is None:
        return []
    with _conn() as c:
        rows = c.execute(
            """SELECT revision, source_hash, consistency_mode, created_at
               FROM saved_query_revisions WHERE query_id = ? ORDER BY revision DESC""",
            (query_id,),
        ).fetchall()
    return [{
        "query_id": query_id,
        "revision": int(row["revision"]),
        "source_hash": row["source_hash"],
        "consistency_mode": row["consistency_mode"],
        "created_at": row["created_at"],
    } for row in rows]


def get_saved_query_revision(
    workspace_id: str,
    database: str,
    query_id: str,
    revision: int,
) -> Optional[dict[str, Any]]:
    if get_saved_query(workspace_id, database, query_id) is None:
        return None
    with _conn() as c:
        row = c.execute(
            """SELECT revision, sql_encrypted, source_hash, consistency_mode, created_at
               FROM saved_query_revisions WHERE query_id = ? AND revision = ?""",
            (query_id, revision),
        ).fetchone()
    if row is None:
        return None
    return {
        "query_id": query_id,
        "revision": int(row["revision"]),
        "sql": decrypt_password(row["sql_encrypted"]),
        "source_hash": row["source_hash"],
        "consistency_mode": row["consistency_mode"],
        "created_at": row["created_at"],
    }
