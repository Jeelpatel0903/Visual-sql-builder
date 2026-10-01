"""Local productivity, diagnostics and task persistence.

The store deliberately accepts only already-sanitized metadata.  SQL source,
credentials, result rows and mutation values do not belong in these tables.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from config import get_settings
from database.sqlite_connection import transaction


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS observability_preferences (
    user_key TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    notice_version INTEGER NOT NULL DEFAULT 1,
    notice_acknowledged INTEGER NOT NULL DEFAULT 0 CHECK (notice_acknowledged IN (0, 1)),
    idle_threshold_seconds INTEGER NOT NULL DEFAULT 300,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS productivity_baselines (
    user_key TEXT NOT NULL,
    action TEXT NOT NULL,
    seconds INTEGER NOT NULL CHECK (seconds >= 0 AND seconds <= 86400),
    version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(user_key, action)
);

CREATE TABLE IF NOT EXISTS app_usage_sessions (
    id TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    surface TEXT NOT NULL,
    app_version TEXT NOT NULL,
    started_at TEXT NOT NULL,
    last_heartbeat_at TEXT NOT NULL,
    ended_at TEXT,
    active_seconds REAL NOT NULL DEFAULT 0,
    idle_seconds REAL NOT NULL DEFAULT 0,
    exit_kind TEXT NOT NULL DEFAULT 'open',
    recovered INTEGER NOT NULL DEFAULT 0 CHECK (recovered IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_app_usage_sessions_user_started
    ON app_usage_sessions(user_key, started_at DESC);

CREATE TABLE IF NOT EXISTS activity_events (
    id TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    client_session_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    workspace TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT 'observed',
    server_name TEXT NOT NULL DEFAULT '',
    database_name TEXT NOT NULL DEFAULT '',
    object_name TEXT NOT NULL DEFAULT '',
    correlation_id TEXT NOT NULL DEFAULT '',
    workflow_key TEXT NOT NULL DEFAULT '',
    duration_ms REAL,
    count_value INTEGER NOT NULL DEFAULT 1,
    estimated_saved_seconds REAL NOT NULL DEFAULT 0,
    detail_json TEXT NOT NULL DEFAULT '{}',
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_activity_events_user_time
    ON activity_events(user_key, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_events_workflow
    ON activity_events(user_key, event_type, workflow_key, occurred_at DESC);

CREATE TABLE IF NOT EXISTS performance_events (
    id TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    client_session_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    component TEXT NOT NULL DEFAULT 'frontend',
    value REAL NOT NULL,
    unit TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT 'observed',
    route_template TEXT NOT NULL DEFAULT '',
    response_size_bucket TEXT NOT NULL DEFAULT '',
    correlation_id TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_performance_events_user_time
    ON performance_events(user_key, occurred_at DESC);

CREATE TABLE IF NOT EXISTS productivity_daily (
    user_key TEXT NOT NULL,
    day TEXT NOT NULL,
    active_seconds REAL NOT NULL DEFAULT 0,
    idle_seconds REAL NOT NULL DEFAULT 0,
    session_count INTEGER NOT NULL DEFAULT 0,
    workflow_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,
    cancelled_count INTEGER NOT NULL DEFAULT 0,
    estimated_saved_seconds REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(user_key, day)
);

CREATE TABLE IF NOT EXISTS background_tasks (
    id TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    database_name TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    stage TEXT NOT NULL DEFAULT '',
    retryable INTEGER NOT NULL DEFAULT 0 CHECK (retryable IN (0, 1)),
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    correlation_id TEXT NOT NULL DEFAULT '',
    error_code TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_background_tasks_user_updated
    ON background_tasks(user_key, updated_at DESC);

CREATE TABLE IF NOT EXISTS runtime_incidents (
    id TEXT PRIMARY KEY,
    installation_id TEXT NOT NULL DEFAULT '',
    user_key TEXT NOT NULL DEFAULT '',
    component TEXT NOT NULL,
    incident_type TEXT NOT NULL,
    outcome TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    app_version TEXT NOT NULL DEFAULT '',
    recovery_attempted INTEGER NOT NULL DEFAULT 0 CHECK (recovery_attempted IN (0, 1)),
    recovery_succeeded INTEGER NOT NULL DEFAULT 0 CHECK (recovery_succeeded IN (0, 1)),
    duration_ms REAL,
    correlation_id TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runtime_incidents_user_time
    ON runtime_incidents(user_key, occurred_at DESC);

CREATE TABLE IF NOT EXISTS maintenance_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


DEFAULT_BASELINES: dict[str, int] = {
    "query_completed": 180,
    "saved_query_reused": 60,
    "sp_diagram_completed": 300,
    "sp_viewer_completed": 300,
    "schema_impact_completed": 120,
    "tables_bulk_added": 20,
    "mutation_completed": 120,
    "schema_export_completed": 300,
}


def init_db() -> None:
    with transaction() as connection:
        connection.executescript(_SCHEMA)
        performance_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(performance_events)").fetchall()
        }
        if "response_size_bucket" not in performance_columns:
            connection.execute(
                "ALTER TABLE performance_events ADD COLUMN response_size_bucket TEXT NOT NULL DEFAULT ''"
            )
        connection.execute(
            """UPDATE background_tasks
               SET status = 'interrupted', stage = 'Application restarted',
                   retryable = 1, finished_at = ?, updated_at = ?
               WHERE status IN ('queued', 'running', 'cancelling')""",
            (_now(), _now()),
        )
        connection.execute(
            """INSERT OR IGNORE INTO app_schema_migrations(name, applied_at)
               VALUES ('runtime-productivity-v1', ?)""",
            (_now(),),
        )
        # Workspace recovery was deliberately removed. Dropping the legacy
        # tables both purges existing encrypted snapshots and prevents future
        # code from accidentally treating them as an active storage contract.
        connection.execute("DROP TABLE IF EXISTS workspace_draft_revisions")
        connection.execute("DROP TABLE IF EXISTS workspace_drafts")
        connection.execute(
            """INSERT OR IGNORE INTO app_schema_migrations(name, applied_at)
               VALUES ('workspace-recovery-removed-v1', ?)""",
            (_now(),),
        )


def get_preferences(user_key: str) -> dict[str, Any]:
    with transaction() as connection:
        row = connection.execute(
            "SELECT * FROM observability_preferences WHERE user_key = ?",
            (user_key,),
        ).fetchone()
    if row is None:
        return {
            "enabled": get_settings().observability_enabled,
            "notice_version": 1,
            "notice_acknowledged": False,
            "idle_threshold_seconds": 300,
        }
    return {
        "enabled": bool(row["enabled"]),
        "notice_version": int(row["notice_version"]),
        "notice_acknowledged": bool(row["notice_acknowledged"]),
        "idle_threshold_seconds": int(row["idle_threshold_seconds"]),
    }


def update_preferences(
    user_key: str,
    *,
    enabled: bool,
    notice_acknowledged: bool,
    idle_threshold_seconds: int,
) -> dict[str, Any]:
    now = _now()
    with transaction() as connection:
        connection.execute(
            """INSERT INTO observability_preferences
               (user_key, enabled, notice_version, notice_acknowledged,
                idle_threshold_seconds, updated_at)
               VALUES (?, ?, 1, ?, ?, ?)
               ON CONFLICT(user_key) DO UPDATE SET
                 enabled = excluded.enabled,
                 notice_acknowledged = excluded.notice_acknowledged,
                 idle_threshold_seconds = excluded.idle_threshold_seconds,
                 updated_at = excluded.updated_at""",
            (
                user_key,
                int(enabled),
                int(notice_acknowledged),
                idle_threshold_seconds,
                now,
            ),
        )
    return get_preferences(user_key)


def get_baselines(user_key: str) -> dict[str, int]:
    with transaction() as connection:
        rows = connection.execute(
            "SELECT action, seconds FROM productivity_baselines WHERE user_key = ?",
            (user_key,),
        ).fetchall()
    result = dict(DEFAULT_BASELINES)
    result.update({str(row["action"]): int(row["seconds"]) for row in rows})
    return result


def replace_baselines(user_key: str, values: dict[str, int]) -> dict[str, int]:
    now = _now()
    with transaction() as connection:
        connection.execute(
            "DELETE FROM productivity_baselines WHERE user_key = ?", (user_key,)
        )
        connection.executemany(
            """INSERT INTO productivity_baselines
               (user_key, action, seconds, version, updated_at)
               VALUES (?, ?, ?, 1, ?)""",
            [(user_key, action, seconds, now) for action, seconds in values.items()],
        )
    return get_baselines(user_key)


def workflow_recently_credited(
    user_key: str, event_type: str, workflow_key: str, since: str
) -> bool:
    if not workflow_key:
        return False
    with transaction() as connection:
        row = connection.execute(
            """SELECT 1 FROM activity_events
               WHERE user_key = ? AND event_type = ? AND workflow_key = ?
                 AND estimated_saved_seconds > 0 AND occurred_at >= ?
               LIMIT 1""",
            (user_key, event_type, workflow_key, since),
        ).fetchone()
    return row is not None


def upsert_usage_session(
    *,
    session_id: str,
    user_key: str,
    surface: str,
    app_version: str,
    active_seconds: float,
    idle_seconds: float,
    event_type: str,
    recovered: bool = False,
) -> bool:
    now = _now()
    exit_kind = "clean" if event_type == "app_session_ended" else "open"
    with transaction() as connection:
        if event_type == "app_session_started" and surface == "desktop":
            connection.execute(
                """UPDATE app_usage_sessions
                   SET exit_kind = 'crashed', ended_at = last_heartbeat_at
                   WHERE user_key = ? AND surface = 'desktop' AND exit_kind = 'open'
                     AND id <> ?""",
                (user_key, session_id),
            )
        is_new = connection.execute(
            "SELECT 1 FROM app_usage_sessions WHERE id = ?", (session_id,)
        ).fetchone() is None
        connection.execute(
            """INSERT INTO app_usage_sessions
               (id, user_key, surface, app_version, started_at, last_heartbeat_at,
                ended_at, active_seconds, idle_seconds, exit_kind, recovered)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 last_heartbeat_at = excluded.last_heartbeat_at,
                 ended_at = CASE WHEN excluded.exit_kind = 'clean' THEN excluded.last_heartbeat_at
                                 ELSE app_usage_sessions.ended_at END,
                 active_seconds = app_usage_sessions.active_seconds + excluded.active_seconds,
                 idle_seconds = app_usage_sessions.idle_seconds + excluded.idle_seconds,
                 exit_kind = CASE WHEN excluded.exit_kind = 'clean' THEN 'clean'
                                  ELSE app_usage_sessions.exit_kind END,
                 recovered = MAX(app_usage_sessions.recovered, excluded.recovered)""",
            (
                session_id,
                user_key,
                surface,
                app_version,
                now,
                now,
                now if exit_kind == "clean" else None,
                active_seconds,
                idle_seconds,
                exit_kind,
                int(recovered),
            ),
        )
    return is_new


def record_activity(
    *,
    user_key: str,
    client_session_id: str,
    event_type: str,
    workspace: str,
    outcome: str,
    server_name: str,
    database_name: str,
    object_name: str,
    correlation_id: str,
    workflow_key: str,
    duration_ms: Optional[float],
    count_value: int,
    estimated_saved_seconds: float,
    detail: dict[str, Any],
    occurred_at: Optional[str] = None,
) -> str:
    event_id = str(uuid.uuid4())
    timestamp = occurred_at or _now()
    with transaction() as connection:
        connection.execute(
            """INSERT INTO activity_events
               (id, user_key, client_session_id, event_type, workspace, outcome,
                server_name, database_name, object_name, correlation_id,
                workflow_key, duration_ms, count_value, estimated_saved_seconds,
                detail_json, occurred_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id,
                user_key,
                client_session_id,
                event_type,
                workspace,
                outcome,
                server_name,
                database_name,
                object_name,
                correlation_id,
                workflow_key,
                duration_ms,
                count_value,
                estimated_saved_seconds,
                json.dumps(detail, separators=(",", ":")),
                timestamp,
            ),
        )
        day = timestamp[:10]
        workflow_count = int(
            event_type in DEFAULT_BASELINES and outcome == "success"
        )
        connection.execute(
            """INSERT INTO productivity_daily
               (user_key, day, workflow_count, success_count, failure_count,
                cancelled_count, estimated_saved_seconds, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_key, day) DO UPDATE SET
                 workflow_count = workflow_count + excluded.workflow_count,
                 success_count = success_count + excluded.success_count,
                 failure_count = failure_count + excluded.failure_count,
                 cancelled_count = cancelled_count + excluded.cancelled_count,
                 estimated_saved_seconds =
                   estimated_saved_seconds + excluded.estimated_saved_seconds,
                 updated_at = excluded.updated_at""",
            (
                user_key,
                day,
                workflow_count,
                int(outcome == "success"),
                int(outcome in {"failure", "denied"}),
                int(outcome == "cancelled"),
                estimated_saved_seconds,
                _now(),
            ),
        )
    return event_id


def record_performance(
    *,
    user_key: str,
    client_session_id: str,
    metric: str,
    component: str,
    value: float,
    unit: str,
    outcome: str,
    route_template: str,
    response_size_bucket: str,
    correlation_id: str,
    occurred_at: Optional[str] = None,
) -> str:
    event_id = str(uuid.uuid4())
    with transaction() as connection:
        connection.execute(
            """INSERT INTO performance_events
               (id, user_key, client_session_id, metric, component, value, unit,
                outcome, route_template, response_size_bucket, correlation_id, occurred_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id,
                user_key,
                client_session_id,
                metric,
                component,
                value,
                unit,
                outcome,
                route_template,
                response_size_bucket,
                correlation_id,
                occurred_at or _now(),
            ),
        )
    return event_id


def update_daily_time(
    user_key: str, day: str, active_delta: float, idle_delta: float
) -> None:
    with transaction() as connection:
        connection.execute(
            """INSERT INTO productivity_daily
               (user_key, day, active_seconds, idle_seconds, session_count, updated_at)
               VALUES (?, ?, ?, ?, 0, ?)
               ON CONFLICT(user_key, day) DO UPDATE SET
                 active_seconds = active_seconds + excluded.active_seconds,
                 idle_seconds = idle_seconds + excluded.idle_seconds,
                 updated_at = excluded.updated_at""",
            (user_key, day, active_delta, idle_delta, _now()),
        )


def increment_daily_session(user_key: str, day: str) -> None:
    with transaction() as connection:
        connection.execute(
            """INSERT INTO productivity_daily
               (user_key, day, session_count, updated_at)
               VALUES (?, ?, 1, ?)
               ON CONFLICT(user_key, day) DO UPDATE SET
                 session_count = session_count + 1,
                 updated_at = excluded.updated_at""",
            (user_key, day, _now()),
        )


def list_activity(
    user_key: str, *, since: str, until: str, limit: int, before: Optional[str]
) -> list[dict[str, Any]]:
    query = """SELECT id, event_type, workspace, outcome, server_name,
                      database_name, object_name, correlation_id, duration_ms,
                      count_value, estimated_saved_seconds, detail_json, occurred_at
               FROM activity_events
               WHERE user_key = ? AND occurred_at >= ? AND occurred_at < ?"""
    params: list[Any] = [user_key, since, until]
    if before:
        query += " AND occurred_at < ?"
        params.append(before)
    query += " ORDER BY occurred_at DESC, id DESC LIMIT ?"
    params.append(limit)
    with transaction() as connection:
        rows = connection.execute(query, params).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["detail"] = json.loads(item.pop("detail_json") or "{}")
        result.append(item)
    return result


def productivity_summary(user_key: str, since: str, until: str) -> dict[str, Any]:
    with transaction() as connection:
        daily = [
            dict(row)
            for row in connection.execute(
                """SELECT * FROM productivity_daily
                   WHERE user_key = ? AND day >= ? AND day <= ?
                   ORDER BY day""",
                (user_key, since[:10], until[:10]),
            ).fetchall()
        ]
        session_row = connection.execute(
            """SELECT COUNT(*) AS sessions,
                      SUM(CASE WHEN exit_kind = 'crashed' THEN 1 ELSE 0 END) AS crashes
               FROM app_usage_sessions
               WHERE user_key = ? AND started_at >= ? AND started_at < ?""",
            (user_key, since, until),
        ).fetchone()
        feature_rows = connection.execute(
            """SELECT workspace, COUNT(*) AS count
               FROM activity_events
               WHERE user_key = ? AND occurred_at >= ? AND occurred_at < ?
                 AND workspace <> ''
               GROUP BY workspace ORDER BY count DESC""",
            (user_key, since, until),
        ).fetchall()
    totals = {
        "active_seconds": sum(float(row["active_seconds"]) for row in daily),
        "idle_seconds": sum(float(row["idle_seconds"]) for row in daily),
        "workflows": sum(int(row["workflow_count"]) for row in daily),
        "successes": sum(int(row["success_count"]) for row in daily),
        "failures": sum(int(row["failure_count"]) for row in daily),
        "cancelled": sum(int(row["cancelled_count"]) for row in daily),
        "estimated_saved_seconds": sum(
            float(row["estimated_saved_seconds"]) for row in daily
        ),
        "sessions": int(session_row["sessions"] or 0),
        "crashes": int(session_row["crashes"] or 0),
    }
    sessions = max(0, totals["sessions"])
    totals["crash_free_rate"] = (
        max(0.0, 1.0 - totals["crashes"] / sessions) if sessions else None
    )
    return {
        "from": since,
        "to": until,
        "totals": totals,
        "daily": daily,
        "features": [
            {"workspace": str(row["workspace"]), "count": int(row["count"])}
            for row in feature_rows
        ],
    }


def performance_summary(user_key: str, since: str, until: str) -> dict[str, Any]:
    with transaction() as connection:
        rows = connection.execute(
            """SELECT metric, component, unit, COUNT(*) AS samples,
                      AVG(value) AS average, MIN(value) AS minimum, MAX(value) AS maximum
               FROM performance_events
               WHERE user_key = ? AND occurred_at >= ? AND occurred_at < ?
               GROUP BY metric, component, unit
               ORDER BY component, metric""",
            (user_key, since, until),
        ).fetchall()
    return {"from": since, "to": until, "metrics": [dict(row) for row in rows]}


def reliability_samples(user_key: str, since: str, until: str) -> dict[str, Any]:
    """Return sample-level ratios used by the transparent reliability score."""
    with transaction() as connection:
        session = connection.execute(
            """SELECT COUNT(*) AS sessions,
                      SUM(CASE WHEN exit_kind = 'crashed' THEN 1 ELSE 0 END) AS crashes
               FROM app_usage_sessions
               WHERE user_key = ? AND started_at >= ? AND started_at < ?""",
            (user_key, since, until),
        ).fetchone()
        health = connection.execute(
            """SELECT COUNT(*) AS samples, AVG(value) AS healthy_ratio
               FROM performance_events
               WHERE user_key = ? AND occurred_at >= ? AND occurred_at < ?
                 AND metric = 'component_health'""",
            (user_key, since, until),
        ).fetchone()
        responsive = connection.execute(
            """SELECT COUNT(*) AS samples,
                      AVG(CASE
                            WHEN metric = 'api_latency_ms' AND value <= 100 THEN 1.0
                            WHEN metric = 'long_task_ms' AND value <= 100 THEN 1.0
                            ELSE 0.0
                          END) AS responsive_ratio
               FROM performance_events
               WHERE user_key = ? AND occurred_at >= ? AND occurred_at < ?
                 AND metric IN ('api_latency_ms', 'long_task_ms')""",
            (user_key, since, until),
        ).fetchone()
    sessions = int(session["sessions"] or 0)
    crashes = int(session["crashes"] or 0)
    return {
        "sessions": sessions,
        "crashes": crashes,
        "crash_free_rate": max(0.0, 1.0 - crashes / sessions) if sessions else None,
        "health_samples": int(health["samples"] or 0),
        "healthy_component_rate": (
            float(health["healthy_ratio"]) if health["healthy_ratio"] is not None else None
        ),
        "response_samples": int(responsive["samples"] or 0),
        "responsive_sample_rate": (
            float(responsive["responsive_ratio"])
            if responsive["responsive_ratio"] is not None
            else None
        ),
    }


def export_observability_data(user_key: str) -> dict[str, Any]:
    """Export only the principal's allow-listed local analytics fields."""
    with transaction() as connection:
        sessions = [
            dict(row)
            for row in connection.execute(
                """SELECT id AS client_session_id, surface, app_version, started_at,
                          ended_at, active_seconds, idle_seconds, exit_kind, recovered
                   FROM app_usage_sessions WHERE user_key = ?
                   ORDER BY started_at""",
                (user_key,),
            ).fetchall()
        ]
        activity = [
            dict(row)
            for row in connection.execute(
                """SELECT event_type, workspace, outcome, server_name, database_name,
                          object_name, correlation_id, duration_ms, count_value,
                          estimated_saved_seconds, detail_json, occurred_at
                   FROM activity_events WHERE user_key = ? ORDER BY occurred_at""",
                (user_key,),
            ).fetchall()
        ]
        performance = [
            dict(row)
            for row in connection.execute(
                """SELECT metric, component, value, unit, outcome, route_template,
                          response_size_bucket, correlation_id, occurred_at
                   FROM performance_events WHERE user_key = ? ORDER BY occurred_at""",
                (user_key,),
            ).fetchall()
        ]
        daily = [
            dict(row)
            for row in connection.execute(
                """SELECT day, active_seconds, idle_seconds, session_count,
                          workflow_count, success_count, failure_count,
                          cancelled_count, estimated_saved_seconds
                   FROM productivity_daily WHERE user_key = ? ORDER BY day""",
                (user_key,),
            ).fetchall()
        ]
    for item in sessions:
        item["recovered"] = bool(item["recovered"])
    for item in activity:
        item["detail"] = json.loads(item.pop("detail_json") or "{}")
    return {
        "sessions": sessions,
        "activity": activity,
        "performance": performance,
        "daily_aggregates": daily,
    }


def create_task(
    *,
    user_key: str,
    database_name: str,
    kind: str,
    correlation_id: str,
    task_id: Optional[str] = None,
    enforce_scope_limit: bool = False,
) -> dict[str, Any]:
    task_id = task_id or str(uuid.uuid4())
    now = _now()
    with transaction() as connection:
        if enforce_scope_limit:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                """SELECT 1 FROM background_tasks
                   WHERE user_key = ? AND database_name = ?
                     AND status IN ('queued', 'running', 'cancelling')
                   LIMIT 1""",
                (user_key, database_name),
            ).fetchone()
            if active:
                raise RuntimeError("TASK_CONCURRENCY_LIMIT")
        connection.execute(
            """INSERT INTO background_tasks
               (id, user_key, database_name, kind, status, progress, stage,
                correlation_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'queued', 0, 'Waiting', ?, ?, ?)""",
            (task_id, user_key, database_name, kind, correlation_id, now, now),
        )
    return get_task(task_id, user_key) or {}


def has_active_task(user_key: str, database_name: str) -> bool:
    with transaction() as connection:
        row = connection.execute(
            """SELECT 1 FROM background_tasks
               WHERE user_key = ? AND database_name = ?
                 AND status IN ('queued', 'running', 'cancelling')
               LIMIT 1""",
            (user_key, database_name),
        ).fetchone()
    return row is not None


def update_task(task_id: str, **changes: Any) -> None:
    allowed = {
        "status",
        "progress",
        "stage",
        "retryable",
        "cancel_requested",
        "error_code",
        "started_at",
        "finished_at",
    }
    values = {key: value for key, value in changes.items() if key in allowed}
    if not values:
        return
    values["updated_at"] = _now()
    assignments = ", ".join(f"{key} = ?" for key in values)
    with transaction() as connection:
        connection.execute(
            f"UPDATE background_tasks SET {assignments} WHERE id = ?",
            (*values.values(), task_id),
        )


def _public_task(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["retryable"] = bool(item["retryable"])
    item["cancel_requested"] = bool(item["cancel_requested"])
    started_raw = item.get("started_at") or item.get("created_at")
    finished_raw = item.get("finished_at")
    try:
        started = datetime.fromisoformat(str(started_raw).replace("Z", "+00:00"))
        end = (
            datetime.fromisoformat(str(finished_raw).replace("Z", "+00:00"))
            if finished_raw
            else datetime.now(timezone.utc)
        )
        elapsed = max(0.0, (end - started).total_seconds())
    except (TypeError, ValueError):
        elapsed = 0.0
    item["elapsed_seconds"] = round(elapsed, 1)
    progress = int(item.get("progress") or 0)
    item["estimated_remaining_seconds"] = (
        round(elapsed * (100 - progress) / progress, 1)
        if item.get("status") == "running" and 0 < progress < 100
        else None
    )
    return item


def get_task(task_id: str, user_key: str) -> Optional[dict[str, Any]]:
    with transaction() as connection:
        row = connection.execute(
            "SELECT * FROM background_tasks WHERE id = ? AND user_key = ?",
            (task_id, user_key),
        ).fetchone()
    if row is None:
        return None
    return _public_task(row)


def list_tasks(user_key: str, limit: int = 100) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """SELECT * FROM background_tasks WHERE user_key = ?
               ORDER BY updated_at DESC LIMIT ?""",
            (user_key, limit),
        ).fetchall()
    return [_public_task(row) for row in rows]


def record_incident(payload: dict[str, Any]) -> str:
    incident_id = str(uuid.uuid4())
    with transaction() as connection:
        connection.execute(
            """INSERT INTO runtime_incidents
               (id, installation_id, user_key, component, incident_type, outcome,
                reason, app_version, recovery_attempted, recovery_succeeded,
                duration_ms, correlation_id, occurred_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                incident_id,
                payload.get("installation_id", ""),
                payload.get("user_key", ""),
                payload["component"],
                payload["incident_type"],
                payload["outcome"],
                payload.get("reason", ""),
                payload.get("app_version", ""),
                int(bool(payload.get("recovery_attempted"))),
                int(bool(payload.get("recovery_succeeded"))),
                payload.get("duration_ms"),
                payload.get("correlation_id", ""),
                payload.get("occurred_at") or _now(),
            ),
        )
    return incident_id


def get_maintenance_value(key: str) -> Optional[str]:
    with transaction() as connection:
        row = connection.execute(
            "SELECT value FROM maintenance_metadata WHERE key = ?", (key,)
        ).fetchone()
    return str(row["value"]) if row is not None else None


def set_maintenance_value(key: str, value: str) -> None:
    with transaction() as connection:
        connection.execute(
            """INSERT INTO maintenance_metadata(key, value, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET
                 value = excluded.value, updated_at = excluded.updated_at""",
            (key, value, _now()),
        )


def recent_incidents(user_key: str, since: str, limit: int = 50) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """SELECT component, incident_type, outcome, reason, app_version,
                      recovery_attempted, recovery_succeeded, duration_ms,
                      correlation_id, occurred_at
               FROM runtime_incidents
               WHERE (user_key = ? OR user_key = '') AND occurred_at >= ?
               ORDER BY occurred_at DESC LIMIT ?""",
            (user_key, since, limit),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["recovery_attempted"] = bool(item["recovery_attempted"])
        item["recovery_succeeded"] = bool(item["recovery_succeeded"])
        result.append(item)
    return result


def delete_observability_data(user_key: str) -> None:
    with transaction() as connection:
        for table in (
            "activity_events",
            "performance_events",
            "productivity_daily",
            "app_usage_sessions",
        ):
            connection.execute(f"DELETE FROM {table} WHERE user_key = ?", (user_key,))


def cleanup() -> None:
    settings = get_settings()
    raw_cutoff = (
        datetime.now(timezone.utc)
        - timedelta(days=settings.observability_raw_retention_days)
    ).isoformat()
    aggregate_cutoff = (
        datetime.now(timezone.utc)
        - timedelta(days=settings.observability_aggregate_retention_days)
    ).date().isoformat()
    incident_cutoff = (datetime.now(timezone.utc) - timedelta(days=180)).isoformat()
    with transaction() as connection:
        connection.execute(
            "DELETE FROM activity_events WHERE occurred_at < ?", (raw_cutoff,)
        )
        connection.execute(
            "DELETE FROM performance_events WHERE occurred_at < ?", (raw_cutoff,)
        )
        connection.execute(
            "DELETE FROM app_usage_sessions WHERE started_at < ?", (raw_cutoff,)
        )
        connection.execute(
            "DELETE FROM productivity_daily WHERE day < ?", (aggregate_cutoff,)
        )
        connection.execute(
            "DELETE FROM runtime_incidents WHERE occurred_at < ?", (incident_cutoff,)
        )
