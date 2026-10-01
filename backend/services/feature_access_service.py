"""Per-database-principal feature preferences and access checks."""
from __future__ import annotations

import hashlib
from typing import Any

from database import sqlite_store
from services.connection_service import sessions
from config import get_settings


FEATURES: tuple[dict[str, Any], ...] = (
    {"key": "query_builder", "label": "Query Builder", "tab": "builder", "default_enabled": True},
    {"key": "sp_diagram", "label": "SP Diagram", "tab": "sp", "default_enabled": True},
    {"key": "sp_viewer", "label": "SP Viewer", "tab": "sp-viewer", "default_enabled": True},
    {"key": "sp_builder", "label": "SP Builder", "tab": "sp-builder", "default_enabled": False},
    {"key": "schema_explorer", "label": "Schema Explorer", "tab": "schema-explorer", "default_enabled": False},
    {"key": "insights", "label": "Insights", "tab": "insights", "default_enabled": False},
    {"key": "ai_assistant", "label": "AI Assistant", "tab": "ai-assistant", "default_enabled": False},
    {"key": "sp_profiler", "label": "Stored Procedure Profiler", "tab": "sp-profiler", "default_enabled": True},
    {
        "key": "daily_workspace_v3",
        "label": "Daily Workspace V3",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "result_workbench",
        "label": "Result Workbench",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "query_parameters",
        "label": "Typed Query Parameters",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "query_accuracy_gate",
        "label": "Query Accuracy Gate",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "query_performance_lab",
        "label": "Query Performance Lab",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "query_history_v2",
        "label": "Semantic Query History",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "query_automation",
        "label": "Read-only Query Automation",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "global_navigation",
        "label": "Global Navigation",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "team_query_library",
        "label": "Team Query Library",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "complex_visual_sql",
        "label": "Complex Visual SQL",
        "tab": "builder",
        "default_enabled": False,
    },
    {
        "key": "sp_regression_testing",
        "label": "SP Regression Testing",
        "tab": "sp-profiler",
        "default_enabled": False,
    },
)
FEATURE_KEYS = frozenset(str(item["key"]) for item in FEATURES)
ROADMAP_FEATURE_KEYS = frozenset({
    "daily_workspace_v3",
    "result_workbench",
    "query_parameters",
    "query_accuracy_gate",
    "query_performance_lab",
    "query_history_v2",
    "query_automation",
    "global_navigation",
    "team_query_library",
    "complex_visual_sql",
    "sp_regression_testing",
})


def _default_enabled(definition: dict[str, Any]) -> bool:
    key = str(definition["key"])
    if (
        key in ROADMAP_FEATURE_KEYS
        and get_settings().roadmap_features_default_enabled
    ):
        return True
    return bool(definition["default_enabled"])


def resolve_identity(session_id: str) -> dict[str, str]:
    info = sessions.get(session_id)
    cached = info.get("user_identity")
    if isinstance(cached, dict):
        return cached

    # Lightweight router/unit fixtures and legacy in-process integrations may
    # expose only the session's server/database metadata. Production sessions
    # always have an operation lock and are resolved authoritatively below.
    if "operation_lock" not in info:
        server = str(info.get("server", "test-server"))
        display = str(info.get("user", "database-principal"))
        identity = {
            "key": hashlib.sha256(f"{server.casefold()}\0{display}".encode("utf-8")).hexdigest(),
            "display_name": display,
            "database_user": display,
            "server": server,
        }
        info["user_identity"] = identity
        return identity

    with sessions.connection_scope(session_id) as connection:
        cursor = connection.cursor()
        try:
            row = cursor.execute(
                """SELECT
                       COALESCE(CONVERT(nvarchar(256), SERVERPROPERTY('ServerName')), @@SERVERNAME),
                       SUSER_SNAME(),
                       USER_NAME(),
                       SUSER_SID()"""
            ).fetchone()
        finally:
            cursor.close()

    server = str(row[0] or info.get("server") or "")
    login_name = str(row[1] or "")
    database_user = str(row[2] or "")
    sid_value = row[3]
    if isinstance(sid_value, memoryview):
        sid_value = sid_value.tobytes()
    if isinstance(sid_value, (bytes, bytearray)):
        sid = bytes(sid_value).hex()
    else:
        sid = str(sid_value or login_name or database_user)
    user_key = hashlib.sha256(
        f"{server.casefold()}\0{sid}".encode("utf-8")
    ).hexdigest()
    identity = {
        "key": user_key,
        "display_name": login_name or database_user or "SQL Server user",
        "database_user": database_user,
        "server": server,
    }
    info["user_identity"] = identity
    return identity


def _available(feature_key: str) -> tuple[bool, str | None]:
    if get_settings().safe_mode and feature_key != "query_builder":
        return False, "This workspace is temporarily unavailable in Safe Mode."
    if feature_key == "schema_explorer" and not get_settings().schema_explorer_enabled:
        return False, "Schema Explorer is disabled by deployment policy."
    if feature_key == "ai_assistant" and not get_settings().ai_assistant_enabled:
        return False, "AI Assistant is disabled by deployment policy."
    if feature_key == "sp_profiler" and not get_settings().sp_profiler_enabled:
        return False, "Stored Procedure Profiler is disabled by deployment policy."
    if (
        feature_key == "daily_workspace_v3"
        and not get_settings().daily_workspace_v3_enabled
    ):
        return False, "Daily Workspace V3 is disabled by deployment policy."
    if (
        feature_key == "result_workbench"
        and not get_settings().result_workbench_enabled
    ):
        return False, "Result Workbench is disabled by deployment policy."
    if (
        feature_key == "query_parameters"
        and not get_settings().query_parameters_enabled
    ):
        return False, "Typed Query Parameters are disabled by deployment policy."
    if (
        feature_key == "query_accuracy_gate"
        and not get_settings().query_accuracy_gate_enabled
    ):
        return False, "Query Accuracy Gate is disabled by deployment policy."
    if (
        feature_key == "query_performance_lab"
        and not get_settings().query_performance_lab_enabled
    ):
        return False, "Query Performance Lab is disabled by deployment policy."
    roadmap_flags = {
        "query_history_v2": (
            get_settings().query_history_v2_enabled,
            "Semantic Query History",
        ),
        "query_automation": (
            get_settings().query_automation_enabled,
            "Read-only Query Automation",
        ),
        "global_navigation": (
            get_settings().global_navigation_enabled,
            "Global Navigation",
        ),
        "team_query_library": (
            get_settings().team_query_library_enabled,
            "Team Query Library",
        ),
        "complex_visual_sql": (
            get_settings().complex_visual_sql_enabled,
            "Complex Visual SQL",
        ),
        "sp_regression_testing": (
            get_settings().sp_regression_testing_enabled,
            "SP Regression Testing",
        ),
    }
    if feature_key in roadmap_flags and not roadmap_flags[feature_key][0]:
        return False, f"{roadmap_flags[feature_key][1]} is disabled by deployment policy."
    if (
        feature_key == "team_query_library"
        and get_settings().team_identity_mode != "unique_sql_principal"
    ):
        return (
            False,
            "Team Query Library requires an operator-attested unique SQL principal per human or an approved upstream identity provider.",
        )
    return True, None


def get_preferences(session_id: str) -> dict[str, Any]:
    identity = resolve_identity(session_id)
    saved = sqlite_store.get_feature_preferences(identity["key"])
    features: list[dict[str, Any]] = []
    roadmap_capabilities = {
        "daily_workspace_v3": get_settings().daily_workspace_v3_enabled,
        "result_workbench": get_settings().result_workbench_enabled,
        "query_parameters": get_settings().query_parameters_enabled,
        "query_accuracy_gate": get_settings().query_accuracy_gate_enabled,
        "query_performance_lab": get_settings().query_performance_lab_enabled,
        "query_history_v2": get_settings().query_history_v2_enabled,
        "query_automation": get_settings().query_automation_enabled,
        "global_navigation": get_settings().global_navigation_enabled,
        "team_query_library": get_settings().team_query_library_enabled,
        "complex_visual_sql": get_settings().complex_visual_sql_enabled,
        "sp_regression_testing": get_settings().sp_regression_testing_enabled,
    }
    for definition in FEATURES:
        key = str(definition["key"])
        if key in roadmap_capabilities and not roadmap_capabilities[key]:
            # Roadmap preferences are not exposed before the deployment
            # capability exists; this avoids pre-enabling a future rollout.
            continue
        available, unavailable_reason = _available(key)
        default_enabled = _default_enabled(definition)
        enabled = (
            True
            if get_settings().safe_mode and key == "query_builder"
            else bool(saved.get(key, default_enabled)) and available
        )
        features.append({
            **definition,
            "default_enabled": default_enabled,
            "enabled": enabled,
            "available": available,
            "unavailable_reason": unavailable_reason,
        })
    return {"user": identity, "features": features}


def update_preferences(session_id: str, preferences: dict[str, bool]) -> dict[str, Any]:
    unknown = set(preferences) - FEATURE_KEYS
    if unknown:
        raise ValueError("Unknown feature setting: " + ", ".join(sorted(unknown)))
    if (
        preferences.get("daily_workspace_v3")
        and not get_settings().daily_workspace_v3_enabled
    ):
        raise ValueError(
            "Daily Workspace V3 is unavailable in this deployment."
        )
    if (
        preferences.get("result_workbench")
        and not get_settings().result_workbench_enabled
    ):
        raise ValueError(
            "Result Workbench is unavailable in this deployment."
        )
    if (
        preferences.get("query_parameters")
        and not get_settings().query_parameters_enabled
    ):
        raise ValueError(
            "Typed Query Parameters are unavailable in this deployment."
        )
    if (
        preferences.get("query_accuracy_gate")
        and not get_settings().query_accuracy_gate_enabled
    ):
        raise ValueError(
            "Query Accuracy Gate is unavailable in this deployment."
        )
    if (
        preferences.get("query_performance_lab")
        and not get_settings().query_performance_lab_enabled
    ):
        raise ValueError(
            "Query Performance Lab is unavailable in this deployment."
        )
    future_flags = {
        "query_history_v2": (
            get_settings().query_history_v2_enabled,
            "Semantic Query History",
        ),
        "query_automation": (
            get_settings().query_automation_enabled,
            "Read-only Query Automation",
        ),
        "global_navigation": (
            get_settings().global_navigation_enabled,
            "Global Navigation",
        ),
        "team_query_library": (
            get_settings().team_query_library_enabled,
            "Team Query Library",
        ),
        "complex_visual_sql": (
            get_settings().complex_visual_sql_enabled,
            "Complex Visual SQL",
        ),
        "sp_regression_testing": (
            get_settings().sp_regression_testing_enabled,
            "SP Regression Testing",
        ),
    }
    for key, (available, label) in future_flags.items():
        if preferences.get(key) and not available:
            raise ValueError(f"{label} is unavailable in this deployment.")
        if preferences.get(key):
            runtime_available, reason = _available(key)
            if not runtime_available:
                raise ValueError(reason or f"{label} is unavailable.")
    identity = resolve_identity(session_id)
    saved = sqlite_store.get_feature_preferences(identity["key"])
    current = {
        str(item["key"]): bool(
            saved.get(str(item["key"]), _default_enabled(item))
        )
        for item in FEATURES
    }
    current.update({key: bool(value) for key, value in preferences.items()})
    sqlite_store.replace_feature_preferences(identity["key"], current)
    return get_preferences(session_id)


def is_enabled(session_id: str, feature_key: str) -> bool:
    if feature_key not in FEATURE_KEYS:
        return False
    response = get_preferences(session_id)
    return any(
        item["key"] == feature_key and item["enabled"] and item["available"]
        for item in response["features"]
    )


def require_feature(session_id: str, feature_key: str) -> None:
    if not is_enabled(session_id, feature_key):
        raise PermissionError(
            f"{next((item['label'] for item in FEATURES if item['key'] == feature_key), feature_key)} "
            "is disabled in Feature Settings."
        )
