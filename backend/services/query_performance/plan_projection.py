"""Convert the neutral SHOWPLAN parse into a bounded literal-free API model."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def _metric(
    name: str,
    value: Any,
    unit: str,
    scope: str,
    limitation: str,
) -> dict[str, Any]:
    return {
        "name": name,
        "value": value,
        "unit": unit,
        "provenance": "estimated_plan",
        "scope": scope,
        "available": value is not None,
        "limitation": "" if value is not None else limitation,
    }


def _source_span(source: str) -> dict[str, int]:
    utf16_length = len(source.encode("utf-16-le")) // 2
    line = 1
    column = 1
    index = 0
    while index < len(source):
        character = source[index]
        if character == "\r":
            if index + 1 < len(source) and source[index + 1] == "\n":
                index += 1
            line += 1
            column = 1
        elif character == "\n":
            line += 1
            column = 1
        else:
            column += len(character.encode("utf-16-le")) // 2
        index += 1
    return {
        "start_line": 1,
        "start_column": 1,
        "end_line": line,
        "end_column": column,
        "start_offset": 0,
        "length": utf16_length,
    }


def _fingerprint(parsed: dict[str, Any]) -> str:
    id_to_index = {
        str(operator["id"]): index
        for index, operator in enumerate(parsed["operators"])
    }
    canonical = {
        "statement_type": (
            (parsed.get("statement") or {}).get("statement_type")
        ),
        "operators": [
            {
                "parent": id_to_index.get(str(operator.get("parent_id"))),
                "physical_op": operator.get("physical_op"),
                "logical_op": operator.get("logical_op"),
                "object": operator.get("object"),
                "parallel": operator.get("parallel"),
                "predicate_columns": operator.get("predicate_columns", []),
            }
            for operator in parsed["operators"]
        ],
    }
    encoded = json.dumps(
        canonical,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def public_plan(
    parsed: dict[str, Any],
    *,
    plan_id: str,
    source: str,
) -> dict[str, Any]:
    unavailable_estimate = (
        "SQL Server did not expose this estimate in the plan."
    )
    statement_data = parsed.get("statement")
    statement = None
    if statement_data is not None:
        statement = {
            "statement_type": str(
                statement_data.get("statement_type") or "Statement"
            )[:100],
            "statement_id": statement_data.get("statement_id"),
            "estimated_rows": _metric(
                "estimated_rows",
                statement_data.get("estimated_rows"),
                "rows",
                "statement",
                unavailable_estimate,
            ),
            "estimated_subtree_cost": _metric(
                "estimated_subtree_cost",
                statement_data.get("estimated_subtree_cost"),
                "cost_units",
                "statement",
                unavailable_estimate,
            ),
            "optimization_level": (
                str(statement_data["optimization_level"])[:100]
                if statement_data.get("optimization_level")
                else None
            ),
            "early_abort_reason": (
                str(statement_data["early_abort_reason"])[:200]
                if statement_data.get("early_abort_reason")
                else None
            ),
            "source_span": _source_span(source),
            "source_mapping": "whole_validated_statement",
        }

    memory_data = parsed.get("memory_grant")
    memory_grant = None
    if memory_data is not None:
        memory_grant = {
            key: _metric(
                key,
                memory_data.get(key),
                "count" if key == "degree_of_parallelism" else "kb",
                "plan",
                unavailable_estimate,
            )
            for key in (
                "serial_required_kb",
                "serial_desired_kb",
                "requested_kb",
                "granted_kb",
                "max_used_kb",
                "degree_of_parallelism",
            )
        }

    operators = []
    for operator in parsed["operators"]:
        object_data = operator.get("object")
        public_object = (
            {
                key: (
                    str(object_data[key])[:128]
                    if object_data.get(key)
                    else None
                )
                for key in (
                    "server",
                    "database",
                    "schema",
                    "table",
                    "index",
                    "alias",
                )
            }
            if object_data
            else None
        )
        operators.append({
            "id": str(operator["id"])[:200],
            "parent_id": (
                str(operator["parent_id"])[:200]
                if operator.get("parent_id")
                else None
            ),
            "node_id": int(operator["node_id"]),
            "physical_op": str(operator.get("physical_op") or "")[:200],
            "logical_op": str(operator.get("logical_op") or "")[:200],
            "object": public_object,
            "estimated_rows": _metric(
                "estimated_rows",
                operator.get("estimated_rows"),
                "rows",
                "operator",
                unavailable_estimate,
            ),
            "estimated_subtree_cost": _metric(
                "estimated_subtree_cost",
                operator.get("estimated_cost"),
                "cost_units",
                "operator",
                unavailable_estimate,
            ),
            "estimated_io_cost": _metric(
                "estimated_io_cost",
                operator.get("estimated_io"),
                "cost_units",
                "operator",
                unavailable_estimate,
            ),
            "estimated_cpu_cost": _metric(
                "estimated_cpu_cost",
                operator.get("estimated_cpu"),
                "cost_units",
                "operator",
                unavailable_estimate,
            ),
            "estimate_rebinds": _metric(
                "estimate_rebinds",
                operator.get("estimate_rebinds"),
                "count",
                "operator",
                unavailable_estimate,
            ),
            "estimate_rewinds": _metric(
                "estimate_rewinds",
                operator.get("estimate_rewinds"),
                "count",
                "operator",
                unavailable_estimate,
            ),
            "parallel": operator.get("parallel"),
            "predicate_present": bool(operator.get("predicate_present")),
            "predicate_columns": [
                str(value)[:512]
                for value in operator.get("predicate_columns", [])[:256]
            ],
            "warnings": [
                str(value)[:100]
                for value in operator.get("warnings", [])[:100]
            ],
            "limitations": [
                "Predicate literals and scalar text are intentionally omitted.",
                "Estimated values do not describe a real execution.",
            ],
        })

    missing_indexes = []
    for observation in parsed.get("missing_indexes", [])[:1_000]:
        columns = observation.get("columns") or {}
        missing_indexes.append({
            "object_name": (
                str(observation["object_name"])[:512]
                if observation.get("object_name")
                else None
            ),
            "estimated_impact": _metric(
                "estimated_missing_index_impact",
                observation.get("impact"),
                "percent",
                "plan",
                unavailable_estimate,
            ),
            "equality_columns": [
                str(value)[:128]
                for value in columns.get("EQUALITY", [])[:256]
            ],
            "inequality_columns": [
                str(value)[:128]
                for value in columns.get("INEQUALITY", [])[:256]
            ],
            "include_columns": [
                str(value)[:128]
                for value in columns.get("INCLUDE", [])[:256]
            ],
            "limitation": (
                "Optimizer observation only; this is not an unconditional "
                "index recommendation."
            ),
        })

    parsed_status = str(parsed.get("status") or "invalid")
    plan_status = (
        "complete"
        if parsed_status == "parsed" and parsed.get("complete")
        else "partial"
        if parsed_status == "parsed"
        else "oversized"
        if parsed_status == "oversized"
        else "invalid"
    )
    return {
        "id": plan_id,
        "status": plan_status,
        "complete": plan_status == "complete",
        "fingerprint": _fingerprint(parsed),
        "size_bytes": int(parsed.get("size_bytes") or 0),
        "namespace": str(parsed.get("namespace") or "")[:500],
        "statement": statement,
        "memory_grant": memory_grant,
        "operators": operators,
        "total_operator_count": int(
            parsed.get("total_operator_count") or 0
        ),
        "operator_truncated": bool(parsed.get("operator_truncated")),
        "missing_index_observations": missing_indexes,
        "unsupported_attributes": [
            {
                "element": str(item.get("element") or "Unknown")[:100],
                "attribute": str(item.get("attribute") or "Unknown")[:100],
            }
            for item in parsed.get("unsupported_attributes", [])[:100]
        ],
        "diagnostics": [
            {
                "code": str(item.get("code") or "SHOWPLAN_PARTIAL")[:100],
                "severity": (
                    str(item.get("severity"))
                    if item.get("severity") in {"info", "warning", "error"}
                    else "warning"
                ),
                "message": str(item.get("message") or "Plan coverage is partial.")[
                    :1_000
                ],
            }
            for item in parsed.get("diagnostics", [])[:100]
        ],
        "raw_xml_returned": False,
        "statement_text_returned": False,
    }


def _actual_metric(
    name: str,
    value: Any,
    unit: str,
) -> dict[str, Any]:
    return {
        "name": name,
        "value": value,
        "unit": unit,
        "provenance": "actual_plan",
        "scope": "operator",
        "available": value is not None,
        "limitation": (
            ""
            if value is not None
            else "SQL Server did not expose this runtime counter in the plan."
        ),
    }


def public_actual_plan(
    parsed: dict[str, Any],
    *,
    plan_id: str,
    source: str,
) -> dict[str, Any]:
    """Project runtime counters without raw XML, text, or scalar values."""
    projected = public_plan(parsed, plan_id=plan_id, source=source)
    parsed_operators = {
        str(item.get("id")): item
        for item in parsed.get("operators", [])
    }
    for operator in projected["operators"]:
        observed = parsed_operators.get(str(operator["id"]), {})
        operator.update({
            "actual_rows": _actual_metric(
                "actual_rows", observed.get("actual_rows"), "rows"
            ),
            "actual_executions": _actual_metric(
                "actual_executions",
                observed.get("actual_executions"),
                "count",
            ),
            "elapsed_ms": _actual_metric(
                "elapsed_ms", observed.get("elapsed_ms"), "ms"
            ),
            "cpu_ms": _actual_metric(
                "cpu_ms", observed.get("cpu_ms"), "ms"
            ),
            "logical_reads": _actual_metric(
                "logical_reads", observed.get("logical_reads"), "reads"
            ),
            "physical_reads": _actual_metric(
                "physical_reads", observed.get("physical_reads"), "reads"
            ),
            "writes": _actual_metric(
                "writes", observed.get("writes"), "writes"
            ),
        })
        operator["limitations"] = [
            "Predicate literals and scalar text are intentionally omitted.",
            "Runtime counters are observations of this approved capture only.",
        ]
    return projected
