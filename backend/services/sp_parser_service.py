"""Parse a stored procedure definition into a friendly flow diagram JSON.

Strategy: T-SQL procedural bodies (IF/WHILE/BEGIN..END) are not fully
expressible in sqlglot's AST, so we do a light structural scan of the body to
find control flow and statement boundaries, then use sqlglot per-statement to
extract the tables each statement touches. Every node gets a plain-language
label so non-developers can follow the flow.
"""
import re
from typing import Optional

import sqlglot
from sqlglot import exp

from models.schemas import SpFlowEdge, SpFlowNode, SpParam

_PARAM_RE = re.compile(
    r"(@\w+)\s+([\w\(\),\s]+?)(?:\s*=\s*([^,\n]+?))?\s*(?:,|\n|OUTPUT|OUT\b|AS\b|$)",
    re.IGNORECASE,
)


def _extract_params(definition: str) -> list[SpParam]:
    """Pull parameter declarations between CREATE PROCEDURE and AS."""
    header_match = re.search(
        r"CREATE\s+(?:OR\s+ALTER\s+)?PROC(?:EDURE)?\s+[\[\]\w\.]+\s*(.*?)\bAS\b",
        definition,
        re.IGNORECASE | re.DOTALL,
    )
    if not header_match:
        return []
    header = header_match.group(1)
    params: list[SpParam] = []
    for m in _PARAM_RE.finditer(header):
        name, type_, default = m.group(1), m.group(2).strip(), m.group(3)
        is_output = bool(re.search(r"\bOUT(?:PUT)?\b", header[m.start(): m.end()], re.IGNORECASE))
        params.append(
            SpParam(
                name=name,
                data_type=re.sub(r"\s+", " ", type_),
                default=default.strip() if default else None,
                is_output=is_output,
            )
        )
    return params


def _strip_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return sql


def _body_after_as(definition: str) -> str:
    m = re.search(
        r"CREATE\s+(?:OR\s+ALTER\s+)?PROC(?:EDURE)?\s+[\[\]\w\.]+.*?\bAS\b(.*)",
        definition,
        re.IGNORECASE | re.DOTALL,
    )
    return m.group(1) if m else definition


_STATEMENT_STARTERS = re.compile(
    r"\b(IF|ELSE|WHILE|BEGIN|END|SELECT|INSERT|UPDATE|DELETE|MERGE|EXEC(?:UTE)?|"
    r"DECLARE|SET|WITH|CREATE|DROP|TRUNCATE|RETURN|PRINT|RAISERROR|THROW|"
    r"BEGIN\s+TRY|END\s+TRY|BEGIN\s+CATCH|END\s+CATCH|COMMIT|ROLLBACK)\b",
    re.IGNORECASE,
)


def _split_statements(body: str) -> list[str]:
    """Greedy split of a T-SQL body into top-level statement chunks."""
    text = _strip_comments(body)
    matches = list(_STATEMENT_STARTERS.finditer(text))
    chunks: list[str] = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        chunk = text[start:end].strip().rstrip(";").strip()
        if chunk:
            chunks.append(chunk)
    return chunks


def _tables_in(sql: str) -> list[str]:
    try:
        parsed = sqlglot.parse_one(sql, read="tsql")
    except Exception:
        # fall back to regex for FROM/JOIN/INTO/UPDATE targets
        found = re.findall(r"(?:FROM|JOIN|INTO|UPDATE)\s+([#\[\]\w\.]+)", sql, re.IGNORECASE)
        seen: list[str] = []
        for f in found:
            clean = f.strip("[]")
            if clean and clean.lower() not in ("select",) and clean not in seen:
                seen.append(clean)
        return seen
    names: list[str] = []
    for table in parsed.find_all(exp.Table):
        name = table.name
        if name and name not in names:
            names.append(name)
    return names


def _friendly_list(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _condition_text(chunk: str, keyword: str) -> str:
    rest = re.sub(rf"^\s*{keyword}\b", "", chunk, flags=re.IGNORECASE).strip()
    rest = re.sub(r"\bBEGIN\b.*", "", rest, flags=re.IGNORECASE | re.DOTALL).strip()
    return rest[:120] or "condition"


def _clause(sql: str, start: str, end_keywords: tuple[str, ...]) -> str:
    end_pattern = "|".join(re.escape(k) for k in end_keywords)
    pattern = rf"\b{re.escape(start)}\b\s+(.*?)(?=\b(?:{end_pattern})\b|$)"
    m = re.search(pattern, sql, re.IGNORECASE | re.DOTALL)
    if not m:
        return ""
    return re.sub(r"\s+", " ", m.group(1)).strip()


def _where_clause(sql: str) -> str:
    return _clause(sql, "WHERE", ("GROUP BY", "HAVING", "ORDER BY", "OPTION", "UNION", "END"))


def _group_clause(sql: str) -> str:
    return _clause(sql, "GROUP BY", ("HAVING", "ORDER BY", "OPTION", "UNION", "END"))


def _having_clause(sql: str) -> str:
    return _clause(sql, "HAVING", ("ORDER BY", "OPTION", "UNION", "END"))


def _order_clause(sql: str) -> str:
    return _clause(sql, "ORDER BY", ("OPTION", "UNION", "END"))


def _view_body(definition: str) -> str:
    m = re.search(
        r"CREATE\s+(?:OR\s+ALTER\s+)?VIEW\s+[\[\]\w\.]+(?:\s+WITH\s+.*?)?\s+AS\b(.*)",
        definition,
        re.IGNORECASE | re.DOTALL,
    )
    return m.group(1).strip() if m else definition.strip()


def _join_steps(sql: str) -> list[tuple[str, str]]:
    pattern = re.compile(
        r"\b((?:INNER|LEFT(?:\s+OUTER)?|RIGHT(?:\s+OUTER)?|FULL(?:\s+OUTER)?|CROSS)?\s*JOIN)"
        r"\s+([#\[\]\w\.]+)(?:\s+(?:AS\s+)?[\[\]\w]+)?\s*"
        r"(?:ON\s+(.*?))?"
        r"(?=\b(?:INNER|LEFT|RIGHT|FULL|CROSS)?\s*JOIN\b|\bWHERE\b|\bGROUP\s+BY\b|\bHAVING\b|\bORDER\s+BY\b|$)",
        re.IGNORECASE | re.DOTALL,
    )
    joins: list[tuple[str, str]] = []
    for m in pattern.finditer(sql):
        join_type = re.sub(r"\s+", " ", m.group(1).upper()).strip()
        target = m.group(2).strip()
        condition = re.sub(r"\s+", " ", (m.group(3) or "")).strip()
        detail = f"{join_type} {target}"
        if condition:
            detail += f" ON {condition}"
        joins.append((target.strip("[]"), detail))
    return joins


def _select_columns(sql: str) -> list[str]:
    try:
        parsed = sqlglot.parse_one(sql, read="tsql")
    except Exception:
        return []
    select = parsed if isinstance(parsed, exp.Select) else parsed.find(exp.Select)
    if not select:
        return []
    cols: list[str] = []
    for expr in select.expressions[:12]:
        rendered = expr.sql(dialect="tsql")
        cols.append(re.sub(r"\s+", " ", rendered).strip())
    return cols


def _add_select_analysis(fb: "_FlowBuilder", chunk: str, verb: str = "Read") -> None:
    tables = _tables_in(chunk)
    if tables:
        fb.add("source", f"{verb} source data from {_friendly_list(tables)}", detail=chunk, tables=tables)
    else:
        fb.add("select", f"{verb} calculated values", detail=chunk)

    for target, detail in _join_steps(chunk):
        fb.add("join", f"Join with {target}", detail=detail, tables=[target])

    where = _where_clause(chunk)
    if where:
        fb.add("filter", "Apply filter condition", detail=where, tables=tables)

    group_by = _group_clause(chunk)
    if group_by:
        fb.add("aggregate", "Group / summarize data", detail=group_by, tables=tables)

    having = _having_clause(chunk)
    if having:
        fb.add("filter", "Filter grouped results", detail=having, tables=tables)

    order_by = _order_clause(chunk)
    if order_by:
        fb.add("sort", "Sort final rows", detail=order_by, tables=tables)

    columns = _select_columns(chunk)
    if columns:
        fb.add(
            "output",
            f"Return {len(columns)} output column(s)",
            detail=", ".join(columns),
            tables=tables,
        )


class _FlowBuilder:
    def __init__(self) -> None:
        self.nodes: list[SpFlowNode] = []
        self.edges: list[SpFlowEdge] = []
        self._counter = 0
        self._last_id: Optional[str] = None
        self._pending_branch_label: Optional[str] = None

    def _next_id(self) -> str:
        self._counter += 1
        return f"n{self._counter}"

    def add(self, type_: str, label: str, detail: str = "", tables: Optional[list[str]] = None) -> str:
        node_id = self._next_id()
        self.nodes.append(
            SpFlowNode(id=node_id, type=type_, label=label, detail=detail[:400], tables=tables or [])
        )
        if self._last_id is not None:
            self.edges.append(
                SpFlowEdge(
                    id=f"e{self._last_id}-{node_id}",
                    source=self._last_id,
                    target=node_id,
                    label=self._pending_branch_label,
                )
            )
        self._pending_branch_label = None
        self._last_id = node_id
        return node_id

    def branch_label(self, label: str) -> None:
        self._pending_branch_label = label


def parse_procedure(name: str, definition: str) -> dict:
    params = _extract_params(definition)
    body = _body_after_as(definition)
    chunks = _split_statements(body)

    fb = _FlowBuilder()
    fb.add("start", f"Start: {name}", detail="Procedure begins")

    if params:
        param_desc = ", ".join(f"{p.name} ({p.data_type})" for p in params)
        fb.add("params", f"Receives {len(params)} input(s)", detail=param_desc)

    if_stack: list[str] = []  # node ids of open IF nodes

    for chunk in chunks:
        upper = chunk.upper()
        first_word = upper.split(None, 1)[0] if upper.split() else ""

        if first_word == "IF":
            cond = _condition_text(chunk, "IF")
            node_id = fb.add("decision", "Decision: is this true?", detail=cond)
            if_stack.append(node_id)
            fb.branch_label("Yes")
        elif first_word == "ELSE":
            if if_stack:
                fb._last_id = if_stack[-1]
                fb.branch_label("No")
        elif first_word == "WHILE":
            cond = _condition_text(chunk, "WHILE")
            fb.add("loop", "Repeat while condition holds", detail=cond)
        elif first_word in ("BEGIN", "END") and first_word == upper.strip():
            continue  # bare block markers
        elif upper.startswith("BEGIN TRY"):
            fb.add("try", "Try the following steps", detail="Errors will be caught below")
        elif upper.startswith("BEGIN CATCH"):
            fb.add("catch", "If something went wrong", detail="Error handling")
        elif upper.startswith(("END TRY", "END CATCH")):
            continue
        elif first_word == "DECLARE":
            table_var = re.search(r"DECLARE\s+(@\w+)\s+TABLE", chunk, re.IGNORECASE)
            if table_var:
                fb.add("temp_table", f"Create in-memory table {table_var.group(1)}", detail=chunk)
            # plain variable declarations are noise — skip
        elif first_word == "CREATE" and re.search(r"CREATE\s+TABLE\s+#", chunk, re.IGNORECASE):
            tname = re.search(r"CREATE\s+TABLE\s+(#\w+)", chunk, re.IGNORECASE)
            fb.add("temp_table", f"Create temporary table {tname.group(1) if tname else ''}", detail=chunk)
        elif first_word == "WITH":
            cte_names = re.findall(r"(\w+)\s+AS\s*\(", chunk)
            tables = _tables_in(chunk)
            fb.add(
                "cte",
                f"Prepare reusable step(s): {_friendly_list(cte_names) or 'CTE'}",
                detail=chunk,
                tables=tables,
            )
            _add_select_analysis(fb, chunk, "Read")
        elif first_word == "SELECT":
            tables = _tables_in(chunk)
            into = re.search(r"INTO\s+(#?\w+)", chunk, re.IGNORECASE)
            if into:
                fb.add(
                    "temp_table",
                    f"Copy data into {into.group(1)}",
                    detail=chunk,
                    tables=tables,
                )
                where = _where_clause(chunk)
                if where:
                    fb.add("filter", "Apply filter before storing rows", detail=where, tables=tables)
            else:
                _add_select_analysis(fb, chunk, "Read")
        elif first_word == "INSERT":
            tables = _tables_in(chunk)
            target = re.search(r"INSERT\s+(?:INTO\s+)?(#?[\[\]\w\.]+)", chunk, re.IGNORECASE)
            tgt = target.group(1).strip("[]") if target else (tables[0] if tables else "table")
            fb.add("insert", f"Add new rows into {tgt}", detail=chunk, tables=tables)
        elif first_word == "UPDATE":
            tables = _tables_in(chunk)
            tgt = tables[0] if tables else "table"
            fb.add("update", f"Change existing rows in {tgt}", detail=chunk, tables=tables)
            where = _where_clause(chunk)
            if where:
                fb.add("filter", "Only update rows matching condition", detail=where, tables=tables)
        elif first_word == "DELETE":
            tables = _tables_in(chunk)
            tgt = tables[0] if tables else "table"
            fb.add("delete", f"Remove rows from {tgt}", detail=chunk, tables=tables)
            where = _where_clause(chunk)
            if where:
                fb.add("filter", "Only delete rows matching condition", detail=where, tables=tables)
        elif first_word == "MERGE":
            tables = _tables_in(chunk)
            fb.add("merge", f"Sync data between {_friendly_list(tables) or 'tables'}", detail=chunk, tables=tables)
        elif first_word in ("EXEC", "EXECUTE"):
            called = re.search(r"EXEC(?:UTE)?\s+([\[\]\w\.@]+)", chunk, re.IGNORECASE)
            target = called.group(1).strip("[]") if called else "another procedure"
            fb.add("exec", f"Run another procedure: {target}", detail=chunk)
        elif first_word == "RETURN":
            fb.add("end", "Finish and return", detail=chunk)
        elif first_word in ("PRINT", "RAISERROR", "THROW"):
            fb.add("message", "Show a message / raise an error", detail=chunk)
        elif first_word in ("COMMIT", "ROLLBACK"):
            verb = "Save all changes" if first_word == "COMMIT" else "Undo all changes"
            fb.add("transaction", verb, detail=chunk)
        elif first_word == "SET":
            continue  # session options / variable assignment — noise
        elif first_word in ("DROP", "TRUNCATE"):
            tname = re.search(r"(?:DROP\s+TABLE|TRUNCATE\s+TABLE)\s+(?:IF\s+EXISTS\s+)?(#?[\[\]\w\.]+)", chunk, re.IGNORECASE)
            tgt = tname.group(1).strip("[]") if tname else "table"
            fb.add("delete", f"Clear out {tgt}", detail=chunk)

    if not fb.nodes or fb.nodes[-1].type != "end":
        fb.add("end", "End of procedure")

    return {
        "name": name,
        "params": params,
        "nodes": fb.nodes,
        "edges": fb.edges,
    }


def parse_view(name: str, definition: str) -> dict:
    body = _view_body(definition)

    fb = _FlowBuilder()
    fb.add("start", f"View: {name}", detail="View definition begins")

    cte_names = re.findall(r"(?:WITH|,)\s*([\[\]\w]+)\s+AS\s*\(", body, re.IGNORECASE)
    for cte in cte_names:
        clean = cte.strip("[]")
        fb.add("cte", f"Prepare reusable data step: {clean}", detail=body)

    _add_select_analysis(fb, body, "Read")

    if not fb.nodes or fb.nodes[-1].type != "end":
        fb.add("end", "End of view data flow")

    return {
        "name": name,
        "params": [],
        "nodes": fb.nodes,
        "edges": fb.edges,
    }
