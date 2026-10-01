"""Validate Query Builder canvas state and compile deterministic T-SQL."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any, Optional

from models.schemas import CanvasJoin, CanvasNode, CanvasState, FilterCondition, SelectedColumn


SCALAR_FUNCTIONS: frozenset[str] = frozenset({
    "UPPER", "LOWER", "LTRIM", "RTRIM", "TRIM", "LEN", "DATALENGTH",
    "REVERSE", "LEFT", "RIGHT", "SUBSTRING", "REPLACE", "REPLICATE",
    "CHARINDEX", "PATINDEX", "CONCAT", "CONCAT_WS", "STUFF", "TRANSLATE",
    "QUOTENAME", "STR", "FORMAT", "ASCII", "CHAR", "UNICODE", "NCHAR",
    "SPACE", "SOUNDEX", "DIFFERENCE", "STRING_ESCAPE",
    "ABS", "CEILING", "FLOOR", "ROUND", "SIGN", "SQRT", "SQUARE", "POWER",
    "EXP", "LOG", "LOG10", "DEGREES", "RADIANS", "SIN", "COS", "TAN",
    "ASIN", "ACOS", "ATAN", "ATN2", "COT",
    "DAY", "MONTH", "YEAR", "DATEPART", "DATENAME", "DATEADD", "DATEDIFF",
    "EOMONTH", "ISDATE", "DATETRUNC",
    "CAST", "CONVERT", "TRY_CAST", "TRY_CONVERT",
    "ISNULL", "COALESCE", "NULLIF", "IIF", "CHOOSE",
    "ISNUMERIC", "CHECKSUM", "HASHBYTES",
})

AGGREGATE_FUNCTIONS: frozenset[str] = frozenset({
    "COUNT", "COUNT_BIG", "SUM", "AVG", "MIN", "MAX",
    "STDEV", "STDEVP", "VAR", "VARP",
})

_SPECIAL_FORMS = {
    "CAST": "CAST({expr} AS {args})",
    "TRY_CAST": "TRY_CAST({expr} AS {args})",
    "CONVERT": "CONVERT({args}, {expr})",
    "TRY_CONVERT": "TRY_CONVERT({args}, {expr})",
    "DATEADD": "DATEADD({args}, {expr})",
    "DATEDIFF": "DATEDIFF({args}, {expr})",
    "DATEPART": "DATEPART({args}, {expr})",
    "DATENAME": "DATENAME({args}, {expr})",
    "DATETRUNC": "DATETRUNC({args}, {expr})",
}
_PREFIX_FIRST_ARG = frozenset({"PATINDEX", "HASHBYTES"})
_PREFIX_WITH_REMAINDER = frozenset({"CHARINDEX", "CONCAT_WS"})
_REQUIRES_ARGS = frozenset({
    "LEFT", "RIGHT", "SUBSTRING", "REPLACE", "REPLICATE", "CHARINDEX",
    "PATINDEX", "CONCAT", "CONCAT_WS", "STUFF", "TRANSLATE", "FORMAT", "DIFFERENCE",
    "STRING_ESCAPE", "ROUND", "POWER", "ATN2", "DATEPART", "DATENAME",
    "DATEADD", "DATEDIFF", "DATETRUNC", "CAST", "TRY_CAST", "CONVERT",
    "TRY_CONVERT", "ISNULL", "COALESCE", "NULLIF", "IIF", "CHOOSE", "HASHBYTES",
})
_ARG_COUNTS: dict[str, tuple[int, Optional[int]]] = {
    "LEFT": (1, 1), "RIGHT": (1, 1), "SUBSTRING": (2, 2), "REPLACE": (2, 2),
    "REPLICATE": (1, 1), "CHARINDEX": (1, 2), "PATINDEX": (1, 1), "CONCAT": (1, None),
    "CONCAT_WS": (1, None), "STUFF": (3, 3), "TRANSLATE": (2, 2), "FORMAT": (1, 2),
    "DIFFERENCE": (1, 1), "STRING_ESCAPE": (1, 1), "ROUND": (1, 2), "POWER": (1, 1),
    "ATN2": (1, 1), "DATEPART": (1, 1), "DATENAME": (1, 1), "DATEADD": (2, 2),
    "DATEDIFF": (2, 2), "DATETRUNC": (1, 1), "CAST": (1, 1), "TRY_CAST": (1, 1),
    "CONVERT": (1, 2), "TRY_CONVERT": (1, 2), "ISNULL": (1, 1), "COALESCE": (1, None),
    "NULLIF": (1, 1), "IIF": (2, 2), "CHOOSE": (1, None), "HASHBYTES": (1, 1),
}
_ARGS_FORBIDDEN = re.compile(r"(;|--|/\*|\*/)")


@dataclass(frozen=True)
class _BuildContext:
    state: CanvasState
    nodes: dict[str, CanvasNode]
    refs: dict[str, str]


def _quote_ident(name: str) -> str:
    return "[" + name.replace("]", "]]" ) + "]"


def _split_args(args: str) -> list[str]:
    values: list[str] = []
    start = 0
    depth = 0
    quoted = False
    index = 0
    while index < len(args):
        character = args[index]
        if character == "'":
            if quoted and index + 1 < len(args) and args[index + 1] == "'":
                index += 2
                continue
            quoted = not quoted
        elif not quoted:
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError("Function arguments contain an unmatched closing parenthesis.")
            elif character == "," and depth == 0:
                values.append(args[start:index].strip())
                start = index + 1
        index += 1
    if quoted or depth != 0:
        raise ValueError("Function arguments contain an unmatched quote or parenthesis.")
    values.append(args[start:].strip())
    if any(not value for value in values):
        raise ValueError("Function arguments cannot contain an empty item.")
    return values


def _sanitize_args(args: str) -> str:
    value = args.strip()
    if _ARGS_FORBIDDEN.search(value):
        raise ValueError("Function arguments cannot contain comments or statement separators.")
    _split_args(value)
    return value


def _apply_func(expr: str, func: str, func_args: Optional[str]) -> str:
    name = func.upper().strip()
    if name not in SCALAR_FUNCTIONS:
        raise ValueError(f"Function '{func}' is not in the allowed function list.")
    args = _sanitize_args(func_args) if func_args and func_args.strip() else ""
    if name in _REQUIRES_ARGS and not args:
        raise ValueError(f"Function '{name}' requires additional arguments.")
    if args and name in _ARG_COUNTS:
        count = len(_split_args(args))
        minimum, maximum = _ARG_COUNTS[name]
        if count < minimum or maximum is not None and count > maximum:
            expected = str(minimum) if maximum == minimum else f"{minimum} to {maximum}" if maximum is not None else f"at least {minimum}"
            raise ValueError(f"Function '{name}' requires {expected} additional argument(s); received {count}.")
    if name in _SPECIAL_FORMS:
        return _SPECIAL_FORMS[name].format(expr=expr, args=args)
    if name in _PREFIX_FIRST_ARG:
        return f"{name}({args}, {expr})"
    if name in _PREFIX_WITH_REMAINDER:
        parts = _split_args(args)
        return f"{name}({parts[0]}, {expr}{''.join(f', {item}' for item in parts[1:])})"
    return f"{name}({expr}{f', {args}' if args else ''})"


def _build_context(state: CanvasState) -> _BuildContext:
    if not state.nodes:
        raise ValueError("Canvas has no tables. Drag at least one table onto the canvas.")
    nodes: dict[str, CanvasNode] = {}
    node_ids: set[str] = set()
    for node in state.nodes:
        if not node.id.strip():
            raise ValueError("Every table node must have a non-empty id.")
        key = node.id.casefold()
        if key in node_ids:
            raise ValueError(f"Duplicate table node id '{node.id}'.")
        if not node.table.strip():
            raise ValueError(f"Table node '{node.id}' has no table name.")
        nodes[node.id] = node
        node_ids.add(key)

    explicit_aliases: dict[str, str] = {}
    for node in state.nodes:
        if not node.alias:
            continue
        key = node.alias.casefold()
        if key in explicit_aliases:
            raise ValueError(f"Duplicate table alias '{node.alias}'. Use a unique alias for each table.")
        explicit_aliases[key] = node.id

    refs: dict[str, str] = {}
    used: set[str] = set(explicit_aliases)
    suffixes: dict[str, int] = {}
    for node in state.nodes:
        if node.alias:
            refs[node.id] = node.alias
            continue
        base = node.table
        key = base.casefold()
        if key not in used:
            refs[node.id] = base
            used.add(key)
            continue
        suffix = suffixes.get(key, 1) + 1
        candidate = f"{base}_{suffix}"
        while candidate.casefold() in used:
            suffix += 1
            candidate = f"{base}_{suffix}"
        suffixes[key] = suffix
        refs[node.id] = candidate
        used.add(candidate.casefold())
    return _BuildContext(state=state, nodes=nodes, refs=refs)


def _node_ref(context: _BuildContext, node_id: str) -> str:
    try:
        return _quote_ident(context.refs[node_id])
    except KeyError as exc:
        raise ValueError(f"Query item references missing table node '{node_id}'.") from exc


def _indent(text: str, pad: str = "    ") -> str:
    return "\n".join(pad + line for line in text.splitlines())


def _node_from_clause(context: _BuildContext, node_id: str, *, joined: bool = False) -> str:
    node = context.nodes[node_id]
    effective_ref = context.refs[node_id]
    needs_alias = bool(node.alias) or effective_ref.casefold() != node.table.casefold()
    alias = f" AS {_quote_ident(effective_ref)}" if needs_alias else ""
    if node.type == "table":
        hint = " WITH (NOLOCK)" if joined else ""
        return f"{_quote_ident(node.schema_name)}.{_quote_ident(node.table)}{alias}{hint}"
    if node.type == "cte":
        return f"{_quote_ident(node.table)}{alias}"
    if node.type == "temp_table":
        if not node.table.startswith("#"):
            raise ValueError(f"Temporary table '{node.table}' must start with #.")
        return f"{node.table}{alias}"
    if node.type == "subquery":
        inner = node.body_sql or (build_sql(node.body).rstrip(";") if node.body else "")
        if not inner.strip():
            raise ValueError(f"Subquery '{node.table}' has no query body.")
        return f"(\n{_indent(inner)}\n) AS {_quote_ident(effective_ref)}"
    raise ValueError(f"Unknown node type: {node.type}")


def _format_value(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Numeric filter values must be finite.")
        return str(value)
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _is_empty(value: Any) -> bool:
    return value is None or isinstance(value, str) and not value.strip()


def _filter_to_sql(context: _BuildContext, condition: FilterCondition) -> str:
    column = f"{_node_ref(context, condition.node_id)}.{_quote_ident(condition.column)}"
    operator = condition.operator
    if operator in ("IS NULL", "IS NOT NULL"):
        return f"{column} {operator}"
    if operator == "BETWEEN":
        if _is_empty(condition.value) or _is_empty(condition.value2):
            raise ValueError(f"BETWEEN on '{condition.column}' requires both values.")
        return f"{column} BETWEEN {_format_value(condition.value)} AND {_format_value(condition.value2)}"
    if operator in ("IN", "NOT IN"):
        if isinstance(condition.value, list):
            values = condition.value
        else:
            values = re.split(r"[,\r\n]+", str(condition.value or ""))
        values = [value.strip() if isinstance(value, str) else value for value in values]
        values = [value for value in values if not _is_empty(value)]
        if not values:
            raise ValueError(f"{operator} on '{condition.column}' requires at least one value.")
        return f"{column} {operator} ({', '.join(_format_value(value) for value in values)})"
    if _is_empty(condition.value):
        raise ValueError(f"{operator} on '{condition.column}' requires a value.")
    return f"{column} {operator} {_format_value(condition.value)}"


def _column_to_sql(context: _BuildContext, column: SelectedColumn) -> str:
    expression = f"{_node_ref(context, column.node_id)}.*" if column.column == "*" else f"{_node_ref(context, column.node_id)}.{_quote_ident(column.column)}"
    if column.func:
        expression = _apply_func(expression, column.func, column.func_args)
    if column.aggregate:
        aggregate = column.aggregate.upper()
        if aggregate not in AGGREGATE_FUNCTIONS:
            raise ValueError(f"Aggregate '{column.aggregate}' is not allowed.")
        expression = f"{aggregate}({expression})"
    if column.alias:
        expression += f" AS {_quote_ident(column.alias)}"
    return expression


def _validate_references(context: _BuildContext) -> None:
    state = context.state
    for collection_name, items in (
        ("output column", state.columns),
        ("filter", state.filters),
        ("grouping", state.group_by),
        ("ordering", state.order_by),
    ):
        for item in items:
            if item.node_id not in context.nodes:
                raise ValueError(f"A {collection_name} references missing table node '{item.node_id}'.")
            if not item.column.strip():
                raise ValueError(f"A {collection_name} has an empty column name.")

    join_ids: set[str] = set()
    for join in state.joins:
        if not join.id.strip() or join.id.casefold() in join_ids:
            raise ValueError(f"Duplicate or empty join id '{join.id}'.")
        join_ids.add(join.id.casefold())
        if join.source_node not in context.nodes or join.target_node not in context.nodes:
            raise ValueError(f"Join '{join.id}' references a table that is no longer on the canvas.")
        if join.source_node == join.target_node:
            raise ValueError(f"Join '{join.id}' connects a table node to itself. Add a second aliased table node for a self-join.")
        predicates = join.predicates or []
        if not predicates and (not join.source_column.strip() or not join.target_column.strip()):
            raise ValueError(f"Join '{join.id}' has no valid equality predicate.")
        for predicate in predicates:
            if not predicate.source_column.strip() or not predicate.target_column.strip():
                raise ValueError(f"Join '{join.id}' contains an empty predicate column.")

    grouped = {(item.node_id, item.column.casefold()) for item in state.group_by}
    if any(column.aggregate for column in state.columns):
        missing = [column for column in state.columns if not column.aggregate and column.column != "*" and (column.node_id, column.column.casefold()) not in grouped]
        if missing:
            names = ", ".join(column.column for column in missing[:3])
            raise ValueError(f"Non-aggregated output columns must be grouped: {names}.")
    if state.distinct:
        selected = {(item.node_id, item.column.casefold()) for item in state.columns}
        missing_order = [item.column for item in state.order_by if (item.node_id, item.column.casefold()) not in selected]
        if missing_order:
            raise ValueError("With DISTINCT, every ORDER BY column must also be selected: " + ", ".join(missing_order[:3]) + ".")


def _join_condition(context: _BuildContext, join: CanvasJoin) -> str:
    predicates = join.predicates or []
    pairs = [(item.source_column, item.target_column) for item in predicates] or [(join.source_column, join.target_column)]
    return " AND ".join(
        f"{_node_ref(context, join.source_node)}.{_quote_ident(source)} = {_node_ref(context, join.target_node)}.{_quote_ident(target)}"
        for source, target in pairs
    )


def _reverse_join_type(join_type: str) -> str:
    if join_type == "LEFT":
        return "RIGHT"
    if join_type == "RIGHT":
        return "LEFT"
    return join_type


def _compile_joins(context: _BuildContext, warnings: list[str]) -> tuple[str, list[str]]:
    state = context.state
    emitted: set[str] = set()
    processed: set[str] = set()
    lines: list[str] = []
    cycle_conditions: list[str] = []
    from_clause = ""

    for component_root in state.nodes:
        if component_root.id in emitted:
            continue
        if not emitted:
            from_clause = _node_from_clause(context, component_root.id)
        else:
            lines.append(f"CROSS JOIN {_node_from_clause(context, component_root.id, joined=True)}")
            warnings.append(f"'{component_root.table}' begins a disconnected join component and was added with CROSS JOIN.")
        emitted.add(component_root.id)

        made_progress = True
        while made_progress:
            made_progress = False
            for join in state.joins:
                if join.id in processed:
                    continue
                source_ready = join.source_node in emitted
                target_ready = join.target_node in emitted
                if source_ready == target_ready:
                    continue
                if source_ready:
                    new_node = join.target_node
                    join_type = join.join_type
                else:
                    new_node = join.source_node
                    join_type = _reverse_join_type(join.join_type)
                lines.append(f"{join_type} JOIN {_node_from_clause(context, new_node, joined=True)} ON {_join_condition(context, join)}")
                emitted.add(new_node)
                processed.add(join.id)
                made_progress = True

        for join in state.joins:
            if join.id in processed:
                continue
            if join.source_node in emitted and join.target_node in emitted:
                if join.join_type != "INNER":
                    raise ValueError(f"Outer-join cycle '{join.id}' cannot be represented accurately. Remove the cycle or rewrite it in SQL mode.")
                cycle_conditions.append(_join_condition(context, join))
                processed.add(join.id)

    if len(processed) != len(state.joins):
        missing = next(join.id for join in state.joins if join.id not in processed)
        raise ValueError(f"Join '{missing}' could not be placed in the query graph.")
    return from_clause + ("\n" + "\n".join(lines) if lines else ""), cycle_conditions


def build_sql(state: Optional[CanvasState]) -> str:
    if state is None:
        raise ValueError("A query canvas is required.")
    return build_sql_with_warnings(state, [])


def build_sql_with_warnings(state: CanvasState, warnings: list[str]) -> str:
    context = _build_context(state)
    if not state.columns:
        raise ValueError("At least one output column is required. Select a column before generating SQL.")
    if state.top is not None and not 1 <= state.top <= 1_000_000:
        raise ValueError("TOP must be a whole number between 1 and 1,000,000.")
    _validate_references(context)

    cte_clauses: list[str] = []
    for node in state.nodes:
        if node.type != "cte":
            continue
        inner = node.body_sql or (build_sql(node.body).rstrip(";") if node.body else "")
        if not inner.strip():
            raise ValueError(f"CTE '{node.table}' has no query body.")
        cte_clauses.append(f"{_quote_ident(node.table)} AS (\n{_indent(inner.rstrip(';'))}\n)")

    select_keyword = "SELECT"
    if state.distinct:
        select_keyword += " DISTINCT"
    if state.top is not None:
        select_keyword += f" TOP {state.top}"
    select_list = ",\n    ".join(_column_to_sql(context, column) for column in state.columns)
    from_and_joins, cycle_conditions = _compile_joins(context, warnings)

    filter_parts: list[str] = []
    for index, condition in enumerate(state.filters):
        rendered = _filter_to_sql(context, condition)
        filter_parts.append(rendered if index == 0 else f"{condition.conjunction} {rendered}")
    where_clause = ""
    if filter_parts and cycle_conditions:
        where_clause = "\nWHERE (\n  " + "\n  ".join(filter_parts) + "\n)\n  AND " + "\n  AND ".join(cycle_conditions)
    elif filter_parts:
        where_clause = "\nWHERE " + "\n  ".join(filter_parts)
    elif cycle_conditions:
        where_clause = "\nWHERE " + "\n  AND ".join(cycle_conditions)

    group_clause = ""
    if state.group_by:
        group_clause = "\nGROUP BY " + ", ".join(
            f"{_node_ref(context, item.node_id)}.{_quote_ident(item.column)}" for item in state.group_by
        )
    order_clause = ""
    if state.order_by:
        order_clause = "\nORDER BY " + ", ".join(
            f"{_node_ref(context, item.node_id)}.{_quote_ident(item.column)} {item.direction}" for item in state.order_by
        )

    body = f"{select_keyword}\n    {select_list}\nFROM {from_and_joins}{where_clause}{group_clause}{order_clause}"
    if cte_clauses:
        return "WITH " + ",\n".join(cte_clauses) + "\n" + body + ";"
    return body + ";"
