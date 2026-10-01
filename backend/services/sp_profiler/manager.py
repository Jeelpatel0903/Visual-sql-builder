"""Persistent asynchronous orchestration for stored procedure profiler runs."""
from __future__ import annotations

import hashlib
import re
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Optional

import pyodbc

from config import get_settings
from database import profiler_store
from models.profiler import CreateProfilerRunRequest, PreflightRequest, ProfilerRun
from services import connection_service, feature_access_service, schema_service
from services.connection_service import sessions
from services.sp_profiler import analysis, preflight
from services.sp_profiler.sqlserver_provider import (
    ProfilerExecutionError,
    SqlServerProfilerProvider,
)

_TERMINAL = {"completed", "failed", "cancelled", "timed_out", "interrupted"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _metric(
    value: Optional[float],
    unit: str,
    provenance: str,
    *,
    scope: str = "run",
    precision: Optional[float] = None,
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
        "precision": precision if precision is not None else (0.001 if unit == "ms" else 1),
        "unavailable_reason": None,
    }


def _metric_value(metrics: dict[str, Any], name: str) -> Optional[float]:
    metric = metrics.get(name)
    if not isinstance(metric, dict):
        return None
    value = metric.get("value")
    return float(value) if isinstance(value, (int, float)) else None


def _sum_operation_metric(
    operations: list[dict[str, Any]], name: str
) -> Optional[float]:
    values = [
        value
        for operation in operations
        if operation.get("status") == "completed"
        and (value := _metric_value(operation.get("metrics", {}), name)) is not None
    ]
    return sum(values) if values else None


def _sanitize_error(exc: BaseException) -> tuple[str, str, str]:
    if isinstance(exc, ProfilerExecutionError):
        exc = exc.cause
    text = " ".join(str(exc).replace("\r", " ").replace("\n", " ").split())
    lower = text.casefold()
    if isinstance(exc, InterruptedError):
        return "cancelled", "PROFILER_CANCELLED", "The profiler run was cancelled."
    if "timeout" in lower or "hyt00" in lower or "hyt01" in lower:
        return "timed_out", "PROFILER_TIMEOUT", "SQL Server did not finish before the profiler timeout."
    if "deadlock" in lower or "40001" in lower or "1205" in lower:
        return "failed", "SQL_DEADLOCK", "SQL Server selected this execution as a deadlock victim."
    if isinstance(exc, pyodbc.Error):
        return "failed", "SQL_EXECUTION_FAILED", "SQL Server could not complete the profiler run."
    if isinstance(exc, ValueError):
        return "failed", "PROFILER_VALIDATION_FAILED", text[:500]
    return "failed", "PROFILER_EXECUTION_FAILED", "The profiler run failed during execution or capture."


class ProfilerRunManager:
    def __init__(self) -> None:
        self._provider = SqlServerProfilerProvider()
        self._executor = ThreadPoolExecutor(
            max_workers=get_settings().sp_profiler_workers,
            thread_name_prefix="sp-profiler",
        )
        self._lock = threading.RLock()
        self._payloads: dict[str, dict[str, Any]] = {}
        self._futures: dict[str, Future[Any]] = {}
        self._cancelled: dict[str, threading.Event] = {}
        self._cursors: dict[str, pyodbc.Cursor] = {}
        self._spids: dict[str, int] = {}
        self._full_gates: dict[str, threading.Semaphore] = {}

    def create(
        self, session_id: str, request: CreateProfilerRunRequest
    ) -> ProfilerRun:
        request_without_confirmation = PreflightRequest.model_validate(
            request.model_dump(
                exclude={"preflight_id", "confirmation_token"},
                mode="python",
            )
        )
        record = preflight.get_preflight(
            session_id, request.preflight_id, request_without_confirmation
        )
        preflight.consume_confirmation(record, request.confirmation_token)
        identity = feature_access_service.resolve_identity(session_id)
        info = sessions.get(session_id)
        run_id = str(uuid.uuid4())
        parameter_values = list(record["parameter_values"])
        masked = preflight.masked_parameters(
            parameter_values, list(record["parameter_definitions"])
        )
        principal_settings = preflight.settings_for(session_id)
        run = {
            "id": run_id,
            "server": record["server"],
            "database": record["database"],
            "environment": record["environment"],
            "object_name": record["object_name"],
            "source_kind": record["source_kind"],
            "definition_hash": record["definition_hash"],
            "execution_mode": record["execution_mode"],
            "requested_tier": record["requested_tier"],
            "capture_tier": record["resolved_tier"],
            "status": "queued",
            "progress": 0,
            "phase": "queued",
            "message": "Waiting for an isolated profiler worker.",
            "capabilities": record["capabilities"],
        }
        stored = profiler_store.create_run(
            run=run,
            principal_key=identity["key"],
            principal_display=identity["display_name"],
            source=record["source"],
            parameters=masked,
            parameter_fingerprint=preflight.parameter_fingerprint(parameter_values),
            retention_days=principal_settings.retention_days,
        )
        payload = {
            **record,
            "run_id": run_id,
            "session_id": session_id,
            "connection_params": info["params"],
            "settings": principal_settings.model_dump(mode="json"),
        }
        cancel_event = threading.Event()
        with self._lock:
            self._payloads[run_id] = payload
            self._cancelled[run_id] = cancel_event
            try:
                self._futures[run_id] = self._executor.submit(
                    self._execute, run_id
                )
            except RuntimeError:
                self._payloads.pop(run_id, None)
                self._cancelled.pop(run_id, None)
                profiler_store.update_run(
                    run_id,
                    {
                        "status": "interrupted",
                        "partial": True,
                        "progress": 1,
                        "phase": "interrupted",
                        "message": "The profiler service is shutting down.",
                        "error_code": "PROFILER_INTERRUPTED",
                        "completed_at": _now(),
                    },
                )
                raise
        profiler_store.audit(
            principal_key=identity["key"],
            principal_display=identity["display_name"],
            server=record["server"],
            database=record["database"],
            environment=record["environment"],
            run_id=run_id,
            action="run_queued",
            status="accepted",
            detail={
                "capture_tier": record["resolved_tier"],
                "execution_mode": record["execution_mode"],
                "source_kind": record["source_kind"],
            },
        )
        return ProfilerRun.model_validate(stored)

    def _execute(self, run_id: str) -> None:
        with self._lock:
            payload = self._payloads.get(run_id)
            cancel_event = self._cancelled.get(run_id)
        if payload is None or cancel_event is None:
            return
        started = time.perf_counter()

        def progress(phase: str, amount: float, message: str) -> None:
            if cancel_event.is_set():
                raise InterruptedError("Profiler run was cancelled.")
            status = "running" if phase not in {"preparing", "queued"} else "preparing"
            profiler_store.update_run(
                run_id,
                {
                    "status": status,
                    "phase": phase,
                    "progress": min(max(amount, 0), 0.99),
                    "message": message[:500],
                },
            )
            profiler_store.append_event(
                run_id,
                "run.progress",
                {
                    "status": status,
                    "phase": phase,
                    "progress": min(max(amount, 0), 0.99),
                    "message": message[:500],
                },
            )

        def observe_cursor(cursor: Optional[pyodbc.Cursor]) -> None:
            with self._lock:
                if cursor is None:
                    self._cursors.pop(run_id, None)
                else:
                    self._cursors[run_id] = cursor

        def observe_spid(spid: Optional[int]) -> None:
            with self._lock:
                if spid is None:
                    self._spids.pop(run_id, None)
                else:
                    self._spids[run_id] = int(spid)

        try:
            profiler_store.update_run(
                run_id,
                {
                    "status": "preparing",
                    "started_at": _now(),
                    "phase": "preparing",
                    "progress": 0.02,
                    "message": "Rechecking the pinned procedure and database.",
                },
            )
            profiler_store.append_event(
                run_id,
                "run.started",
                {"status": "preparing", "phase": "preparing", "progress": 0.02},
            )
            self._recheck_catalog(payload)
            full_gate: Optional[threading.Semaphore] = None
            if payload["resolved_tier"] == "full":
                server_key = str(payload["server"]).casefold()
                with self._lock:
                    full_gate = self._full_gates.setdefault(
                        server_key, threading.Semaphore(1)
                    )
                progress(
                    "preparing",
                    0.05,
                    "Waiting for the server's bounded Full-capture slot.",
                )
                while not full_gate.acquire(timeout=0.25):
                    if cancel_event.is_set():
                        raise InterruptedError("Profiler run was cancelled.")
            try:
                result = self._provider.execute(
                    connection_params=payload["connection_params"],
                    database=payload["database"],
                    run_id=run_id,
                    object_name=payload["object_name"],
                    expected_definition_hash=payload["definition_hash"],
                    source_kind=payload["source_kind"],
                    temporary_source=payload.get("temporary_source"),
                    temporary_name=payload.get("temporary_name"),
                    parameter_definitions=list(payload["parameter_definitions"]),
                    parameter_values=list(payload["parameter_values"]),
                    execution_mode=payload["execution_mode"],
                    capture_tier=payload["resolved_tier"],
                    capabilities=dict(payload["capabilities"]),
                    statements=list(payload["statements"]),
                    cancelled=cancel_event.is_set,
                    cursor_observer=observe_cursor,
                    spid_observer=observe_spid,
                    progress=progress,
                    run_settings=dict(payload["settings"]),
                    resource_created=lambda name, scope: profiler_store.register_capture_resource(
                        run_id=run_id,
                        session_id=payload["session_id"],
                        server=payload["server"],
                        database=payload["database"],
                        resource_name=name,
                        resource_scope=scope,
                    ),
                    resource_cleaned=lambda name: profiler_store.mark_capture_resource_cleaned(
                        run_id, name
                    ),
                )
            finally:
                if full_gate is not None:
                    full_gate.release()
            self._persist_result(run_id, payload, result, started)
        except Exception as exc:
            status, code, message = _sanitize_error(exc)
            partial_result = (
                exc.partial_result
                if isinstance(exc, ProfilerExecutionError)
                else None
            )
            if partial_result is not None:
                try:
                    self._persist_result(
                        run_id,
                        payload,
                        partial_result,
                        started,
                        final_status=status,
                        message=message,
                        error_code=code,
                    )
                except Exception:
                    self._persist_failure(
                        run_id, payload, status, code, message
                    )
            else:
                self._persist_failure(run_id, payload, status, code, message)
        finally:
            with self._lock:
                self._cursors.pop(run_id, None)
                self._spids.pop(run_id, None)
                self._payloads.pop(run_id, None)
                self._cancelled.pop(run_id, None)
                self._futures.pop(run_id, None)

    def _recheck_catalog(self, payload: dict[str, Any]) -> None:
        if payload["source_kind"] != "catalog":
            return
        connection = connection_service.open_connection(
            payload["connection_params"],
            database_override=payload["database"],
            application_name=f"Visual SQL Builder Profiler preflight/{payload['run_id'][:36]}",
        )
        try:
            definition = schema_service.fetch_sp_definition(
                connection, payload["object_name"]
            )
            digest = hashlib.sha256(
                str(definition["definition"]).encode("utf-8")
            ).hexdigest()
            if digest != payload["definition_hash"]:
                raise ValueError(
                    "The deployed procedure changed after preflight. Reload it and try again."
                )
        finally:
            try:
                connection.close()
            except pyodbc.Error:
                pass

    def _persist_failure(
        self,
        run_id: str,
        payload: dict[str, Any],
        status: str,
        code: str,
        message: str,
    ) -> None:
        profiler_store.update_run(
            run_id,
            {
                "status": status,
                "partial": True,
                "progress": 1,
                "phase": status,
                "message": message,
                "error_code": code,
                "completed_at": _now(),
            },
        )
        profiler_store.append_event(
            run_id,
            "run.completed",
            {
                "status": status,
                "phase": status,
                "progress": 1,
                "partial": True,
                "message": message,
                "error_code": code,
            },
        )
        profiler_store.audit(
            principal_key=payload["principal_key"],
            principal_display=payload["principal_display"],
            server=payload["server"],
            database=payload["database"],
            environment=payload["environment"],
            run_id=run_id,
            action="run_completed",
            status=status,
            error_code=code,
            detail={
                "capture_tier": payload["resolved_tier"],
                "execution_mode": payload["execution_mode"],
                "source_kind": payload["source_kind"],
            },
        )

    def _persist_result(
        self,
        run_id: str,
        payload: dict[str, Any],
        result: dict[str, Any],
        started: float,
        *,
        final_status: str = "completed",
        message: Optional[str] = None,
        error_code: str = "",
    ) -> None:
        persistence_started = time.perf_counter()
        operations = list(result.get("operations") or [])
        if payload["settings"].get("mask_sql_text", False):
            operations = [{**item, "sql_text": ""} for item in operations]
        plans = list(result.get("plans") or [])
        for plan in plans:
            profiler_store.add_plan(
                run_id,
                plan_id=str(plan["id"]),
                statement_id=plan.get("statement_id"),
                estimated=bool(plan.get("estimated")),
                oversized=bool(plan.get("oversized")),
                size_bytes=int(plan.get("size_bytes") or 0),
                statement_text=str(plan.get("statement_text") or ""),
                xml=str(plan.get("xml") or ""),
                operators=list(plan.get("operators") or []),
                missing_indexes=list(plan.get("missing_indexes") or []),
            )
        profiler_store.add_operations(run_id, operations)
        profiler_store.append_events(
            run_id,
            [
                ("capture.event", dict(event))
                for event in list(result.get("capture_events") or [])
            ],
        )
        findings = (
            analysis.detect_findings(
                run_id,
                operations,
                plans,
                dict(result.get("samples_summary") or {}),
                dict(payload["settings"]),
            )
            if payload["settings"].get("automatic_bottlenecks", True)
            else []
        )
        profiler_store.replace_findings(run_id, findings)

        samples = dict(result.get("samples_summary") or {})
        cpu = _sum_operation_metric(operations, "cpu_time")
        logical = _sum_operation_metric(operations, "logical_reads")
        physical = _sum_operation_metric(operations, "physical_reads")
        writes = _sum_operation_metric(operations, "writes")
        wait = samples.get("wait_ms")
        memory = samples.get("memory_bytes")
        most_expensive = max(
            operations,
            key=lambda operation: float(operation.get("exclusive_ms") or 0),
            default=None,
        )
        statement_count = sum(
            int(operation.get("execution_count") or 0)
            for operation in operations
            if operation.get("status") == "completed"
            and operation.get("kind") != "procedure"
        )
        warnings = list(result.get("capture_warnings") or [])
        overhead = dict(result.get("overhead") or {})
        overhead["persistence_ms"] = (
            time.perf_counter() - persistence_started
        ) * 1000
        overhead["orchestration_wall_ms"] = (time.perf_counter() - started) * 1000
        metrics = {
            "total_elapsed": _metric(
                float(result.get("total_ms") or 0),
                "ms",
                "measured",
            ),
            "cpu_time": _metric(
                cpu,
                "ms",
                "measured",
                reason="Runtime plans did not expose CPU time.",
            ),
            "wait_time": _metric(
                float(wait) if isinstance(wait, (int, float)) else None,
                "ms",
                "sampled",
                precision=float(payload["settings"]["sample_interval_ms"]),
                reason="Wait sampling was unavailable at this capture tier.",
            ),
            "logical_reads": _metric(
                logical,
                "pages",
                "measured",
                reason="Runtime plans did not expose logical reads.",
            ),
            "physical_reads": _metric(
                physical,
                "pages",
                "measured",
                reason="Runtime plans did not expose physical reads.",
            ),
            "writes": _metric(
                writes,
                "pages",
                "measured",
                reason="Runtime plans did not expose writes.",
            ),
            "memory": _metric(
                float(memory) if isinstance(memory, (int, float)) else None,
                "bytes",
                "sampled",
                precision=float(payload["settings"]["sample_interval_ms"]),
                reason="Memory-grant sampling was unavailable at this capture tier.",
            ),
            "rows_returned": _metric(
                float(result.get("rows_returned") or 0), "rows", "measured"
            ),
            "rows_affected": _metric(
                float(result.get("rows_affected") or 0), "rows", "measured"
            ),
        }
        is_success = final_status == "completed"
        is_partial = bool(result.get("partial")) or not is_success
        completion_message = message or (
            "Profile completed with partial chronology."
            if is_partial
            else "Profile completed."
        )
        profiler_store.update_run(
            run_id,
            {
                "status": final_status,
                "capture_tier": str(
                    result.get("capture_tier") or payload["resolved_tier"]
                ),
                "partial": is_partial,
                "progress": 1,
                "phase": final_status,
                "message": completion_message,
                "error_code": error_code,
                "completed_at": _now(),
                "total_elapsed_ms": metrics["total_elapsed"]["value"],
                "cpu_ms": metrics["cpu_time"]["value"],
                "wait_ms": metrics["wait_time"]["value"],
                "logical_reads": metrics["logical_reads"]["value"],
                "physical_reads": metrics["physical_reads"]["value"],
                "writes": metrics["writes"]["value"],
                "memory_bytes": metrics["memory"]["value"],
                "rows_returned": metrics["rows_returned"]["value"],
                "rows_affected": metrics["rows_affected"]["value"],
                "statement_count": statement_count,
                "warning_count": len(warnings)
                + sum(1 for item in findings if item["severity"] in {"warning", "high", "critical"}),
                "error_count": 0 if is_success else 1,
                "most_expensive_operation": (
                    most_expensive.get("label") if most_expensive else None
                ),
                "client_drain_ms": float(result.get("client_drain_ms") or 0),
                "server_execution_ms": float(result.get("execution_ms") or 0),
                "transaction_outcome": str(
                    result.get("transaction_outcome") or "unavailable"
                ),
                "unattributed_ms": float(result.get("unattributed_ms") or 0),
                "metrics": metrics,
                "overhead": overhead,
            },
        )
        profiler_store.append_event(
            run_id,
            "run.completed",
            {
                "status": final_status,
                "phase": final_status,
                "progress": 1,
                "partial": is_partial,
                "operation_count": len(operations),
                "finding_count": len(findings),
                "capture_tier": str(
                    result.get("capture_tier") or payload["resolved_tier"]
                ),
                "message": completion_message,
                "error_code": error_code,
            },
        )
        profiler_store.audit(
            principal_key=payload["principal_key"],
            principal_display=payload["principal_display"],
            server=payload["server"],
            database=payload["database"],
            environment=payload["environment"],
            run_id=run_id,
            action="run_completed",
            status=final_status,
            error_code=error_code,
            detail={
                "capture_tier": payload["resolved_tier"],
                "execution_mode": payload["execution_mode"],
                "source_kind": payload["source_kind"],
                "operation_count": len(operations),
            },
        )

    def cancel(self, run_id: str, principal_key: str) -> Optional[dict[str, Any]]:
        run = profiler_store.get_run(run_id, principal_key)
        if run is None:
            return None
        if run["status"] in _TERMINAL:
            return run
        profiler_store.update_run(
            run_id,
            {
                "status": "cancelling",
                "phase": "cancelling",
                "message": "Cancellation requested; closing the isolated profiler execution.",
            },
        )
        profiler_store.append_event(
            run_id,
            "run.progress",
            {
                "status": "cancelling",
                "phase": "cancelling",
                "message": "Cancellation requested.",
            },
        )
        termination: Optional[tuple[dict[str, Any], int]] = None
        with self._lock:
            event = self._cancelled.get(run_id)
            cursor = self._cursors.get(run_id)
            future = self._futures.get(run_id)
            payload = self._payloads.get(run_id)
            spid = self._spids.get(run_id)
            if event:
                event.set()
            if future and future.cancel():
                self._payloads.pop(run_id, None)
                self._cancelled.pop(run_id, None)
                self._futures.pop(run_id, None)
                profiler_store.update_run(
                    run_id,
                    {
                        "status": "cancelled",
                        "partial": True,
                        "progress": 1,
                        "phase": "cancelled",
                        "message": "The queued profiler run was cancelled.",
                        "error_code": "PROFILER_CANCELLED",
                        "completed_at": _now(),
                    },
                )
                profiler_store.append_event(
                    run_id,
                    "run.completed",
                    {
                        "status": "cancelled",
                        "phase": "cancelled",
                        "progress": 1,
                        "error_code": "PROFILER_CANCELLED",
                    },
                )
                if payload is not None:
                    profiler_store.audit(
                        principal_key=payload["principal_key"],
                        principal_display=payload["principal_display"],
                        server=payload["server"],
                        database=payload["database"],
                        environment=payload["environment"],
                        run_id=run_id,
                        action="run_completed",
                        status="cancelled",
                        error_code="PROFILER_CANCELLED",
                        detail={
                            "capture_tier": payload["resolved_tier"],
                            "execution_mode": payload["execution_mode"],
                            "source_kind": payload["source_kind"],
                            "queued": True,
                        },
                    )
            if cursor is not None:
                try:
                    cursor.cancel()
                except pyodbc.Error:
                    pass
            if (
                payload is not None
                and spid is not None
                and get_settings().sp_profiler_allow_terminate
            ):
                termination = (dict(payload), int(spid))
        if termination is not None:
            self._terminate_verified(run_id, *termination)
        return profiler_store.get_run(run_id, principal_key)

    def _terminate_verified(
        self, run_id: str, payload: dict[str, Any], spid: int
    ) -> bool:
        """Use privileged termination only after exact target re-verification."""

        connection: Optional[pyodbc.Connection] = None
        cursor: Optional[pyodbc.Cursor] = None
        terminated = False
        try:
            connection = connection_service.open_connection(
                payload["connection_params"],
                database_override=payload["database"],
                application_name="Visual SQL Builder Profiler Cancellation",
            )
            cursor = connection.cursor()
            server_row = cursor.execute(
                "SELECT CONVERT(nvarchar(256), SERVERPROPERTY('ServerName'))"
            ).fetchone()
            if (
                not server_row
                or str(server_row[0]).casefold()
                != str(payload["server"]).casefold()
            ):
                return False
            target = cursor.execute(
                """SELECT s.session_id, s.program_name,
                          DB_NAME(COALESCE(r.database_id, s.database_id))
                   FROM sys.dm_exec_sessions s
                   LEFT JOIN sys.dm_exec_requests r
                     ON r.session_id = s.session_id
                   WHERE s.session_id = ?""",
                (int(spid),),
            ).fetchone()
            expected_program = f"Visual SQL Builder Profiler/{run_id[:36]}"
            if (
                not target
                or int(target[0]) != int(spid)
                or str(target[1] or "") != expected_program
                or str(target[2] or "").casefold()
                != str(payload["database"]).casefold()
            ):
                return False
            cursor.execute(f"KILL {int(spid)}")
            terminated = True
            return True
        except pyodbc.Error:
            return False
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except pyodbc.Error:
                    pass
            if connection is not None:
                try:
                    connection.close()
                except pyodbc.Error:
                    pass
            profiler_store.audit(
                principal_key=payload["principal_key"],
                principal_display=payload["principal_display"],
                server=payload["server"],
                database=payload["database"],
                environment=payload["environment"],
                run_id=run_id,
                action="privileged_termination",
                status="terminated" if terminated else "not_verified",
                detail={"spid": int(spid)},
            )

    def shutdown(self) -> None:
        with self._lock:
            events = list(self._cancelled.values())
            cursors = list(self._cursors.values())
        for event in events:
            event.set()
        for cursor in cursors:
            try:
                cursor.cancel()
            except pyodbc.Error:
                pass
        self._executor.shutdown(wait=False, cancel_futures=True)

    def cleanup_stale_resources(self) -> dict[str, int]:
        attempted = 0
        cleaned = 0
        for resource in profiler_store.pending_capture_resources():
            name = str(resource["resource_name"])
            scope = str(resource["resource_scope"])
            if not re.fullmatch(r"vsbp_[0-9a-f]{24}", name) or scope not in {
                "SERVER",
                "DATABASE",
            }:
                continue
            attempted += 1
            connection: Optional[pyodbc.Connection] = None
            cursor: Optional[pyodbc.Cursor] = None
            try:
                info = sessions.get(str(resource["session_id"]))
                if str(info["server"]).casefold() != str(resource["server"]).casefold():
                    continue
                connection = connection_service.open_connection(
                    info["params"],
                    database_override=str(resource["database"]),
                    application_name="Visual SQL Builder Profiler Recovery",
                )
                cursor = connection.cursor()
                if scope == "DATABASE":
                    exists = cursor.execute(
                        "SELECT 1 FROM sys.database_event_sessions WHERE name = ?",
                        (name,),
                    ).fetchone()
                else:
                    exists = cursor.execute(
                        "SELECT 1 FROM sys.server_event_sessions WHERE name = ?",
                        (name,),
                    ).fetchone()
                if exists:
                    try:
                        cursor.execute(
                            f"ALTER EVENT SESSION [{name}] ON {scope} STATE = STOP;"
                        )
                    except pyodbc.Error:
                        pass
                    cursor.execute(f"DROP EVENT SESSION [{name}] ON {scope};")
                    connection.commit()
                profiler_store.mark_capture_resource_cleaned(
                    str(resource["run_id"]), name, status="recovered"
                )
                cleaned += 1
            except (KeyError, pyodbc.Error, ValueError):
                # Retain active ownership so a later startup can retry.
                continue
            finally:
                try:
                    if cursor is not None:
                        cursor.close()
                except pyodbc.Error:
                    pass
                try:
                    if connection is not None:
                        connection.close()
                except pyodbc.Error:
                    pass
        return {"attempted": attempted, "cleaned": cleaned}


manager = ProfilerRunManager()
