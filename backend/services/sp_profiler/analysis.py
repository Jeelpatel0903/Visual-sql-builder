"""Deterministic profiler findings and run comparison."""
from __future__ import annotations

import uuid
from typing import Any, Optional


def _value(metrics: dict[str, Any], key: str) -> Optional[float]:
    metric = metrics.get(key)
    if isinstance(metric, dict):
        value = metric.get("value")
        return float(value) if isinstance(value, (int, float)) else None
    return None


def _finding(
    run_id: str,
    *,
    code: str,
    severity: str,
    title: str,
    explanation: str,
    recommendation: str,
    risk: str,
    statement_id: Optional[str] = None,
    operation_id: Optional[str] = None,
    evidence: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    return {
        "id": f"finding-{uuid.uuid4()}",
        "run_id": run_id,
        "code": code,
        "severity": severity,
        "title": title,
        "explanation": explanation,
        "recommendation": recommendation,
        "risk": risk,
        "statement_id": statement_id,
        "operation_id": operation_id,
        "evidence": evidence or {},
    }


def detect_findings(
    run_id: str,
    operations: list[dict[str, Any]],
    plans: list[dict[str, Any]],
    samples: dict[str, Any],
    settings: dict[str, Any],
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    observed = [
        operation for operation in operations
        if operation.get("status") == "completed"
    ]
    slow_ms = float(settings.get("slow_statement_ms", 1000))
    cpu_ms = float(settings.get("cpu_threshold_ms", 1000))
    io_reads = float(settings.get("io_threshold_reads", 10_000))
    memory_bytes = float(settings.get("memory_threshold_mb", 256)) * 1024 * 1024

    for operation in operations:
        kind = str(operation.get("kind", "")).casefold()
        if kind in {"loop", "cursor"}:
            findings.append(
                _finding(
                    run_id,
                    code="LOOP_OR_CURSOR",
                    severity="info",
                    title="Loop or cursor structure",
                    explanation=(
                        "ScriptDOM found an iterative control structure. Individual "
                        "iterations are shown only when runtime evidence exposes them."
                    ),
                    recommendation="Compare execution counts and consider a set-based equivalent only when semantics permit it.",
                    risk="Set-based rewrites can change ordering, locking, error handling, and side effects.",
                    statement_id=operation.get("statement_id"),
                    operation_id=operation.get("id"),
                    evidence={
                        "kind": kind,
                        "runtime_status": operation.get("status"),
                        "provenance": (
                            "measured"
                            if operation.get("status") == "completed"
                            else "unavailable"
                        ),
                    },
                )
            )
        if kind == "dynamic_sql":
            findings.append(
                _finding(
                    run_id,
                    code="DYNAMIC_SQL",
                    severity="warning",
                    title="Dynamic SQL reduces static visibility",
                    explanation="The procedure constructs or executes SQL that cannot be mapped completely before runtime.",
                    recommendation="Review generated statements, parameterization, permissions, and runtime query hashes.",
                    risk="Inlining or rewriting dynamic SQL can change security context and plan reuse.",
                    statement_id=operation.get("statement_id"),
                    operation_id=operation.get("id"),
                    evidence={
                        "runtime_status": operation.get("status"),
                        "provenance": "measured"
                        if operation.get("status") == "completed"
                        else "unavailable",
                    },
                )
            )

    for operation in observed:
        duration = float(operation.get("duration_ms", 0))
        cpu = _value(operation.get("metrics", {}), "cpu_time")
        reads = _value(operation.get("metrics", {}), "logical_reads")
        if duration >= slow_ms:
            findings.append(
                _finding(
                    run_id,
                    code="SLOW_STATEMENT",
                    severity="high" if duration >= slow_ms * 5 else "warning",
                    title="Slow statement",
                    explanation="This statement exceeded the configured elapsed-time threshold.",
                    recommendation="Inspect its actual plan, predicates, row estimates, and wait evidence before changing SQL.",
                    risk="Rewriting a query can change locking, semantics, and plan stability; validate against production-like data.",
                    statement_id=operation.get("statement_id"),
                    operation_id=operation["id"],
                    evidence={"duration_ms": duration, "threshold_ms": slow_ms},
                )
            )
        if cpu is not None and cpu >= cpu_ms:
            findings.append(
                _finding(
                    run_id,
                    code="HIGH_CPU",
                    severity="warning",
                    title="High CPU statement",
                    explanation="Measured CPU time exceeded the configured threshold.",
                    recommendation="Review expensive operators, expressions, cardinality estimates, and parallelism.",
                    risk="Reducing parallelism can lower CPU while increasing elapsed time.",
                    statement_id=operation.get("statement_id"),
                    operation_id=operation["id"],
                    evidence={"cpu_ms": cpu, "threshold_ms": cpu_ms},
                )
            )
        if reads is not None and reads >= io_reads:
            findings.append(
                _finding(
                    run_id,
                    code="HIGH_LOGICAL_READS",
                    severity="warning",
                    title="High logical reads",
                    explanation="The statement read more database pages than the configured threshold.",
                    recommendation="Check predicate selectivity, scans, lookups, covering indexes, and stale statistics.",
                    risk="Additional indexes increase storage and write cost and must not be created without review.",
                    statement_id=operation.get("statement_id"),
                    operation_id=operation["id"],
                    evidence={"logical_reads": reads, "threshold_reads": io_reads},
                )
            )
        count = int(operation.get("execution_count", 1))
        if count >= 20:
            findings.append(
                _finding(
                    run_id,
                    code="REPEATED_STATEMENT",
                    severity="warning",
                    title="Repeated statement pattern",
                    explanation="The same statement executed repeatedly during this run.",
                    recommendation="Check whether a loop/cursor can be replaced by a set-based operation or batched safely.",
                    risk="Set-based rewrites can change ordering, error behavior, and locking scope.",
                    statement_id=operation.get("statement_id"),
                    operation_id=operation["id"],
                    evidence={"execution_count": count},
                )
            )
            if str(operation.get("kind", "")).casefold() in {
                "query", "select", "execute", "dynamic_sql"
            }:
                findings.append(
                    _finding(
                        run_id,
                        code="N_PLUS_ONE_PATTERN",
                        severity="warning",
                        title="Possible N+1 execution pattern",
                        explanation="A data-access statement executed repeatedly enough to match an N+1-style pattern.",
                        recommendation="Correlate the repetitions with loop/cursor structure and parameters before batching or rewriting.",
                        risk="Repeated execution can be intentional; batching can change ordering, locking, and error behavior.",
                        statement_id=operation.get("statement_id"),
                        operation_id=operation["id"],
                        evidence={
                            "execution_count": count,
                            "provenance": "measured",
                        },
                    )
                )

    for plan in plans:
        for missing_index in plan.get("missing_indexes", []):
            findings.append(
                _finding(
                    run_id,
                    code="MISSING_INDEX_HINT",
                    severity="info",
                    title="SQL Server missing-index hint",
                    explanation="The optimizer emitted an estimated missing-index candidate for this plan.",
                    recommendation="Compare the candidate with existing indexes and representative workloads; consolidate overlap and validate write cost.",
                    risk="Missing-index hints are estimates for one compilation and must never be applied without workload-wide review.",
                    statement_id=plan.get("statement_id"),
                    evidence={
                        **missing_index,
                        "provenance": "estimated",
                    },
                )
            )
        operators = list(plan.get("operators", []))
        for operator in operators:
            physical = str(operator.get("physical_op", "")).casefold()
            actual = operator.get("actual_rows")
            estimated = operator.get("estimated_rows")
            warning = str(operator.get("warning") or "")
            if "scan" in physical and (actual or 0) >= 10_000:
                findings.append(
                    _finding(
                        run_id,
                        code="EXPENSIVE_SCAN",
                        severity="warning",
                        title=f"Large {operator.get('physical_op', 'scan')}",
                        explanation="An actual plan scan processed a large row set.",
                        recommendation="Validate predicate selectivity and existing indexes before considering an index change.",
                        risk="A scan can be optimal for large result sets; do not replace it based on operator type alone.",
                        statement_id=plan.get("statement_id"),
                        evidence={
                            "node_id": operator.get("node_id"),
                            "actual_rows": actual,
                            "object": operator.get("object_name"),
                        },
                    )
                )
            if "key lookup" in physical and (actual or 0) >= 1_000:
                findings.append(
                    _finding(
                        run_id,
                        code="REPEATED_KEY_LOOKUP",
                        severity="warning",
                        title="High-volume key lookup",
                        explanation="An actual plan key lookup processed a substantial row count.",
                        recommendation="Review selectivity and existing index coverage; validate any proposed covering index against write cost.",
                        risk="Covering indexes increase storage, maintenance, and write amplification.",
                        statement_id=plan.get("statement_id"),
                        evidence={
                            "node_id": operator.get("node_id"),
                            "actual_rows": actual,
                            "object": operator.get("object_name"),
                        },
                    )
                )
            if any(name in physical for name in ("sort", "hash")) and (actual or 0) >= 10_000:
                findings.append(
                    _finding(
                        run_id,
                        code="EXPENSIVE_SORT_OR_HASH",
                        severity="warning",
                        title="Large sort or hash input",
                        explanation="A sort/hash plan operator processed a large actual row set.",
                        recommendation="Review upstream cardinality, ordering needs, memory grants, and spill warnings.",
                        risk="Forcing join algorithms or order can regress other parameter values.",
                        statement_id=plan.get("statement_id"),
                        evidence={
                            "node_id": operator.get("node_id"),
                            "operator": operator.get("physical_op"),
                            "actual_rows": actual,
                        },
                    )
                )
            if actual is not None and estimated not in (None, 0):
                ratio = max(
                    float(actual) / float(estimated),
                    float(estimated) / max(float(actual), 1),
                )
                if ratio >= 10:
                    findings.append(
                        _finding(
                            run_id,
                            code="CARDINALITY_SKEW",
                            severity="high" if ratio >= 100 else "warning",
                            title="Estimated and actual rows differ",
                            explanation="The execution plan row estimate differs materially from runtime rows.",
                            recommendation="Review statistics, predicates, parameter sensitivity, and data skew.",
                            risk="Updating statistics or recompiling can alter plans for other parameter values.",
                            statement_id=plan.get("statement_id"),
                            evidence={
                                "node_id": operator.get("node_id"),
                                "estimated_rows": estimated,
                                "actual_rows": actual,
                                "ratio": ratio,
                            },
                        )
                    )
            if warning:
                code = "TEMPDB_SPILL" if "spill" in warning.casefold() else "PLAN_WARNING"
                findings.append(
                    _finding(
                        run_id,
                        code=code,
                        severity="high" if code == "TEMPDB_SPILL" else "warning",
                        title="Execution plan warning",
                        explanation=f"SQL Server reported: {warning}.",
                        recommendation="Inspect memory grants, estimates, sort/hash inputs, and available indexes.",
                        risk="Increasing memory or adding indexes can affect concurrent workloads.",
                        statement_id=plan.get("statement_id"),
                        evidence={"node_id": operator.get("node_id"), "warning": warning},
                    )
                )

        by_parent: dict[str, list[dict[str, Any]]] = {}
        for operator in operators:
            parent_id = operator.get("parent_id")
            if parent_id:
                by_parent.setdefault(str(parent_id), []).append(operator)
        for operator in operators:
            actual_rows = operator.get("actual_rows")
            children = by_parent.get(str(operator.get("id")), [])
            input_rows = sum(
                float(child.get("actual_rows") or 0) for child in children
            )
            if (
                isinstance(actual_rows, (int, float))
                and float(actual_rows) >= 10_000
                and input_rows > 0
                and float(actual_rows) / input_rows >= 10
            ):
                findings.append(
                    _finding(
                        run_id,
                        code="ROW_EXPLOSION",
                        severity="high",
                        title="Large row-flow expansion",
                        explanation="An actual plan operator produced at least ten times the rows consumed from its children.",
                        recommendation="Inspect join predicates, many-to-many relationships, filters, and estimates at this operator.",
                        risk="Reducing rows without validating join semantics can silently change the result.",
                        statement_id=plan.get("statement_id"),
                        evidence={
                            "node_id": operator.get("node_id"),
                            "operator": operator.get("physical_op"),
                            "input_rows": input_rows,
                            "output_rows": float(actual_rows),
                            "expansion_ratio": float(actual_rows) / input_rows,
                            "provenance": "measured",
                        },
                    )
                )

    if float(samples.get("memory_bytes", 0)) >= memory_bytes:
        findings.append(
            _finding(
                run_id,
                code="HIGH_MEMORY_GRANT",
                severity="warning",
                title="High sampled memory grant",
                explanation="Peak observed query memory exceeded the configured threshold.",
                recommendation="Inspect memory-grant feedback, row estimates, sorts, hashes, and concurrency.",
                risk="Reducing a grant can cause spills; raising it can reduce concurrency.",
                evidence={
                    "peak_memory_bytes": samples.get("memory_bytes"),
                    "threshold_bytes": memory_bytes,
                    "provenance": "sampled",
                },
            )
        )
    if int(samples.get("blocking_samples", 0)) > 0:
        findings.append(
            _finding(
                run_id,
                code="BLOCKING_OBSERVED",
                severity="high",
                title="Blocking observed",
                explanation="The profiler repeatedly sampled a blocking session during execution.",
                recommendation="Use the wait evidence and blocking SPID to inspect the transaction and lock owner.",
                risk="Killing sessions or changing isolation can cause rollbacks, inconsistency, or higher contention.",
                evidence={
                    "blocking_samples": samples.get("blocking_samples"),
                    "provenance": "sampled",
                },
            )
        )
    tempdb_bytes = float(samples.get("tempdb_allocated_bytes", 0))
    if tempdb_bytes >= 64 * 1024 * 1024:
        findings.append(
            _finding(
                run_id,
                code="HIGH_TEMPDB_USAGE",
                severity="warning",
                title="High sampled TempDB allocation",
                explanation="Session TempDB allocation crossed 64 MiB during observed sampling.",
                recommendation="Inspect spills, worktables, sorts, hashes, versioning, and temporary-object reuse.",
                risk="Removing temporary structures can increase memory pressure or change transaction behavior.",
                evidence={
                    "allocated_bytes": tempdb_bytes,
                    "net_bytes": samples.get("tempdb_net_bytes"),
                    "provenance": "sampled",
                },
            )
        )
    event_counts = samples.get("event_counts") or {}
    recompile_count = int(event_counts.get("sql_statement_recompile", 0))
    if recompile_count:
        findings.append(
            _finding(
                run_id,
                code="RECOMPILES_OBSERVED",
                severity="warning",
                title="Statement recompiles observed",
                explanation="Extended Events recorded one or more statement recompiles.",
                recommendation="Review recompile reasons, temporary objects, statistics changes, and parameter sensitivity.",
                risk="Preventing useful recompilation can produce a plan that is poor for changing inputs.",
                evidence={"recompile_count": recompile_count, "provenance": "measured"},
            )
        )
    deadlock_count = int((samples.get("error_numbers") or {}).get("1205", 0))
    if deadlock_count:
        findings.append(
            _finding(
                run_id,
                code="DEADLOCK_VICTIM",
                severity="critical",
                title="Deadlock victim evidence",
                explanation="SQL Server error 1205 was captured for the profiler SPID.",
                recommendation="Correlate this evidence with the server's deadlock graph and inspect resource access order.",
                risk="Changing lock order or isolation can affect correctness and concurrency.",
                evidence={"error_1205_count": deadlock_count, "provenance": "measured"},
            )
        )
    return _deduplicate(findings)


def _deduplicate(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, Any, Any]] = set()
    output: list[dict[str, Any]] = []
    for finding in findings:
        key = (
            finding["code"],
            finding.get("statement_id"),
            finding.get("evidence", {}).get("node_id"),
        )
        if key in seen:
            continue
        seen.add(key)
        output.append(finding)
    return output


def compare_runs(
    left: dict[str, Any],
    right: dict[str, Any],
    left_operations: list[dict[str, Any]],
    right_operations: list[dict[str, Any]],
    left_findings: list[dict[str, Any]],
    right_findings: list[dict[str, Any]],
    parameter_values_equal: Optional[bool],
    left_plans: Optional[list[dict[str, Any]]] = None,
    right_plans: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    def metric(run: dict[str, Any], key: str) -> Optional[float]:
        value = run.get(key)
        if isinstance(value, dict) and isinstance(value.get("value"), (int, float)):
            return float(value["value"])
        return None

    def delta(key: str, unit: str, lower_is_better: bool = True) -> dict[str, Any]:
        before, after = metric(left, key), metric(right, key)
        if before is None or after is None:
            return {
                "left": before,
                "right": after,
                "absolute": None,
                "percent": None,
                "unit": unit,
                "direction": "unknown",
            }
        difference = after - before
        percent = difference / before * 100 if before else None
        if abs(difference) < 0.000001:
            direction = "unchanged"
        else:
            better = difference < 0 if lower_is_better else difference > 0
            direction = "improved" if better else "regressed"
        return {
            "left": before,
            "right": after,
            "absolute": difference,
            "percent": percent,
            "unit": unit,
            "direction": direction,
        }

    left_by_key = _indexed_operations(left_operations)
    right_by_key = _indexed_operations(right_operations)
    operation_deltas: list[dict[str, Any]] = []
    for key in sorted(set(left_by_key) | set(right_by_key)):
        before, after = left_by_key.get(key), right_by_key.get(key)
        before_duration = float(before.get("duration_ms", 0)) if before else None
        after_duration = float(after.get("duration_ms", 0)) if after else None
        difference = (
            after_duration - before_duration
            if before_duration is not None and after_duration is not None
            else None
        )
        operation_deltas.append(
            {
                "key": key,
                "statement_id": (after or before or {}).get("statement_id"),
                "label": (after or before or {}).get("label", "Statement"),
                "status": "matched" if before and after else "introduced" if after else "resolved",
                "left_duration_ms": before_duration,
                "right_duration_ms": after_duration,
                "duration_delta_ms": difference,
                "direction": (
                    "unknown" if difference is None
                    else "improved" if difference < 0
                    else "regressed" if difference > 0
                    else "unchanged"
                ),
            }
        )

    left_codes = {(item["code"], item.get("statement_id")): item for item in left_findings}
    right_codes = {(item["code"], item.get("statement_id")): item for item in right_findings}
    plan_operator_changes = _compare_plan_operators(
        left_plans or [], right_plans or []
    )
    return {
        "left_run_id": left["id"],
        "right_run_id": right["id"],
        "summary": {
            "total_elapsed": delta("total_elapsed", "ms"),
            "cpu_time": delta("cpu_time", "ms"),
            "wait_time": delta("wait_time", "ms"),
            "logical_reads": delta("logical_reads", "pages"),
            "physical_reads": delta("physical_reads", "pages"),
            "memory": delta("memory", "bytes"),
            "rows_returned": delta("rows_returned", "rows", lower_is_better=False),
        },
        "operations": operation_deltas,
        "introduced_findings": [
            value for key, value in right_codes.items() if key not in left_codes
        ],
        "resolved_findings": [
            value for key, value in left_codes.items() if key not in right_codes
        ],
        "plan_operator_changes": plan_operator_changes,
        "environment_changes": {
            field: {"left": left.get(field), "right": right.get(field)}
            for field in ("server", "database", "environment", "capture_tier")
            if left.get(field) != right.get(field)
        },
        "parameter_values_equal": parameter_values_equal,
    }


def _operation_key(operation: dict[str, Any]) -> str:
    if operation.get("statement_id"):
        return str(operation["statement_id"])
    span = operation.get("span") or {}
    return (
        f"{operation.get('kind')}:{span.get('start_offset', -1)}:"
        f"{str(operation.get('sql_text', '')).strip().casefold()}"
    )


def _indexed_operations(
    operations: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    counts: dict[str, int] = {}
    output: dict[str, dict[str, Any]] = {}
    for operation in sorted(
        operations,
        key=lambda item: (
            int(item.get("sequence") or 0),
            float(item.get("start_offset_ms") or 0),
        ),
    ):
        base = _operation_key(operation)
        ordinal = counts.get(base, 0) + 1
        counts[base] = ordinal
        output[f"{base}#{ordinal}"] = operation
    return output


def _compare_plan_operators(
    left_plans: list[dict[str, Any]],
    right_plans: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Align duplicate operators by statement, operator shape, and ordinal."""

    def indexed(plans: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        output: dict[str, dict[str, Any]] = {}
        duplicate_counts: dict[str, int] = {}
        for plan in plans:
            statement_id = str(plan.get("statement_id") or "unmapped")
            for operator in list(plan.get("operators") or []):
                base = "|".join(
                    (
                        statement_id,
                        str(operator.get("physical_op") or "").casefold(),
                        str(operator.get("logical_op") or "").casefold(),
                        str(operator.get("object_name") or "").casefold(),
                    )
                )
                ordinal = duplicate_counts.get(base, 0)
                duplicate_counts[base] = ordinal + 1
                output[f"{base}|{ordinal}"] = operator
        return output

    left = indexed(left_plans)
    right = indexed(right_plans)
    changes: list[dict[str, Any]] = []
    for key in sorted(set(left) | set(right)):
        before, after = left.get(key), right.get(key)

        def numeric(item: Optional[dict[str, Any]], field: str) -> Optional[float]:
            value = item.get(field) if item else None
            return float(value) if isinstance(value, (int, float)) else None

        left_rows = numeric(before, "actual_rows")
        right_rows = numeric(after, "actual_rows")
        left_cost = numeric(before, "estimated_cost")
        right_cost = numeric(after, "estimated_cost")
        changes.append(
            {
                "key": key,
                "status": (
                    "matched" if before and after else "introduced" if after else "resolved"
                ),
                "physical_op": (after or before or {}).get("physical_op", ""),
                "logical_op": (after or before or {}).get("logical_op", ""),
                "object_name": (after or before or {}).get("object_name"),
                "left_actual_rows": left_rows,
                "right_actual_rows": right_rows,
                "actual_rows_delta": (
                    right_rows - left_rows
                    if left_rows is not None and right_rows is not None
                    else None
                ),
                "left_estimated_cost": left_cost,
                "right_estimated_cost": right_cost,
                "estimated_cost_delta": (
                    right_cost - left_cost
                    if left_cost is not None and right_cost is not None
                    else None
                ),
            }
        )
    return changes
