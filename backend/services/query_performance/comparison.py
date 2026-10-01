"""Deterministic comparison for compatible estimated-plan history."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any


class PerformanceComparisonError(ValueError):
    pass


def _metric(
    *,
    name: str,
    unit: str,
    value: float | int | None,
) -> dict[str, Any]:
    return {
        "name": name,
        "value": value,
        "unit": unit,
        "provenance": "estimated_plan",
        "available": value is not None,
    }


def _nested_metric(
    value: dict[str, Any] | None,
    *,
    fallback_name: str,
    fallback_unit: str,
) -> dict[str, Any]:
    if not isinstance(value, dict):
        return _metric(
            name=fallback_name,
            unit=fallback_unit,
            value=None,
        )
    concrete = value.get("value")
    if (
        not value.get("available")
        or isinstance(concrete, bool)
        or not isinstance(concrete, (int, float))
    ):
        concrete = None
    return {
        "name": str(value.get("name") or fallback_name),
        "value": concrete,
        "unit": str(value.get("unit") or fallback_unit),
        "provenance": str(
            value.get("provenance") or "estimated_plan"
        ),
        "available": concrete is not None,
    }


def _delta(
    name: str,
    left: dict[str, Any],
    right: dict[str, Any],
) -> dict[str, Any]:
    unit = str(left.get("unit") or right.get("unit") or "count")
    provenance = str(
        left.get("provenance")
        or right.get("provenance")
        or "estimated_plan"
    )
    if (
        left.get("unit") != right.get("unit")
        or left.get("provenance") != right.get("provenance")
    ):
        return {
            "metric": name,
            "unit": unit,
            "provenance": "estimated_plan",
            "left": None,
            "right": None,
            "absolute": None,
            "percent": None,
            "status": "incompatible",
            "direction": "unavailable",
            "limitation": (
                "Metric unit or provenance differs between captures."
            ),
        }
    left_value = left.get("value")
    right_value = right.get("value")
    if (
        isinstance(left_value, bool)
        or isinstance(right_value, bool)
        or not isinstance(left_value, (int, float))
        or not isinstance(right_value, (int, float))
    ):
        return {
            "metric": name,
            "unit": unit,
            "provenance": provenance,
            "left": (
                float(left_value)
                if isinstance(left_value, (int, float))
                and not isinstance(left_value, bool)
                else None
            ),
            "right": (
                float(right_value)
                if isinstance(right_value, (int, float))
                and not isinstance(right_value, bool)
                else None
            ),
            "absolute": None,
            "percent": None,
            "status": "missing",
            "direction": "unavailable",
            "limitation": (
                "One or both estimated values are unavailable."
            ),
        }
    left_number = float(left_value)
    right_number = float(right_value)
    if not math.isfinite(left_number) or not math.isfinite(right_number):
        return {
            "metric": name,
            "unit": unit,
            "provenance": provenance,
            "left": None,
            "right": None,
            "absolute": None,
            "percent": None,
            "status": "incompatible",
            "direction": "unavailable",
            "limitation": "One or both numeric estimates are non-finite.",
        }
    absolute = right_number - left_number
    if not math.isfinite(absolute):
        return {
            "metric": name,
            "unit": unit,
            "provenance": provenance,
            "left": left_number,
            "right": right_number,
            "absolute": None,
            "percent": None,
            "status": "incompatible",
            "direction": "unavailable",
            "limitation": "The numeric delta exceeds the supported range.",
        }
    direction = (
        "unchanged"
        if abs(absolute) < 1e-12
        else "lower"
        if absolute < 0
        else "higher"
    )
    percent = (
        None
        if left_number == 0
        else absolute / abs(left_number) * 100
    )
    percent_overflow = percent is not None and not math.isfinite(percent)
    if percent_overflow:
        percent = None
    return {
        "metric": name,
        "unit": unit,
        "provenance": provenance,
        "left": left_number,
        "right": right_number,
        "absolute": absolute,
        "percent": percent,
        "status": (
            "baseline_zero"
            if left_number == 0
            else "incompatible"
            if percent_overflow
            else "available"
        ),
        "direction": "unavailable" if percent_overflow else direction,
        "limitation": (
            "Percentage delta is unavailable because the baseline is zero."
            if left_number == 0
            else "The percentage delta exceeds the supported range."
            if percent_overflow
            else ""
        ),
    }


def _capture_metrics(capture: dict[str, Any]) -> dict[str, dict[str, Any]]:
    plan = capture["plan"]
    statement = plan.get("statement") or {}
    memory = plan.get("memory_grant") or {}
    return {
        "statement_estimated_subtree_cost": _nested_metric(
            statement.get("estimated_subtree_cost"),
            fallback_name="statement_estimated_subtree_cost",
            fallback_unit="cost_units",
        ),
        "statement_estimated_rows": _nested_metric(
            statement.get("estimated_rows"),
            fallback_name="statement_estimated_rows",
            fallback_unit="rows",
        ),
        "serial_desired_memory_kb": _nested_metric(
            memory.get("serial_desired_kb"),
            fallback_name="serial_desired_memory_kb",
            fallback_unit="kb",
        ),
        "degree_of_parallelism": _nested_metric(
            memory.get("degree_of_parallelism"),
            fallback_name="degree_of_parallelism",
            fallback_unit="count",
        ),
        "operator_count": _metric(
            name="operator_count",
            unit="count",
            value=len(plan.get("operators") or []),
        ),
    }


def _object_key(value: Any) -> str:
    return json.dumps(
        value or {},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).casefold()


def _indexed_operators(
    capture: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    counts: dict[str, int] = {}
    indexed: dict[str, dict[str, Any]] = {}
    for operator in capture["plan"].get("operators") or []:
        base = "|".join((
            str(operator.get("physical_op") or "").casefold(),
            str(operator.get("logical_op") or "").casefold(),
            _object_key(operator.get("object")),
        ))
        ordinal = counts.get(base, 0)
        counts[base] = ordinal + 1
        indexed[f"{base}|{ordinal}"] = operator
    return indexed


def _operator_metric(
    operator: dict[str, Any] | None,
    field: str,
    unit: str,
) -> dict[str, Any]:
    return _nested_metric(
        operator.get(field) if operator else None,
        fallback_name=field,
        fallback_unit=unit,
    )


def _operator_comparisons(
    left: dict[str, Any],
    right: dict[str, Any],
) -> tuple[list[dict[str, Any]], int, bool]:
    left_index = _indexed_operators(left)
    right_index = _indexed_operators(right)
    output: list[dict[str, Any]] = []
    keys = sorted(set(left_index) | set(right_index))
    for key in keys[:100_000]:
        before = left_index.get(key)
        after = right_index.get(key)
        selected = after or before or {}
        left_warnings = set((before or {}).get("warnings") or [])
        right_warnings = set((after or {}).get("warnings") or [])
        output.append({
            "key": key[:1_000],
            "status": (
                "matched"
                if before is not None and after is not None
                else "introduced"
                if after is not None
                else "resolved"
            ),
            "physical_op": str(
                selected.get("physical_op") or ""
            )[:200],
            "logical_op": str(
                selected.get("logical_op") or ""
            )[:200],
            "object": selected.get("object"),
            "metrics": {
                "estimated_rows": _delta(
                    "estimated_rows",
                    _operator_metric(before, "estimated_rows", "rows"),
                    _operator_metric(after, "estimated_rows", "rows"),
                ),
                "estimated_subtree_cost": _delta(
                    "estimated_subtree_cost",
                    _operator_metric(
                        before,
                        "estimated_subtree_cost",
                        "cost_units",
                    ),
                    _operator_metric(
                        after,
                        "estimated_subtree_cost",
                        "cost_units",
                    ),
                ),
                "estimated_io_cost": _delta(
                    "estimated_io_cost",
                    _operator_metric(
                        before, "estimated_io_cost", "cost_units"
                    ),
                    _operator_metric(
                        after, "estimated_io_cost", "cost_units"
                    ),
                ),
                "estimated_cpu_cost": _delta(
                    "estimated_cpu_cost",
                    _operator_metric(
                        before, "estimated_cpu_cost", "cost_units"
                    ),
                    _operator_metric(
                        after, "estimated_cpu_cost", "cost_units"
                    ),
                ),
            },
            "parallel_changed": (
                (before or {}).get("parallel")
                != (after or {}).get("parallel")
            ),
            "left_parallel": (before or {}).get("parallel"),
            "right_parallel": (after or {}).get("parallel"),
            "introduced_warnings": sorted(
                right_warnings - left_warnings
            )[:100],
            "resolved_warnings": sorted(
                left_warnings - right_warnings
            )[:100],
        })
    return output, len(keys), len(keys) > 100_000


def _warnings(record: dict[str, Any]) -> set[str]:
    capture = record["response"]
    warnings = {
        str(value)
        for operator in capture["plan"].get("operators") or []
        for value in operator.get("warnings") or []
    }
    warnings.update(
        f"plan:{item.get('code')}"
        for item in capture["plan"].get("diagnostics") or []
        if item.get("severity") in {"warning", "error"}
    )
    warnings.update(
        f"static:{item.get('code')}"
        for item in record["preflight"].get("findings") or []
    )
    return warnings


def _source_relation(
    left: dict[str, Any],
    right: dict[str, Any],
) -> str:
    if left["source_hash"] == right["source_hash"]:
        return "exact_source"
    left_workspace = left.get("workspace_id")
    right_workspace = right.get("workspace_id")
    left_revision = left.get("query_revision")
    right_revision = right.get("query_revision")
    if (
        left_workspace
        and left_workspace == right_workspace
        and isinstance(left_revision, int)
        and isinstance(right_revision, int)
        and right_revision > left_revision
    ):
        return "workspace_revision_lineage"
    raise PerformanceComparisonError(
        "Captures must use the exact source or newer revisions of the same workspace."
    )


def compare(
    *,
    left_record: dict[str, Any],
    right_record: dict[str, Any],
    selected_metric: str,
) -> dict[str, Any]:
    left = left_record["response"]
    right = right_record["response"]
    for field in ("principal_key", "server_key", "database_key"):
        if left["binding"][field] != right["binding"][field]:
            raise PerformanceComparisonError(
                "Estimated captures belong to different database scopes."
            )
    relation = _source_relation(left, right)
    left_metrics = _capture_metrics(left)
    right_metrics = _capture_metrics(right)
    deltas = {
        name: _delta(name, left_metrics[name], right_metrics[name])
        for name in left_metrics
    }
    context_fields = (
        ("environment", left["binding"], right["binding"]),
        ("catalog_stamp", left["binding"], right["binding"]),
        ("consistency_mode", left, right),
        ("source_hash", left, right),
        ("workspace_id", left, right),
        ("query_revision", left, right),
        (
            "plan_fingerprint",
            left["plan"],
            right["plan"],
        ),
    )
    differences = [
        {
            "field": field,
            "left": left_source.get(
                "fingerprint" if field == "plan_fingerprint" else field
            ),
            "right": right_source.get(
                "fingerprint" if field == "plan_fingerprint" else field
            ),
        }
        for field, left_source, right_source in context_fields
        if left_source.get(
            "fingerprint" if field == "plan_fingerprint" else field
        )
        != right_source.get(
            "fingerprint" if field == "plan_fingerprint" else field
        )
    ]
    left_warnings = _warnings(left_record)
    right_warnings = _warnings(right_record)
    operator_changes, total_operator_changes, operator_truncated = (
        _operator_comparisons(left, right)
    )
    return {
        "left_capture_id": left["capture_id"],
        "right_capture_id": right["capture_id"],
        "compatible": True,
        "source_relation": relation,
        "evidence_tier": "estimated_plan",
        "selected_metric": selected_metric,
        "selected_metric_delta": deltas[selected_metric],
        "assessment": "not_verified",
        "no_global_score": True,
        "structure_status": (
            "same_fingerprint"
            if left["plan"]["fingerprint"]
            == right["plan"]["fingerprint"]
            else "changed"
        ),
        "metrics": deltas,
        "operators": operator_changes,
        "total_operator_changes": total_operator_changes,
        "operator_comparison_truncated": operator_truncated,
        "introduced_warnings": sorted(
            right_warnings - left_warnings
        )[:500],
        "resolved_warnings": sorted(
            left_warnings - right_warnings
        )[:500],
        "context_differences": differences,
        "limitations": [
            "All values are estimated-plan evidence; no query execution was observed.",
            "Lower estimated cost alone is not a verified performance improvement.",
            "Plan comparison does not prove equivalent result semantics.",
            "No global performance score is calculated.",
        ],
        "created_at": datetime.now(timezone.utc),
    }
