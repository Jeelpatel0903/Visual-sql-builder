"""SQL Server execution and metric capture provider."""
from __future__ import annotations

import hashlib
import math
import re
import statistics
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import pyodbc

from config import get_settings
from services import connection_service
from services.query_plan import parse_showplan_xml

_TIER_RANK = {"basic": 0, "plan": 1, "observed": 2, "full": 3}
_SHOWPLAN_COLUMN = "xml showplan"
_IDENTIFIER = re.compile(r"^[A-Za-z_#][A-Za-z0-9_#$@]{0,127}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _quote_ident(value: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"Invalid SQL identifier: {value!r}")
    return "[" + value.replace("]", "]]") + "]"


def _split_name(value: str) -> tuple[str, str]:
    bare = value.replace("[", "").replace("]", "").strip()
    parts = [part.strip() for part in bare.split(".") if part.strip()]
    if len(parts) == 1:
        return "dbo", parts[0]
    if len(parts) == 2:
        return parts[0], parts[1]
    raise ValueError("Use a stored procedure name in schema.name form.")


def _scalar(row: Any, index: int, default: Any = None) -> Any:
    try:
        value = row[index]
    except (IndexError, TypeError):
        return default
    return default if value is None else value


def _safe_close(value: Any) -> None:
    try:
        if value is not None:
            value.close()
    except (pyodbc.Error, AttributeError):
        pass


@dataclass
class CaptureState:
    spid: int
    capture_tier: str
    platform: str
    xe_name: Optional[str] = None
    xe_scope: Optional[str] = None
    xe_connection: Optional[pyodbc.Connection] = None
    sampler_stop: threading.Event = field(default_factory=threading.Event)
    sampler_thread: Optional[threading.Thread] = None
    samples: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    setup_ms: float = 0
    sample_ms: float = 0
    event_ingestion_ms: float = 0
    event_drop_ms: float = 0
    resource_created: Optional[Callable[[str, str], None]] = None
    resource_cleaned: Optional[Callable[[str], None]] = None


class ProfilerExecutionError(RuntimeError):
    """Carries defensible capture evidence collected before execution failed."""

    def __init__(
        self,
        cause: Exception,
        partial_result: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.partial_result = partial_result


class SqlServerProfilerProvider:
    """Captures only metrics the connected engine exposes."""

    def discover_capabilities(self, connection: pyodbc.Connection) -> dict[str, Any]:
        cursor = connection.cursor()
        try:
            row = cursor.execute(
                """SELECT
                     CONVERT(nvarchar(256), SERVERPROPERTY('Edition')),
                     CONVERT(nvarchar(128), SERVERPROPERTY('ProductVersion')),
                     TRY_CONVERT(int, SERVERPROPERTY('EngineEdition')),
                     TRY_CONVERT(int, SERVERPROPERTY('ProductMajorVersion')),
                     COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'SHOWPLAN'), 0),
                     COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DATABASE STATE'), 0),
                     COALESCE(HAS_PERMS_BY_NAME(NULL, NULL, 'VIEW SERVER STATE'), 0),
                     COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DATABASE PERFORMANCE STATE'), 0),
                     COALESCE(HAS_PERMS_BY_NAME(NULL, NULL, 'VIEW SERVER PERFORMANCE STATE'), 0),
                     COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'ALTER ANY DATABASE EVENT SESSION'), 0),
                     COALESCE(HAS_PERMS_BY_NAME(NULL, NULL, 'ALTER ANY EVENT SESSION'), 0),
                     COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE PROCEDURE'), 0)"""
            ).fetchone()
        finally:
            _safe_close(cursor)
        engine_edition = int(_scalar(row, 2, 0))
        major = int(_scalar(row, 3, 0))
        if engine_edition == 5:
            platform = "azure_sql_database"
        elif engine_edition == 8:
            platform = "azure_managed_instance"
        else:
            platform = "sqlserver"
        showplan = bool(_scalar(row, 4, 0))
        database_state = bool(_scalar(row, 5, 0))
        server_state = bool(_scalar(row, 6, 0))
        database_performance_state = bool(_scalar(row, 7, 0))
        server_performance_state = bool(_scalar(row, 8, 0))
        database_xe = bool(_scalar(row, 9, 0))
        server_xe = bool(_scalar(row, 10, 0))
        create_proc = bool(_scalar(row, 11, 0))
        live = (
            database_state
            or server_state
            or database_performance_state
            or server_performance_state
        )
        xe = database_xe if platform == "azure_sql_database" else server_xe
        tier = "full" if showplan and live and xe else (
            "observed" if showplan and live else "plan" if showplan else "basic"
        )
        limitations: list[str] = []
        if platform == "sqlserver" and major and major < 15:
            limitations.append("Stored Procedure Profiler requires SQL Server 2019 or newer.")
        if not showplan:
            limitations.append("Actual execution plans are unavailable without SHOWPLAN.")
        if not live:
            limitations.append(
                "Live waits, blocking, and memory are unavailable without performance-state permission."
            )
        if not xe:
            limitations.append(
                "Exact statement chronology and Extended Event waits are unavailable."
            )
        return {
            "engine": "sqlserver",
            "edition": str(_scalar(row, 0, "")),
            "product_version": str(_scalar(row, 1, "")),
            "engine_edition": engine_edition,
            "platform": platform,
            "highest_tier": tier,
            "actual_plans": {
                "available": showplan,
                "reason": "" if showplan else "SHOWPLAN permission is required.",
                "permission": "SHOWPLAN",
            },
            "live_profiles": {
                "available": live,
                "reason": "" if live else "Performance-state permission is required.",
                "permission": (
                    "VIEW DATABASE PERFORMANCE STATE or VIEW SERVER PERFORMANCE STATE "
                    "(VIEW DATABASE/VIEW SERVER STATE on older versions)"
                ),
            },
            "extended_events": {
                "available": xe,
                "reason": "" if xe else "Event-session permission is required.",
                "permission": (
                    "ALTER ANY DATABASE EVENT SESSION"
                    if platform == "azure_sql_database"
                    else "ALTER ANY EVENT SESSION"
                ),
            },
            "execute_draft": {
                "available": create_proc,
                "reason": "" if create_proc else "CREATE PROCEDURE permission is required.",
                "permission": "CREATE PROCEDURE",
            },
            "limitations": limitations,
            "server_major_version": major,
        }

    @staticmethod
    def resolve_tier(requested: str, capabilities: dict[str, Any]) -> str:
        highest = str(capabilities.get("highest_tier", "basic"))
        if requested == "auto":
            return highest
        return requested if _TIER_RANK[requested] <= _TIER_RANK[highest] else highest

    def parameter_metadata(
        self, connection: pyodbc.Connection, object_name: str
    ) -> list[dict[str, Any]]:
        schema, procedure = _split_name(object_name)
        cursor = connection.cursor()
        try:
            rows = cursor.execute(
                """SELECT p.name, ts.name, t.name, p.max_length, p.precision,
                          p.scale, p.is_output, p.is_readonly, p.has_default_value,
                          CONVERT(nvarchar(max), p.default_value),
                          tt.type_table_object_id, TYPE_NAME(t.system_type_id)
                   FROM sys.parameters p
                   JOIN sys.procedures pr ON pr.object_id = p.object_id
                   JOIN sys.schemas s ON s.schema_id = pr.schema_id
                   JOIN sys.types t ON t.user_type_id = p.user_type_id
                   JOIN sys.schemas ts ON ts.schema_id = t.schema_id
                   LEFT JOIN sys.table_types tt ON tt.user_type_id = t.user_type_id
                   WHERE s.name = ? AND pr.name = ? AND p.parameter_id > 0
                   ORDER BY p.parameter_id""",
                (schema, procedure),
            ).fetchall()
            output: list[dict[str, Any]] = []
            for row in rows:
                table_columns: list[dict[str, Any]] = []
                if row[10]:
                    column_rows = cursor.execute(
                        """SELECT c.name, ts.name, t.name, c.max_length,
                                  c.precision, c.scale, c.is_nullable,
                                  TYPE_NAME(t.system_type_id)
                           FROM sys.columns c
                           JOIN sys.types t ON t.user_type_id = c.user_type_id
                           JOIN sys.schemas ts ON ts.schema_id = t.schema_id
                           WHERE c.object_id = ? ORDER BY c.column_id""",
                        (row[10],),
                    ).fetchall()
                    table_columns = [
                        {
                            "name": str(item[0]),
                            "data_type": self._format_type(
                                str(item[1]), str(item[2]), item[3], item[4], item[5]
                            ),
                            "nullable": bool(item[6]),
                            "max_length": self._declared_length(
                                str(item[2]), item[3]
                            ),
                            "precision": int(item[4]) if item[4] is not None else None,
                            "scale": int(item[5]) if item[5] is not None else None,
                            "binding_type": str(item[7] or item[2]),
                        }
                        for item in column_rows
                    ]
                output.append(
                    {
                        "name": str(row[0]),
                        "data_type": self._format_type(
                            str(row[1]), str(row[2]), row[3], row[4], row[5]
                        ),
                        "has_default": bool(row[8]),
                        "default": str(row[9]) if row[9] is not None else None,
                        "is_output": bool(row[6]),
                        "is_readonly": bool(row[7]),
                        "required": not bool(row[8]),
                        "max_length": self._declared_length(str(row[2]), row[3]),
                        "precision": int(row[4]) if row[4] is not None else None,
                        "scale": int(row[5]) if row[5] is not None else None,
                        "binding_type": str(row[11] or row[2]),
                        "table_columns": table_columns,
                    }
                )
            return output
        finally:
            _safe_close(cursor)

    @staticmethod
    def _declared_length(name: str, max_length: Any) -> Optional[int]:
        raw = int(max_length or 0)
        if raw == -1:
            return None
        return raw // 2 if name.casefold() in {"nvarchar", "nchar"} else raw

    @staticmethod
    def _format_type(
        schema: str,
        name: str,
        max_length: Any,
        precision: Any,
        scale: Any,
    ) -> str:
        lower = name.casefold()
        if lower in {"varchar", "char", "varbinary", "binary"}:
            suffix = "max" if int(max_length or 0) == -1 else str(int(max_length or 0))
            return f"{name}({suffix})"
        if lower in {"nvarchar", "nchar"}:
            raw = int(max_length or 0)
            suffix = "max" if raw == -1 else str(raw // 2)
            return f"{name}({suffix})"
        if lower in {"decimal", "numeric"}:
            return f"{name}({int(precision or 18)},{int(scale or 0)})"
        if lower in {"datetime2", "datetimeoffset", "time"}:
            return f"{name}({int(scale or 7)})"
        if schema.casefold() not in {"sys", "dbo"}:
            return f"{_quote_ident(schema)}.{_quote_ident(name)}"
        return name

    def execute(
        self,
        *,
        connection_params: Any,
        database: str,
        run_id: str,
        object_name: str,
        expected_definition_hash: str,
        source_kind: str,
        temporary_source: Optional[str],
        temporary_name: Optional[str],
        parameter_definitions: list[dict[str, Any]],
        parameter_values: list[dict[str, Any]],
        execution_mode: str,
        capture_tier: str,
        capabilities: dict[str, Any],
        statements: list[dict[str, Any]],
        cancelled: Callable[[], bool],
        cursor_observer: Callable[[Optional[pyodbc.Cursor]], None],
        progress: Callable[[str, float, str], None],
        spid_observer: Optional[Callable[[Optional[int]], None]] = None,
        run_settings: Optional[dict[str, Any]] = None,
        resource_created: Optional[Callable[[str, str], None]] = None,
        resource_cleaned: Optional[Callable[[str], None]] = None,
        result_observer: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        effective = run_settings or {}
        connection: Optional[pyodbc.Connection] = None
        cursor: Optional[pyodbc.Cursor] = None
        state: Optional[CaptureState] = None
        started = time.perf_counter()
        plans: list[str] = []
        rows_returned = 0
        rows_affected = 0
        result_sets = 0
        messages: list[str] = []
        transaction_outcome = "not_started"
        server_call_ms = 0.0
        client_drain_ms = 0.0
        execution_started: Optional[float] = None
        execution_wall_ms = 0.0
        try:
            progress("preparing", 0.08, "Opening an isolated profiler connection.")
            connection = connection_service.open_connection(
                connection_params,
                database_override=database,
                application_name=f"Visual SQL Builder Profiler/{run_id[:36]}",
            )
            execution_timeout = min(
                int(effective.get("max_execution_seconds", settings.sp_profiler_max_execution_seconds)),
                settings.sp_profiler_max_execution_seconds,
            )
            cursor = connection.cursor()
            cursor.timeout = execution_timeout
            cursor_observer(cursor)
            row = cursor.execute(
                "SELECT @@SPID, DB_NAME(), CONVERT(nvarchar(256), SERVERPROPERTY('ServerName'))"
            ).fetchone()
            spid = int(row[0])
            if spid_observer:
                spid_observer(spid)
            if str(row[1]).casefold() != database.casefold():
                raise RuntimeError("The profiler connection opened in the wrong database.")
            if source_kind == "catalog":
                definition_row = cursor.execute(
                    "SELECT OBJECT_DEFINITION(OBJECT_ID(?))", (object_name,)
                ).fetchone()
                definition = str(definition_row[0]) if definition_row and definition_row[0] else ""
                if not definition or not hashlib.sha256(
                    definition.encode("utf-8")
                ).hexdigest() == expected_definition_hash:
                    raise ValueError(
                        "The deployed procedure changed after preflight. Reload it and try again."
                    )

            if source_kind == "draft":
                if not temporary_source or not temporary_name:
                    raise ValueError("Validated temporary procedure source is missing.")
                progress("preparing", 0.12, "Creating a connection-local temporary procedure.")
                create_source = re.sub(
                    r"(?is)^\s*(?:CREATE\s+OR\s+ALTER|ALTER)\s+(PROC(?:EDURE)?)\b",
                    r"CREATE \1",
                    temporary_source,
                    count=1,
                )
                create_source = re.sub(
                    r"(?im)^\s*GO(?:\s*--.*)?\s*$", "", create_source
                ).strip()
                cursor.execute(create_source)
                connection.commit()

            state = self._start_capture(
                connection_params=connection_params,
                database=database,
                spid=spid,
                capture_tier=capture_tier,
                capabilities=capabilities,
                run_id=run_id,
                sample_interval_ms=int(
                    effective.get(
                        "sample_interval_ms", settings.sp_profiler_sample_interval_ms
                    )
                ),
                resource_created=resource_created,
                resource_cleaned=resource_cleaned,
            )
            progress("capturing", 0.2, f"{capture_tier.title()} capture is ready.")

            if capture_tier in {"plan", "observed", "full"}:
                cursor.execute("SET STATISTICS XML ON")
            if execution_mode == "rollback":
                cursor.execute("BEGIN TRANSACTION")
                transaction_outcome = "rollback_pending"

            target = (
                _quote_ident(temporary_name)
                if source_kind == "draft" and temporary_name
                else ".".join(_quote_ident(part) for part in _split_name(object_name))
            )
            sql, values = self._execution_batch(
                target, parameter_definitions, parameter_values
            )
            if cancelled():
                raise InterruptedError("Profiler run was cancelled.")

            progress("running", 0.3, "The stored procedure is running.")
            execution_started = time.perf_counter()
            call_started = time.perf_counter()
            try:
                cursor.execute(sql, values)
            finally:
                server_call_ms += (time.perf_counter() - call_started) * 1000
            while True:
                if cancelled():
                    try:
                        cursor.cancel()
                    except pyodbc.Error:
                        pass
                    raise InterruptedError("Profiler run was cancelled.")
                description = list(cursor.description or [])
                if description:
                    names = [str(item[0] or "") for item in description]
                    is_plan = (
                        len(names) == 1
                        and _SHOWPLAN_COLUMN in names[0].casefold()
                    )
                    result_set_index = result_sets
                    if not is_plan and result_observer is not None:
                        result_observer(
                            {
                                "kind": "result_set_started",
                                "result_set": result_set_index,
                                "columns": [
                                    {
                                        "ordinal": ordinal,
                                        "name": str(item[0] or ""),
                                        "type": getattr(
                                            item[1], "__name__", str(item[1])
                                        ),
                                        "display_size": item[2],
                                        "internal_size": item[3],
                                        "precision": item[4],
                                        "scale": item[5],
                                        "nullable": item[6],
                                    }
                                    for ordinal, item in enumerate(description)
                                ],
                            }
                        )
                    batch_count = 0
                    while True:
                        drain_started = time.perf_counter()
                        batch = cursor.fetchmany(512)
                        client_drain_ms += (time.perf_counter() - drain_started) * 1000
                        if not batch:
                            break
                        if is_plan:
                            for item in batch:
                                if item and item[0] is not None:
                                    plans.append(str(item[0]))
                        else:
                            batch_count += len(batch)
                            if result_observer is not None:
                                result_observer(
                                    {
                                        "kind": "rows",
                                        "result_set": result_set_index,
                                        # The callback is synchronous and memory-only.
                                        # It must never retain or log these raw values.
                                        "rows": batch,
                                    }
                                )
                        if cancelled():
                            try:
                                cursor.cancel()
                            except pyodbc.Error:
                                pass
                            raise InterruptedError("Profiler run was cancelled.")
                    if not is_plan:
                        if result_observer is not None:
                            result_observer(
                                {
                                    "kind": "result_set_completed",
                                    "result_set": result_set_index,
                                    "row_count": batch_count,
                                }
                            )
                        result_sets += 1
                        rows_returned += batch_count
                elif cursor.rowcount is not None and cursor.rowcount > 0:
                    rows_affected += int(cursor.rowcount)
                call_started = time.perf_counter()
                try:
                    has_next = cursor.nextset()
                finally:
                    server_call_ms += (time.perf_counter() - call_started) * 1000
                if not has_next:
                    break
            execution_wall_ms = (time.perf_counter() - execution_started) * 1000
            if result_observer is not None:
                result_observer(
                    {
                        "kind": "execution_completed",
                        "result_set_count": result_sets,
                        "message_count": len(messages),
                    }
                )

            if capture_tier in {"plan", "observed", "full"}:
                try:
                    cursor.execute("SET STATISTICS XML OFF")
                except pyodbc.Error:
                    pass
            if execution_mode == "rollback":
                connection.rollback()
                transaction_outcome = "rolled_back"
            else:
                connection.commit()
                transaction_outcome = "committed"
            progress("finalizing", 0.78, "Normalizing captured metrics.")

            capture = self._stop_capture(state)
            state = None
            return self._build_execution_result(
                plans=plans,
                capture=capture,
                statements=statements,
                execution_wall_ms=execution_wall_ms,
                server_call_ms=server_call_ms,
                client_drain_ms=client_drain_ms,
                rows_returned=rows_returned,
                rows_affected=rows_affected,
                result_sets=result_sets,
                transaction_outcome=transaction_outcome,
                effective=effective,
                settings=settings,
                profiler_started=started,
                messages=messages,
                partial=False,
            )
        except Exception as exc:
            partial_result: Optional[dict[str, Any]] = None
            if execution_started is not None:
                execution_wall_ms = max(
                    execution_wall_ms,
                    (time.perf_counter() - execution_started) * 1000,
                )
            if connection is not None:
                try:
                    connection.rollback()
                    transaction_outcome = "rolled_back_after_error"
                except pyodbc.Error:
                    transaction_outcome = "cleanup_unverified"
            if state is not None:
                try:
                    capture = self._stop_capture(state)
                    state = None
                    capture["warnings"] = [
                        *list(capture.get("warnings") or []),
                        "Execution ended before completion; retained evidence is partial.",
                    ]
                    partial_result = self._build_execution_result(
                        plans=plans,
                        capture=capture,
                        statements=statements,
                        execution_wall_ms=execution_wall_ms,
                        server_call_ms=server_call_ms,
                        client_drain_ms=client_drain_ms,
                        rows_returned=rows_returned,
                        rows_affected=rows_affected,
                        result_sets=result_sets,
                        transaction_outcome=transaction_outcome,
                        effective=effective,
                        settings=settings,
                        profiler_started=started,
                        messages=messages,
                        partial=True,
                    )
                except Exception:
                    # Preserve the original SQL/cancellation error if capture
                    # finalization itself cannot produce a usable partial result.
                    partial_result = None
            reported_error: Exception = (
                InterruptedError("Profiler run was cancelled.")
                if cancelled()
                else exc
            )
            raise ProfilerExecutionError(reported_error, partial_result) from exc
        finally:
            cursor_observer(None)
            if spid_observer:
                spid_observer(None)
            if state is not None:
                self._stop_capture(state)
            _safe_close(cursor)
            _safe_close(connection)

    def _build_execution_result(
        self,
        *,
        plans: list[str],
        capture: dict[str, Any],
        statements: list[dict[str, Any]],
        execution_wall_ms: float,
        server_call_ms: float,
        client_drain_ms: float,
        rows_returned: int,
        rows_affected: int,
        result_sets: int,
        transaction_outcome: str,
        effective: dict[str, Any],
        settings: Any,
        profiler_started: float,
        messages: list[str],
        partial: bool,
    ) -> dict[str, Any]:
        normalized = normalize_capture(
            plans=plans,
            xe_events=list(capture.get("xe_events") or []),
            statements=statements,
            total_ms=execution_wall_ms,
            max_plan_bytes=min(
                int(effective.get("max_plan_bytes", settings.sp_profiler_max_plan_bytes)),
                settings.sp_profiler_max_plan_bytes,
            ),
            max_statements=min(
                int(
                    effective.get(
                        "max_captured_statements", settings.sp_profiler_max_statements
                    )
                ),
                settings.sp_profiler_max_statements,
            ),
        )
        xe_events = list(capture.get("xe_events") or [])
        samples = list(capture.get("samples") or [])
        if not effective.get("collect_waits", True):
            xe_events = [
                event
                for event in xe_events
                if str(event.get("name") or "") != "wait_info"
            ]
            samples = [
                {**sample, "wait_ms": 0, "wait_type": ""}
                for sample in samples
            ]
        sampled = summarize_samples(samples)
        if not effective.get("collect_waits", True):
            sampled["wait_ms"] = None
            sampled["wait_types"] = {}
        sampled["event_counts"] = (
            dict(Counter(str(event.get("name", "")) for event in xe_events))
            if xe_events
            else {}
        )
        sampled["error_numbers"] = dict(
            Counter(
                str(event.get("error_number"))
                for event in xe_events
                if event.get("error_number") is not None
            )
        )
        normalized.update(
            {
                "partial": partial or bool(normalized.get("partial")),
                "capture_tier": str(
                    capture.get("capture_tier") or "basic"
                ),
                "total_ms": execution_wall_ms,
                "execution_ms": server_call_ms,
                "execution_wall_ms": execution_wall_ms,
                "client_drain_ms": client_drain_ms,
                "rows_returned": rows_returned,
                "rows_affected": rows_affected,
                "result_sets": result_sets,
                "transaction_outcome": transaction_outcome,
                "samples_summary": sampled,
                "capture_events": [
                    {
                        key: value
                        for key, value in event.items()
                        if key
                        in {
                            "name",
                            "timestamp",
                            "duration",
                            "cpu_time",
                            "logical_reads",
                            "physical_reads",
                            "writes",
                            "row_count",
                            "wait_type",
                            "error_number",
                            "severity",
                            "attach_activity_id",
                            "attach_activity_id_xfer",
                            "query_hash",
                        }
                    }
                    for event in xe_events
                ],
                "capture_warnings": list(capture.get("warnings") or []),
                "overhead": {
                    "capture_setup_ms": float(capture.get("setup_ms") or 0),
                    "observer_sampling_ms": float(capture.get("sample_ms") or 0),
                    "event_ingestion_ms": float(
                        capture.get("event_ingestion_ms") or 0
                    ),
                    "plan_parsing_normalization_ms": normalized.pop(
                        "normalization_ms", 0
                    ),
                    "event_drop_ms": float(capture.get("event_drop_ms") or 0),
                    "profiler_wall_ms": (time.perf_counter() - profiler_started) * 1000,
                    "event_count": len(xe_events),
                    "sample_count": len(samples),
                    "plan_count": len(plans),
                    "plan_bytes": sum(len(plan.encode("utf-8")) for plan in plans),
                    "execution_perturbation": "not_measurable_without_paired_run",
                },
                "messages": messages,
            }
        )
        return normalized

    def _execution_batch(
        self,
        target: str,
        parameter_definitions: list[dict[str, Any]],
        parameter_values: list[dict[str, Any]],
    ) -> tuple[str, list[Any]]:
        provided = {
            str(item["name"]).casefold(): item.get("value")
            for item in parameter_values
        }
        declarations: list[str] = []
        inserts: list[str] = []
        clauses: list[str] = []
        values: list[Any] = []
        for ordinal, definition in enumerate(parameter_definitions):
            name = str(definition["name"])
            normalized = name if name.startswith("@") else "@" + name
            key = normalized.casefold()
            if key not in provided and not definition.get("required"):
                continue
            if key not in provided and definition.get("required"):
                raise ValueError(f"Required parameter {normalized} is missing.")
            safe_name = normalized[1:]
            if not _IDENTIFIER.fullmatch(safe_name):
                raise ValueError(f"Invalid parameter name {normalized!r}.")
            table_columns = definition.get("table_columns") or []
            if table_columns:
                variable = f"@__vsbp_tvp_{ordinal}"
                type_name = self._validated_type(str(definition["data_type"]))
                declarations.append(f"DECLARE {variable} {type_name};")
                raw_rows = provided.get(key) or []
                if not isinstance(raw_rows, list):
                    raise ValueError(f"Table-valued parameter {normalized} requires an array.")
                for raw in raw_rows:
                    if isinstance(raw, dict):
                        row_values = [raw.get(column["name"]) for column in table_columns]
                    elif isinstance(raw, (list, tuple)):
                        row_values = list(raw)
                    else:
                        row_values = [raw]
                    if len(row_values) != len(table_columns):
                        raise ValueError(
                            f"Each {normalized} row must contain {len(table_columns)} values."
                        )
                    columns = ", ".join(_quote_ident(str(item["name"])) for item in table_columns)
                    placeholders = ", ".join("?" for _ in table_columns)
                    inserts.append(
                        f"INSERT INTO {variable} ({columns}) VALUES ({placeholders});"
                    )
                    values.extend(row_values)
                clauses.append(f"{normalized} = {variable}")
                continue
            value = provided.get(key)
            if definition.get("is_output"):
                variable = f"@__vsbp_out_{ordinal}"
                type_name = self._validated_type(str(definition["data_type"]))
                declarations.append(f"DECLARE {variable} {type_name};")
                if value is not None:
                    declarations.append(f"SET {variable} = ?;")
                    values.append(value)
                clauses.append(f"{normalized} = {variable} OUTPUT")
            else:
                clauses.append(f"{normalized} = ?")
                values.append(value)
        execute = f"EXEC {target}" + ((" " + ", ".join(clauses)) if clauses else "") + ";"
        return "\n".join([*declarations, *inserts, execute]), values

    @staticmethod
    def _validated_type(value: str) -> str:
        normalized = value.strip()
        if not re.fullmatch(
            r"(?:\[[A-Za-z0-9_]+\]\.)?\[?[A-Za-z0-9_]+\]?"
            r"(?:\s*\(\s*(?:max|\d+)(?:\s*,\s*\d+)?\s*\))?",
            normalized,
            re.IGNORECASE,
        ):
            raise ValueError(f"Unsupported parameter data type {value!r}.")
        return normalized

    def _start_capture(
        self,
        *,
        connection_params: Any,
        database: str,
        spid: int,
        capture_tier: str,
        capabilities: dict[str, Any],
        run_id: str,
        sample_interval_ms: int,
        resource_created: Optional[Callable[[str, str], None]],
        resource_cleaned: Optional[Callable[[str], None]],
    ) -> CaptureState:
        started = time.perf_counter()
        state = CaptureState(
            spid=spid,
            capture_tier=capture_tier,
            platform=str(capabilities.get("platform", "sqlserver")),
            resource_created=resource_created,
            resource_cleaned=resource_cleaned,
        )
        if capture_tier in {"observed", "full"}:
            self._start_sampler(
                state, connection_params, database, sample_interval_ms
            )
        if capture_tier == "full":
            try:
                self._start_xe(state, connection_params, database, run_id)
            except (pyodbc.Error, ValueError) as exc:
                state.warnings.append("Extended Events could not be started.")
                self._stop_capture(state)
                raise ValueError(
                    "Full capture setup failed before procedure execution. "
                    "Run preflight again and choose Observed or a lower tier."
                ) from exc
        state.setup_ms = (time.perf_counter() - started) * 1000
        return state

    def _start_sampler(
        self,
        state: CaptureState,
        connection_params: Any,
        database: str,
        sample_interval_ms: int,
    ) -> None:
        interval = max(100, min(5_000, sample_interval_ms)) / 1000

        def sample() -> None:
            connection: Optional[pyodbc.Connection] = None
            cursor: Optional[pyodbc.Cursor] = None
            spent = 0.0
            try:
                connection = connection_service.open_connection(
                    connection_params,
                    database_override=database,
                    application_name="Visual SQL Builder Profiler Observer",
                )
                cursor = connection.cursor()
                while not state.sampler_stop.wait(interval):
                    started = time.perf_counter()
                    row = cursor.execute(
                        """SELECT r.cpu_time, r.total_elapsed_time, r.reads,
                                  r.logical_reads, r.writes, r.wait_time,
                                  r.wait_type, r.blocking_session_id,
                                  mg.granted_memory_kb, r.dop,
                                  COALESCE(su.user_objects_alloc_page_count, 0)
                                    + COALESCE(su.internal_objects_alloc_page_count, 0),
                                  COALESCE(su.user_objects_dealloc_page_count, 0)
                                    + COALESCE(su.internal_objects_dealloc_page_count, 0),
                                  COALESCE(lock_sample.lock_count, 0),
                                  COALESCE(profile_sample.profile_rows, 0),
                                  COALESCE(profile_sample.profile_nodes, 0)
                           FROM sys.dm_exec_requests r
                           LEFT JOIN sys.dm_exec_query_memory_grants mg
                             ON mg.session_id = r.session_id
                            AND mg.request_id = r.request_id
                           LEFT JOIN sys.dm_db_session_space_usage su
                             ON su.session_id = r.session_id
                           OUTER APPLY (
                             SELECT COUNT_BIG(*) AS lock_count
                             FROM sys.dm_tran_locks l
                             WHERE l.request_session_id = r.session_id
                           ) lock_sample
                           OUTER APPLY (
                             SELECT SUM(CONVERT(bigint, qp.row_count)) AS profile_rows,
                                    COUNT_BIG(*) AS profile_nodes
                             FROM sys.dm_exec_query_profiles qp
                             WHERE qp.session_id = r.session_id
                               AND qp.request_id = r.request_id
                           ) profile_sample
                           WHERE r.session_id = ?""",
                        (state.spid,),
                    ).fetchone()
                    spent += (time.perf_counter() - started) * 1000
                    if row:
                        sample_value = {
                                "timestamp": _utc_now(),
                                "cpu_ms": float(row[0] or 0),
                                "elapsed_ms": float(row[1] or 0),
                                "physical_reads": float(row[2] or 0),
                                "logical_reads": float(row[3] or 0),
                                "writes": float(row[4] or 0),
                                "wait_ms": float(row[5] or 0),
                                "wait_type": str(row[6] or ""),
                                "blocking_session_id": int(row[7] or 0),
                                "memory_bytes": float(row[8] or 0) * 1024,
                                "dop": int(row[9] or 0),
                                "tempdb_allocated_bytes": float(row[10] or 0) * 8192,
                                "tempdb_deallocated_bytes": float(row[11] or 0) * 8192,
                                "lock_count": int(row[12] or 0),
                                "profile_rows": float(row[13] or 0),
                                "profile_nodes": int(row[14] or 0),
                            }
                        if len(state.samples) < 100_000:
                            state.samples.append(sample_value)
                        elif not any(
                            "sampling ceiling" in warning
                            for warning in state.warnings
                        ):
                            state.warnings.append(
                                "Observer sampling reached the 100,000-sample ceiling."
                            )
            except pyodbc.Error:
                state.warnings.append(
                    "Live DMV sampling stopped because SQL Server denied or interrupted the observer."
                )
            finally:
                state.sample_ms = spent
                _safe_close(cursor)
                _safe_close(connection)

        state.sampler_thread = threading.Thread(
            target=sample,
            name=f"sp-profiler-sampler-{state.spid}",
            daemon=True,
        )
        state.sampler_thread.start()

    def _start_xe(
        self,
        state: CaptureState,
        connection_params: Any,
        database: str,
        run_id: str,
    ) -> None:
        connection = connection_service.open_connection(
            connection_params,
            database_override=database,
            application_name="Visual SQL Builder Profiler XE",
        )
        cursor = connection.cursor()
        try:
            available = {
                str(row[0])
                for row in cursor.execute(
                    """SELECT o.name
                       FROM sys.dm_xe_objects o
                       JOIN sys.dm_xe_packages p ON p.guid = o.package_guid
                       WHERE o.object_type = 'event' AND p.name = 'sqlserver'
                         AND o.name IN (
                           'sp_statement_completed','sql_statement_completed',
                           'module_start','module_end','error_reported','attention',
                           'wait_info','execution_warning','sort_warning',
                           'sql_statement_recompile',
                           'hash_spill_details','exchange_spill')"""
                ).fetchall()
            }
            available_actions = {
                str(row[0])
                for row in cursor.execute(
                    """SELECT DISTINCT o.name
                       FROM sys.dm_xe_objects o
                       JOIN sys.dm_xe_packages p ON p.guid = o.package_guid
                       WHERE o.object_type = 'action' AND p.name = 'sqlserver'
                         AND o.name IN (
                           'session_id','database_id','sql_text','query_hash',
                           'plan_handle','attach_activity_id',
                           'attach_activity_id_xfer')"""
                ).fetchall()
            }
            preferred = [
                "sp_statement_completed",
                "sql_statement_completed",
                "module_start",
                "module_end",
                "error_reported",
                "attention",
                "wait_info",
                "execution_warning",
                "sort_warning",
                "sql_statement_recompile",
                "hash_spill_details",
                "exchange_spill",
            ]
            selected = [event for event in preferred if event in available]
            if not selected:
                raise ValueError("No supported Extended Events are available.")
            name = "vsbp_" + run_id.replace("-", "")[:24]
            scope = "DATABASE" if state.platform == "azure_sql_database" else "SERVER"
            additions = []
            for event in selected:
                if "session_id" not in available_actions:
                    raise ValueError("The session_id Extended Event action is unavailable.")
                actions = ",".join(
                    f"sqlserver.{action}"
                    for action in (
                        "session_id",
                        "database_id",
                        "sql_text",
                        "query_hash",
                        "plan_handle",
                        "attach_activity_id",
                        "attach_activity_id_xfer",
                    )
                    if action in available_actions
                )
                additions.append(
                    f"ADD EVENT sqlserver.{event}"
                    f"(ACTION({actions}) WHERE (sqlserver.session_id=({int(state.spid)})))"
                )
            ddl = (
                f"CREATE EVENT SESSION [{name}] ON {scope}\n"
                + ",\n".join(additions)
                + "\nADD TARGET package0.ring_buffer"
                  "(SET max_memory=4096, max_events_limit=100000)"
                  "\nWITH (MAX_MEMORY=4096 KB, EVENT_RETENTION_MODE=ALLOW_SINGLE_EVENT_LOSS,"
                  " MAX_DISPATCH_LATENCY=1 SECONDS, TRACK_CAUSALITY=ON, STARTUP_STATE=OFF);"
            )
            cursor.execute(ddl)
            cursor.execute(f"ALTER EVENT SESSION [{name}] ON {scope} STATE = START;")
            connection.commit()
            state.xe_name = name
            state.xe_scope = scope
            state.xe_connection = connection
            if state.resource_created:
                state.resource_created(name, scope)
            connection = None
        finally:
            _safe_close(cursor)
            _safe_close(connection)

    def _stop_capture(self, state: CaptureState) -> dict[str, Any]:
        state.sampler_stop.set()
        if state.sampler_thread is not None:
            state.sampler_thread.join(timeout=2)
        xe_events: list[dict[str, Any]] = []
        if state.xe_connection is not None and state.xe_name and state.xe_scope:
            cursor = state.xe_connection.cursor()
            try:
                cursor.execute(
                    f"ALTER EVENT SESSION [{state.xe_name}] ON {state.xe_scope} STATE = STOP;"
                )
                ingestion_started = time.perf_counter()
                if state.xe_scope == "DATABASE":
                    row = cursor.execute(
                        """SELECT CONVERT(nvarchar(max), t.target_data)
                           FROM sys.dm_xe_database_session_targets t
                           JOIN sys.dm_xe_database_sessions s
                             ON s.address = t.event_session_address
                           WHERE s.name = ? AND t.target_name = 'ring_buffer'""",
                        (state.xe_name,),
                    ).fetchone()
                else:
                    row = cursor.execute(
                        """SELECT CONVERT(nvarchar(max), t.target_data)
                           FROM sys.dm_xe_session_targets t
                           JOIN sys.dm_xe_sessions s
                             ON s.address = t.event_session_address
                           WHERE s.name = ? AND t.target_name = 'ring_buffer'""",
                        (state.xe_name,),
                    ).fetchone()
                if row and row[0]:
                    xe_events = parse_xe_ring_buffer(str(row[0]))
                state.event_ingestion_ms = (
                    time.perf_counter() - ingestion_started
                ) * 1000
            except (pyodbc.Error, ET.ParseError):
                state.warnings.append(
                    "Extended Event data was partial or unavailable during finalization."
                )
            finally:
                drop_started = time.perf_counter()
                try:
                    cursor.execute(
                        f"DROP EVENT SESSION [{state.xe_name}] ON {state.xe_scope};"
                    )
                    state.xe_connection.commit()
                    if state.resource_cleaned:
                        state.resource_cleaned(state.xe_name)
                except pyodbc.Error:
                    state.warnings.append(
                        f"Temporary event session {state.xe_name} requires administrator cleanup."
                    )
                finally:
                    state.event_drop_ms = (
                        time.perf_counter() - drop_started
                    ) * 1000
                _safe_close(cursor)
                _safe_close(state.xe_connection)
        return {
            "samples": state.samples,
            "xe_events": xe_events,
            "warnings": list(dict.fromkeys(state.warnings)),
            "capture_tier": state.capture_tier,
            "setup_ms": state.setup_ms,
            "sample_ms": state.sample_ms,
            "event_ingestion_ms": state.event_ingestion_ms,
            "event_drop_ms": state.event_drop_ms,
        }


def parse_xe_ring_buffer(xml: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml)
    output: list[dict[str, Any]] = []
    for event in root.findall(".//event"):
        item: dict[str, Any] = {
            "name": event.attrib.get("name", ""),
            "timestamp": event.attrib.get("timestamp", ""),
        }
        for child in list(event):
            name = child.attrib.get("name", "")
            value_node = child.find("value")
            text_node = child.find("text")
            value = (
                value_node.text
                if value_node is not None
                else text_node.text if text_node is not None else None
            )
            if value is not None:
                item[name] = value
        output.append(item)
    return output


def _number(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def summarize_samples(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not samples:
        return {}
    waits: dict[str, int] = {}
    blocking_samples = 0
    for sample in samples:
        wait_type = str(sample.get("wait_type") or "")
        if wait_type:
            waits[wait_type] = waits.get(wait_type, 0) + 1
        if int(sample.get("blocking_session_id") or 0) > 0:
            blocking_samples += 1
    latest = samples[-1]
    return {
        "cpu_ms": max(float(item.get("cpu_ms", 0)) for item in samples),
        "wait_ms": max(float(item.get("wait_ms", 0)) for item in samples),
        "logical_reads": max(float(item.get("logical_reads", 0)) for item in samples),
        "physical_reads": max(float(item.get("physical_reads", 0)) for item in samples),
        "writes": max(float(item.get("writes", 0)) for item in samples),
        "memory_bytes": max(float(item.get("memory_bytes", 0)) for item in samples),
        "max_dop": max(int(item.get("dop", 0)) for item in samples),
        "tempdb_allocated_bytes": max(
            float(item.get("tempdb_allocated_bytes", 0)) for item in samples
        ),
        "tempdb_net_bytes": max(
            0.0,
            max(
                float(item.get("tempdb_allocated_bytes", 0))
                - float(item.get("tempdb_deallocated_bytes", 0))
                for item in samples
            ),
        ),
        "max_lock_count": max(int(item.get("lock_count", 0)) for item in samples),
        "live_profile_rows": max(
            float(item.get("profile_rows", 0)) for item in samples
        ),
        "live_profile_nodes": max(
            int(item.get("profile_nodes", 0)) for item in samples
        ),
        "wait_types": waits,
        "blocking_samples": blocking_samples,
        "last_elapsed_ms": float(latest.get("elapsed_ms", 0)),
    }


def normalize_capture(
    *,
    plans: list[str],
    xe_events: list[dict[str, Any]],
    statements: list[dict[str, Any]],
    total_ms: float,
    max_plan_bytes: int,
    max_statements: int,
) -> dict[str, Any]:
    started = time.perf_counter()
    parsed_plans: list[dict[str, Any]] = []
    plan_operations: list[dict[str, Any]] = []
    statement_lookup = {
        _normalize_sql(str(item.get("text", ""))): item for item in statements
    }
    for xml in plans:
        plan_id = f"plan-{uuid.uuid4()}"
        parsed = parse_showplan_xml(
            xml,
            plan_id=plan_id,
            max_plan_bytes=max_plan_bytes,
        )
        parsed_successfully = parsed["status"] == "parsed"
        plan = {
            "id": plan_id,
            "statement_id": None,
            "estimated": False,
            # The profiler's existing public contract uses `oversized` for
            # both byte-limit and malformed-plan partial states.
            "oversized": not parsed_successfully,
            "size_bytes": parsed["size_bytes"],
            "statement_text": parsed["statement_text"],
            "xml": parsed["xml"],
            "missing_indexes": parsed["missing_indexes"],
            "operators": parsed["operators"],
        }
        mapped = _match_statement(
            str(parsed["statement_text"]), statement_lookup
        )
        plan["statement_id"] = mapped.get("id") if mapped else None
        if parsed_successfully and mapped:
            duration = max(
                (
                    float(operator.get("elapsed_ms") or 0)
                    for operator in plan["operators"]
                    if operator.get("parent_id") is None
                ),
                default=0,
            )
            cpu = sum(
                float(operator.get("cpu_ms") or 0)
                for operator in plan["operators"]
                if operator.get("parent_id") is None
            )
            reads = sum(
                float(operator.get("logical_reads") or 0)
                for operator in plan["operators"]
            )
            plan_operations.append(
                _operation_from_statement(
                    mapped,
                    len(plan_operations) + 1,
                    duration,
                    total_ms,
                    plan_id,
                    cpu=cpu,
                    logical_reads=reads,
                    provenance="measured",
                )
            )
        parsed_plans.append(plan)

    operations = _operations_from_xe(
        xe_events, statements, total_ms
    ) if xe_events else plan_operations
    root_id = f"operation-{uuid.uuid4()}"
    operations.insert(
        0,
        {
            "id": root_id,
            "sequence": 0,
            "parent_id": None,
            "statement_id": None,
            "kind": "procedure",
            "label": "Stored procedure execution",
            "sql_text": "",
            "span": None,
            "start_offset_ms": 0,
            "duration_ms": max(0, total_ms),
            "exclusive_ms": max(0, total_ms),
            "percent_total": 100 if total_ms > 0 else 0,
            "execution_count": 1,
            "status": "completed",
            "metrics": {
                "duration": _metric(
                    max(0, total_ms), "ms", "measured", "procedure"
                )
            },
            "warning": None,
            "error": None,
            "plan_id": None,
        },
    )
    observed_ids = {item.get("statement_id") for item in operations}
    for statement in statements:
        if statement.get("id") in observed_ids:
            continue
        operations.append(
            {
                "id": f"operation-{uuid.uuid4()}",
                "sequence": len(operations) + 1,
                "parent_id": statement.get("parent_id"),
                "statement_id": statement.get("id"),
                "kind": statement.get("kind", "statement"),
                "label": statement.get("label", "Statement"),
                "sql_text": statement.get("text", ""),
                "span": statement.get("span"),
                "start_offset_ms": 0,
                "duration_ms": 0,
                "exclusive_ms": 0,
                "percent_total": 0,
                "execution_count": 0,
                "status": "not_observed",
                "metrics": {},
                "warning": "Runtime execution was not observed at the available capture tier.",
                "error": None,
                "plan_id": None,
            }
        )
    operations.sort(
        key=lambda item: (
            1 if item["status"] == "not_observed" else 0,
            item.get("start_offset_ms", 0),
            item["sequence"],
        )
    )
    for sequence, operation in enumerate(operations, 1):
        operation["sequence"] = sequence
    _resolve_parents_and_exclusive(operations, root_id, total_ms)
    partial = False
    if len(operations) > max_statements:
        operations = _aggregate_operations(operations, max_statements)
        partial = True
    attributed = _interval_union(
        [
            (
                float(item.get("start_offset_ms", 0)),
                float(item.get("start_offset_ms", 0)) + float(item.get("duration_ms", 0)),
            )
            for item in operations
            if item.get("status") == "completed"
            and item.get("kind") != "procedure"
            and item.get("duration_ms", 0) > 0
        ]
    )
    return {
        "operations": operations,
        "plans": parsed_plans,
        "partial": partial or any(item.get("oversized") for item in parsed_plans),
        "unattributed_ms": max(0.0, total_ms - attributed),
        "normalization_ms": (time.perf_counter() - started) * 1000,
    }


def _resolve_parents_and_exclusive(
    operations: list[dict[str, Any]], root_id: str, total_ms: float
) -> None:
    by_statement: dict[str, list[dict[str, Any]]] = {}
    for operation in operations:
        if operation.get("statement_id"):
            by_statement.setdefault(str(operation["statement_id"]), []).append(
                operation
            )
    for operation in operations:
        if operation["id"] == root_id:
            continue
        parent_statement = operation.get("parent_id")
        candidates = by_statement.get(str(parent_statement), []) if parent_statement else []
        start = float(operation.get("start_offset_ms", 0))
        end = start + float(operation.get("duration_ms", 0))
        containing = [
            candidate
            for candidate in candidates
            if candidate["id"] != operation["id"]
            and float(candidate.get("start_offset_ms", 0)) <= start
            and (
                float(candidate.get("start_offset_ms", 0))
                + float(candidate.get("duration_ms", 0))
            ) >= end
        ]
        parent = min(
            containing,
            key=lambda item: float(item.get("duration_ms", 0)),
            default=next(
                (candidate for candidate in candidates if candidate["id"] != operation["id"]),
                None,
            ),
        )
        operation["parent_id"] = parent["id"] if parent else root_id

    by_id = {operation["id"]: operation for operation in operations}

    def depth(operation: dict[str, Any]) -> int:
        value = 0
        seen = {operation["id"]}
        parent_id = operation.get("parent_id")
        while parent_id in by_id and parent_id not in seen and value < 64:
            seen.add(str(parent_id))
            value += 1
            parent_id = by_id[str(parent_id)].get("parent_id")
        return value

    completed = [
        operation
        for operation in operations
        if operation.get("status") == "completed"
        and float(operation.get("duration_ms", 0)) > 0
    ]
    endpoints = sorted(
        {
            max(0.0, min(total_ms, point))
            for operation in completed
            for point in (
                float(operation.get("start_offset_ms", 0)),
                float(operation.get("start_offset_ms", 0))
                + float(operation.get("duration_ms", 0)),
            )
        }
    )
    credited = {operation["id"]: 0.0 for operation in operations}
    for left, right in zip(endpoints, endpoints[1:]):
        if right <= left:
            continue
        active = [
            operation
            for operation in completed
            if float(operation.get("start_offset_ms", 0)) <= left
            and (
                float(operation.get("start_offset_ms", 0))
                + float(operation.get("duration_ms", 0))
            ) >= right
        ]
        if not active:
            continue
        owner = max(
            active,
            key=lambda item: (
                depth(item),
                -float(item.get("duration_ms", 0)),
                -int(item.get("sequence", 0)),
            ),
        )
        credited[owner["id"]] += right - left
    for operation in operations:
        exclusive = credited.get(operation["id"], 0.0)
        operation["exclusive_ms"] = exclusive
        operation["percent_total"] = exclusive / total_ms * 100 if total_ms > 0 else 0


def _normalize_sql(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().rstrip(";").casefold()


def _match_statement(
    statement_text: str, lookup: dict[str, dict[str, Any]]
) -> Optional[dict[str, Any]]:
    normalized = _normalize_sql(statement_text)
    if normalized in lookup:
        return lookup[normalized]
    candidates = [
        item
        for text, item in lookup.items()
        if normalized and (normalized in text or text in normalized)
    ]
    return min(candidates, key=lambda item: len(str(item.get("text", ""))), default=None)


def _metric(value: Optional[float], unit: str, provenance: str, scope: str) -> dict[str, Any]:
    return {
        "value": value,
        "unit": unit,
        "provenance": provenance if value is not None else "unavailable",
        "scope": scope,
        "precision": 0.001 if unit == "ms" else 1,
        "unavailable_reason": None if value is not None else "The capture did not expose this metric.",
    }


def _operation_from_statement(
    statement: dict[str, Any],
    sequence: int,
    duration: float,
    total_ms: float,
    plan_id: Optional[str],
    *,
    cpu: Optional[float] = None,
    logical_reads: Optional[float] = None,
    provenance: str,
    start_offset_ms: float = 0,
) -> dict[str, Any]:
    return {
        "id": f"operation-{uuid.uuid4()}",
        "sequence": sequence,
        "parent_id": statement.get("parent_id"),
        "statement_id": statement.get("id"),
        "kind": statement.get("kind", "statement"),
        "label": statement.get("label", "Statement"),
        "sql_text": statement.get("text", ""),
        "span": statement.get("span"),
        "start_offset_ms": max(0, start_offset_ms),
        "duration_ms": max(0, duration),
        "exclusive_ms": max(0, duration),
        "percent_total": (max(0, duration) / total_ms * 100) if total_ms > 0 else 0,
        "execution_count": 1,
        "status": "completed",
        "metrics": {
            "duration": _metric(duration, "ms", provenance, "statement"),
            "cpu_time": _metric(cpu, "ms", provenance, "statement"),
            "logical_reads": _metric(logical_reads, "pages", provenance, "statement"),
        },
        "warning": None,
        "error": None,
        "plan_id": plan_id,
    }


def _operations_from_xe(
    events: list[dict[str, Any]],
    statements: list[dict[str, Any]],
    total_ms: float,
) -> list[dict[str, Any]]:
    completed = [
        event for event in events
        if event.get("name") in {"sp_statement_completed", "sql_statement_completed"}
    ]
    if not completed:
        return []
    parsed_times: list[datetime] = []
    for event in completed:
        try:
            parsed_times.append(datetime.fromisoformat(str(event.get("timestamp", "")).replace("Z", "+00:00")))
        except ValueError:
            parsed_times.append(datetime.now(timezone.utc))
    start = min(parsed_times)
    lookup = {_normalize_sql(str(item.get("text", ""))): item for item in statements}
    output: list[dict[str, Any]] = []
    for index, (event, timestamp) in enumerate(zip(completed, parsed_times), 1):
        text = str(event.get("statement") or event.get("sql_text") or "")
        statement = _match_statement(text, lookup) or {
            "id": None,
            "kind": "statement",
            "label": str(event.get("name", "Statement")).replace("_", " ").title(),
            "text": text,
            "span": None,
            "parent_id": None,
        }
        duration_us = _number(event.get("duration")) or 0
        duration_ms = duration_us / 1000
        end_offset = (timestamp - start).total_seconds() * 1000
        output.append(
            _operation_from_statement(
                statement,
                index,
                duration_ms,
                total_ms,
                None,
                cpu=(_number(event.get("cpu_time")) or 0) / 1000,
                logical_reads=_number(event.get("logical_reads")),
                provenance="measured",
                start_offset_ms=max(0, end_offset - duration_ms),
            )
        )
        output[-1]["metrics"].update(
            {
                "physical_reads": _metric(
                    _number(event.get("physical_reads")), "pages", "measured", "statement"
                ),
                "writes": _metric(
                    _number(event.get("writes")), "pages", "measured", "statement"
                ),
                "rows_affected": _metric(
                    _number(event.get("row_count")), "rows", "measured", "statement"
                ),
            }
        )
    return output


def _interval_union(intervals: list[tuple[float, float]]) -> float:
    valid = sorted((start, end) for start, end in intervals if end > start)
    if not valid:
        return 0
    total = 0.0
    current_start, current_end = valid[0]
    for start, end in valid[1:]:
        if start <= current_end:
            current_end = max(current_end, end)
        else:
            total += current_end - current_start
            current_start, current_end = start, end
    return total + current_end - current_start


def _aggregate_operations(
    operations: list[dict[str, Any]], limit: int
) -> list[dict[str, Any]]:
    observed = [item for item in operations if item.get("status") != "not_observed"]
    structural = [item for item in operations if item.get("status") == "not_observed"]
    budget = max(1, limit - min(len(structural), limit // 10))
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in observed:
        key = str(item.get("statement_id") or item.get("label"))
        groups.setdefault(key, []).append(item)
    aggregated: list[dict[str, Any]] = []
    for items in groups.values():
        first = dict(items[0])
        durations = [float(item.get("duration_ms", 0)) for item in items]
        first["id"] = f"operation-{uuid.uuid4()}"
        first["execution_count"] = sum(int(item.get("execution_count", 1)) for item in items)
        first["duration_ms"] = sum(durations)
        first["exclusive_ms"] = sum(float(item.get("exclusive_ms", 0)) for item in items)
        first["warning"] = (
            f"Aggregated {len(items)} occurrences after the capture limit."
            if len(items) > 1 else first.get("warning")
        )
        first_offset = min(float(item.get("start_offset_ms", 0)) for item in items)
        last_offset = max(
            float(item.get("start_offset_ms", 0))
            + float(item.get("duration_ms", 0))
            for item in items
        )
        first["metrics"].update(
            {
                "occurrence_count": _metric(
                    float(first["execution_count"]),
                    "occurrences",
                    "calculated",
                    "statement",
                ),
                "first_occurrence": _metric(
                    first_offset, "ms", "calculated", "run"
                ),
                "last_occurrence": _metric(
                    last_offset, "ms", "calculated", "run"
                ),
                "duration_min": _metric(
                    min(durations), "ms", "calculated", "statement"
                ),
                "duration_max": _metric(
                    max(durations), "ms", "calculated", "statement"
                ),
                "duration_mean": _metric(
                    statistics.fmean(durations), "ms", "calculated", "statement"
                ),
                "duration_p95": _metric(
                    sorted(durations)[
                        max(0, math.ceil(len(durations) * 0.95) - 1)
                    ],
                    "ms",
                    "calculated",
                    "statement",
                ),
            }
        )
        aggregated.append(first)
    aggregated.sort(key=lambda item: float(item.get("start_offset_ms", 0)))
    return [*aggregated[:budget], *structural[: max(0, limit - budget)]]
