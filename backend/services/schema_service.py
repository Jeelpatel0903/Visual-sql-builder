"""Read database metadata: tables, columns, PKs, FKs, stored procedures."""
from typing import Any

import pyodbc


def _close_cursor(cursor: Any) -> None:
    close = getattr(cursor, "close", None)
    if close is None:
        return
    try:
        close()
    except pyodbc.Error:
        pass


def _fetchall(conn: pyodbc.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[Any]:
    cursor = conn.cursor()
    try:
        return cursor.execute(sql, params).fetchall() if params else cursor.execute(sql).fetchall()
    finally:
        _close_cursor(cursor)


def _fetchone(conn: pyodbc.Connection, sql: str, params: tuple[Any, ...] = ()) -> Any:
    cursor = conn.cursor()
    try:
        return cursor.execute(sql, params).fetchone() if params else cursor.execute(sql).fetchone()
    finally:
        _close_cursor(cursor)

_TABLES_SQL = """
SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE
FROM INFORMATION_SCHEMA.TABLES
WHERE TABLE_TYPE IN ('BASE TABLE', 'VIEW')
ORDER BY TABLE_SCHEMA, TABLE_NAME
"""

_COLUMNS_SQL = """
SELECT
    c.TABLE_SCHEMA,
    c.TABLE_NAME,
    c.COLUMN_NAME,
    c.DATA_TYPE,
    c.IS_NULLABLE,
    c.CHARACTER_MAXIMUM_LENGTH,
    c.NUMERIC_PRECISION,
    c.NUMERIC_SCALE,
    COLUMNPROPERTY(OBJECT_ID(QUOTENAME(c.TABLE_SCHEMA) + '.' + QUOTENAME(c.TABLE_NAME)),
                   c.COLUMN_NAME, 'IsIdentity') AS IS_IDENTITY
FROM INFORMATION_SCHEMA.COLUMNS c
ORDER BY c.TABLE_SCHEMA, c.TABLE_NAME, c.ORDINAL_POSITION
"""

_PK_SQL = """
SELECT kcu.TABLE_SCHEMA, kcu.TABLE_NAME, kcu.COLUMN_NAME
FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
  ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
 AND tc.TABLE_SCHEMA = kcu.TABLE_SCHEMA
WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
"""

_FK_SQL = """
SELECT
    fk.name AS fk_name,
    fkc.constraint_column_id AS ordinal,
    sch1.name AS from_schema,
    t1.name AS from_table,
    c1.name AS from_column,
    sch2.name AS to_schema,
    t2.name AS to_table,
    c2.name AS to_column,
    c1.is_nullable AS source_nullable,
    fk.is_not_trusted
FROM sys.foreign_key_columns fkc
JOIN sys.foreign_keys fk ON fk.object_id = fkc.constraint_object_id
JOIN sys.tables t1 ON t1.object_id = fkc.parent_object_id
JOIN sys.schemas sch1 ON sch1.schema_id = t1.schema_id
JOIN sys.columns c1 ON c1.object_id = fkc.parent_object_id AND c1.column_id = fkc.parent_column_id
JOIN sys.tables t2 ON t2.object_id = fkc.referenced_object_id
JOIN sys.schemas sch2 ON sch2.schema_id = t2.schema_id
JOIN sys.columns c2 ON c2.object_id = fkc.referenced_object_id AND c2.column_id = fkc.referenced_column_id
ORDER BY fk.name, fkc.constraint_column_id
"""

_UNIQUE_KEY_SQL = """
SELECT
    s.name AS schema_name,
    t.name AS table_name,
    i.name AS index_name,
    ic.key_ordinal,
    c.name AS column_name
FROM sys.indexes i
JOIN sys.tables t ON t.object_id = i.object_id
JOIN sys.schemas s ON s.schema_id = t.schema_id
JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
WHERE i.is_unique = 1
  AND i.is_disabled = 0
  AND i.has_filter = 0
  AND ic.is_included_column = 0
  AND ic.key_ordinal > 0
ORDER BY s.name, t.name, i.name, ic.key_ordinal
"""

_SP_SQL = """
SELECT s.name AS schema_name, p.name, p.create_date, p.modify_date
FROM sys.procedures p
JOIN sys.schemas s ON s.schema_id = p.schema_id
WHERE p.is_ms_shipped = 0
ORDER BY s.name, p.name
"""

_CATALOGUE_CONTEXT_SQL = """
SELECT
    DB_NAME() AS database_name,
    (SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES
      WHERE TABLE_TYPE IN ('BASE TABLE', 'VIEW')) AS object_count,
    (SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS) AS column_count,
    (SELECT COUNT(*) FROM sys.procedures WHERE is_ms_shipped = 0) AS procedure_count,
    COALESCE(CONVERT(varchar(33), MAX(modify_date), 126), '') AS catalogue_version
FROM sys.objects
WHERE is_ms_shipped = 0
"""

_CATALOGUE_STAMP_SQL = """
SELECT COALESCE(CONVERT(varchar(33), MAX(modify_date), 126), '')
FROM sys.objects
WHERE is_ms_shipped = 0
"""

_CATALOGUE_TABLE_COUNT_SQL = """
SELECT COUNT(*)
FROM INFORMATION_SCHEMA.TABLES t
WHERE t.TABLE_TYPE IN ('BASE TABLE', 'VIEW')
  AND (? = '' OR t.TABLE_SCHEMA LIKE ? ESCAPE '\\'
       OR t.TABLE_NAME LIKE ? ESCAPE '\\'
       OR t.TABLE_SCHEMA + '.' + t.TABLE_NAME LIKE ? ESCAPE '\\'
       OR EXISTS (
           SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS c
           WHERE c.TABLE_SCHEMA = t.TABLE_SCHEMA
             AND c.TABLE_NAME = t.TABLE_NAME
             AND c.COLUMN_NAME LIKE ? ESCAPE '\\'
       ))
"""

_CATALOGUE_TABLE_PAGE_SQL = """
SELECT t.TABLE_SCHEMA, t.TABLE_NAME, t.TABLE_TYPE
FROM INFORMATION_SCHEMA.TABLES t
WHERE t.TABLE_TYPE IN ('BASE TABLE', 'VIEW')
  AND (? = '' OR t.TABLE_SCHEMA LIKE ? ESCAPE '\\'
       OR t.TABLE_NAME LIKE ? ESCAPE '\\'
       OR t.TABLE_SCHEMA + '.' + t.TABLE_NAME LIKE ? ESCAPE '\\'
       OR EXISTS (
           SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS c
           WHERE c.TABLE_SCHEMA = t.TABLE_SCHEMA
             AND c.TABLE_NAME = t.TABLE_NAME
             AND c.COLUMN_NAME LIKE ? ESCAPE '\\'
       ))
ORDER BY t.TABLE_SCHEMA, t.TABLE_NAME
OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
"""

_TABLE_COLUMNS_SQL = """
SELECT
    c.TABLE_SCHEMA, c.TABLE_NAME, c.COLUMN_NAME, c.DATA_TYPE, c.IS_NULLABLE,
    c.CHARACTER_MAXIMUM_LENGTH, c.NUMERIC_PRECISION, c.NUMERIC_SCALE,
    COLUMNPROPERTY(OBJECT_ID(QUOTENAME(c.TABLE_SCHEMA) + '.' + QUOTENAME(c.TABLE_NAME)),
                   c.COLUMN_NAME, 'IsIdentity') AS IS_IDENTITY
FROM INFORMATION_SCHEMA.COLUMNS c
WHERE c.TABLE_SCHEMA = ? AND c.TABLE_NAME = ?
ORDER BY c.ORDINAL_POSITION
"""

_TABLE_PK_SQL = """
SELECT kcu.COLUMN_NAME
FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
  ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
 AND tc.TABLE_SCHEMA = kcu.TABLE_SCHEMA
 AND tc.TABLE_NAME = kcu.TABLE_NAME
WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
  AND kcu.TABLE_SCHEMA = ? AND kcu.TABLE_NAME = ?
"""

_TABLE_UNIQUE_SQL = """
SELECT i.name, ic.key_ordinal, c.name
FROM sys.indexes i
JOIN sys.tables t ON t.object_id = i.object_id
JOIN sys.schemas s ON s.schema_id = t.schema_id
JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
WHERE s.name = ? AND t.name = ? AND i.is_unique = 1 AND i.is_disabled = 0
  AND i.has_filter = 0 AND ic.is_included_column = 0 AND ic.key_ordinal > 0
ORDER BY i.name, ic.key_ordinal
"""

_TABLE_RELATIONSHIPS_SQL = """
SELECT
    fk.name AS fk_name, fkc.constraint_column_id AS ordinal,
    sch1.name AS from_schema, t1.name AS from_table, c1.name AS from_column,
    sch2.name AS to_schema, t2.name AS to_table, c2.name AS to_column,
    c1.is_nullable AS source_nullable, fk.is_not_trusted
FROM sys.foreign_key_columns fkc
JOIN sys.foreign_keys fk ON fk.object_id = fkc.constraint_object_id
JOIN sys.tables t1 ON t1.object_id = fkc.parent_object_id
JOIN sys.schemas sch1 ON sch1.schema_id = t1.schema_id
JOIN sys.columns c1 ON c1.object_id = fkc.parent_object_id AND c1.column_id = fkc.parent_column_id
JOIN sys.tables t2 ON t2.object_id = fkc.referenced_object_id
JOIN sys.schemas sch2 ON sch2.schema_id = t2.schema_id
JOIN sys.columns c2 ON c2.object_id = fkc.referenced_object_id AND c2.column_id = fkc.referenced_column_id
WHERE (sch1.name = ? AND t1.name = ?) OR (sch2.name = ? AND t2.name = ?)
ORDER BY fk.name, fkc.constraint_column_id
"""

_CATALOGUE_PROCEDURE_COUNT_SQL = """
SELECT COUNT(*)
FROM sys.procedures p JOIN sys.schemas s ON s.schema_id = p.schema_id
WHERE p.is_ms_shipped = 0
  AND (? = '' OR s.name LIKE ? ESCAPE '\\' OR p.name LIKE ? ESCAPE '\\'
       OR s.name + '.' + p.name LIKE ? ESCAPE '\\')
"""

_CATALOGUE_PROCEDURE_PAGE_SQL = """
SELECT s.name, p.name, p.create_date, p.modify_date
FROM sys.procedures p JOIN sys.schemas s ON s.schema_id = p.schema_id
WHERE p.is_ms_shipped = 0
  AND (? = '' OR s.name LIKE ? ESCAPE '\\' OR p.name LIKE ? ESCAPE '\\'
       OR s.name + '.' + p.name LIKE ? ESCAPE '\\')
ORDER BY s.name, p.name
OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
"""


def _search_pattern(value: str) -> tuple[str, str, str, str]:
    query = value.strip()[:128]
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    return query, pattern, pattern, pattern


def _table_search_pattern(value: str) -> tuple[str, str, str, str, str]:
    query, schema_pattern, name_pattern, full_pattern = _search_pattern(value)
    return query, schema_pattern, name_pattern, full_pattern, name_pattern


def catalogue_context(conn: pyodbc.Connection, *, object_threshold: int, column_threshold: int, page_size: int) -> dict[str, Any]:
    row = _fetchone(conn, _CATALOGUE_CONTEXT_SQL)
    object_count = int(row[1] or 0)
    column_count = int(row[2] or 0)
    return {
        "database": str(row[0] or ""),
        "object_count": object_count,
        "column_count": column_count,
        "procedure_count": int(row[3] or 0),
        "large_database": object_count >= object_threshold or column_count >= column_threshold,
        "catalogue_version": str(row[4] or ""),
        "page_size": page_size,
    }


def catalogue_stamp(conn: pyodbc.Connection) -> str:
    """Return bounded metadata freshness evidence without scanning row data."""
    row = _fetchone(conn, _CATALOGUE_STAMP_SQL)
    return str(row[0] or "") if row is not None else ""


def catalogue_tables(
    conn: pyodbc.Connection, *, query: str, cursor: int, limit: int
) -> dict[str, Any]:
    search = _table_search_pattern(query)
    total = int(_fetchone(conn, _CATALOGUE_TABLE_COUNT_SQL, search)[0] or 0)
    rows = _fetchall(conn, _CATALOGUE_TABLE_PAGE_SQL, (*search, cursor, limit))
    items = [
        {
            "schema": str(row[0]),
            "name": str(row[1]),
            "type": "view" if str(row[2]) == "VIEW" else "table",
            "columns": [],
        }
        for row in rows
    ]
    loaded = len(items)
    return {
        "database": str(_fetchone(conn, "SELECT DB_NAME()")[0] or ""),
        "items": items,
        "loaded_count": loaded,
        "total_count": total,
        "next_cursor": cursor + loaded if cursor + loaded < total else None,
        "query": search[0],
    }


def catalogue_procedures(
    conn: pyodbc.Connection, *, query: str, cursor: int, limit: int
) -> dict[str, Any]:
    search = _search_pattern(query)
    total = int(_fetchone(conn, _CATALOGUE_PROCEDURE_COUNT_SQL, search)[0] or 0)
    rows = _fetchall(conn, _CATALOGUE_PROCEDURE_PAGE_SQL, (*search, cursor, limit))
    items = [
        {
            "schema": str(row[0]),
            "name": str(row[1]),
            "created": row[2].isoformat() if row[2] else None,
            "modified": row[3].isoformat() if row[3] else None,
        }
        for row in rows
    ]
    loaded = len(items)
    return {
        "items": items,
        "loaded_count": loaded,
        "total_count": total,
        "next_cursor": cursor + loaded if cursor + loaded < total else None,
        "query": search[0],
    }


def catalogue_table_details(
    conn: pyodbc.Connection, *, schema: str, table: str
) -> dict[str, Any]:
    table_row = _fetchone(
        conn,
        """SELECT TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES
           WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ?
             AND TABLE_TYPE IN ('BASE TABLE', 'VIEW')""",
        (schema, table),
    )
    if table_row is None:
        raise KeyError(f"Table or view '{schema}.{table}' is not visible.")
    pk_columns = {
        str(row[0]).casefold() for row in _fetchall(conn, _TABLE_PK_SQL, (schema, table))
    }
    unique_groups: dict[str, list[str]] = {}
    for row in _fetchall(conn, _TABLE_UNIQUE_SQL, (schema, table)):
        unique_groups.setdefault(str(row[0]), []).append(str(row[2]))
    single_unique = {
        columns[0].casefold() for columns in unique_groups.values() if len(columns) == 1
    }
    columns = [
        {
            "name": str(row[2]),
            "data_type": str(row[3]),
            "is_nullable": str(row[4]) == "YES",
            "max_length": row[5],
            "numeric_precision": row[6],
            "numeric_scale": row[7],
            "is_primary_key": str(row[2]).casefold() in pk_columns,
            "is_identity": bool(row[8]),
            "is_unique": str(row[2]).casefold() in single_unique,
        }
        for row in _fetchall(conn, _TABLE_COLUMNS_SQL, (schema, table))
    ]
    relationship_rows = _fetchall(
        conn, _TABLE_RELATIONSHIPS_SQL, (schema, table, schema, table)
    )
    foreign_keys = [
        {
            "name": str(row[0]),
            "from_schema": str(row[2]),
            "from_table": str(row[3]),
            "from_column": str(row[4]),
            "to_schema": str(row[5]),
            "to_table": str(row[6]),
            "to_column": str(row[7]),
        }
        for row in relationship_rows
    ]
    groups: dict[tuple[str, str, str, str, str], list[Any]] = {}
    for row in relationship_rows:
        groups.setdefault(
            (str(row[0]), str(row[2]), str(row[3]), str(row[5]), str(row[6])), []
        ).append(row)
    relationships = []
    for (name, from_schema, from_table, to_schema, to_table), rows in groups.items():
        ordered = sorted(rows, key=lambda item: int(item[1]))
        source_columns = [str(item[4]).casefold() for item in ordered]
        source_unique = (
            from_schema.casefold() == schema.casefold()
            and from_table.casefold() == table.casefold()
            and any(
                [column.casefold() for column in group] == source_columns
                for group in unique_groups.values()
            )
        )
        relationships.append(
            {
                "id": f"{from_schema}.{from_table}.{name}",
                "name": name,
                "from_schema": from_schema,
                "from_table": from_table,
                "to_schema": to_schema,
                "to_table": to_table,
                "column_mappings": [
                    {
                        "ordinal": int(item[1]),
                        "from_column": str(item[4]),
                        "to_column": str(item[7]),
                    }
                    for item in ordered
                ],
                "source_nullable": any(bool(item[8]) for item in ordered),
                "source_unique": source_unique,
                "target_unique": True,
                "trusted": not any(bool(item[9]) for item in ordered),
                "cardinality": "one_to_one" if source_unique else "many_to_one",
                "evidence": "database_foreign_key",
            }
        )
    return {
        "table": {
            "schema": schema,
            "name": table,
            "type": "view" if str(table_row[0]) == "VIEW" else "table",
            "columns": columns,
        },
        "foreign_keys": foreign_keys,
        "relationships": relationships,
    }


def read_schema(conn: pyodbc.Connection) -> dict[str, Any]:
    database = _fetchone(conn, "SELECT DB_NAME()")[0]

    pk_set: set[tuple[str, str, str]] = {
        (r[0], r[1], r[2]) for r in _fetchall(conn, _PK_SQL)
    }
    unique_groups: dict[tuple[str, str, str], list[str]] = {}
    for row in _fetchall(conn, _UNIQUE_KEY_SQL):
        unique_groups.setdefault((str(row[0]), str(row[1]), str(row[2])), []).append(str(row[4]))
    unique_keys = {
        (schema.lower(), table.lower(), tuple(column.lower() for column in columns))
        for (schema, table, _), columns in unique_groups.items()
    }
    single_unique_columns = {
        (schema, table, columns[0])
        for schema, table, columns in unique_keys
        if len(columns) == 1
    }

    columns_by_table: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in _fetchall(conn, _COLUMNS_SQL):
        key = (r[0], r[1])
        columns_by_table.setdefault(key, []).append(
            {
                "name": r[2],
                "data_type": r[3],
                "is_nullable": r[4] == "YES",
                "max_length": r[5],
                "is_primary_key": (r[0], r[1], r[2]) in pk_set,
                "is_identity": bool(r[8]),
                "is_unique": (str(r[0]).lower(), str(r[1]).lower(), str(r[2]).lower()) in single_unique_columns,
                "numeric_precision": r[6],
                "numeric_scale": r[7],
            }
        )

    tables = []
    for r in _fetchall(conn, _TABLES_SQL):
        tables.append(
            {
                "schema": r[0],
                "name": r[1],
                "type": "view" if r[2] == "VIEW" else "table",
                "columns": columns_by_table.get((r[0], r[1]), []),
            }
        )

    fk_rows = _fetchall(conn, _FK_SQL)
    foreign_keys = [
        {
            "name": r[0],
            "from_schema": r[2],
            "from_table": r[3],
            "from_column": r[4],
            "to_schema": r[5],
            "to_table": r[6],
            "to_column": r[7],
        }
        for r in fk_rows
    ]

    relationship_groups: dict[tuple[str, str, str, str, str], list[Any]] = {}
    for row in fk_rows:
        key = (str(row[0]), str(row[2]), str(row[3]), str(row[5]), str(row[6]))
        relationship_groups.setdefault(key, []).append(row)
    relationships = []
    for (name, from_schema, from_table, to_schema, to_table), rows in relationship_groups.items():
        ordered = sorted(rows, key=lambda row: int(row[1]))
        source_columns = tuple(str(row[4]).lower() for row in ordered)
        source_unique = (from_schema.lower(), from_table.lower(), source_columns) in unique_keys
        relationships.append({
            "id": f"{from_schema}.{from_table}.{name}",
            "name": name,
            "from_schema": from_schema,
            "from_table": from_table,
            "to_schema": to_schema,
            "to_table": to_table,
            "column_mappings": [
                {"ordinal": int(row[1]), "from_column": str(row[4]), "to_column": str(row[7])}
                for row in ordered
            ],
            "source_nullable": any(bool(row[8]) for row in ordered),
            "source_unique": source_unique,
            "target_unique": True,
            "trusted": not any(bool(row[9]) for row in ordered),
            "cardinality": "one_to_one" if source_unique else "many_to_one",
            "evidence": "database_foreign_key",
        })

    procedures = [
        {
            "schema": r[0],
            "name": r[1],
            "created": r[2].isoformat() if r[2] else None,
            "modified": r[3].isoformat() if r[3] else None,
        }
        for r in _fetchall(conn, _SP_SQL)
    ]

    return {
        "database": database,
        "tables": tables,
        "foreign_keys": foreign_keys,
        "relationships": relationships,
        "procedures": procedures,
    }


def fetch_sp_definition(conn: pyodbc.Connection, name: str) -> dict[str, str]:
    """name may be 'dbo.MyProc' or 'MyProc'."""
    if "." in name:
        schema, proc = name.split(".", 1)
    else:
        schema, proc = "dbo", name
    row = _fetchone(
        conn,
        """SELECT m.definition
           FROM sys.sql_modules m
           JOIN sys.procedures p ON p.object_id = m.object_id
           JOIN sys.schemas s ON s.schema_id = p.schema_id
           WHERE s.name = ? AND p.name = ?""",
        (schema, proc),
    )
    if row is None:
        raise KeyError(f"Stored procedure '{schema}.{proc}' not found")
    if row[0] is None:
        raise PermissionError(
            f"Stored procedure '{schema}.{proc}' definition is not available. "
            "It may be encrypted, or your login may not have VIEW DEFINITION permission."
        )
    return {"schema": schema, "name": proc, "definition": row[0]}


def fetch_view_definition(conn: pyodbc.Connection, name: str) -> dict[str, str]:
    """name may be 'dbo.MyView' or 'MyView'."""
    if "." in name:
        schema, view = name.split(".", 1)
    else:
        schema, view = "dbo", name
    row = _fetchone(
        conn,
        """SELECT m.definition
           FROM sys.sql_modules m
           JOIN sys.views v ON v.object_id = m.object_id
           JOIN sys.schemas s ON s.schema_id = v.schema_id
           WHERE s.name = ? AND v.name = ?""",
        (schema, view),
    )
    if row is None:
        raise KeyError(f"View '{schema}.{view}' not found")
    if row[0] is None:
        raise PermissionError(
            f"View '{schema}.{view}' definition is not available. "
            "Your login may not have VIEW DEFINITION permission."
        )
    return {"schema": schema, "name": view, "definition": row[0]}
