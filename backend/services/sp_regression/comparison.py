"""Exact-revision regression baseline comparison with explicit unknown states."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def capability_fingerprint(capabilities: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            capabilities, sort_keys=True, separators=(",", ":"), default=str
        ).encode("utf-8")
    ).hexdigest()


def plan_fingerprint(plans: list[dict[str, Any]]) -> str:
    structural = [
        [
            {
                "node_id": item.get("node_id"),
                "physical_op": item.get("physical_op"),
                "logical_op": item.get("logical_op"),
                "object_name": item.get("object_name"),
            }
            for item in plan.get("operators") or []
        ]
        for plan in plans
    ]
    return hashlib.sha256(
        json.dumps(structural, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def compare_metric(
    current: float | None,
    baseline: float | None,
    threshold_percent: float | None,
    *,
    required: bool,
) -> dict[str, Any]:
    if current is None or baseline is None:
        return {
            "state": "failed" if required else "unresolved",
            "percent": None,
            "code": "METRIC_UNAVAILABLE",
        }
    if baseline == 0:
        if current == 0:
            return {"state": "passed", "percent": 0.0, "code": "UNCHANGED"}
        return {
            "state": "failed" if threshold_percent is not None else "changed",
            "percent": None,
            "code": "ZERO_BASELINE_CHANGED",
        }
    percent = (current - baseline) / abs(baseline) * 100
    failed = threshold_percent is not None and percent > threshold_percent
    return {
        "state": "failed" if failed else "passed",
        "percent": percent,
        "code": "THRESHOLD_EXCEEDED" if failed else "WITHIN_THRESHOLD",
    }


def compare_case(
    current: dict[str, Any],
    baseline: dict[str, Any] | None,
    thresholds: dict[str, Any],
) -> dict[str, Any]:
    if baseline is None:
        return {"state": "unresolved", "code": "BASELINE_MISSING", "metrics": {}}
    metrics = {
        "elapsed": compare_metric(
            current.get("total_ms"),
            baseline.get("total_ms"),
            thresholds.get("elapsed_percent"),
            required=bool(thresholds.get("require_metrics")),
        ),
        "cpu": compare_metric(
            current.get("cpu_ms"),
            baseline.get("cpu_ms"),
            thresholds.get("cpu_percent"),
            required=bool(thresholds.get("require_metrics")),
        ),
        "logical_reads": compare_metric(
            current.get("logical_reads"),
            baseline.get("logical_reads"),
            thresholds.get("logical_reads_percent"),
            required=bool(thresholds.get("require_metrics")),
        ),
    }
    changed = current.get("plan_fingerprint") != baseline.get("plan_fingerprint")
    plan = {
        "state": (
            "failed"
            if changed and thresholds.get("fail_on_plan_change")
            else "changed" if changed else "unchanged"
        ),
        "code": "PLAN_CHANGED" if changed else "PLAN_UNCHANGED",
        "accuracy_notice": "A structural plan change is evidence, not automatically a regression.",
    }
    failed = any(item["state"] == "failed" for item in metrics.values()) or plan[
        "state"
    ] == "failed"
    return {
        "state": "failed" if failed else "passed",
        "code": "BASELINE_REGRESSION" if failed else "BASELINE_COMPATIBLE",
        "metrics": metrics,
        "plan": plan,
    }
