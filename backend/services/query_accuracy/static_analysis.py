"""Deterministic, non-executing accuracy checks over parser/catalog evidence."""
from __future__ import annotations

import uuid
from typing import Any

from models.query_accuracy import AccuracyIntent
from models.schemas import (
    QueryDocumentJoin,
    QueryDocumentNode,
    QueryDocumentV2,
    QueryOutputMetadata,
)

_ALL_CHECKS = (
    "join_cardinality",
    "grain_key_coverage",
    "outer_join_filter",
    "distinct_masking",
    "aggregate_multiplication",
)


def _opaque(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4()}"


def _identity(node: QueryDocumentNode) -> tuple[str, str]:
    return (node.schema_name.casefold(), node.table.casefold())


def _relationship_candidates(
    source: QueryDocumentNode,
    target: QueryDocumentNode,
    join: QueryDocumentJoin,
    catalog_by_node: dict[str, dict[str, Any]],
) -> list[tuple[str, dict[str, Any]]]:
    predicates = {
        (
            str(item.get("source_column", "")).casefold(),
            str(item.get("target_column", "")).casefold(),
        )
        for item in join.predicates
    }
    if not predicates:
        return []
    relationships: dict[str, dict[str, Any]] = {}
    for details in (
        catalog_by_node.get(source.id),
        catalog_by_node.get(target.id),
    ):
        if details:
            for relationship in details.get("relationships", []):
                relationship_id = str(relationship["id"])
                detail_identity = (
                    str(details.get("table", {}).get("schema", "")).casefold(),
                    str(details.get("table", {}).get("name", "")).casefold(),
                )
                from_identity = (
                    str(relationship["from_schema"]).casefold(),
                    str(relationship["from_table"]).casefold(),
                )
                if (
                    relationship_id not in relationships
                    or detail_identity == from_identity
                ):
                    # catalogue_table_details can fully determine source-side
                    # uniqueness only when loaded for the FK source table.
                    relationships[relationship_id] = relationship

    source_identity = _identity(source)
    target_identity = _identity(target)
    candidates: list[tuple[str, dict[str, Any]]] = []
    for relationship in relationships.values():
        from_identity = (
            str(relationship["from_schema"]).casefold(),
            str(relationship["from_table"]).casefold(),
        )
        to_identity = (
            str(relationship["to_schema"]).casefold(),
            str(relationship["to_table"]).casefold(),
        )
        forward = {
            (
                str(item["from_column"]).casefold(),
                str(item["to_column"]).casefold(),
            )
            for item in relationship.get("column_mappings", [])
        }
        reverse = {(right, left) for left, right in forward}
        cardinality = str(relationship.get("cardinality") or "many_to_one")
        if (
            source_identity == from_identity
            and target_identity == to_identity
            and forward
            and forward.issubset(predicates)
        ):
            classification = (
                "one_to_one" if cardinality == "one_to_one" else "many_to_one"
            )
            candidates.append((classification, relationship))
        if (
            source_identity == to_identity
            and target_identity == from_identity
            and reverse
            and reverse.issubset(predicates)
        ):
            classification = (
                "one_to_one" if cardinality == "one_to_one" else "one_to_many"
            )
            candidates.append((classification, relationship))
    return candidates


def analyze(
    *,
    document: QueryDocumentV2,
    output_columns: list[QueryOutputMetadata],
    intent: AccuracyIntent,
    catalog_by_node: dict[str, dict[str, Any]],
    binding: dict[str, Any],
    parser_evidence_id: str,
    catalog_evidence_id: str,
) -> dict[str, Any]:
    requested = set(intent.checks)
    if intent.expected_grain_ordinals:
        requested.add("grain_key_coverage")
    if intent.measure_ordinals:
        requested.add("aggregate_multiplication")
    nodes = {item.id: item for item in document.nodes}
    checks: dict[str, dict[str, Any]] = {
        code: {
            "code": code,
            "status": "not_requested" if code not in requested else "unresolved",
            "evidence_ids": [],
            "limitations": [],
        }
        for code in _ALL_CHECKS
    }
    findings: list[dict[str, Any]] = []
    joins: list[dict[str, Any]] = []

    def finding(
        *,
        code: str,
        severity: str,
        evidence_status: str,
        evidence_ids: list[str],
        explanation: str,
        remediation: str,
        limitations: list[str],
        source_span: Any = None,
    ) -> None:
        findings.append({
            "id": _opaque("finding"),
            "code": code,
            "severity": severity,
            "blocking": False,
            "evidence_status": evidence_status,
            "evidence_ids": evidence_ids,
            "scope": binding,
            "source_span": (
                source_span.model_dump(mode="json")
                if hasattr(source_span, "model_dump")
                else source_span
            ),
            "explanation": explanation,
            "remediation": remediation,
            "limitations": limitations,
        })

    if "join_cardinality" in requested:
        join_check = checks["join_cardinality"]
        join_check["evidence_ids"] = [parser_evidence_id, catalog_evidence_id]
        has_warning = False
        has_unresolved = False
        for join in document.joins[:10]:
            source = nodes.get(join.source_node)
            target = nodes.get(join.target_node)
            limitations: list[str] = []
            relationship_id = None
            trusted = None
            evidence_id = catalog_evidence_id
            if join.join_type == "CROSS":
                classification = "cross"
                evidence_id = parser_evidence_id
            elif source is None or target is None:
                classification = "unresolved"
                limitations.append(
                    "One or both parser node identities are unavailable."
                )
            elif source.database or target.database:
                classification = "unresolved"
                limitations.append(
                    "Cross-database sources are outside static cardinality coverage."
                )
            else:
                candidates = _relationship_candidates(
                    source, target, join, catalog_by_node
                )
                if len(candidates) == 1:
                    classification, relationship = candidates[0]
                    relationship_id = str(relationship["id"])
                    trusted = bool(relationship.get("trusted", False))
                    if not trusted:
                        limitations.append(
                            "The matching foreign key is not trusted by SQL Server."
                        )
                elif len(candidates) > 1:
                    classification = "ambiguous"
                    limitations.append(
                        "More than one catalog relationship matches this join edge."
                    )
                else:
                    classification = "unresolved"
                    limitations.append(
                        "No complete visible key/foreign-key relationship matches the equality predicates."
                    )
            joins.append({
                "join_id": join.id,
                "source_node_id": join.source_node,
                "target_node_id": join.target_node,
                "classification": classification,
                "evidence_id": evidence_id,
                "relationship_id": relationship_id,
                "trusted": trusted,
                "limitations": limitations,
            })

            if classification == "cross":
                has_warning = True
                finding(
                    code="JOIN_CROSS_PRODUCT_RISK",
                    severity="warning",
                    evidence_status="statically_proven",
                    evidence_ids=[parser_evidence_id],
                    source_span=join.span,
                    explanation=(
                        "This join has no equality relationship and can multiply "
                        "every left row by every right row."
                    ),
                    remediation=(
                        "Review the intended relationship and add an explicit, "
                        "database-valid join predicate if appropriate."
                    ),
                    limitations=[
                        "Static structure identifies the cross product but does not observe row counts."
                    ],
                )
            elif classification == "one_to_many":
                has_warning = True
                finding(
                    code="JOIN_ONE_TO_MANY_FANOUT_RISK",
                    severity="warning",
                    evidence_status="catalog_verified",
                    evidence_ids=[parser_evidence_id, catalog_evidence_id],
                    source_span=join.span,
                    explanation=(
                        "Catalog metadata places the left source on the one side "
                        "of a one-to-many relationship, so left-side rows may repeat."
                    ),
                    remediation=(
                        "Confirm the intended result grain before trusting counts "
                        "or aggregates from the one side."
                    ),
                    limitations=[
                        "No rows were read; actual fan-out and current data quality were not observed.",
                        *limitations,
                    ],
                )
            elif classification in {"unresolved", "ambiguous"}:
                has_unresolved = True
                finding(
                    code="JOIN_CARDINALITY_UNRESOLVED",
                    severity="info",
                    evidence_status="unresolved",
                    evidence_ids=[parser_evidence_id, catalog_evidence_id],
                    source_span=join.span,
                    explanation=(
                        "Static parser and visible catalog metadata cannot prove "
                        "the cardinality of this join."
                    ),
                    remediation=(
                        "Review keys and join predicates; a later approved probe "
                        "may observe fan-out without returning row values."
                    ),
                    limitations=limitations,
                )
            elif trusted is False:
                has_warning = True
                finding(
                    code="JOIN_FOREIGN_KEY_UNTRUSTED",
                    severity="warning",
                    evidence_status="catalog_verified",
                    evidence_ids=[catalog_evidence_id],
                    source_span=join.span,
                    explanation=(
                        "The matching foreign key is untrusted, so SQL Server has "
                        "not verified all existing rows against it."
                    ),
                    remediation=(
                        "Treat the declared relationship as a limitation until "
                        "database administrators validate the constraint."
                    ),
                    limitations=limitations,
                )
        if len(document.joins) > 10:
            has_unresolved = True
            join_check["limitations"].append(
                "Only the first 10 join edges are covered in the static release."
            )
        if not document.joins:
            join_check["limitations"].append(
                "The current query has no join edges to classify."
            )
        if has_warning:
            join_check["status"] = "warning"
        elif has_unresolved:
            join_check["status"] = "unresolved"
        else:
            join_check["status"] = "passed_supported"

    if "grain_key_coverage" in requested:
        grain_check = checks["grain_key_coverage"]
        grain_check["evidence_ids"] = [catalog_evidence_id]
        if not intent.expected_grain_ordinals:
            grain_check["status"] = "unresolved"
            grain_check["limitations"] = [
                "No expected output grain was declared for this check."
            ]
        selected = {
            item.ordinal: item
            for item in output_columns
            if item.ordinal in intent.expected_grain_ordinals
        }
        selected_by_identity: dict[tuple[str, str], set[str]] = {}
        unresolved = False
        warning = False
        for ordinal in intent.expected_grain_ordinals:
            column = selected[ordinal]
            if not column.source_schema or not column.source_table or not column.source_column:
                unresolved = True
                finding(
                    code="GRAIN_SOURCE_UNRESOLVED",
                    severity="info",
                    evidence_status="unresolved",
                    evidence_ids=[parser_evidence_id],
                    explanation=(
                        f"Output ordinal {ordinal} cannot be bound to one visible base column."
                    ),
                    remediation="Choose output columns with deterministic base-column lineage.",
                    limitations=["Derived or ambiguous output lineage is not guessed."],
                )
                continue
            identity = (
                column.source_schema.casefold(),
                column.source_table.casefold(),
            )
            selected_by_identity.setdefault(identity, set()).add(
                column.source_column.casefold()
            )

        nodes_by_identity: dict[tuple[str, str], list[QueryDocumentNode]] = {}
        for node in document.nodes:
            nodes_by_identity.setdefault(_identity(node), []).append(node)
        for identity, selected_columns in selected_by_identity.items():
            matching_nodes = nodes_by_identity.get(identity, [])
            if len(matching_nodes) != 1:
                unresolved = True
                finding(
                    code="GRAIN_SOURCE_AMBIGUOUS",
                    severity="info",
                    evidence_status="unresolved",
                    evidence_ids=[parser_evidence_id],
                    explanation=(
                        "The selected grain source appears more than once or is "
                        "not represented by a unique parser node."
                    ),
                    remediation="Bind grain columns to an unambiguous source alias.",
                    limitations=["Self-join lineage is not inferred from table names."],
                )
                continue
            node = matching_nodes[0]
            details = catalog_by_node.get(node.id)
            if details is None:
                unresolved = True
                continue
            columns = details["table"].get("columns", [])
            primary_key = {
                str(item["name"]).casefold()
                for item in columns
                if item.get("is_primary_key")
            }
            single_unique = {
                str(item["name"]).casefold()
                for item in columns
                if item.get("is_unique")
            }
            key_covered = bool(
                (primary_key and primary_key.issubset(selected_columns))
                or single_unique.intersection(selected_columns)
            )
            if not key_covered:
                warning = True
                finding(
                    code="EXPECTED_GRAIN_KEY_NOT_COVERED",
                    severity="warning",
                    evidence_status="catalog_verified",
                    evidence_ids=[catalog_evidence_id],
                    explanation=(
                        f"The selected grain does not contain a visible primary "
                        f"or single-column unique key for {node.schema_name}.{node.table}."
                    ),
                    remediation=(
                        "Review the intended grain and include its complete key, "
                        "or leave the check unresolved if business grain differs."
                    ),
                    limitations=[
                        "Missing key coverage is a structural risk, not proof that duplicate rows exist."
                    ],
                )
        if intent.expected_grain_ordinals:
            if warning:
                grain_check["status"] = "warning"
            elif unresolved:
                grain_check["status"] = "unresolved"
            else:
                grain_check["status"] = "passed_supported"
                grain_check["limitations"].append(
                    "Catalog key coverage does not prove observed uniqueness."
                )

    for code in (
        "outer_join_filter",
        "distinct_masking",
        "aggregate_multiplication",
    ):
        if code in requested:
            checks[code]["status"] = "not_supported"
            checks[code]["evidence_ids"] = [parser_evidence_id]
            checks[code]["limitations"] = [
                "This static check awaits dedicated ScriptDOM structure and corpus coverage."
            ]

    check_list = [checks[code] for code in _ALL_CHECKS]
    requested_checks = [item for item in check_list if item["status"] != "not_requested"]
    warning_checks = sum(item["status"] == "warning" for item in requested_checks)
    unresolved_checks = sum(
        item["status"] in {"unresolved", "not_supported"}
        for item in requested_checks
    )
    passed_checks = sum(
        item["status"] == "passed_supported" for item in requested_checks
    )
    if warning_checks:
        gate_state = "warning"
    elif unresolved_checks:
        gate_state = "partial"
    else:
        gate_state = "passed_supported_checks"
    return {
        "gate_state": gate_state,
        "checks": check_list,
        "joins": joins,
        "findings": findings,
        "coverage": {
            "mode": "static",
            "requested_checks": len(requested_checks),
            "passed_supported_checks": passed_checks,
            "warning_checks": warning_checks,
            "unresolved_checks": unresolved_checks,
            "classified_joins": sum(
                item["classification"] not in {"unresolved", "ambiguous"}
                for item in joins
            ),
            "total_joins": len(document.joins),
            "population_known": False,
        },
    }
