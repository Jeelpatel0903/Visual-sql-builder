"""Encrypted, principal-scoped persistence for Stored Procedure Profiler."""
from __future__ import annotations

import base64
import json
import sqlite3
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from config import get_settings
from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import transaction

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiler_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiler_runs (
    id TEXT PRIMARY KEY,
    principal_key TEXT NOT NULL,
    principal_display TEXT NOT NULL,
    server_name TEXT NOT NULL,
    database_name TEXT NOT NULL,
    environment TEXT NOT NULL,
    object_name TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    definition_hash TEXT NOT NULL,
    source_encrypted TEXT NOT NULL,
    parameters_encrypted TEXT NOT NULL,
    parameter_fingerprint TEXT NOT NULL,
    execution_mode TEXT NOT NULL,
    requested_tier TEXT NOT NULL,
    capture_tier TEXT NOT NULL,
    status TEXT NOT NULL,
    partial INTEGER NOT NULL DEFAULT 0,
    progress REAL NOT NULL DEFAULT 0,
    phase TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    error_code TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    updated_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    total_elapsed_ms REAL,
    cpu_ms REAL,
    wait_ms REAL,
    logical_reads REAL,
    physical_reads REAL,
    writes REAL,
    memory_bytes REAL,
    rows_returned REAL,
    rows_affected REAL,
    statement_count INTEGER NOT NULL DEFAULT 0,
    warning_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    most_expensive_operation TEXT,
    server_execution_ms REAL NOT NULL DEFAULT 0,
    client_drain_ms REAL NOT NULL DEFAULT 0,
    transaction_outcome TEXT NOT NULL DEFAULT 'not_started',
    unattributed_ms REAL NOT NULL DEFAULT 0,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    overhead_json TEXT NOT NULL DEFAULT '{}',
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    notes_encrypted TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS ix_profiler_runs_principal_created
    ON profiler_runs(principal_key, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_profiler_runs_scope
    ON profiler_runs(principal_key, server_name, database_name, object_name, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_profiler_runs_status
    ON profiler_runs(status, updated_at);

CREATE TABLE IF NOT EXISTS profiler_operations (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES profiler_runs(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    parent_id TEXT,
    statement_id TEXT,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    sql_encrypted TEXT NOT NULL DEFAULT '',
    start_line INTEGER,
    start_column INTEGER,
    end_line INTEGER,
    end_column INTEGER,
    start_offset INTEGER,
    source_length INTEGER,
    start_offset_ms REAL NOT NULL DEFAULT 0,
    duration_ms REAL NOT NULL DEFAULT 0,
    exclusive_ms REAL NOT NULL DEFAULT 0,
    percent_total REAL NOT NULL DEFAULT 0,
    execution_count INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'completed',
    metrics_json TEXT NOT NULL DEFAULT '{}',
    warning TEXT,
    error_encrypted TEXT NOT NULL DEFAULT '',
    plan_id TEXT,
    UNIQUE(run_id, sequence)
);
CREATE INDEX IF NOT EXISTS ix_profiler_operations_run_sequence
    ON profiler_operations(run_id, sequence);
CREATE INDEX IF NOT EXISTS ix_profiler_operations_run_duration
    ON profiler_operations(run_id, duration_ms DESC);
CREATE INDEX IF NOT EXISTS ix_profiler_operations_statement
    ON profiler_operations(run_id, statement_id);

CREATE TABLE IF NOT EXISTS profiler_run_events (
    run_id TEXT NOT NULL REFERENCES profiler_runs(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(run_id, sequence)
);

CREATE TABLE IF NOT EXISTS profiler_plans (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES profiler_runs(id) ON DELETE CASCADE,
    statement_id TEXT,
    estimated INTEGER NOT NULL DEFAULT 0,
    oversized INTEGER NOT NULL DEFAULT 0,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    statement_text_encrypted TEXT NOT NULL DEFAULT '',
    metadata_encrypted TEXT NOT NULL DEFAULT '',
    xml_encrypted TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_profiler_plans_run ON profiler_plans(run_id);

CREATE TABLE IF NOT EXISTS profiler_plan_operators (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES profiler_plans(id) ON DELETE CASCADE,
    parent_id TEXT,
    node_id INTEGER NOT NULL,
    physical_op TEXT NOT NULL,
    logical_op TEXT NOT NULL,
    object_name_encrypted TEXT NOT NULL DEFAULT '',
    estimated_rows REAL,
    actual_rows REAL,
    actual_executions REAL,
    estimated_cost REAL,
    elapsed_ms REAL,
    cpu_ms REAL,
    logical_reads REAL,
    physical_reads REAL,
    writes REAL,
    warning TEXT
);
CREATE INDEX IF NOT EXISTS ix_profiler_plan_operators_plan
    ON profiler_plan_operators(plan_id, node_id);

CREATE TABLE IF NOT EXISTS profiler_findings (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES profiler_runs(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    explanation TEXT NOT NULL,
    recommendation TEXT NOT NULL,
    risk TEXT NOT NULL,
    statement_id TEXT,
    operation_id TEXT,
    evidence_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_profiler_findings_run
    ON profiler_findings(run_id, severity, code);

CREATE TABLE IF NOT EXISTS profiler_labels (
    run_id TEXT NOT NULL REFERENCES profiler_runs(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    PRIMARY KEY(run_id, label)
);

CREATE TABLE IF NOT EXISTS profiler_settings (
    principal_key TEXT PRIMARY KEY,
    settings_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiler_role_assignments (
    principal_key TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('profiler_user','profiler_operator','profiler_admin')),
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiler_approvals (
    token_hash TEXT PRIMARY KEY,
    preflight_id TEXT NOT NULL,
    principal_key TEXT NOT NULL,
    session_hash TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_profiler_approvals_expiry
    ON profiler_approvals(expires_at, used_at);

CREATE TABLE IF NOT EXISTS profiler_audit (
    id TEXT PRIMARY KEY,
    principal_key TEXT NOT NULL,
    principal_display TEXT NOT NULL,
    server_name TEXT NOT NULL,
    database_name TEXT NOT NULL,
    environment TEXT NOT NULL,
    run_id TEXT,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT NOT NULL DEFAULT '',
    correlation_id TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_profiler_audit_principal_time
    ON profiler_audit(principal_key, occurred_at DESC);

CREATE TABLE IF NOT EXISTS profiler_capture_resources (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES profiler_runs(id) ON DELETE CASCADE,
    session_id_encrypted TEXT NOT NULL,
    server_name TEXT NOT NULL,
    database_name TEXT NOT NULL,
    resource_name TEXT NOT NULL,
    resource_scope TEXT NOT NULL CHECK(resource_scope IN ('SERVER','DATABASE')),
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    cleaned_at TEXT,
    UNIQUE(resource_scope, server_name, database_name, resource_name)
);
CREATE INDEX IF NOT EXISTS ix_profiler_capture_resources_status
    ON profiler_capture_resources(status, created_at);
"""


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now() -> str:
    return _now_dt().isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _pack_text(value: str) -> str:
    if not value:
        return ""
    compressed = zlib.compress(value.encode("utf-8"), level=6)
    return encrypt_secret(base64.b64encode(compressed).decode("ascii"))


def _unpack_text(value: str) -> str:
    if not value:
        return ""
    packed = base64.b64decode(decrypt_secret(value).encode("ascii"), validate=True)
    return zlib.decompress(packed).decode("utf-8")


def _pack_json(value: Any) -> str:
    return _pack_text(_json(value))


def _unpack_json(value: str, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(_unpack_text(value))
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError, zlib.error):
        return fallback


def init_db() -> None:
    with transaction() as connection:
        connection.executescript(_SCHEMA)
        run_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(profiler_runs)").fetchall()
        }
        if "server_execution_ms" not in run_columns:
            connection.execute(
                "ALTER TABLE profiler_runs ADD COLUMN server_execution_ms REAL NOT NULL DEFAULT 0"
            )
        if "transaction_outcome" not in run_columns:
            connection.execute(
                """ALTER TABLE profiler_runs
                   ADD COLUMN transaction_outcome TEXT NOT NULL DEFAULT 'not_started'"""
            )
        plan_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(profiler_plans)").fetchall()
        }
        if "metadata_encrypted" not in plan_columns:
            connection.execute(
                """ALTER TABLE profiler_plans
                   ADD COLUMN metadata_encrypted TEXT NOT NULL DEFAULT ''"""
            )
        connection.execute(
            """INSERT OR IGNORE INTO profiler_schema_migrations(name, applied_at)
               VALUES ('sp_profiler_001', ?)""",
            (_now(),),
        )


def recover_interrupted() -> int:
    now = _now()
    with transaction() as connection:
        cursor = connection.execute(
            """UPDATE profiler_runs
               SET status = 'interrupted', partial = 1, progress = 1,
                   phase = 'interrupted',
                   message = 'The backend restarted before this run finished.',
                   error_code = 'PROFILER_INTERRUPTED',
                   completed_at = COALESCE(completed_at, ?), updated_at = ?
               WHERE status IN ('queued','preparing','running','cancelling')""",
            (now, now),
        )
        return cursor.rowcount


def cleanup() -> int:
    settings = get_settings()
    cutoff = (_now_dt() - timedelta(days=settings.sp_profiler_history_retention_days)).isoformat()
    now = _now()
    removed = 0
    with transaction() as connection:
        cursor = connection.execute(
            "DELETE FROM profiler_runs WHERE expires_at < ? OR created_at < ?",
            (now, cutoff),
        )
        removed += cursor.rowcount
        principals = connection.execute(
            "SELECT DISTINCT principal_key FROM profiler_runs"
        ).fetchall()
        saved_settings = {
            row["principal_key"]: _parse_json(row["settings_json"], {})
            for row in connection.execute(
                "SELECT principal_key, settings_json FROM profiler_settings"
            ).fetchall()
        }
        for row in principals:
            principal_settings = saved_settings.get(row["principal_key"], {})
            history_limit = min(
                settings.sp_profiler_history_max_runs,
                max(
                    1,
                    int(
                        principal_settings.get(
                            "max_history_runs",
                            settings.sp_profiler_history_max_runs,
                        )
                    ),
                ),
            )
            extra = connection.execute(
                """SELECT id FROM profiler_runs
                   WHERE principal_key = ?
                   ORDER BY created_at DESC
                   LIMIT -1 OFFSET ?""",
                (row["principal_key"], history_limit),
            ).fetchall()
            if extra:
                placeholders = ",".join("?" for _ in extra)
                cursor = connection.execute(
                    f"DELETE FROM profiler_runs WHERE id IN ({placeholders})",
                    tuple(item["id"] for item in extra),
                )
                removed += cursor.rowcount
        connection.execute(
            "DELETE FROM profiler_approvals WHERE expires_at < ? OR used_at IS NOT NULL",
            (now,),
        )
    return removed


def save_settings(principal_key: str, settings: dict[str, Any]) -> None:
    with transaction() as connection:
        connection.execute(
            """INSERT INTO profiler_settings(principal_key, settings_json, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(principal_key) DO UPDATE SET
                 settings_json = excluded.settings_json,
                 updated_at = excluded.updated_at""",
            (principal_key, _json(settings), _now()),
        )


def load_settings(principal_key: str) -> Optional[dict[str, Any]]:
    with transaction() as connection:
        row = connection.execute(
            "SELECT settings_json FROM profiler_settings WHERE principal_key = ?",
            (principal_key,),
        ).fetchone()
    if not row:
        return None
    try:
        parsed = json.loads(row["settings_json"])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def role_for(
    principal_key: str, display_name: str, database_user: str = ""
) -> str:
    admins = set(get_settings().sp_profiler_admin_principals)
    if (
        principal_key.casefold() in admins
        or display_name.casefold() in admins
        or database_user.casefold() in admins
    ):
        return "profiler_admin"
    with transaction() as connection:
        row = connection.execute(
            "SELECT role FROM profiler_role_assignments WHERE principal_key = ?",
            (principal_key,),
        ).fetchone()
    return str(row["role"]) if row else "profiler_user"


def list_roles() -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """SELECT principal_key, display_name, role, updated_at
               FROM profiler_role_assignments ORDER BY display_name"""
        ).fetchall()
    return [dict(row) for row in rows]


def assign_role(
    principal_key: str,
    display_name: str,
    role: str,
    updated_by: str,
) -> dict[str, Any]:
    now = _now()
    with transaction() as connection:
        connection.execute(
            """INSERT INTO profiler_role_assignments
               (principal_key, display_name, role, updated_by, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(principal_key) DO UPDATE SET
                 display_name = excluded.display_name,
                 role = excluded.role,
                 updated_by = excluded.updated_by,
                 updated_at = excluded.updated_at""",
            (principal_key, display_name, role, updated_by, now),
        )
    return {
        "principal_key": principal_key,
        "display_name": display_name,
        "role": role,
        "updated_at": now,
    }


def save_approval(
    *,
    token_hash: str,
    preflight_id: str,
    principal_key: str,
    session_hash: str,
    request_hash: str,
    expires_at: str,
) -> None:
    with transaction() as connection:
        connection.execute(
            """INSERT INTO profiler_approvals
               (token_hash, preflight_id, principal_key, session_hash,
                request_hash, expires_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                token_hash,
                preflight_id,
                principal_key,
                session_hash,
                request_hash,
                expires_at,
            ),
        )


def consume_approval(
    *,
    token_hash: str,
    preflight_id: str,
    principal_key: str,
    session_hash: str,
    request_hash: str,
) -> bool:
    now = _now()
    with transaction() as connection:
        cursor = connection.execute(
            """UPDATE profiler_approvals SET used_at = ?
               WHERE token_hash = ? AND preflight_id = ?
                 AND principal_key = ? AND session_hash = ?
                 AND request_hash = ? AND used_at IS NULL AND expires_at >= ?""",
            (
                now,
                token_hash,
                preflight_id,
                principal_key,
                session_hash,
                request_hash,
                now,
            ),
        )
        return cursor.rowcount == 1


def create_run(
    *,
    run: dict[str, Any],
    principal_key: str,
    principal_display: str,
    source: str,
    parameters: list[dict[str, Any]],
    parameter_fingerprint: str,
    retention_days: Optional[int] = None,
) -> dict[str, Any]:
    now = run.get("created_at") or _now()
    expires = (
        datetime.fromisoformat(now)
        + timedelta(
            days=min(
                max(1, int(retention_days or get_settings().sp_profiler_history_retention_days)),
                get_settings().sp_profiler_history_retention_days,
            )
        )
    ).isoformat()
    metrics = run.get("metrics", {})
    with transaction() as connection:
        connection.execute(
            """INSERT INTO profiler_runs (
               id, principal_key, principal_display, server_name, database_name,
               environment, object_name, source_kind, definition_hash,
               source_encrypted, parameters_encrypted, parameter_fingerprint,
               execution_mode, requested_tier, capture_tier, status, partial,
               progress, phase, message, error_code, created_at, updated_at,
               expires_at, metrics_json, overhead_json, capabilities_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                run["id"],
                principal_key,
                principal_display,
                run["server"],
                run["database"],
                run["environment"],
                run["object_name"],
                run["source_kind"],
                run["definition_hash"],
                _pack_text(source),
                _pack_json(parameters),
                parameter_fingerprint,
                run["execution_mode"],
                run["requested_tier"],
                run["capture_tier"],
                run["status"],
                int(bool(run.get("partial"))),
                float(run.get("progress", 0)),
                run.get("phase", ""),
                run.get("message", ""),
                run.get("error_code", ""),
                now,
                now,
                expires,
                _json(metrics),
                _json(run.get("overhead", {})),
                _json(run.get("capabilities", {})),
            ),
        )
    append_event(run["id"], "run.status", {"status": run["status"], "phase": run.get("phase", "")})
    stored = get_run(run["id"], principal_key)
    assert stored is not None
    return stored


_UPDATE_COLUMNS = {
    "status",
    "capture_tier",
    "partial",
    "progress",
    "phase",
    "message",
    "error_code",
    "started_at",
    "completed_at",
    "total_elapsed_ms",
    "cpu_ms",
    "wait_ms",
    "logical_reads",
    "physical_reads",
    "writes",
    "memory_bytes",
    "rows_returned",
    "rows_affected",
    "statement_count",
    "warning_count",
    "error_count",
    "most_expensive_operation",
    "server_execution_ms",
    "client_drain_ms",
    "transaction_outcome",
    "unattributed_ms",
}


def update_run(run_id: str, values: dict[str, Any]) -> None:
    safe = {key: value for key, value in values.items() if key in _UPDATE_COLUMNS}
    if not safe and not any(key in values for key in ("metrics", "overhead", "capabilities")):
        return
    assignments: list[str] = []
    params: list[Any] = []
    for key, value in safe.items():
        assignments.append(f"{key} = ?")
        params.append(int(value) if key == "partial" else value)
    for key, column in (
        ("metrics", "metrics_json"),
        ("overhead", "overhead_json"),
        ("capabilities", "capabilities_json"),
    ):
        if key in values:
            assignments.append(f"{column} = ?")
            params.append(_json(values[key]))
    assignments.append("updated_at = ?")
    params.append(_now())
    params.append(run_id)
    with transaction() as connection:
        connection.execute(
            f"UPDATE profiler_runs SET {', '.join(assignments)} WHERE id = ?",
            tuple(params),
        )


def _metric(
    value: Optional[float],
    unit: str,
    *,
    provenance: str = "measured",
    scope: str = "run",
    reason: str = "",
) -> dict[str, Any]:
    if value is None:
        return {
            "value": None,
            "unit": unit,
            "provenance": "unavailable",
            "scope": scope,
            "precision": None,
            "unavailable_reason": reason or "SQL Server did not expose this metric.",
        }
    return {
        "value": float(value),
        "unit": unit,
        "provenance": provenance,
        "scope": scope,
        "precision": 0.001 if unit == "ms" else 1,
        "unavailable_reason": None,
    }


def _parse_json(value: str, fallback: Any) -> Any:
    try:
        parsed = json.loads(value or "")
        return parsed
    except json.JSONDecodeError:
        return fallback


def _run(row: sqlite3.Row) -> dict[str, Any]:
    metrics = _parse_json(row["metrics_json"], {})
    metric_map = {
        "total_elapsed": _metric(row["total_elapsed_ms"], "ms"),
        "cpu_time": _metric(row["cpu_ms"], "ms"),
        "wait_time": _metric(row["wait_ms"], "ms", provenance="sampled"),
        "logical_reads": _metric(row["logical_reads"], "pages"),
        "physical_reads": _metric(row["physical_reads"], "pages"),
        "writes": _metric(row["writes"], "pages"),
        "memory": _metric(row["memory_bytes"], "bytes", provenance="sampled"),
        "rows_returned": _metric(row["rows_returned"], "rows"),
        "rows_affected": _metric(row["rows_affected"], "rows"),
    }
    for key, value in metrics.items():
        if key in metric_map and isinstance(value, dict):
            metric_map[key] = value
    return {
        "id": row["id"],
        "status": row["status"],
        "object_name": row["object_name"],
        "source_kind": row["source_kind"],
        "definition_hash": row["definition_hash"],
        "server": row["server_name"],
        "database": row["database_name"],
        "environment": row["environment"],
        "execution_mode": row["execution_mode"],
        "requested_tier": row["requested_tier"],
        "capture_tier": row["capture_tier"],
        "partial": bool(row["partial"]),
        "progress": float(row["progress"]),
        "phase": row["phase"],
        "message": row["message"],
        "error_code": row["error_code"],
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        **metric_map,
        "statement_count": int(row["statement_count"]),
        "warning_count": int(row["warning_count"]),
        "error_count": int(row["error_count"]),
        "most_expensive_operation": row["most_expensive_operation"],
        "server_execution_ms": float(row["server_execution_ms"]),
        "client_drain_ms": float(row["client_drain_ms"]),
        "transaction_outcome": row["transaction_outcome"],
        "unattributed_ms": float(row["unattributed_ms"]),
        "overhead": _parse_json(row["overhead_json"], {}),
        "capabilities": _parse_json(row["capabilities_json"], {}),
        "notes": _unpack_text(row["notes_encrypted"]),
        "labels": [],
    }


def get_run(run_id: str, principal_key: str) -> Optional[dict[str, Any]]:
    with transaction() as connection:
        row = connection.execute(
            "SELECT * FROM profiler_runs WHERE id = ? AND principal_key = ?",
            (run_id, principal_key),
        ).fetchone()
        if not row:
            return None
        labels = connection.execute(
            "SELECT label FROM profiler_labels WHERE run_id = ? ORDER BY label",
            (run_id,),
        ).fetchall()
    result = _run(row)
    result["labels"] = [item["label"] for item in labels]
    return result


def get_run_internal(run_id: str) -> Optional[dict[str, Any]]:
    with transaction() as connection:
        row = connection.execute(
            "SELECT * FROM profiler_runs WHERE id = ?", (run_id,)
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    result["source"] = _unpack_text(row["source_encrypted"])
    result["parameters"] = _unpack_json(row["parameters_encrypted"], [])
    result["capabilities"] = _parse_json(row["capabilities_json"], {})
    return result


def source_for(run_id: str, principal_key: str) -> Optional[str]:
    with transaction() as connection:
        row = connection.execute(
            """SELECT source_encrypted FROM profiler_runs
               WHERE id = ? AND principal_key = ?""",
            (run_id, principal_key),
        ).fetchone()
    return _unpack_text(row["source_encrypted"]) if row else None


def update_notes_labels(
    run_id: str,
    principal_key: str,
    notes: Optional[str],
    labels: Optional[list[str]],
) -> bool:
    with transaction() as connection:
        exists = connection.execute(
            "SELECT 1 FROM profiler_runs WHERE id = ? AND principal_key = ?",
            (run_id, principal_key),
        ).fetchone()
        if not exists:
            return False
        if notes is not None:
            connection.execute(
                "UPDATE profiler_runs SET notes_encrypted = ?, updated_at = ? WHERE id = ?",
                (_pack_text(notes), _now(), run_id),
            )
        if labels is not None:
            connection.execute("DELETE FROM profiler_labels WHERE run_id = ?", (run_id,))
            connection.executemany(
                "INSERT INTO profiler_labels(run_id, label) VALUES (?, ?)",
                [(run_id, label) for label in labels],
            )
    return True


def delete_run(run_id: str, principal_key: str) -> bool:
    with transaction() as connection:
        cursor = connection.execute(
            "DELETE FROM profiler_runs WHERE id = ? AND principal_key = ?",
            (run_id, principal_key),
        )
        return cursor.rowcount == 1


def list_runs(
    principal_key: str,
    *,
    cursor: int = 0,
    limit: int = 100,
    search: str = "",
    status: str = "",
    database: str = "",
) -> tuple[list[dict[str, Any]], int, Optional[int]]:
    clauses = ["principal_key = ?"]
    params: list[Any] = [principal_key]
    if search:
        clauses.append("object_name LIKE ? ESCAPE '\\'")
        safe = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{safe}%")
    if status:
        clauses.append("status = ?")
        params.append(status)
    if database:
        clauses.append("database_name = ?")
        params.append(database)
    where = " AND ".join(clauses)
    with transaction() as connection:
        total = int(
            connection.execute(
                f"SELECT COUNT(*) FROM profiler_runs WHERE {where}", tuple(params)
            ).fetchone()[0]
        )
        rows = connection.execute(
            f"""SELECT * FROM profiler_runs WHERE {where}
                ORDER BY created_at DESC LIMIT ? OFFSET ?""",
            (*params, limit, cursor),
        ).fetchall()
        run_ids = [row["id"] for row in rows]
        labels: dict[str, list[str]] = {run_id: [] for run_id in run_ids}
        if run_ids:
            placeholders = ",".join("?" for _ in run_ids)
            label_rows = connection.execute(
                f"SELECT run_id, label FROM profiler_labels WHERE run_id IN ({placeholders})",
                tuple(run_ids),
            ).fetchall()
            for label in label_rows:
                labels[label["run_id"]].append(label["label"])
    items = [_run(row) for row in rows]
    for item in items:
        item["labels"] = sorted(labels.get(item["id"], []))
    next_cursor = cursor + limit if cursor + limit < total else None
    return items, total, next_cursor


def append_event(run_id: str, event_type: str, payload: dict[str, Any]) -> int:
    with transaction() as connection:
        sequence = int(
            connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM profiler_run_events WHERE run_id = ?",
                (run_id,),
            ).fetchone()[0]
        )
        connection.execute(
            """INSERT INTO profiler_run_events
               (run_id, sequence, event_type, payload_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (run_id, sequence, event_type, _json(payload), _now()),
        )
    return sequence


def append_events(
    run_id: str, events: list[tuple[str, dict[str, Any]]]
) -> tuple[int, int]:
    if not events:
        return 0, 0
    now = _now()
    with transaction() as connection:
        first = int(
            connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM profiler_run_events WHERE run_id = ?",
                (run_id,),
            ).fetchone()[0]
        )
        connection.executemany(
            """INSERT INTO profiler_run_events
               (run_id, sequence, event_type, payload_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (run_id, first + index, event_type, _json(payload), now)
                for index, (event_type, payload) in enumerate(events)
            ],
        )
    return first, first + len(events) - 1


def events_after(
    run_id: str, principal_key: str, after: int, limit: int = 1000
) -> list[dict[str, Any]]:
    with transaction() as connection:
        allowed = connection.execute(
            "SELECT 1 FROM profiler_runs WHERE id = ? AND principal_key = ?",
            (run_id, principal_key),
        ).fetchone()
        if not allowed:
            return []
        rows = connection.execute(
            """SELECT sequence, event_type, payload_json, created_at
               FROM profiler_run_events
               WHERE run_id = ? AND sequence > ?
               ORDER BY sequence LIMIT ?""",
            (run_id, after, limit),
        ).fetchall()
    return [
        {
            "sequence": int(row["sequence"]),
            "type": row["event_type"],
            "payload": _parse_json(row["payload_json"], {}),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def add_operations(run_id: str, operations: list[dict[str, Any]]) -> None:
    if not operations:
        return
    rows: list[tuple[Any, ...]] = []
    for operation in operations:
        span = operation.get("span") or {}
        rows.append(
            (
                operation["id"],
                run_id,
                operation["sequence"],
                operation.get("parent_id"),
                operation.get("statement_id"),
                operation["kind"],
                operation["label"],
                _pack_text(operation.get("sql_text", "")),
                span.get("start_line"),
                span.get("start_column"),
                span.get("end_line"),
                span.get("end_column"),
                span.get("start_offset"),
                span.get("length"),
                operation.get("start_offset_ms", 0),
                operation.get("duration_ms", 0),
                operation.get("exclusive_ms", operation.get("duration_ms", 0)),
                operation.get("percent_total", 0),
                operation.get("execution_count", 1),
                operation.get("status", "completed"),
                _json(operation.get("metrics", {})),
                operation.get("warning"),
                _pack_text(operation.get("error", "") or ""),
                operation.get("plan_id"),
            )
        )
    with transaction() as connection:
        connection.executemany(
            """INSERT OR REPLACE INTO profiler_operations (
               id, run_id, sequence, parent_id, statement_id, kind, label,
               sql_encrypted, start_line, start_column, end_line, end_column,
               start_offset, source_length, start_offset_ms, duration_ms,
               exclusive_ms, percent_total, execution_count, status,
               metrics_json, warning, error_encrypted, plan_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )


def _operation(row: sqlite3.Row, include_sql: bool = True) -> dict[str, Any]:
    span = None
    if row["start_line"] is not None:
        span = {
            "start_line": int(row["start_line"]),
            "start_column": int(row["start_column"]),
            "end_line": int(row["end_line"]),
            "end_column": int(row["end_column"]),
            "start_offset": int(row["start_offset"]),
            "length": int(row["source_length"]),
        }
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "sequence": int(row["sequence"]),
        "parent_id": row["parent_id"],
        "statement_id": row["statement_id"],
        "kind": row["kind"],
        "label": row["label"],
        "sql_text": _unpack_text(row["sql_encrypted"]) if include_sql else "",
        "span": span,
        "start_offset_ms": float(row["start_offset_ms"]),
        "duration_ms": float(row["duration_ms"]),
        "exclusive_ms": float(row["exclusive_ms"]),
        "percent_total": float(row["percent_total"]),
        "execution_count": int(row["execution_count"]),
        "status": row["status"],
        "metrics": _parse_json(row["metrics_json"], {}),
        "warning": row["warning"],
        "error": _unpack_text(row["error_encrypted"]),
        "plan_id": row["plan_id"],
    }


def operations(
    run_id: str,
    principal_key: str,
    *,
    cursor: int = 0,
    limit: int = 100,
    search: str = "",
    kind: str = "",
    sort: str = "sequence",
) -> tuple[list[dict[str, Any]], int, Optional[int]]:
    clauses = ["o.run_id = ?", "r.principal_key = ?"]
    params: list[Any] = [run_id, principal_key]
    if search:
        clauses.append("o.label LIKE ? ESCAPE '\\'")
        safe = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{safe}%")
    if kind:
        clauses.append("o.kind = ?")
        params.append(kind)
    order = {
        "sequence": "o.sequence",
        "duration_desc": "o.duration_ms DESC, o.sequence",
        "cpu_desc": "json_extract(o.metrics_json, '$.cpu_time.value') DESC, o.sequence",
    }.get(sort, "o.sequence")
    where = " AND ".join(clauses)
    with transaction() as connection:
        total = int(
            connection.execute(
                f"""SELECT COUNT(*) FROM profiler_operations o
                    JOIN profiler_runs r ON r.id = o.run_id WHERE {where}""",
                tuple(params),
            ).fetchone()[0]
        )
        rows = connection.execute(
            f"""SELECT o.* FROM profiler_operations o
                JOIN profiler_runs r ON r.id = o.run_id
                WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?""",
            (*params, limit, cursor),
        ).fetchall()
    next_cursor = cursor + limit if cursor + limit < total else None
    return [_operation(row) for row in rows], total, next_cursor


def all_operations(run_id: str, principal_key: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """SELECT o.* FROM profiler_operations o
               JOIN profiler_runs r ON r.id = o.run_id
               WHERE o.run_id = ? AND r.principal_key = ?
               ORDER BY o.sequence""",
            (run_id, principal_key),
        ).fetchall()
    return [_operation(row) for row in rows]


def add_plan(
    run_id: str,
    *,
    plan_id: str,
    statement_id: Optional[str],
    estimated: bool,
    oversized: bool,
    size_bytes: int,
    statement_text: str,
    xml: str,
    operators: list[dict[str, Any]],
    missing_indexes: Optional[list[dict[str, Any]]] = None,
) -> None:
    with transaction() as connection:
        connection.execute(
            """INSERT OR REPLACE INTO profiler_plans
               (id, run_id, statement_id, estimated, oversized, size_bytes,
                statement_text_encrypted, metadata_encrypted, xml_encrypted)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                plan_id,
                run_id,
                statement_id,
                int(estimated),
                int(oversized),
                size_bytes,
                _pack_text(statement_text),
                _pack_json({"missing_indexes": missing_indexes or []}),
                _pack_text(xml),
            ),
        )
        connection.execute(
            "DELETE FROM profiler_plan_operators WHERE plan_id = ?", (plan_id,)
        )
        connection.executemany(
            """INSERT INTO profiler_plan_operators (
               id, plan_id, parent_id, node_id, physical_op, logical_op,
               object_name_encrypted, estimated_rows, actual_rows,
               actual_executions, estimated_cost, elapsed_ms, cpu_ms,
               logical_reads, physical_reads, writes, warning)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                (
                    item["id"],
                    plan_id,
                    item.get("parent_id"),
                    item["node_id"],
                    item.get("physical_op", ""),
                    item.get("logical_op", ""),
                    _pack_text(item.get("object_name", "") or ""),
                    item.get("estimated_rows"),
                    item.get("actual_rows"),
                    item.get("actual_executions"),
                    item.get("estimated_cost"),
                    item.get("elapsed_ms"),
                    item.get("cpu_ms"),
                    item.get("logical_reads"),
                    item.get("physical_reads"),
                    item.get("writes"),
                    item.get("warning"),
                )
                for item in operators
            ],
        )


def plans(run_id: str, principal_key: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """SELECT p.* FROM profiler_plans p
               JOIN profiler_runs r ON r.id = p.run_id
               WHERE p.run_id = ? AND r.principal_key = ?
               ORDER BY p.rowid""",
            (run_id, principal_key),
        ).fetchall()
        plan_ids = [row["id"] for row in rows]
        by_plan: dict[str, list[dict[str, Any]]] = {plan_id: [] for plan_id in plan_ids}
        if plan_ids:
            placeholders = ",".join("?" for _ in plan_ids)
            operators_rows = connection.execute(
                f"""SELECT * FROM profiler_plan_operators
                    WHERE plan_id IN ({placeholders}) ORDER BY plan_id, node_id""",
                tuple(plan_ids),
            ).fetchall()
            for item in operators_rows:
                by_plan[item["plan_id"]].append(
                    {
                        "id": item["id"],
                        "plan_id": item["plan_id"],
                        "parent_id": item["parent_id"],
                        "node_id": int(item["node_id"]),
                        "physical_op": item["physical_op"],
                        "logical_op": item["logical_op"],
                        "object_name": _unpack_text(item["object_name_encrypted"]) or None,
                        "estimated_rows": item["estimated_rows"],
                        "actual_rows": item["actual_rows"],
                        "actual_executions": item["actual_executions"],
                        "estimated_cost": item["estimated_cost"],
                        "elapsed_ms": item["elapsed_ms"],
                        "cpu_ms": item["cpu_ms"],
                        "logical_reads": item["logical_reads"],
                        "physical_reads": item["physical_reads"],
                        "writes": item["writes"],
                        "warning": item["warning"],
                    }
                )
    return [
        {
            "id": row["id"],
            "run_id": row["run_id"],
            "statement_id": row["statement_id"],
            "estimated": bool(row["estimated"]),
            "oversized": bool(row["oversized"]),
            "size_bytes": int(row["size_bytes"]),
            "statement_text": _unpack_text(row["statement_text_encrypted"]),
            "missing_indexes": _unpack_json(
                row["metadata_encrypted"], {}
            ).get("missing_indexes", []),
            "operators": by_plan.get(row["id"], []),
        }
        for row in rows
    ]


def plan_xml(run_id: str, plan_id: str, principal_key: str) -> Optional[str]:
    with transaction() as connection:
        row = connection.execute(
            """SELECT p.xml_encrypted FROM profiler_plans p
               JOIN profiler_runs r ON r.id = p.run_id
               WHERE p.id = ? AND p.run_id = ? AND r.principal_key = ?""",
            (plan_id, run_id, principal_key),
        ).fetchone()
    return _unpack_text(row["xml_encrypted"]) if row else None


def replace_findings(run_id: str, findings: list[dict[str, Any]]) -> None:
    with transaction() as connection:
        connection.execute("DELETE FROM profiler_findings WHERE run_id = ?", (run_id,))
        connection.executemany(
            """INSERT INTO profiler_findings (
               id, run_id, code, severity, title, explanation, recommendation,
               risk, statement_id, operation_id, evidence_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            [
                (
                    item["id"],
                    run_id,
                    item["code"],
                    item["severity"],
                    item["title"],
                    item["explanation"],
                    item["recommendation"],
                    item["risk"],
                    item.get("statement_id"),
                    item.get("operation_id"),
                    _json(item.get("evidence", {})),
                )
                for item in findings
            ],
        )


def findings(run_id: str, principal_key: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """SELECT f.* FROM profiler_findings f
               JOIN profiler_runs r ON r.id = f.run_id
               WHERE f.run_id = ? AND r.principal_key = ?
               ORDER BY CASE f.severity
                 WHEN 'critical' THEN 0 WHEN 'high' THEN 1
                 WHEN 'warning' THEN 2 ELSE 3 END, f.code""",
            (run_id, principal_key),
        ).fetchall()
    return [
        {
            **dict(row),
            "evidence": _parse_json(row["evidence_json"], {}),
        }
        for row in rows
    ]


def audit(
    *,
    principal_key: str,
    principal_display: str,
    server: str,
    database: str,
    environment: str,
    action: str,
    status: str,
    run_id: Optional[str] = None,
    error_code: str = "",
    correlation_id: str = "",
    detail: Optional[dict[str, Any]] = None,
) -> str:
    audit_id = str(uuid.uuid4())
    safe_detail = {
        key: value
        for key, value in (detail or {}).items()
        if key in {"capture_tier", "execution_mode", "source_kind", "operation_count"}
    }
    with transaction() as connection:
        connection.execute(
            """INSERT INTO profiler_audit (
               id, principal_key, principal_display, server_name, database_name,
               environment, run_id, action, status, error_code, correlation_id,
               detail_json, occurred_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                audit_id,
                principal_key,
                principal_display,
                server,
                database,
                environment,
                run_id,
                action,
                status,
                error_code,
                correlation_id,
                _json(safe_detail),
                _now(),
            ),
        )
    return audit_id


def register_capture_resource(
    *,
    run_id: str,
    session_id: str,
    server: str,
    database: str,
    resource_name: str,
    resource_scope: str,
) -> str:
    resource_id = str(uuid.uuid4())
    with transaction() as connection:
        connection.execute(
            """INSERT INTO profiler_capture_resources (
               id, run_id, session_id_encrypted, server_name, database_name,
               resource_name, resource_scope, status, created_at)
               VALUES (?,?,?,?,?,?,?,'active',?)""",
            (
                resource_id,
                run_id,
                _pack_text(session_id),
                server,
                database,
                resource_name,
                resource_scope,
                _now(),
            ),
        )
    return resource_id


def mark_capture_resource_cleaned(
    run_id: str, resource_name: str, *, status: str = "cleaned"
) -> None:
    with transaction() as connection:
        connection.execute(
            """UPDATE profiler_capture_resources
               SET status = ?, cleaned_at = ?
               WHERE run_id = ? AND resource_name = ? AND status = 'active'""",
            (status, _now(), run_id, resource_name),
        )


def pending_capture_resources() -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """SELECT id, run_id, session_id_encrypted, server_name,
                      database_name, resource_name, resource_scope, created_at
               FROM profiler_capture_resources
               WHERE status = 'active'
               ORDER BY created_at"""
        ).fetchall()
    return [
        {
            "id": row["id"],
            "run_id": row["run_id"],
            "session_id": _unpack_text(row["session_id_encrypted"]),
            "server": row["server_name"],
            "database": row["database_name"],
            "resource_name": row["resource_name"],
            "resource_scope": row["resource_scope"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
