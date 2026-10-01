"""SQLite catalogue and workspace persistence for Schema Explorer.

The connected SQL Server is never modified.  All Explorer-owned state is kept
in the application's existing SQLite database and migrated transactionally.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Optional

from config import get_settings
from database.sqlite_connection import transaction


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _conn() -> Iterator[Any]:
    with transaction() as conn:
        yield conn


_MIGRATION_1 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS explorer_snapshots (
    id TEXT PRIMARY KEY,
    scope_key TEXT NOT NULL,
    permission_fingerprint TEXT NOT NULL,
    provider TEXT NOT NULL,
    server_name TEXT NOT NULL,
    database_name TEXT NOT NULL,
    database_id INTEGER,
    catalog_stamp TEXT NOT NULL,
    status TEXT NOT NULL,
    capabilities_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    object_count INTEGER NOT NULL DEFAULT 0,
    column_count INTEGER NOT NULL DEFAULT 0,
    relationship_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_explorer_snapshots_scope
    ON explorer_snapshots(scope_key, permission_fingerprint, created_at DESC);
CREATE TABLE IF NOT EXISTS explorer_objects (
    id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    native_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    database_name TEXT NOT NULL,
    schema_name TEXT NOT NULL,
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    description TEXT,
    created_at TEXT,
    modified_at TEXT,
    row_count INTEGER,
    data_size_bytes INTEGER,
    index_size_bytes INTEGER,
    partition_count INTEGER,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);
CREATE INDEX IF NOT EXISTS ix_explorer_objects_lookup
    ON explorer_objects(snapshot_id, schema_name, name, kind);
CREATE TABLE IF NOT EXISTS explorer_columns (
    id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL,
    native_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    data_type TEXT NOT NULL,
    max_length INTEGER,
    precision INTEGER,
    scale INTEGER,
    nullable INTEGER NOT NULL,
    default_value TEXT,
    identity_flag INTEGER NOT NULL DEFAULT 0,
    computed_flag INTEGER NOT NULL DEFAULT 0,
    computed_definition TEXT,
    primary_key_flag INTEGER NOT NULL DEFAULT 0,
    foreign_key_flag INTEGER NOT NULL DEFAULT 0,
    unique_flag INTEGER NOT NULL DEFAULT 0,
    sensitive_flag INTEGER NOT NULL DEFAULT 0,
    sensitivity_label TEXT,
    description TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);
CREATE INDEX IF NOT EXISTS ix_explorer_columns_object
    ON explorer_columns(snapshot_id, object_id, ordinal);
CREATE INDEX IF NOT EXISTS ix_explorer_columns_name
    ON explorer_columns(snapshot_id, name COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS explorer_relationships (
    id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    native_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    target_name TEXT NOT NULL,
    mappings_json TEXT NOT NULL,
    cardinality TEXT NOT NULL,
    delete_action TEXT NOT NULL,
    update_action TEXT NOT NULL,
    derived_flag INTEGER NOT NULL DEFAULT 0,
    evidence TEXT NOT NULL DEFAULT 'catalog',
    content_hash TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);
CREATE INDEX IF NOT EXISTS ix_explorer_relationships_source
    ON explorer_relationships(snapshot_id, source_id);
CREATE INDEX IF NOT EXISTS ix_explorer_relationships_target
    ON explorer_relationships(snapshot_id, target_id);
CREATE TABLE IF NOT EXISTS explorer_dependencies (
    id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    source_id TEXT NOT NULL,
    target_id TEXT,
    source_name TEXT NOT NULL,
    target_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    ambiguous_flag INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);
CREATE INDEX IF NOT EXISTS ix_explorer_dependencies_source
    ON explorer_dependencies(snapshot_id, source_id);
CREATE INDEX IF NOT EXISTS ix_explorer_dependencies_target
    ON explorer_dependencies(snapshot_id, target_id);
CREATE TABLE IF NOT EXISTS explorer_search_items (
    item_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    database_name TEXT NOT NULL,
    schema_name TEXT NOT NULL,
    parent_id TEXT,
    parent_name TEXT,
    data_type TEXT,
    description TEXT,
    search_text TEXT NOT NULL,
    flags_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (snapshot_id, item_id, kind)
);
CREATE INDEX IF NOT EXISTS ix_explorer_search_name
    ON explorer_search_items(snapshot_id, name COLLATE NOCASE, kind);
CREATE TABLE IF NOT EXISTS explorer_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    workspace_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    scope_key TEXT,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    result_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS explorer_changes (
    id TEXT PRIMARY KEY,
    scope_key TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    previous_snapshot_id TEXT,
    object_id TEXT,
    change_kind TEXT NOT NULL,
    object_kind TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_explorer_changes_scope
    ON explorer_changes(scope_key, created_at DESC);
CREATE TABLE IF NOT EXISTS explorer_layouts (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    name TEXT NOT NULL,
    database_scope TEXT NOT NULL,
    root_id TEXT,
    state_json TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    share_token TEXT UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_explorer_layouts_workspace
    ON explorer_layouts(workspace_id, database_scope, updated_at DESC);
CREATE TABLE IF NOT EXISTS explorer_artifacts (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    database_scope TEXT NOT NULL,
    kind TEXT NOT NULL,
    target_id TEXT,
    name TEXT,
    value_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_explorer_artifacts_workspace
    ON explorer_artifacts(workspace_id, database_scope, kind, updated_at DESC);
CREATE TABLE IF NOT EXISTS explorer_audit_events (
    id TEXT PRIMARY KEY,
    workspace_id TEXT,
    session_hash TEXT,
    correlation_id TEXT,
    action TEXT NOT NULL,
    target_id TEXT,
    outcome TEXT NOT NULL,
    duration_ms REAL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_explorer_audit_created
    ON explorer_audit_events(created_at DESC);
"""

_MIGRATION_2 = """
CREATE TABLE IF NOT EXISTS explorer_constraints (
    id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    columns_json TEXT NOT NULL DEFAULT '[]',
    definition TEXT,
    trusted INTEGER,
    disabled INTEGER,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);
CREATE INDEX IF NOT EXISTS ix_explorer_constraints_object
    ON explorer_constraints(snapshot_id, object_id, kind, name);
CREATE TABLE IF NOT EXISTS explorer_indexes (
    id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    unique_flag INTEGER NOT NULL DEFAULT 0,
    primary_key_flag INTEGER NOT NULL DEFAULT 0,
    unique_constraint_flag INTEGER NOT NULL DEFAULT 0,
    disabled_flag INTEGER NOT NULL DEFAULT 0,
    filter_definition TEXT,
    columns_json TEXT NOT NULL DEFAULT '[]',
    included_columns_json TEXT NOT NULL DEFAULT '[]',
    usage_json TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);
CREATE INDEX IF NOT EXISTS ix_explorer_indexes_object
    ON explorer_indexes(snapshot_id, object_id, name);
"""

_MIGRATION_5 = """
CREATE TABLE IF NOT EXISTS explorer_module_references (
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL,
    definition_hash TEXT NOT NULL,
    tokens_json TEXT NOT NULL DEFAULT '[]',
    dynamic_sql INTEGER NOT NULL DEFAULT 0,
    unavailable INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (snapshot_id, object_id)
);
CREATE INDEX IF NOT EXISTS ix_explorer_module_references_snapshot
    ON explorer_module_references(snapshot_id, object_id);
"""

_MIGRATION_6 = """
CREATE TABLE IF NOT EXISTS explorer_module_analysis (
    snapshot_id TEXT NOT NULL REFERENCES explorer_snapshots(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL,
    definition_hash TEXT NOT NULL,
    analysis_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, object_id, definition_hash)
);
CREATE INDEX IF NOT EXISTS ix_explorer_module_analysis_snapshot
    ON explorer_module_analysis(snapshot_id, object_id);
"""


def _module_reference_row(obj: dict[str, Any]) -> Optional[dict[str, Any]]:
    metadata = _loads(obj.get("metadata_json"), {})
    module = metadata.get("module") if isinstance(metadata, dict) else None
    if not isinstance(module, dict):
        return None
    definition = module.get("definition")
    unavailable = not isinstance(definition, str) or not definition.strip()
    source = str(definition or "")
    # Do not index comments or SQL literal values. Only normalized identifier-like
    # tokens are retained for deterministic module discovery.
    sanitized = re.sub(r"/\*[\s\S]*?\*/|--[^\r\n]*", " ", source)
    sanitized = re.sub(r"N?'(?:''|[^'])*'", " ", sanitized, flags=re.IGNORECASE)
    tokens = sorted({
        token.casefold()
        for token in re.findall(r"[A-Za-z_][A-Za-z0-9_$#@]{1,127}", sanitized)
    })
    return {
        "snapshot_id": str(obj["snapshot_id"]),
        "object_id": str(obj["id"]),
        "definition_hash": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "tokens_json": json.dumps(tokens[:10_000], separators=(",", ":")),
        "dynamic_sql": int(bool(re.search(
            r"\b(sp_executesql|EXEC(?:UTE)?\s*\(|EXEC(?:UTE)?\s+@)",
            sanitized,
            flags=re.IGNORECASE,
        ))),
        "unavailable": int(unavailable),
    }


def _insert_module_references(
    conn: sqlite3.Connection,
    objects: list[dict[str, Any]],
    *,
    or_replace: bool = False,
) -> None:
    rows = [row for item in objects if (row := _module_reference_row(item)) is not None]
    if not rows:
        return
    conflict = "OR REPLACE " if or_replace else ""
    conn.executemany(
        f"""INSERT {conflict}INTO explorer_module_references(
               snapshot_id, object_id, definition_hash, tokens_json,
               dynamic_sql, unavailable
           ) VALUES (
               :snapshot_id, :object_id, :definition_hash, :tokens_json,
               :dynamic_sql, :unavailable
           )""",
        rows,
    )


def init_db() -> None:
    with _conn() as conn:
        conn.executescript(_MIGRATION_1)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(name, applied_at) VALUES (?, ?)",
            ("schema_explorer_001", _now()),
        )
        migration_2_applied = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE name = ?", ("schema_explorer_002",)
        ).fetchone() is not None
        conn.executescript(_MIGRATION_2)
        if not migration_2_applied:
            _backfill_constraints_and_indexes(conn)
            conn.execute(
                "INSERT INTO schema_migrations(name, applied_at) VALUES (?, ?)",
                ("schema_explorer_002", _now()),
            )
        migration_3_applied = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE name = ?", ("schema_explorer_003",)
        ).fetchone() is not None
        if not migration_3_applied:
            change_columns = {row[1] for row in conn.execute("PRAGMA table_info(explorer_changes)").fetchall()}
            if "permission_fingerprint" not in change_columns:
                conn.execute("ALTER TABLE explorer_changes ADD COLUMN permission_fingerprint TEXT")
            conn.execute(
                """UPDATE explorer_changes SET permission_fingerprint = (
                       SELECT permission_fingerprint FROM explorer_snapshots
                       WHERE explorer_snapshots.id = explorer_changes.snapshot_id
                   ) WHERE permission_fingerprint IS NULL"""
            )
            conn.execute(
                """CREATE INDEX IF NOT EXISTS ix_explorer_changes_permission
                   ON explorer_changes(scope_key, permission_fingerprint, created_at DESC)"""
            )
            conn.execute(
                "INSERT INTO schema_migrations(name, applied_at) VALUES (?, ?)",
                ("schema_explorer_003", _now()),
            )
        migration_4_applied = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE name = ?", ("schema_explorer_004",)
        ).fetchone()
        if not migration_4_applied:
            type_kinds = {
                "U": "table", "V": "view", "P": "procedure", "PC": "procedure",
                "FN": "function", "IF": "function", "TF": "function",
                "FS": "function", "FT": "function", "TR": "trigger", "TA": "trigger",
            }
            object_rows = conn.execute(
                "SELECT id, snapshot_id, metadata_json FROM explorer_objects WHERE kind = 'object'"
            ).fetchall()
            updates = []
            for object_row in object_rows:
                metadata = _loads(object_row["metadata_json"], {})
                normalized_kind = type_kinds.get(str(metadata.get("type_code", "")).strip().upper())
                if normalized_kind:
                    updates.append((normalized_kind, object_row["snapshot_id"], object_row["id"]))
            conn.executemany(
                "UPDATE explorer_objects SET kind = ? WHERE snapshot_id = ? AND id = ?", updates
            )
            conn.executemany(
                "UPDATE explorer_search_items SET kind = ? WHERE snapshot_id = ? AND item_id = ? AND kind = 'object'",
                updates,
            )
            conn.execute(
                "INSERT INTO schema_migrations(name, applied_at) VALUES (?, ?)",
                ("schema_explorer_004", _now()),
            )
        migration_5_applied = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE name = ?", ("schema_explorer_005",)
        ).fetchone() is not None
        conn.executescript(_MIGRATION_5)
        if not migration_5_applied:
            dependency_columns = {
                row[1] for row in conn.execute(
                    "PRAGMA table_info(explorer_dependencies)"
                ).fetchall()
            }
            if "source_column_id" not in dependency_columns:
                conn.execute(
                    "ALTER TABLE explorer_dependencies ADD COLUMN source_column_id TEXT"
                )
            if "target_column_id" not in dependency_columns:
                conn.execute(
                    "ALTER TABLE explorer_dependencies ADD COLUMN target_column_id TEXT"
                )
            object_rows = [
                dict(row) for row in conn.execute(
                    """SELECT id, snapshot_id, metadata_json
                       FROM explorer_objects
                       WHERE kind IN ('view', 'procedure', 'function', 'trigger')"""
                ).fetchall()
            ]
            _insert_module_references(conn, object_rows, or_replace=True)
            conn.execute(
                "INSERT INTO schema_migrations(name, applied_at) VALUES (?, ?)",
                ("schema_explorer_005", _now()),
            )
        conn.executescript(_MIGRATION_6)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(name, applied_at) VALUES (?, ?)",
            ("schema_explorer_006", _now()),
        )
        try:
            conn.execute(
                """CREATE VIRTUAL TABLE IF NOT EXISTS explorer_search_fts USING fts5(
                    item_id UNINDEXED, snapshot_id UNINDEXED, name,
                    qualified_name, search_text, tokenize='unicode61'
                )"""
            )
        except sqlite3.OperationalError:
            # Some embedded SQLite builds omit FTS5. Indexed LIKE remains safe.
            pass
        conn.execute(
            """UPDATE explorer_jobs
               SET status = 'failed',
                   message = 'Task was interrupted by an application restart.',
                   error_json = ?,
                   updated_at = ?
               WHERE status IN ('queued', 'running')""",
            (
                json.dumps(
                    {
                        "code": "TASK_INTERRUPTED",
                        "message": "Task was interrupted by an application restart.",
                        "retryable": True,
                    },
                    separators=(",", ":"),
                ),
                _now(),
            ),
        )


def _normalized_constraints_and_indexes(objects: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    constraints: list[dict[str, Any]] = []
    indexes: list[dict[str, Any]] = []
    for obj in objects:
        metadata = _loads(obj.get("metadata_json"), {})
        for constraint in metadata.get("constraints", []):
            normalized = {
                "id": constraint["id"], "snapshot_id": obj["snapshot_id"], "object_id": obj["id"],
                "name": constraint["name"], "kind": constraint["kind"],
                "columns_json": json.dumps(constraint.get("columns", []), separators=(",", ":")),
                "definition": constraint.get("definition"),
                "trusted": None if constraint.get("trusted") is None else int(bool(constraint.get("trusted"))),
                "disabled": None if constraint.get("disabled") is None else int(bool(constraint.get("disabled"))),
                "metadata_json": "{}", "content_hash": "",
            }
            normalized["content_hash"] = hashlib.sha256(
                json.dumps(normalized, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
            ).hexdigest()
            constraints.append(normalized)
        for index in metadata.get("indexes", []):
            normalized = {
                "id": index["id"], "snapshot_id": obj["snapshot_id"], "object_id": obj["id"],
                "name": index["name"], "type": index.get("type", "UNKNOWN"),
                "unique_flag": int(bool(index.get("unique"))),
                "primary_key_flag": int(bool(index.get("primary_key"))),
                "unique_constraint_flag": int(bool(index.get("unique_constraint"))),
                "disabled_flag": int(bool(index.get("disabled"))),
                "filter_definition": index.get("filter_definition"),
                "columns_json": json.dumps(index.get("columns", []), separators=(",", ":")),
                "included_columns_json": json.dumps(index.get("included_columns", []), separators=(",", ":")),
                "usage_json": json.dumps(index.get("usage"), separators=(",", ":"), default=str) if index.get("usage") is not None else None,
                "metadata_json": "{}", "content_hash": "",
            }
            normalized["content_hash"] = hashlib.sha256(
                json.dumps(normalized, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
            ).hexdigest()
            indexes.append(normalized)
    return constraints, indexes


def _backfill_constraints_and_indexes(conn: sqlite3.Connection) -> None:
    rows = [dict(row) for row in conn.execute(
        "SELECT id, snapshot_id, metadata_json FROM explorer_objects"
    ).fetchall()]
    constraints, indexes = _normalized_constraints_and_indexes(rows)
    _insert_constraints_and_indexes(conn, constraints, indexes, or_ignore=True)


def _insert_constraints_and_indexes(conn: sqlite3.Connection, constraints: list[dict[str, Any]],
                                    indexes: list[dict[str, Any]], or_ignore: bool = False) -> None:
    conflict = "OR IGNORE " if or_ignore else ""
    conn.executemany(
        f"""INSERT {conflict}INTO explorer_constraints
            (id, snapshot_id, object_id, name, kind, columns_json, definition,
             trusted, disabled, metadata_json, content_hash)
            VALUES (:id, :snapshot_id, :object_id, :name, :kind, :columns_json,
             :definition, :trusted, :disabled, :metadata_json, :content_hash)""",
        constraints,
    )
    conn.executemany(
        f"""INSERT {conflict}INTO explorer_indexes
            (id, snapshot_id, object_id, name, type, unique_flag, primary_key_flag,
             unique_constraint_flag, disabled_flag, filter_definition, columns_json,
             included_columns_json, usage_json, metadata_json, content_hash)
            VALUES (:id, :snapshot_id, :object_id, :name, :type, :unique_flag,
             :primary_key_flag, :unique_constraint_flag, :disabled_flag,
             :filter_definition, :columns_json, :included_columns_json, :usage_json,
             :metadata_json, :content_hash)""",
        indexes,
    )


def _loads(value: Optional[str], default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def latest_snapshot(scope_key: str, permission_fingerprint: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            """SELECT * FROM explorer_snapshots
               WHERE scope_key = ? AND permission_fingerprint = ? AND status = 'completed'
               ORDER BY created_at DESC LIMIT 1""",
            (scope_key, permission_fingerprint),
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    result["capabilities"] = _loads(result.pop("capabilities_json"), {})
    result["warnings"] = _loads(result.pop("warnings_json"), [])
    return result


def snapshot_by_id(snapshot_id: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM explorer_snapshots WHERE id = ?", (snapshot_id,)).fetchone()
    if not row:
        return None
    result = dict(row)
    result["capabilities"] = _loads(result.pop("capabilities_json"), {})
    result["warnings"] = _loads(result.pop("warnings_json"), [])
    return result


def save_snapshot(snapshot: dict[str, Any]) -> None:
    """Atomically publish a complete snapshot and its indexed search catalogue."""
    with _conn() as conn:
        conn.execute(
            """INSERT INTO explorer_snapshots
               (id, scope_key, permission_fingerprint, provider, server_name,
                database_name, database_id, catalog_stamp, status,
                capabilities_json, warnings_json, object_count, column_count,
                relationship_count, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'building', ?, ?, ?, ?, ?, ?)""",
            (
                snapshot["id"], snapshot["scope_key"], snapshot["permission_fingerprint"],
                snapshot["provider"], snapshot["server_name"], snapshot["database_name"],
                snapshot.get("database_id"), snapshot["catalog_stamp"],
                json.dumps(snapshot["capabilities"], separators=(",", ":")),
                json.dumps(snapshot.get("warnings", []), separators=(",", ":")),
                len(snapshot["objects"]), len(snapshot["columns"]),
                len(snapshot["relationships"]), snapshot["created_at"],
            ),
        )
        dependencies = [
            {
                **item,
                "source_column_id": item.get("source_column_id"),
                "target_column_id": item.get("target_column_id"),
            }
            for item in snapshot["dependencies"]
        ]
        conn.executemany(
            """INSERT INTO explorer_objects
               (id, snapshot_id, native_id, kind, database_name, schema_name,
                name, qualified_name, description, created_at, modified_at,
                row_count, data_size_bytes, index_size_bytes, partition_count,
                metadata_json, content_hash)
               VALUES (:id, :snapshot_id, :native_id, :kind, :database_name,
                :schema_name, :name, :qualified_name, :description, :created_at,
                :modified_at, :row_count, :data_size_bytes, :index_size_bytes,
                :partition_count, :metadata_json, :content_hash)""",
            snapshot["objects"],
        )
        normalized_constraints, normalized_indexes = _normalized_constraints_and_indexes(snapshot["objects"])
        _insert_constraints_and_indexes(conn, normalized_constraints, normalized_indexes)
        _insert_module_references(conn, snapshot["objects"])
        conn.executemany(
            """INSERT INTO explorer_columns
               (id, snapshot_id, object_id, native_id, name, ordinal, data_type,
                max_length, precision, scale, nullable, default_value,
                identity_flag, computed_flag, computed_definition,
                primary_key_flag, foreign_key_flag, unique_flag, sensitive_flag,
                sensitivity_label, description, metadata_json, content_hash)
               VALUES (:id, :snapshot_id, :object_id, :native_id, :name, :ordinal,
                :data_type, :max_length, :precision, :scale, :nullable,
                :default_value, :identity_flag, :computed_flag,
                :computed_definition, :primary_key_flag, :foreign_key_flag,
                :unique_flag, :sensitive_flag, :sensitivity_label, :description,
                :metadata_json, :content_hash)""",
            snapshot["columns"],
        )
        conn.executemany(
            """INSERT INTO explorer_relationships
               (id, snapshot_id, native_id, name, source_id, target_id,
                source_name, target_name, mappings_json, cardinality,
                delete_action, update_action, derived_flag, evidence, content_hash)
               VALUES (:id, :snapshot_id, :native_id, :name, :source_id,
                :target_id, :source_name, :target_name, :mappings_json,
                :cardinality, :delete_action, :update_action, :derived_flag,
                :evidence, :content_hash)""",
            snapshot["relationships"],
        )
        conn.executemany(
            """INSERT INTO explorer_dependencies
                (id, snapshot_id, source_id, target_id, source_name, target_name,
                 kind, ambiguous_flag, content_hash, source_column_id, target_column_id)
                VALUES (:id, :snapshot_id, :source_id, :target_id, :source_name,
                 :target_name, :kind, :ambiguous_flag, :content_hash,
                 :source_column_id, :target_column_id)""",
            dependencies,
        )
        conn.executemany(
            """INSERT INTO explorer_search_items
               (item_id, snapshot_id, kind, name, qualified_name, database_name,
                schema_name, parent_id, parent_name, data_type, description,
                search_text, flags_json)
               VALUES (:item_id, :snapshot_id, :kind, :name, :qualified_name,
                :database_name, :schema_name, :parent_id, :parent_name,
                :data_type, :description, :search_text, :flags_json)""",
            snapshot["search_items"],
        )
        try:
            conn.executemany(
                """INSERT INTO explorer_search_fts
                   (item_id, snapshot_id, name, qualified_name, search_text)
                   VALUES (:item_id, :snapshot_id, :name, :qualified_name, :search_text)""",
                snapshot["search_items"],
            )
        except sqlite3.OperationalError:
            pass
        conn.execute(
            "UPDATE explorer_snapshots SET status = 'completed' WHERE id = ?",
            (snapshot["id"],),
        )


def record_changes(snapshot: dict[str, Any], previous: Optional[dict[str, Any]]) -> None:
    if previous is None:
        return
    previous_id = previous["id"]
    with _conn() as conn:
        old_rows = conn.execute(
            "SELECT id, kind, qualified_name, content_hash FROM explorer_objects WHERE snapshot_id = ?",
            (previous_id,),
        ).fetchall()
        old = {r["id"]: dict(r) for r in old_rows}
        current = {o["id"]: o for o in snapshot["objects"]}
        changes: list[tuple[Any, ...]] = []
        now = _now()
        for object_id, item in current.items():
            prior = old.get(object_id)
            kind = "added" if prior is None else (
                "modified" if prior["content_hash"] != item["content_hash"] else ""
            )
            if kind:
                changes.append((str(uuid.uuid4()), snapshot["scope_key"], snapshot["permission_fingerprint"], snapshot["id"], previous_id,
                                object_id, kind, item["kind"], item["qualified_name"], "{}", now))
        for object_id, item in old.items():
            if object_id not in current:
                changes.append((str(uuid.uuid4()), snapshot["scope_key"], snapshot["permission_fingerprint"], snapshot["id"], previous_id,
                                object_id, "removed", item["kind"], item["qualified_name"], "{}", now))
        conn.executemany(
            """INSERT INTO explorer_changes
               (id, scope_key, permission_fingerprint, snapshot_id, previous_snapshot_id, object_id,
                change_kind, object_kind, qualified_name, detail_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            changes,
        )


def prune_snapshots(scope_key: str) -> None:
    settings = get_settings()
    cutoff = (datetime.now(timezone.utc) - timedelta(
        days=settings.schema_explorer_snapshot_retention_days
    )).isoformat()
    with _conn() as conn:
        rows = conn.execute(
            """SELECT id, created_at FROM explorer_snapshots WHERE scope_key = ?
               ORDER BY created_at DESC""", (scope_key,)
        ).fetchall()
        remove = [r["id"] for i, r in enumerate(rows)
                  if i >= settings.schema_explorer_snapshot_retention or r["created_at"] < cutoff]
        conn.executemany("DELETE FROM explorer_snapshots WHERE id = ?", [(i,) for i in remove])
        try:
            conn.executemany("DELETE FROM explorer_search_fts WHERE snapshot_id = ?", [(i,) for i in remove])
        except sqlite3.OperationalError:
            pass


def create_job(kind: str, workspace_id: str, session_id: str, scope_key: str = "") -> dict[str, Any]:
    job_id = str(uuid.uuid4())
    now = _now()
    with _conn() as conn:
        conn.execute(
            """INSERT INTO explorer_jobs
               (id, kind, workspace_id, session_id, scope_key, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)""",
            (job_id, kind, workspace_id, hashlib.sha256(session_id.encode("utf-8")).hexdigest(), scope_key, now, now),
        )
    return get_job(job_id, workspace_id)  # type: ignore[return-value]


def active_job(kind: str, workspace_id: str, scope_key: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            """SELECT * FROM explorer_jobs WHERE kind = ? AND workspace_id = ? AND scope_key = ?
               AND status IN ('queued', 'running') ORDER BY created_at DESC LIMIT 1""",
            (kind, workspace_id, scope_key),
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    result["result"] = _loads(result.pop("result_json"), None)
    result["error"] = _loads(result.pop("error_json"), None)
    return result


def update_job(job_id: str, **values: Any) -> None:
    allowed = {"scope_key", "status", "progress", "cancel_requested", "message", "result_json", "error_json"}
    fields = {key: value for key, value in values.items() if key in allowed}
    if not fields:
        return
    fields["updated_at"] = _now()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    with _conn() as conn:
        conn.execute(
            f"UPDATE explorer_jobs SET {assignments} WHERE id = ?",  # noqa: S608 - fixed allow-list above
            (*fields.values(), job_id),
        )


def get_job(job_id: str, workspace_id: Optional[str] = None) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM explorer_jobs WHERE id = ?"
    params: tuple[Any, ...] = (job_id,)
    if workspace_id is not None:
        query += " AND workspace_id = ?"
        params += (workspace_id,)
    with _conn() as conn:
        row = conn.execute(query, params).fetchone()
    if not row:
        return None
    result = dict(row)
    result["result"] = _loads(result.pop("result_json"), None)
    result["error"] = _loads(result.pop("error_json"), None)
    result["kind"] = result["kind"]
    return result


def cancel_job(job_id: str, workspace_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            """UPDATE explorer_jobs SET cancel_requested = 1,
               status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END,
               updated_at = ? WHERE id = ? AND workspace_id = ?
               AND status IN ('queued', 'running')""",
            (_now(), job_id, workspace_id),
        )
    return cur.rowcount > 0


def cancel_job_by_id(job_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            """UPDATE explorer_jobs SET cancel_requested = 1,
               status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END,
               updated_at = ? WHERE id = ?
               AND status IN ('queued', 'running')""",
            (_now(), job_id),
        )
    return cur.rowcount > 0


def search_items(snapshot_id: str, query: str, kinds: list[str], schemas: list[str],
                 mode: str, offset: int, limit: int) -> tuple[list[dict[str, Any]], int]:
    clauses = ["snapshot_id = ?"]
    params: list[Any] = [snapshot_id]
    if kinds:
        clauses.append(f"kind IN ({','.join('?' for _ in kinds)})")
        params.extend(kinds)
    if schemas:
        clauses.append(f"schema_name IN ({','.join('?' for _ in schemas)})")
        params.extend(schemas)
    q = query.strip().lower()
    if q:
        if mode == "exact":
            clauses.append("name = ? COLLATE NOCASE")
            params.append(q)
        elif mode == "prefix":
            clauses.append("name LIKE ? ESCAPE '\\' COLLATE NOCASE")
            params.append(_like(q) + "%")
        else:
            # Contains search must remain complete for compound SQL identifiers such as
            # UserDetailId. FTS token-prefix results alone can omit these infix matches.
            clauses.append("lower(search_text) LIKE ? ESCAPE '\\'")
            params.append("%" + _like(q) + "%")
    where = " AND ".join(clauses)
    rank_sql = ""
    rank_params: list[Any] = []
    if q:
        rank_sql = """CASE
            WHEN lower(name) = ? THEN 0
            WHEN lower(name) LIKE ? ESCAPE '\\' THEN 1
            WHEN lower(qualified_name) LIKE ? ESCAPE '\\' THEN 2
            ELSE 3 END,"""
        rank_params = [q, _like(q) + "%", "%" + _like(q) + "%"]
    with _conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM explorer_search_items WHERE {where}", params).fetchone()[0]
        rows = conn.execute(
            f"""SELECT * FROM explorer_search_items WHERE {where}
                ORDER BY {rank_sql}
                         CASE kind WHEN 'table' THEN 0 WHEN 'view' THEN 1 WHEN 'column' THEN 2 ELSE 3 END,
                         name COLLATE NOCASE LIMIT ? OFFSET ?""",
            (*params, *rank_params, limit, offset),
        ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["flags"] = _loads(item.pop("flags_json"), [])
        items.append(item)
    return items, total


def _search_items_fts(snapshot_id: str, query: str, kinds: list[str], schemas: list[str],
                      offset: int, limit: int) -> Optional[tuple[list[dict[str, Any]], int]]:
    """Search token prefixes through FTS5, or signal that indexed LIKE should be used."""
    tokens = [token for token in re.findall(r"\w+", query, flags=re.UNICODE) if token]
    if not tokens:
        return None
    match_query = " AND ".join(f'"{token.replace(chr(34), chr(34) * 2)}"*' for token in tokens)
    clauses = ["s.snapshot_id = ?", "explorer_search_fts MATCH ?"]
    params: list[Any] = [snapshot_id, match_query]
    if kinds:
        clauses.append(f"s.kind IN ({','.join('?' for _ in kinds)})")
        params.extend(kinds)
    if schemas:
        clauses.append(f"s.schema_name IN ({','.join('?' for _ in schemas)})")
        params.extend(schemas)
    where = " AND ".join(clauses)
    join = """FROM explorer_search_fts
              JOIN explorer_search_items AS s
                ON s.snapshot_id = explorer_search_fts.snapshot_id
               AND s.item_id = explorer_search_fts.item_id"""
    try:
        with _conn() as conn:
            total = conn.execute(f"SELECT COUNT(*) {join} WHERE {where}", params).fetchone()[0]
            rows = conn.execute(
                f"""SELECT s.* {join} WHERE {where}
                    ORDER BY bm25(explorer_search_fts),
                             CASE s.kind WHEN 'table' THEN 0 WHEN 'view' THEN 1 WHEN 'column' THEN 2 ELSE 3 END,
                             s.name COLLATE NOCASE LIMIT ? OFFSET ?""",
                (*params, limit, offset),
            ).fetchall()
    except sqlite3.OperationalError:
        return None
    items = []
    for row in rows:
        item = dict(row)
        item["flags"] = _loads(item.pop("flags_json"), [])
        items.append(item)
    return items, total


def search_item(snapshot_id: str, item_id: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM explorer_search_items WHERE snapshot_id = ? AND item_id = ? LIMIT 1",
            (snapshot_id, item_id),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["flags"] = _loads(item.pop("flags_json"), [])
    return item


def visible_item_ids(snapshot_id: str) -> set[str]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT item_id FROM explorer_search_items WHERE snapshot_id = ?",
            (snapshot_id,),
        ).fetchall()
    return {str(row[0]) for row in rows}


def fuzzy_candidates(snapshot_id: str, kinds: list[str], schemas: list[str], limit: int = 1000) -> list[dict[str, Any]]:
    clauses = ["snapshot_id = ?"]
    params: list[Any] = [snapshot_id]
    if kinds:
        clauses.append(f"kind IN ({','.join('?' for _ in kinds)})")
        params.extend(kinds)
    if schemas:
        clauses.append(f"schema_name IN ({','.join('?' for _ in schemas)})")
        params.extend(schemas)
    with _conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM explorer_search_items WHERE {' AND '.join(clauses)} LIMIT ?",
            (*params, limit),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["flags"] = _loads(item.pop("flags_json"), [])
        result.append(item)
    return result


def _like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def object_row(snapshot_id: str, object_id: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM explorer_objects WHERE snapshot_id = ? AND id = ?",
            (snapshot_id, object_id),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["metadata"] = _loads(item.pop("metadata_json"), {})
    return item


def column_row(snapshot_id: str, column_id: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM explorer_columns WHERE snapshot_id = ? AND id = ?",
            (snapshot_id, column_id),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["metadata"] = _loads(item.pop("metadata_json"), {})
    return item


def object_columns(snapshot_id: str, object_id: str) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """SELECT * FROM explorer_columns WHERE snapshot_id = ? AND object_id = ?
               ORDER BY ordinal""", (snapshot_id, object_id)
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["metadata"] = _loads(item.pop("metadata_json"), {})
        result.append(item)
    return result


def object_constraints(snapshot_id: str, object_id: str) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """SELECT * FROM explorer_constraints WHERE snapshot_id = ? AND object_id = ?
               ORDER BY kind, name""",
            (snapshot_id, object_id),
        ).fetchall()
    return [{
        "id": row["id"], "name": row["name"], "kind": row["kind"],
        "columns": _loads(row["columns_json"], []), "definition": row["definition"],
        "trusted": None if row["trusted"] is None else bool(row["trusted"]),
        "disabled": None if row["disabled"] is None else bool(row["disabled"]),
    } for row in rows]


def object_indexes(snapshot_id: str, object_id: str) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """SELECT * FROM explorer_indexes WHERE snapshot_id = ? AND object_id = ?
               ORDER BY name""",
            (snapshot_id, object_id),
        ).fetchall()
    return [{
        "id": row["id"], "name": row["name"], "type": row["type"],
        "unique": bool(row["unique_flag"]), "primary_key": bool(row["primary_key_flag"]),
        "unique_constraint": bool(row["unique_constraint_flag"]),
        "disabled": bool(row["disabled_flag"]), "filter_definition": row["filter_definition"],
        "columns": _loads(row["columns_json"], []),
        "included_columns": _loads(row["included_columns_json"], []),
        "usage": _loads(row["usage_json"], None),
    } for row in rows]


def relationships_for(snapshot_id: str, object_ids: list[str]) -> list[dict[str, Any]]:
    if not object_ids:
        return []
    marks = ",".join("?" for _ in object_ids)
    with _conn() as conn:
        rows = conn.execute(
            f"""SELECT * FROM explorer_relationships WHERE snapshot_id = ?
                AND (source_id IN ({marks}) OR target_id IN ({marks})) ORDER BY id""",
            (snapshot_id, *object_ids, *object_ids),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["column_mappings"] = _loads(item.pop("mappings_json"), [])
        result.append(item)
    return result


def relationship_row(snapshot_id: str, relationship_id: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM explorer_relationships WHERE snapshot_id = ? AND id = ?",
            (snapshot_id, relationship_id),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["column_mappings"] = _loads(item.pop("mappings_json"), [])
    return item


def dependencies_for(snapshot_id: str, object_ids: list[str]) -> list[dict[str, Any]]:
    if not object_ids:
        return []
    marks = ",".join("?" for _ in object_ids)
    with _conn() as conn:
        rows = conn.execute(
            f"""SELECT * FROM explorer_dependencies WHERE snapshot_id = ?
                AND (source_id IN ({marks}) OR target_id IN ({marks})) ORDER BY id""",
            (snapshot_id, *object_ids, *object_ids),
        ).fetchall()
    return [dict(row) for row in rows]


def objects_by_ids(snapshot_id: str, ids: list[str]) -> list[dict[str, Any]]:
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    with _conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM explorer_objects WHERE snapshot_id = ? AND id IN ({marks})",
            (snapshot_id, *ids),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["metadata"] = _loads(item.pop("metadata_json"), {})
        result.append(item)
    return result


def objects_in_schema(snapshot_id: str, schema_name: str) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """SELECT * FROM explorer_objects WHERE snapshot_id = ? AND schema_name = ?
               ORDER BY kind, name COLLATE NOCASE""", (snapshot_id, schema_name)
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["metadata"] = _loads(item.pop("metadata_json"), {})
        result.append(item)
    return result


def all_objects(snapshot_id: str) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM explorer_objects WHERE snapshot_id = ? ORDER BY schema_name, name",
            (snapshot_id,),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["metadata"] = _loads(item.pop("metadata_json"), {})
        result.append(item)
    return result


def all_columns(snapshot_id: str) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM explorer_columns WHERE snapshot_id = ? ORDER BY object_id, ordinal",
            (snapshot_id,),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["metadata"] = _loads(item.pop("metadata_json"), {})
        result.append(item)
    return result


def module_reference_candidates(
    snapshot_id: str,
    tokens: list[str],
    limit: int = 50,
) -> list[dict[str, Any]]:
    wanted = {value.casefold() for value in tokens if value.strip()}
    if not wanted:
        return []
    with _conn() as conn:
        rows = conn.execute(
            """SELECT r.*, o.kind, o.schema_name, o.name, o.qualified_name
               FROM explorer_module_references r
               JOIN explorer_objects o
                 ON o.snapshot_id = r.snapshot_id AND o.id = r.object_id
               WHERE r.snapshot_id = ?""",
            (snapshot_id,),
        ).fetchall()
    scored: list[tuple[int, dict[str, Any]]] = []
    for row in rows:
        item = dict(row)
        indexed = set(_loads(item.pop("tokens_json"), []))
        matches = sorted(wanted.intersection(indexed))
        if not matches:
            continue
        item["matched_tokens"] = matches
        item["dynamic_sql"] = bool(item["dynamic_sql"])
        item["unavailable"] = bool(item["unavailable"])
        scored.append((len(matches), item))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1]["qualified_name"]).casefold()))
    return [item for _, item in scored[:max(1, min(limit, 200))]]


def get_module_analysis(
    snapshot_id: str,
    object_id: str,
    definition_hash: str,
) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            """SELECT analysis_json FROM explorer_module_analysis
               WHERE snapshot_id = ? AND object_id = ? AND definition_hash = ?""",
            (snapshot_id, object_id, definition_hash),
        ).fetchone()
    if row is None:
        return None
    return _loads(row["analysis_json"], {})


def save_module_analysis(
    snapshot_id: str,
    object_id: str,
    definition_hash: str,
    analysis: dict[str, Any],
) -> None:
    with _conn() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO explorer_module_analysis(
                   snapshot_id, object_id, definition_hash, analysis_json,
                   created_at
               ) VALUES (?, ?, ?, ?, ?)""",
            (
                snapshot_id,
                object_id,
                definition_hash,
                json.dumps(analysis, ensure_ascii=False, separators=(",", ":")),
                _now(),
            ),
        )


def all_relationships(snapshot_id: str) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM explorer_relationships WHERE snapshot_id = ? ORDER BY name",
            (snapshot_id,),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["column_mappings"] = _loads(item.pop("mappings_json"), [])
        result.append(item)
    return result


def snapshot_history(scope_key: str, permission_fingerprint: str, limit: int = 50) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """SELECT id, database_name, catalog_stamp, object_count, column_count,
                      relationship_count, created_at
               FROM explorer_snapshots WHERE scope_key = ? AND permission_fingerprint = ?
                 AND status = 'completed'
               ORDER BY created_at DESC LIMIT ?""", (scope_key, permission_fingerprint, limit)
        ).fetchall()
    return [dict(row) for row in rows]


def changes(scope_key: str, permission_fingerprint: str, limit: int = 200) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """SELECT * FROM explorer_changes WHERE scope_key = ? AND permission_fingerprint = ?
               ORDER BY created_at DESC LIMIT ?""",
            (scope_key, permission_fingerprint, limit),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["detail"] = _loads(item.pop("detail_json"), {})
        result.append(item)
    return result


def create_layout(workspace_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    layout_id = str(uuid.uuid4())
    now = _now()
    with _conn() as conn:
        conn.execute(
            """INSERT INTO explorer_layouts
               (id, workspace_id, name, database_scope, root_id, state_json, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (layout_id, workspace_id, payload["name"], payload["database_scope"],
             payload.get("root_id"), json.dumps(payload["state"], separators=(",", ":")), now, now),
        )
    return get_layout(layout_id, workspace_id)  # type: ignore[return-value]


def get_layout(layout_id: str, workspace_id: Optional[str] = None) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM explorer_layouts WHERE id = ?"
    params: tuple[Any, ...] = (layout_id,)
    if workspace_id:
        query += " AND workspace_id = ?"
        params += (workspace_id,)
    with _conn() as conn:
        row = conn.execute(query, params).fetchone()
    return _layout(row) if row else None


def list_layouts(workspace_id: str, database_scope: str) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """SELECT * FROM explorer_layouts WHERE workspace_id = ? AND database_scope = ?
               ORDER BY updated_at DESC""", (workspace_id, database_scope)
        ).fetchall()
    return [_layout(row) for row in rows]


def update_layout(layout_id: str, workspace_id: str, payload: dict[str, Any]) -> Optional[dict[str, Any]]:
    existing = get_layout(layout_id, workspace_id)
    if not existing:
        return None
    name = payload.get("name") or existing["name"]
    state = payload.get("state") if payload.get("state") is not None else existing["state"]
    with _conn() as conn:
        conn.execute(
            """UPDATE explorer_layouts SET name = ?, state_json = ?, version = version + 1,
               updated_at = ? WHERE id = ? AND workspace_id = ?""",
            (name, json.dumps(state, separators=(",", ":")), _now(), layout_id, workspace_id),
        )
    return get_layout(layout_id, workspace_id)


def delete_layout(layout_id: str, workspace_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute("DELETE FROM explorer_layouts WHERE id = ? AND workspace_id = ?", (layout_id, workspace_id))
    return cur.rowcount > 0


def share_layout(layout_id: str, workspace_id: str) -> Optional[dict[str, Any]]:
    if not get_layout(layout_id, workspace_id):
        return None
    token = uuid.uuid4().hex + uuid.uuid4().hex
    with _conn() as conn:
        conn.execute("UPDATE explorer_layouts SET share_token = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
                     (token, _now(), layout_id, workspace_id))
    return get_layout(layout_id, workspace_id)


def revoke_layout(layout_id: str, workspace_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute("UPDATE explorer_layouts SET share_token = NULL, updated_at = ? WHERE id = ? AND workspace_id = ?",
                           (_now(), layout_id, workspace_id))
    return cur.rowcount > 0


def shared_layout(token: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM explorer_layouts WHERE share_token = ?", (token,)).fetchone()
    if not row:
        return None
    item = _layout(row)
    item["workspace_id"] = ""
    return item


def _layout(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["state"] = _loads(item.pop("state_json"), {})
    item.pop("workspace_id", None)
    return item


def upsert_artifact(workspace_id: str, database_scope: str, payload: dict[str, Any]) -> dict[str, Any]:
    target_id = payload.get("target_id")
    kind = payload["kind"]
    with _conn() as conn:
        row = conn.execute(
            """SELECT id FROM explorer_artifacts WHERE workspace_id = ? AND database_scope = ?
               AND kind = ? AND COALESCE(target_id, '') = COALESCE(?, '')
               AND COALESCE(name, '') = COALESCE(?, '') LIMIT 1""",
            (workspace_id, database_scope, kind, target_id, payload.get("name")),
        ).fetchone()
        artifact_id = row["id"] if row else str(uuid.uuid4())
        now = _now()
        if row:
            conn.execute(
                "UPDATE explorer_artifacts SET value_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(payload.get("value", {}), separators=(",", ":")), now, artifact_id),
            )
        else:
            conn.execute(
                """INSERT INTO explorer_artifacts
                   (id, workspace_id, database_scope, kind, target_id, name, value_json, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (artifact_id, workspace_id, database_scope, kind, target_id, payload.get("name"),
                 json.dumps(payload.get("value", {}), separators=(",", ":")), now, now),
            )
    return get_artifact(artifact_id, workspace_id)  # type: ignore[return-value]


def get_artifact(artifact_id: str, workspace_id: str) -> Optional[dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM explorer_artifacts WHERE id = ? AND workspace_id = ?", (artifact_id, workspace_id)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["value"] = _loads(item.pop("value_json"), {})
    item.pop("workspace_id", None)
    return item


def list_artifacts(workspace_id: str, database_scope: str, kind: Optional[str] = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM explorer_artifacts WHERE workspace_id = ? AND database_scope = ?"
    params: tuple[Any, ...] = (workspace_id, database_scope)
    if kind:
        query += " AND kind = ?"
        params += (kind,)
    query += " ORDER BY updated_at DESC LIMIT 250"
    with _conn() as conn:
        rows = conn.execute(query, params).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["value"] = _loads(item.pop("value_json"), {})
        item.pop("workspace_id", None)
        result.append(item)
    return result


def delete_artifact(artifact_id: str, workspace_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute("DELETE FROM explorer_artifacts WHERE id = ? AND workspace_id = ?", (artifact_id, workspace_id))
    return cur.rowcount > 0


def audit(workspace_id: str, session_hash: str, correlation_id: str, action: str,
          outcome: str, target_id: Optional[str] = None, duration_ms: Optional[float] = None,
          detail: Optional[dict[str, Any]] = None) -> None:
    safe_detail = {key: value for key, value in (detail or {}).items()
                   if key not in {"sql", "samples", "password", "connection_string"}}
    with _conn() as conn:
        conn.execute(
            """INSERT INTO explorer_audit_events
               (id, workspace_id, session_hash, correlation_id, action, target_id,
                outcome, duration_ms, detail_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (str(uuid.uuid4()), workspace_id, session_hash, correlation_id, action,
             target_id, outcome, duration_ms, json.dumps(safe_detail, separators=(",", ":")), _now()),
        )
