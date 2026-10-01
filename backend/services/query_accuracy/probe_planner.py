"""Provider-owned exact grain probe planning for proven safe query shapes."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ExactGrainProbePlan:
    sql: str
    grain_ordinals: tuple[int, ...]
    grain_names: tuple[str, ...]


def _quote_identifier(value: str) -> str:
    return "[" + value.replace("]", "]]") + "]"


def _derived_source(source: str) -> str:
    trimmed = source.rstrip()
    if trimmed.endswith(";"):
        trimmed = trimmed[:-1].rstrip()
    return trimmed


def plan_exact_grain(
    *,
    source: str,
    document: Any,
    output_columns: list[Any],
    grain_ordinals: list[int],
) -> tuple[ExactGrainProbePlan | None, str]:
    """Plan one aggregate-only probe or return an explicit limitation."""
    if (
        not document.read_only
        or str(document.statement_type).casefold() != "selectstatement"
        or not document.lossless
    ):
        return None, (
            "Exact grain observation requires one losslessly parsed, read-only "
            "SELECT statement."
        )
    if not grain_ordinals:
        return None, "Exact grain observation requires at least one output ordinal."
    if document.parameters:
        return None, (
            "Exact grain observation does not yet accept transient parameter "
            "values; no value is inferred."
        )
    if any(node.database for node in document.nodes):
        return None, "Cross-database sources are not supported by accuracy probes."
    if any(node.type not in {"table", "view"} for node in document.nodes):
        return None, (
            "CTE, temporary, derived, or other non-physical sources are "
            "unresolved for the exact grain probe."
        )
    clause_kinds = {clause.kind.casefold() for clause in document.clauses}
    if "order_by" in clause_kinds:
        return None, (
            "ORDER BY is not wrapped by the exact grain probe because derived "
            "ordering semantics are not guaranteed."
        )
    unsupported_clauses = clause_kinds & {
        "for",
        "for_json",
        "for_xml",
        "offset",
        "option",
        "query_hint",
    }
    if unsupported_clauses:
        return None, (
            "FOR, OFFSET, OPTION, and query-hint clauses are not wrapped by "
            "the exact grain probe."
        )
    by_ordinal = {int(column.ordinal): column for column in output_columns}
    selected: list[str] = []
    all_names = [
        str(column.name)
        for column in output_columns
        if column.name is not None and str(column.name)
    ]
    counts: dict[str, int] = {}
    for name in all_names:
        counts[name.casefold()] = counts.get(name.casefold(), 0) + 1
    for ordinal in grain_ordinals:
        column = by_ordinal.get(ordinal)
        if column is None or column.name is None or not str(column.name):
            return None, (
                f"Output ordinal {ordinal} has no database-verified name and "
                "cannot be referenced safely by a probe."
            )
        name = str(column.name)
        if counts.get(name.casefold(), 0) != 1:
            return None, (
                f"Output ordinal {ordinal} has a duplicate display name and "
                "cannot be referenced unambiguously by a probe."
            )
        selected.append(name)
    source_without_terminator = _derived_source(source)
    if not source_without_terminator:
        return None, "The validated source is empty."
    columns = [
        f"q.{_quote_identifier(name)}"
        for name in selected
    ]
    group_columns = ", ".join(columns)
    null_predicate = " OR ".join(
        f"{column} IS NULL" for column in columns
    )
    sql = f"""
SELECT
    COALESCE(SUM(g.__vsb_group_count), 0) AS total_rows,
    COUNT_BIG(*) AS distinct_grain_groups,
    COALESCE(SUM(CASE WHEN g.__vsb_group_count > 1
        THEN 1 ELSE 0 END), 0) AS duplicate_grain_groups,
    COALESCE(SUM(CASE WHEN g.__vsb_group_count > 1
        THEN g.__vsb_group_count - 1 ELSE 0 END), 0)
        AS duplicate_excess_rows,
    COALESCE(SUM(CASE WHEN g.__vsb_null_grain = 1
        THEN g.__vsb_group_count ELSE 0 END), 0) AS null_grain_rows,
    COALESCE(MAX(g.__vsb_group_count), 0) AS maximum_multiplicity
FROM (
    SELECT
        {group_columns},
        COUNT_BIG(*) AS __vsb_group_count,
        CASE WHEN {null_predicate}
            THEN CAST(1 AS tinyint) ELSE CAST(0 AS tinyint)
        END AS __vsb_null_grain
    FROM (
        {source_without_terminator}
    ) AS q
    GROUP BY {group_columns}
) AS g
""".strip()
    return (
        ExactGrainProbePlan(
            sql=sql,
            grain_ordinals=tuple(grain_ordinals),
            grain_names=tuple(selected),
        ),
        "",
    )
