"""Business rules for local analytics and internal application diagnostics."""
from __future__ import annotations

import os
import platform
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from config import get_settings
from database import maintenance, runtime_store
from models.app_center import ActivityEventIn, PerformanceEventIn
from services.connection_service import sessions
from services.feature_access_service import resolve_identity

def identity_context(session_id: str) -> tuple[dict[str, str], dict[str, Any]]:
    identity = resolve_identity(session_id)
    info = sessions.get(session_id)
    return identity, info


def preferences(session_id: str) -> dict[str, Any]:
    identity, _ = identity_context(session_id)
    return {
        "user": identity,
        **runtime_store.get_preferences(identity["key"]),
        "raw_retention_days": get_settings().observability_raw_retention_days,
        "aggregate_retention_days": get_settings().observability_aggregate_retention_days,
        "local_only": True,
    }


def update_preferences(
    session_id: str,
    *,
    enabled: bool,
    notice_acknowledged: bool,
    idle_threshold_seconds: int,
) -> dict[str, Any]:
    identity, _ = identity_context(session_id)
    result = runtime_store.update_preferences(
        identity["key"],
        enabled=enabled,
        notice_acknowledged=notice_acknowledged,
        idle_threshold_seconds=idle_threshold_seconds,
    )
    return {
        "user": identity,
        **result,
        "raw_retention_days": get_settings().observability_raw_retention_days,
        "aggregate_retention_days": get_settings().observability_aggregate_retention_days,
        "local_only": True,
    }


def _event_saving(
    user_key: str,
    event: ActivityEventIn,
    baselines: dict[str, int],
) -> float:
    baseline = baselines.get(event.event_type)
    if baseline is None or event.outcome != "success":
        return 0.0
    workflow_key = event.workflow_key
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    if runtime_store.workflow_recently_credited(
        user_key, event.event_type, workflow_key, cutoff
    ):
        return 0.0
    multiplier = max(0, event.count - 1) if event.event_type == "tables_bulk_added" else 1
    if multiplier == 0:
        return 0.0
    measured = (event.duration_ms or 0.0) / 1000.0
    return round(max(0.0, baseline * multiplier - measured), 2)


def record_events(
    session_id: str, events: Iterable[ActivityEventIn | PerformanceEventIn]
) -> dict[str, int]:
    identity, info = identity_context(session_id)
    prefs = runtime_store.get_preferences(identity["key"])
    if not prefs["enabled"] or not get_settings().observability_enabled:
        return {"accepted": 0}
    accepted = 0
    baselines = runtime_store.get_baselines(identity["key"])
    for event in events:
        if isinstance(event, PerformanceEventIn):
            runtime_store.record_performance(
                user_key=identity["key"],
                client_session_id=event.client_session_id,
                metric=event.metric,
                component=event.component,
                value=event.value,
                unit=event.unit,
                outcome=event.outcome,
                route_template=event.route_template,
                response_size_bucket=event.response_size_bucket,
                correlation_id=event.correlation_id,
                occurred_at=event.occurred_at,
            )
            accepted += 1
            continue
        if event.event_type.startswith("app_session_"):
            is_new_session = runtime_store.upsert_usage_session(
                session_id=event.client_session_id,
                user_key=identity["key"],
                surface=event.surface,
                app_version=event.app_version or get_settings().app_version,
                active_seconds=event.active_seconds,
                idle_seconds=event.idle_seconds,
                event_type=event.event_type,
                recovered=event.recovered,
            )
            event_day = (
                event.occurred_at or datetime.now(timezone.utc).isoformat()
            )[:10]
            if event.event_type == "app_session_started" and is_new_session:
                runtime_store.increment_daily_session(identity["key"], event_day)
            if event.event_type == "app_session_heartbeat":
                runtime_store.update_daily_time(
                    identity["key"],
                    event_day,
                    event.active_seconds,
                    event.idle_seconds,
                )
            accepted += 1
            continue
        saving = _event_saving(identity["key"], event, baselines)
        runtime_store.record_activity(
            user_key=identity["key"],
            client_session_id=event.client_session_id,
            event_type=event.event_type,
            workspace=event.workspace,
            outcome=event.outcome,
            server_name=identity.get("server") or str(info.get("server", "")),
            database_name=str(info.get("database", "")),
            object_name=event.object_name,
            correlation_id=event.correlation_id,
            workflow_key=event.workflow_key,
            duration_ms=event.duration_ms,
            count_value=event.count,
            estimated_saved_seconds=saving,
            detail=event.detail,
            occurred_at=event.occurred_at,
        )
        accepted += 1
    return {"accepted": accepted}


def _range(days: int, date_from: Optional[str], date_to: Optional[str]) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    try:
        start = (
            datetime.fromisoformat(date_from.replace("Z", "+00:00"))
            if date_from
            else now - timedelta(days=days)
        )
        end = (
            datetime.fromisoformat(date_to.replace("Z", "+00:00"))
            if date_to
            else now + timedelta(seconds=1)
        )
    except ValueError as exc:
        raise ValueError("Dates must be ISO-8601 values.") from exc
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    if end <= start or end - start > timedelta(days=401):
        raise ValueError("Select a valid range of 400 days or less.")
    return start.astimezone(timezone.utc).isoformat(), end.astimezone(timezone.utc).isoformat()


def productivity(
    session_id: str, *, days: int, date_from: Optional[str], date_to: Optional[str]
) -> dict[str, Any]:
    identity, _ = identity_context(session_id)
    since, until = _range(days, date_from, date_to)
    response = runtime_store.productivity_summary(identity["key"], since, until)
    response["baselines"] = runtime_store.get_baselines(identity["key"])
    response["default_baselines"] = dict(runtime_store.DEFAULT_BASELINES)
    response["baseline_version"] = 1
    return response


def performance(
    session_id: str, *, days: int, date_from: Optional[str], date_to: Optional[str]
) -> dict[str, Any]:
    identity, _ = identity_context(session_id)
    since, until = _range(days, date_from, date_to)
    return runtime_store.performance_summary(identity["key"], since, until)


def activity(
    session_id: str,
    *,
    days: int,
    date_from: Optional[str],
    date_to: Optional[str],
    limit: int,
    before: Optional[str],
) -> dict[str, Any]:
    identity, _ = identity_context(session_id)
    since, until = _range(days, date_from, date_to)
    items = runtime_store.list_activity(
        identity["key"], since=since, until=until, limit=limit, before=before
    )
    return {
        "items": items,
        "next_cursor": items[-1]["occurred_at"] if len(items) == limit else None,
        "from": since,
        "to": until,
    }


def baselines(session_id: str) -> dict[str, int]:
    identity, _ = identity_context(session_id)
    return runtime_store.get_baselines(identity["key"])


def update_baselines(session_id: str, values: dict[str, int]) -> dict[str, int]:
    unknown = set(values) - set(runtime_store.DEFAULT_BASELINES)
    if unknown:
        raise ValueError("Unsupported productivity baseline: " + ", ".join(sorted(unknown)))
    merged = dict(runtime_store.DEFAULT_BASELINES)
    merged.update(values)
    identity, _ = identity_context(session_id)
    return runtime_store.replace_baselines(identity["key"], merged)


def delete_my_data(session_id: str) -> None:
    identity, _ = identity_context(session_id)
    runtime_store.delete_observability_data(identity["key"])


def export_my_data(session_id: str) -> dict[str, Any]:
    identity, _ = identity_context(session_id)
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "principal": {
            "display_name": identity.get("display_name", ""),
            "server": identity.get("server", ""),
        },
        "preferences": preferences(session_id),
        "baselines": runtime_store.get_baselines(identity["key"]),
        "data": runtime_store.export_observability_data(identity["key"]),
        "privacy": {
            "local_only": True,
            "contains_sql": False,
            "contains_credentials": False,
            "contains_parameters_or_values": False,
            "contains_result_rows": False,
            "contains_ai_prompts_or_responses": False,
        },
    }


def _parser_health() -> tuple[str, str]:
    try:
        with urllib.request.urlopen(
            f"{get_settings().tsql_parser_url}/health", timeout=0.8
        ) as response:
            return ("healthy", f"HTTP {response.status}") if response.status == 200 else (
                "degraded",
                f"HTTP {response.status}",
            )
    except Exception:
        return "unavailable", "Parser health endpoint did not respond."


def _reliability(user_key: str, *, days: int, until: str) -> dict[str, Any]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    samples = runtime_store.reliability_samples(user_key, since, until)
    incidents = runtime_store.recent_incidents(user_key, since)
    recovery_attempts = [item for item in incidents if item["recovery_attempted"]]
    recovery_rate = (
        sum(1 for item in recovery_attempts if item["recovery_succeeded"])
        / len(recovery_attempts)
        if recovery_attempts
        else None
    )
    enough_data = (
        samples["sessions"] >= 5
        and samples["health_samples"] >= 20
        and samples["response_samples"] >= 20
        and samples["crash_free_rate"] is not None
        and samples["healthy_component_rate"] is not None
        and samples["responsive_sample_rate"] is not None
    )
    score = None
    if enough_data:
        score = round(
            50 * samples["crash_free_rate"]
            + 20 * samples["healthy_component_rate"]
            + 20 * samples["responsive_sample_rate"]
            + 10 * (recovery_rate if recovery_rate is not None else 1.0)
        )
    return {
        "score": score,
        "period_days": days,
        **samples,
        "minimum_sessions": 5,
        "minimum_health_samples": 20,
        "minimum_response_samples": 20,
        "recovery_success_rate": recovery_rate,
        "incidents": incidents[:10],
    }


def health_details(session_id: Optional[str]) -> dict[str, Any]:
    from contracts import API_CONTRACT_VERSION, PARSER_CONTRACT_VERSION
    checked_at = datetime.now(timezone.utc).isoformat()
    sqlite_started = time.perf_counter()
    sqlite_ok, sqlite_message = maintenance.integrity_check(full=False)
    sqlite_ms = round((time.perf_counter() - sqlite_started) * 1000, 1)
    parser_state, parser_message = _parser_health()
    components: list[dict[str, Any]] = [
        {
            "key": "backend",
            "label": "Application API",
            "status": "healthy",
            "message": "FastAPI is responding.",
        },
        {
            "key": "parser",
            "label": "T-SQL parser",
            "status": parser_state,
            "message": parser_message,
        },
        {
            "key": "sqlite",
            "label": "Local application data",
            "status": "healthy" if sqlite_ok else "unavailable",
            "message": sqlite_message,
            "latency_ms": sqlite_ms,
        },
        {
            "key": "background_tasks",
            "label": "Background tasks",
            "status": "healthy",
            "message": "Task registry is available.",
        },
    ]
    identity: Optional[dict[str, str]] = None
    if session_id:
        try:
            identity, info = identity_context(session_id)
            components.append(
                {
                    "key": "sql_server",
                    "label": "SQL Server session",
                    "status": "healthy",
                    "message": f"Session available for {info.get('database', '')}.",
                }
            )
        except KeyError:
            components.append(
                {
                    "key": "sql_server",
                    "label": "SQL Server session",
                    "status": "unavailable",
                    "message": "Reconnect to SQL Server.",
                }
            )
    priority = {"healthy": 0, "unknown": 1, "degraded": 2, "recovering": 3, "unavailable": 4}
    overall = max(components, key=lambda item: priority[item["status"]])["status"]
    response: dict[str, Any] = {
        "status": overall,
        "checked_at": checked_at,
        "surface": "desktop" if get_settings().desktop_token else "web",
        "app_version": get_settings().app_version,
        "compatibility": {
            "api_contract_version": API_CONTRACT_VERSION,
            "parser_contract_version": PARSER_CONTRACT_VERSION,
            "release_set_required": True,
        },
        "components": components,
        "system": {
            "platform": platform.system(),
            "platform_release": platform.release(),
            "python": platform.python_version(),
            "pid": os.getpid(),
        },
    }
    if identity:
        response["reliability"] = _reliability(
            identity["key"], days=7, until=checked_at
        )
        response["reliability_comparison"] = _reliability(
            identity["key"], days=30, until=checked_at
        )
    else:
        response["reliability"] = {"score": None, "period_days": 7}
        response["reliability_comparison"] = {"score": None, "period_days": 30}
    return response


def diagnostic_manifest(session_id: Optional[str]) -> dict[str, Any]:
    health = health_details(session_id)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "privacy": {
            "contains_sql": False,
            "contains_credentials": False,
            "contains_result_rows": False,
            "contains_crash_dumps": False,
        },
        "health": health,
        "configuration": {
            "query_timeout_seconds": get_settings().query_timeout_seconds,
            "max_query_rows": get_settings().max_query_rows,
            "raw_retention_days": get_settings().observability_raw_retention_days,
            "aggregate_retention_days": get_settings().observability_aggregate_retention_days,
            "schema_explorer_enabled": get_settings().schema_explorer_enabled,
            "ai_assistant_enabled": get_settings().ai_assistant_enabled,
            "ai_history_retention_days": get_settings().ai_history_retention_days,
        },
    }
