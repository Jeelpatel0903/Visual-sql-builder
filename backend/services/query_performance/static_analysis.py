"""Deterministic Tier-0 performance findings over ScriptDOM evidence."""
from __future__ import annotations

import uuid
from typing import Any

from models.schemas import QueryDocumentV2


def _id() -> str:
    return f"performance-finding-{uuid.uuid4()}"


def analyze(
    *,
    document: QueryDocumentV2,
    binding: dict[str, Any],
    parser_evidence_id: str,
) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    leading_signals = [
        item
        for item in document.performance_signals
        if item.code == "LEADING_WILDCARD_LITERAL"
    ]
    for signal in leading_signals:
        findings.append({
            "id": _id(),
            "code": signal.code,
            "severity": (
                "info" if signal.severity == "info" else "warning"
            ),
            "blocking": False,
            "provenance": "static",
            "evidence_ids": [parser_evidence_id],
            "scope": binding,
            "source_span": signal.span.model_dump(mode="json"),
            "explanation": signal.explanation,
            "recommendation": signal.recommendation,
            "risk": (
                "Changing a LIKE pattern can change which rows match; validate "
                "semantics before editing."
            ),
            "limitations": signal.limitations,
        })

    cross_signals = [
        item
        for item in document.performance_signals
        if item.code == "CROSS_JOIN"
    ]
    cross_joins = [
        item for item in document.joins if item.join_type == "CROSS"
    ]
    for signal in cross_signals[:100 - len(findings)]:
        findings.append({
            "id": _id(),
            "code": "CROSS_JOIN_WORK_RISK",
            "severity": "warning",
            "blocking": False,
            "provenance": "static",
            "evidence_ids": [parser_evidence_id],
            "scope": binding,
            "source_span": signal.span.model_dump(mode="json"),
            "explanation": signal.explanation,
            "recommendation": signal.recommendation,
            "risk": (
                "Changing join predicates can change result cardinality and "
                "business meaning."
            ),
            "limitations": signal.limitations,
        })
    if not cross_signals:
        for join in cross_joins[:100 - len(findings)]:
            findings.append({
                "id": _id(),
                "code": "CROSS_JOIN_WORK_RISK",
                "severity": "warning",
                "blocking": False,
                "provenance": "static",
                "evidence_ids": [parser_evidence_id],
                "scope": binding,
                "source_span": join.span.model_dump(mode="json"),
                "explanation": (
                    "This cross join can require work proportional to every "
                    "left/right row combination before later filtering."
                ),
                "recommendation": (
                    "Confirm that a Cartesian product is intended. Add a valid "
                    "relationship predicate only when it preserves query meaning."
                ),
                "risk": (
                    "Changing join predicates can change result cardinality and "
                    "business meaning."
                ),
                "limitations": [
                    "Static structure does not observe source row counts or the chosen plan."
                ],
            })

    leading_status = "warning" if leading_signals else "passed_supported"
    cross_status = (
        "warning"
        if cross_signals or cross_joins
        else "passed_supported"
    )
    checks = [
        {
            "code": "leading_wildcard_literal",
            "status": leading_status,
            "evidence_ids": [parser_evidence_id],
            "limitations": [
                "Only literal AST patterns are covered; parameter values are not inspected."
            ],
        },
        {
            "code": "cross_join",
            "status": cross_status,
            "evidence_ids": [parser_evidence_id],
            "limitations": [
                "ScriptDOM covers explicit cross joins across the parsed statement but does not predict row counts or optimizer choices."
            ],
        },
        {
            "code": "implicit_conversion",
            "status": "not_supported",
            "evidence_ids": [parser_evidence_id],
            "limitations": [
                "Type-precedence analysis awaits deterministic expression/source binding."
            ],
        },
        {
            "code": "index_coverage",
            "status": "not_supported",
            "evidence_ids": [],
            "limitations": [
                "Index recommendations require predicate binding and current catalog evidence."
            ],
        },
    ]
    warning_checks = sum(item["status"] == "warning" for item in checks)
    unsupported_checks = sum(
        item["status"] == "not_supported" for item in checks
    )
    return {
        "status": "warning" if warning_checks else "ready_static",
        "checks": checks,
        "findings": findings,
        "coverage": {
            "mode": "static",
            "supported_checks": 2,
            "warning_checks": warning_checks,
            "unsupported_checks": unsupported_checks,
            "checked_join_edges": len(document.joins),
            "parser_signals": len(document.performance_signals),
            "runtime_observed": False,
        },
    }
