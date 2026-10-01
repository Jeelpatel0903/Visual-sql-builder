"""Sequential, rollback-only regression execution manager."""
from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

import pyodbc

from config import get_settings
from database import sp_regression_store
from models.profiler import PreflightRequest
from models.sp_regression import RegressionRun, RegressionRunCreate, RegressionRunDetail
from services.sp_profiler import preflight as profiler_preflight
from services.sp_profiler.sqlserver_provider import (
    ProfilerExecutionError,
    SqlServerProfilerProvider,
)
from services.sp_regression import assertions, comparison, coverage, preflight, service

_TERMINAL = {"passed", "failed", "partial", "cancelled", "interrupted"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _metric(result: dict[str, Any], key: str) -> float | None:
    value = (result.get("samples_summary") or {}).get(key)
    return float(value) if isinstance(value, (int, float)) else None


def _safe_case_evidence(
    result: dict[str, Any],
    assertion_evidence: dict[str, Any],
    baseline_result: dict[str, Any],
) -> dict[str, Any]:
    return {
        "assertions": assertion_evidence["assertions"],
        "shapes": assertion_evidence["shapes"],
        "result_set_count": assertion_evidence["result_set_count"],
        "row_count": assertion_evidence["row_count"],
        "raw_rows_retained": False,
        "metrics": {
            "total_ms": float(result.get("total_ms") or 0),
            "server_execution_ms": float(result.get("execution_ms") or 0),
            "cpu_ms": _metric(result, "cpu_ms"),
            "logical_reads": _metric(result, "logical_reads"),
            "physical_reads": _metric(result, "physical_reads"),
            "writes": _metric(result, "writes"),
            "memory_bytes": _metric(result, "memory_bytes"),
            "provenance": (
                "sampled" if result.get("samples_summary") else "unavailable"
            ),
        },
        "plan_fingerprint": comparison.plan_fingerprint(
            list(result.get("plans") or [])
        ),
        "plan_count": len(result.get("plans") or []),
        "finding_codes": [],
        "capture_tier": str(result.get("capture_tier") or "basic"),
        "partial": bool(result.get("partial")),
        "transaction_outcome": str(
            result.get("transaction_outcome") or "unavailable"
        ),
        "comparison": baseline_result,
        "accuracy_notices": [
            "Coverage means observed execution for these cases and capture tier; it is not proof of path completeness.",
            "A structural plan change is evidence and is not automatically a regression.",
            "Rollback cannot undo every external, sequence, identity, session, or separately committed effect.",
            "Single-run performance differences are noisy.",
        ],
    }


class RegressionRunManager:
    def __init__(self) -> None:
        self._provider = SqlServerProfilerProvider()
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="sp-regression"
        )
        self._lock = threading.RLock()
        self._payloads: dict[str, dict[str, Any]] = {}
        self._events: dict[str, threading.Event] = {}
        self._futures: dict[str, Future[Any]] = {}
        self._cursors: dict[str, pyodbc.Cursor] = {}

    def create(
        self, session_id: str, body: RegressionRunCreate
    ) -> RegressionRun:
        record = preflight.consume(
            session_id, body.preflight_id, body.confirmation_token
        )
        snapshot = {
            "suite": record["suite"],
            "suite_revision": record["suite_revision"],
            "definition_hash": record["definition_hash"],
            "server": record["server"],
            "database": record["database"],
            "environment": record["environment"],
            "catalog_stamp": record.get("catalog_stamp"),
            "profiler_settings": profiler_preflight.settings_for(
                session_id
            ).model_dump(mode="json"),
            "analyzer_versions": {
                "profiler_parser": "scriptdom-service-v1",
                "regression_assertions": "v1",
                "coverage": "observed-v1",
            },
        }
        try:
            run = sp_regression_store.create_run(
                suite_id=record["suite_id"],
                suite_revision=record["suite_revision"],
                principal_key=record["principal_key"],
                snapshot=snapshot,
                case_count=len(record["cases"]),
            )
        except Exception as exc:
            raise service._map_store(exc) from exc
        run_id = str(run["id"])
        cancel_event = threading.Event()
        payload = {
            **record,
            "run_id": run_id,
            "settings": snapshot["profiler_settings"],
        }
        with self._lock:
            self._payloads[run_id] = payload
            self._events[run_id] = cancel_event
            try:
                self._futures[run_id] = self._executor.submit(
                    self._execute, run_id
                )
            except RuntimeError as exc:
                self._payloads.pop(run_id, None)
                self._events.pop(run_id, None)
                sp_regression_store.update_run(
                    run_id,
                    {
                        "status": "interrupted",
                        "progress": 1,
                        "message": "The regression service is shutting down.",
                        "error_code": "REGRESSION_INTERRUPTED",
                        "completed_at": _now(),
                    },
                )
                raise service.RegressionError(
                    503,
                    "REGRESSION_SERVICE_STOPPING",
                    "The regression service is shutting down.",
                ) from exc
        sp_regression_store.audit(
            record["principal_key"],
            "run_queued",
            "accepted",
            suite_id=record["suite_id"],
            run_id=run_id,
        )
        return RegressionRun.model_validate(run)

    def _execute(self, run_id: str) -> None:
        with self._lock:
            payload = self._payloads.get(run_id)
            cancel_event = self._events.get(run_id)
        if payload is None or cancel_event is None:
            return
        passed = failed = partial = assertion_failures = 0
        rollback_verified = True
        case_operations: list[tuple[str, list[dict[str, Any]]]] = []
        capture_available = True
        terminal = "passed"
        terminal_message = "All configured regression checks passed."
        error_code = ""
        try:
            sp_regression_store.update_run(
                run_id,
                {
                    "status": "running",
                    "started_at": _now(),
                    "message": "Executing cases sequentially with rollback.",
                },
            )
            suite = payload["suite"]
            cases = list(payload["cases"])
            for ordinal, frozen_case in enumerate(cases):
                if cancel_event.is_set():
                    terminal = "cancelled"
                    terminal_message = "Regression execution was cancelled."
                    error_code = "REGRESSION_CANCELLED"
                    break
                if not get_settings().sp_regression_testing_enabled:
                    cancel_event.set()
                    terminal = "cancelled"
                    terminal_message = "Regression execution was disabled by policy."
                    error_code = "REGRESSION_DISABLED_DURING_RUN"
                    break
                case = dict(frozen_case["case"])
                case_id = str(case["id"])
                sp_regression_store.update_run(
                    run_id,
                    {
                        "current_case": ordinal,
                        "progress": ordinal / max(1, len(cases)),
                        "message": f"Running case {ordinal + 1} of {len(cases)}.",
                    },
                )
                started_at = _now()
                collector = assertions.ResultAssertionCollector(
                    payload["suite_id"],
                    list(case.get("assertions") or []),
                    value_assertions_allowed=(
                        get_settings().sp_regression_value_assertions_enabled
                        and payload["environment"] in {"development", "test"}
                    ),
                )

                def observe_cursor(
                    cursor: pyodbc.Cursor | None, *, key: str = run_id
                ) -> None:
                    with self._lock:
                        if cursor is None:
                            self._cursors.pop(key, None)
                        else:
                            self._cursors[key] = cursor

                def progress_callback(
                    phase: str, amount: float, message: str
                ) -> None:
                    if cancel_event.is_set():
                        raise InterruptedError("Regression run was cancelled.")
                    overall = (ordinal + min(max(amount, 0), 1)) / max(
                        1, len(cases)
                    )
                    sp_regression_store.update_run(
                        run_id,
                        {
                            "progress": min(overall, 0.99),
                            "message": (
                                f"Case {ordinal + 1}/{len(cases)}: {phase}."
                            ),
                        },
                    )

                result: dict[str, Any] | None = None
                infrastructure_code = ""
                try:
                    request = PreflightRequest.model_validate(
                        frozen_case["profiler_request"]
                    )
                    profiler_record = profiler_preflight.get_preflight(
                        payload["session_id"],
                        frozen_case["profiler_preflight_id"],
                        request,
                    )
                    effective_settings = {
                        **payload["settings"],
                        "max_execution_seconds": min(
                            int(case.get("timeout_seconds") or 300),
                            int(payload["settings"]["max_execution_seconds"]),
                        ),
                    }
                    result = self._provider.execute(
                        connection_params=payload["connection_params"],
                        database=payload["database"],
                        run_id=f"spr-{run_id[:32]}-{ordinal}",
                        object_name=profiler_record["object_name"],
                        expected_definition_hash=profiler_record["definition_hash"],
                        source_kind=profiler_record["source_kind"],
                        temporary_source=profiler_record.get("temporary_source"),
                        temporary_name=profiler_record.get("temporary_name"),
                        parameter_definitions=list(
                            profiler_record["parameter_definitions"]
                        ),
                        parameter_values=list(profiler_record["parameter_values"]),
                        execution_mode="rollback",
                        capture_tier=str(frozen_case["resolved_tier"]),
                        capabilities=dict(profiler_record["capabilities"]),
                        statements=list(profiler_record["statements"]),
                        cancelled=cancel_event.is_set,
                        cursor_observer=observe_cursor,
                        progress=progress_callback,
                        run_settings=effective_settings,
                        result_observer=collector.observe,
                    )
                except ProfilerExecutionError as exc:
                    result = exc.partial_result
                    infrastructure_code = (
                        "REGRESSION_CANCELLED"
                        if isinstance(exc.cause, InterruptedError)
                        else "CASE_EXECUTION_FAILED"
                    )
                except InterruptedError:
                    infrastructure_code = "REGRESSION_CANCELLED"
                except Exception:
                    infrastructure_code = "CASE_INFRASTRUCTURE_FAILED"

                completed_at = _now()
                assertion_evidence = collector.finalize()
                assertion_results = list(assertion_evidence["assertions"])
                required_failed = sum(
                    1
                    for item in assertion_results
                    if item["required"] and item["status"] == "failed"
                )
                required_unresolved = sum(
                    1
                    for item in assertion_results
                    if item["required"] and item["status"] == "unresolved"
                )
                assertion_failures += required_failed
                rollback_outcome = (
                    str(result.get("transaction_outcome") or "unavailable")
                    if result
                    else "unavailable"
                )
                rollback_ok = rollback_outcome in {
                    "rolled_back",
                    "rolled_back_after_error",
                }
                rollback_verified = rollback_verified and rollback_ok
                if result:
                    case_operations.append(
                        (case_id, list(result.get("operations") or []))
                    )
                    if str(result.get("capture_tier") or "basic") == "basic":
                        capture_available = False
                    metric_snapshot = {
                        "total_ms": float(result.get("total_ms") or 0),
                        "cpu_ms": _metric(result, "cpu_ms"),
                        "logical_reads": _metric(result, "logical_reads"),
                        "plan_fingerprint": comparison.plan_fingerprint(
                            list(result.get("plans") or [])
                        ),
                    }
                else:
                    metric_snapshot = {
                        "total_ms": None,
                        "cpu_ms": None,
                        "logical_reads": None,
                        "plan_fingerprint": None,
                    }
                baseline = sp_regression_store.get_baseline(
                    payload["suite_id"], payload["suite_revision"], case_id
                )
                baseline_result = comparison.compare_case(
                    metric_snapshot,
                    baseline,
                    dict(suite.get("thresholds") or {}),
                )
                baseline_failed = baseline_result["state"] == "failed"
                if infrastructure_code or result is None or not rollback_ok:
                    case_status = (
                        "cancelled"
                        if infrastructure_code == "REGRESSION_CANCELLED"
                        else "partial"
                    )
                    partial += 1
                elif required_failed or baseline_failed:
                    case_status = "failed"
                    failed += 1
                elif required_unresolved or bool(result.get("partial")):
                    case_status = "partial"
                    partial += 1
                else:
                    case_status = "passed"
                    passed += 1
                evidence = _safe_case_evidence(
                    result or {}, assertion_evidence, baseline_result
                )
                evidence["infrastructure_code"] = infrastructure_code
                sp_regression_store.add_case_result(
                    run_id=run_id,
                    case_id=case_id,
                    case_ordinal=ordinal,
                    status=case_status,
                    rollback_outcome=rollback_outcome,
                    assertion_results=assertion_results,
                    evidence=evidence,
                    started_at=started_at,
                    completed_at=completed_at,
                )
                if case_status == "cancelled":
                    terminal = "cancelled"
                    terminal_message = "Regression execution was cancelled."
                    error_code = "REGRESSION_CANCELLED"
                    break
                if not rollback_ok:
                    terminal = "partial"
                    terminal_message = (
                        "Rollback or cleanup could not be verified; remaining cases were halted."
                    )
                    error_code = "ROLLBACK_UNVERIFIED"
                    break
                if suite.get("fail_fast") and case_status in {"failed", "partial"}:
                    break

            statements: list[dict[str, Any]] = []
            if payload["cases"]:
                try:
                    record = profiler_preflight.get_preflight(
                        payload["session_id"],
                        payload["cases"][0]["profiler_preflight_id"],
                    )
                    statements = list(record["statements"])
                except Exception:
                    capture_available = False
            coverage_items, coverage_percent = coverage.aggregate(
                statements,
                case_operations,
                capture_available=capture_available,
            )
            sp_regression_store.replace_coverage(run_id, coverage_items)
            threshold = (suite.get("thresholds") or {}).get(
                "minimum_observed_coverage"
            )
            if threshold is not None:
                if coverage_percent is None:
                    partial += 1
                    if terminal == "passed":
                        terminal = "partial"
                        terminal_message = "Required observed coverage was unavailable."
                        error_code = "COVERAGE_UNAVAILABLE"
                elif coverage_percent < float(threshold):
                    failed += 1
                    terminal = "failed"
                    terminal_message = "Minimum observed coverage was not met."
                    error_code = "COVERAGE_THRESHOLD_FAILED"
            if terminal == "passed":
                if failed:
                    terminal = "failed"
                    terminal_message = "One or more configured regression checks failed."
                    error_code = "REGRESSION_ASSERTION_FAILED"
                elif partial:
                    terminal = "partial"
                    terminal_message = "The suite contains unresolved or partial evidence."
                    error_code = "REGRESSION_PARTIAL"
        except Exception:
            terminal = "partial"
            terminal_message = "Regression orchestration failed safely."
            error_code = "REGRESSION_INFRASTRUCTURE_FAILED"
        finally:
            sp_regression_store.update_run(
                run_id,
                {
                    "status": terminal,
                    "progress": 1,
                    "current_case": None,
                    "passed_cases": passed,
                    "failed_cases": failed,
                    "partial_cases": partial,
                    "assertion_failures": assertion_failures,
                    "observed_coverage": (
                        coverage_percent if "coverage_percent" in locals() else None
                    ),
                    "rollback_verified": rollback_verified and (passed + failed + partial > 0),
                    "message": terminal_message,
                    "error_code": error_code,
                    "completed_at": _now(),
                },
            )
            sp_regression_store.audit(
                payload["principal_key"],
                "run_completed",
                terminal,
                suite_id=payload["suite_id"],
                run_id=run_id,
                code=error_code,
            )
            with self._lock:
                self._payloads.pop(run_id, None)
                self._events.pop(run_id, None)
                self._futures.pop(run_id, None)
                self._cursors.pop(run_id, None)

    def get(self, session_id: str, run_id: str) -> RegressionRunDetail:
        identity, _info, _binding = service.require(session_id)
        try:
            value = sp_regression_store.get_run(
                run_id, identity["key"], detail=True
            )
        except Exception as exc:
            raise service._map_store(exc) from exc
        if value is None:
            raise service.RegressionError(
                404, "REGRESSION_RUN_NOT_FOUND", "Regression run not found."
            )
        return RegressionRunDetail.model_validate(value)

    def list(
        self, session_id: str, suite_id: str | None = None
    ) -> list[RegressionRun]:
        identity, _info, _binding = service.require(session_id)
        return [
            RegressionRun.model_validate(item)
            for item in sp_regression_store.list_runs(identity["key"], suite_id)
        ]

    def cancel(self, session_id: str, run_id: str) -> RegressionRun:
        identity, _info, _binding = service.require(session_id)
        existing = sp_regression_store.get_run(run_id, identity["key"])
        if existing is None:
            raise service.RegressionError(
                404, "REGRESSION_RUN_NOT_FOUND", "Regression run not found."
            )
        if existing["status"] in _TERMINAL:
            return RegressionRun.model_validate(existing)
        with self._lock:
            event = self._events.get(run_id)
            cursor = self._cursors.get(run_id)
            future = self._futures.get(run_id)
            if event:
                event.set()
            if cursor:
                try:
                    cursor.cancel()
                except pyodbc.Error:
                    pass
            if future and future.cancel():
                sp_regression_store.update_run(
                    run_id,
                    {
                        "status": "cancelled",
                        "progress": 1,
                        "message": "The queued regression run was cancelled.",
                        "error_code": "REGRESSION_CANCELLED",
                        "completed_at": _now(),
                    },
                )
        value = sp_regression_store.get_run(run_id, identity["key"])
        assert value is not None
        return RegressionRun.model_validate(value)

    def shutdown(self) -> None:
        with self._lock:
            events = list(self._events.values())
            cursors = list(self._cursors.values())
        for event in events:
            event.set()
        for cursor in cursors:
            try:
                cursor.cancel()
            except pyodbc.Error:
                pass
        self._executor.shutdown(wait=False, cancel_futures=True)


manager = RegressionRunManager()
