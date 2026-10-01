"""Observed execution coverage mapping; it is not path-completeness proof."""
from __future__ import annotations

from typing import Any


def aggregate(
    statements: list[dict[str, Any]],
    case_operations: list[tuple[str, list[dict[str, Any]]]],
    *,
    capture_available: bool,
) -> tuple[list[dict[str, Any]], float | None]:
    observed: dict[str, set[str]] = {}
    ambiguous: set[str] = set()
    for case_id, operations in case_operations:
        for operation in operations:
            statement_id = operation.get("statement_id")
            if not statement_id:
                continue
            if operation.get("status") == "completed":
                observed.setdefault(str(statement_id), set()).add(case_id)
            elif operation.get("status") not in {"not_observed", "completed"}:
                ambiguous.add(str(statement_id))
    result: list[dict[str, Any]] = []
    denominator = 0
    numerator = 0
    for statement in statements:
        statement_id = str(statement.get("id") or "")
        if not statement_id:
            continue
        if statement.get("dynamic"):
            state = "dynamic"
        elif not capture_available:
            state = "unavailable"
        elif statement_id in observed:
            state = "observed"
            denominator += 1
            numerator += 1
        elif statement_id in ambiguous:
            state = "ambiguous"
        else:
            state = "not_observed"
            denominator += 1
        result.append(
            {
                "statement_id": statement_id,
                "state": state,
                "case_ids": sorted(observed.get(statement_id, set())),
            }
        )
    percentage = (numerator / denominator * 100) if denominator else None
    return result, percentage
