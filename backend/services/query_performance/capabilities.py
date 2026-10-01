"""Permission-aware Query Performance capability discovery."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

import pyodbc

from config import get_settings

_CAPABILITY_SQL = """
SELECT
    CONVERT(nvarchar(256), SERVERPROPERTY('Edition')),
    CONVERT(nvarchar(128), SERVERPROPERTY('ProductVersion')),
    TRY_CONVERT(int, SERVERPROPERTY('EngineEdition')),
    TRY_CONVERT(int, SERVERPROPERTY('ProductMajorVersion')),
    (SELECT compatibility_level FROM sys.databases WHERE name = DB_NAME()),
    COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'SHOWPLAN'), 0),
    COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DEFINITION'), 0),
    COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DATABASE STATE'), 0),
    COALESCE(HAS_PERMS_BY_NAME(NULL, NULL, 'VIEW SERVER STATE'), 0),
    COALESCE(HAS_PERMS_BY_NAME(
        DB_NAME(), 'DATABASE', 'VIEW DATABASE PERFORMANCE STATE'
    ), 0),
    COALESCE(HAS_PERMS_BY_NAME(
        NULL, NULL, 'VIEW SERVER PERFORMANCE STATE'
    ), 0)
"""

_QUERY_STORE_SQL = """
SELECT
    COALESCE(actual_state_desc, ''),
    COALESCE(desired_state_desc, ''),
    COALESCE(query_capture_mode_desc, ''),
    COALESCE(wait_stats_capture_mode_desc, ''),
    TRY_CONVERT(bigint, readonly_reason),
    TRY_CONVERT(int, interval_length_minutes)
FROM sys.database_query_store_options
"""


def _item(
    *,
    status: str,
    available: bool,
    implemented: bool,
    permission_required: str | None = None,
    permission_granted: bool | None = None,
    reason: str = "",
    limitations: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "available": available,
        "implemented": implemented,
        "permission_required": permission_required,
        "permission_granted": permission_granted,
        "reason": reason,
        "limitations": limitations or [],
    }


def parser_health() -> tuple[bool, str | None, str]:
    try:
        with urllib.request.urlopen(
            f"{get_settings().tsql_parser_url}/health",
            timeout=0.8,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
        version = str(payload.get("parser") or "").strip()
        if not version:
            return False, None, "The parser health response has no version."
        return True, version, ""
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ):
        return False, None, "The T-SQL parser is unavailable."


def read(
    connection: pyodbc.Connection,
    *,
    scope: dict[str, Any],
    context_generation: int,
    parser_available: bool,
    parser_version: str | None,
    parser_reason: str,
) -> dict[str, Any]:
    cursor = connection.cursor()
    try:
        row = cursor.execute(_CAPABILITY_SQL).fetchone()
        if row is None:
            raise pyodbc.Error("Capability query returned no row.")
        edition = str(row[0] or "")
        product_version = str(row[1] or "")
        engine_edition = int(row[2] or 0)
        server_major = int(row[3]) if row[3] is not None else None
        compatibility = int(row[4]) if row[4] is not None else None
        showplan = bool(row[5])
        view_definition = bool(row[6])
        view_database_state = bool(row[7])
        view_server_state = bool(row[8])
        view_database_performance = bool(row[9])
        view_server_performance = bool(row[10])
        performance_state = any((
            view_database_state,
            view_server_state,
            view_database_performance,
            view_server_performance,
        ))

        query_store = {
            "actual_state": "",
            "desired_state": "",
            "capture_mode": "",
            "wait_stats_capture_mode": "",
            "readonly_reason": None,
            "interval_length_minutes": None,
            "limitations": [],
        }
        if performance_state:
            try:
                query_store_row = cursor.execute(_QUERY_STORE_SQL).fetchone()
                if query_store_row is not None:
                    query_store.update({
                        "actual_state": str(query_store_row[0] or ""),
                        "desired_state": str(query_store_row[1] or ""),
                        "capture_mode": str(query_store_row[2] or ""),
                        "wait_stats_capture_mode": str(
                            query_store_row[3] or ""
                        ),
                        "readonly_reason": (
                            int(query_store_row[4])
                            if query_store_row[4] is not None
                            else None
                        ),
                        "interval_length_minutes": (
                            int(query_store_row[5])
                            if query_store_row[5] is not None
                            else None
                        ),
                    })
            except pyodbc.Error:
                query_store["limitations"].append(
                    "Query Store state could not be read with current visibility."
                )
        else:
            query_store["limitations"].append(
                "Performance-state permission is required to inspect Query Store."
            )
    finally:
        cursor.close()

    platform = (
        "azure_sql_database"
        if engine_edition == 5
        else "azure_managed_instance"
        if engine_edition == 8
        else "sqlserver"
    )
    query_store_on = query_store["actual_state"].upper() in {
        "READ_WRITE", "READ_ONLY"
    }
    query_store_reason = (
        "Query Store state is not permission-visible."
        if not performance_state
        else "Query Store is not enabled for readable history."
        if not query_store_on
        else ""
    )
    wait_store_on = (
        str(query_store["wait_stats_capture_mode"]).upper() == "ON"
    )
    metadata_status = "available" if view_definition else "partial"
    metadata_reason = (
        ""
        if view_definition
        else "Only metadata visible through current object permissions is covered."
    )
    settings = get_settings()
    environment = str(scope["environment"])
    estimated_environment_allowed = environment in {
        "development",
        "test",
        "staging",
    }
    estimated_available = (
        parser_available and showplan and estimated_environment_allowed
    )
    actual_environment_allowed = environment != "unclassified"
    actual_available = (
        settings.query_performance_actual_plan_enabled
        and parser_available
        and showplan
        and actual_environment_allowed
    )
    if estimated_available:
        estimated_status = "available"
        estimated_reason = ""
    elif not estimated_environment_allowed:
        estimated_status = "disabled_by_policy"
        estimated_reason = (
            "Estimated plan capture is limited to development, test, and "
            "staging in this rollout."
        )
    elif not showplan:
        estimated_status = "unavailable"
        estimated_reason = "SHOWPLAN permission is required."
    else:
        estimated_status = "unavailable"
        estimated_reason = (
            "Estimated plan capture requires the T-SQL parser."
        )
    capabilities = {
        "parser": _item(
            status="available" if parser_available else "unavailable",
            available=parser_available,
            implemented=True,
            reason=parser_reason,
        ),
        "static_analysis": _item(
            status="available" if parser_available else "unavailable",
            available=parser_available,
            implemented=True,
            reason=(
                ""
                if parser_available
                else "Static analysis requires the T-SQL parser."
            ),
        ),
        "estimated_plan": _item(
            status=estimated_status,
            available=estimated_available,
            implemented=True,
            permission_required="SHOWPLAN",
            permission_granted=showplan,
            reason=estimated_reason,
            limitations=[
                "Estimated SHOWPLAN compiles but does not execute the query.",
                "Capture uses a short-lived owned connection that is always closed.",
            ],
        ),
        "actual_plan": _item(
            status=(
                "available"
                if actual_available
                else "disabled_by_policy"
                if (
                    not settings.query_performance_actual_plan_enabled
                    or not actual_environment_allowed
                )
                else "unavailable"
            ),
            available=actual_available,
            implemented=True,
            permission_required="SHOWPLAN",
            permission_granted=showplan,
            reason=(
                ""
                if actual_available
                else "Actual plan capture is disabled by operator policy."
                if not settings.query_performance_actual_plan_enabled
                else "Actual plan capture requires an explicitly classified environment."
                if not actual_environment_allowed
                else "SHOWPLAN permission and the T-SQL parser are required."
            ),
            limitations=[
                "Every actual capture requires a short-lived, one-use per-run confirmation.",
                "Running a query can affect cache, locks, tempdb, and server load.",
                "Result values are drained under strict ceilings and are never retained.",
            ],
        ),
        "query_store": _item(
            status=(
                "available"
                if performance_state and query_store_on
                else "unavailable"
            ),
            available=performance_state and query_store_on,
            implemented=True,
            permission_required=(
                "VIEW DATABASE PERFORMANCE STATE or VIEW DATABASE STATE"
            ),
            permission_granted=performance_state,
            reason=query_store_reason,
            limitations=list(query_store["limitations"]),
        ),
        "wait_statistics": _item(
            status=(
                "available"
                if performance_state and query_store_on and wait_store_on
                else "partial"
                if performance_state and query_store_on
                else "unavailable"
            ),
            available=performance_state and query_store_on and wait_store_on,
            implemented=True,
            permission_required=(
                "VIEW DATABASE PERFORMANCE STATE, VIEW SERVER PERFORMANCE "
                "STATE, VIEW DATABASE STATE, or VIEW SERVER STATE"
            ),
            permission_granted=performance_state,
            reason=(
                ""
                if performance_state and query_store_on and wait_store_on
                else "Query Store wait-stat capture is not enabled; runtime aggregates remain available."
                if performance_state and query_store_on
                else "Performance-state permission and readable Query Store history are required."
            ),
            limitations=[
                "Wait categories are historical Query Store aggregates, not current waits."
            ],
        ),
        "index_metadata": _item(
            status=metadata_status,
            available=True,
            implemented=True,
            permission_required="VIEW DEFINITION for database-wide visibility",
            permission_granted=view_definition,
            reason=metadata_reason,
        ),
        "statistics_metadata": _item(
            status=metadata_status,
            available=True,
            implemented=True,
            permission_required="VIEW DEFINITION for database-wide visibility",
            permission_granted=view_definition,
            reason=metadata_reason,
        ),
    }
    limitations = [
        "Capability availability never authorizes a later capture by itself.",
        "Actual-plan capture is a separate explicitly confirmed action and never changes ordinary Run.",
    ]
    if not estimated_environment_allowed:
        limitations.append(
            "Estimated plan capture is disabled outside internal environments."
        )
    if not view_definition:
        limitations.append(
            "Index/statistics visibility is limited to metadata visible to the current principal."
        )
    return {
        "scope": scope,
        "context_generation": max(1, context_generation),
        "engine": "sqlserver",
        "edition": edition,
        "product_version": product_version,
        "engine_edition": engine_edition,
        "server_major_version": server_major,
        "compatibility_level": compatibility,
        "platform": platform,
        "parser_version": parser_version,
        "capabilities": capabilities,
        "query_store_state": query_store,
        "policy": {
            "deployment_enabled": True,
            "principal_enabled": True,
            "environment": environment,
            "estimated_plan_environment_allowed": (
                estimated_environment_allowed
            ),
            "actual_plan_operator_enabled": (
                settings.query_performance_actual_plan_enabled
            ),
            "actual_plan_confirmation_required": True,
            "ordinary_run_unchanged": True,
        },
        "limits": {
            "max_plan_bytes": settings.query_performance_max_plan_bytes,
            "max_operators": settings.query_performance_max_operators,
            "estimated_timeout_seconds": (
                settings.query_performance_estimated_timeout_seconds
            ),
            "actual_timeout_seconds": (
                settings.query_performance_actual_timeout_seconds
            ),
            "query_store_history_days": (
                settings.query_performance_query_store_days
            ),
            "max_query_store_intervals": (
                settings.query_performance_max_intervals
            ),
            "history_retention_days": (
                settings.query_performance_history_retention_days
            ),
            "history_max_runs": (
                settings.query_performance_history_max_runs
            ),
            "max_static_signals": 100,
        },
        "limitations": limitations,
        "captured_at": datetime.now(timezone.utc),
    }
