"""Accuracy-first stored procedure/view lineage backed by ScriptDOM and SQL Server metadata.

The service never executes the selected object. ScriptDOM supplies source-accurate
structure while SQL Server catalog/DMF calls are used only to bind and corroborate
facts. Anything that cannot be proven is returned as unresolved.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

import pyodbc

from config import get_settings
from models.schemas import (
    SourceSpan,
    SpViewerAnalysisResponse,
    SpViewerAnalyzeRequest,
    SpViewerCacheInfo,
    SpViewerCoverage,
    SpViewerDiagnostic,
    SpViewerJoin,
    SpViewerObjectInfo,
    SpViewerOutputColumn,
    SpViewerResultSet,
    SpViewerSourceColumn,
    SpViewerTableRef,
)

ANALYZER_VERSION = "sp-viewer-v2.1"
logger = logging.getLogger(__name__)


class ParserUnavailableError(RuntimeError):
    pass


class ObjectChangedError(RuntimeError):
    pass


class InvalidDraftError(ValueError):
    pass


class ObjectNotFoundError(KeyError):
    pass


class DefinitionPermissionError(PermissionError):
    pass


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


@dataclass(frozen=True)
class CatalogColumn:
    name: str
    data_type: str
    is_nullable: bool
    ordinal: int


@dataclass(frozen=True)
class CatalogObject:
    database: str
    schema: str
    name: str
    kind: str
    columns: tuple[CatalogColumn, ...]

    @property
    def full_name(self) -> str:
        return f"{self.schema}.{self.name}"


class _AnalysisCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: OrderedDict[str, tuple[float, SpViewerAnalysisResponse]] = OrderedDict()

    def get(self, key: str) -> Optional[SpViewerAnalysisResponse]:
        settings = get_settings()
        now = time.monotonic()
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            created, value = item
            if now - created > settings.sp_viewer_cache_ttl_seconds:
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return value.model_copy(deep=True)

    def put(self, key: str, value: SpViewerAnalysisResponse) -> None:
        settings = get_settings()
        with self._lock:
            self._items[key] = (time.monotonic(), value.model_copy(deep=True))
            self._items.move_to_end(key)
            while len(self._items) > settings.sp_viewer_cache_size:
                self._items.popitem(last=False)


_cache = _AnalysisCache()


def _clean_identifier(value: str) -> str:
    value = value.strip()
    value = re.sub(r"\[([^\]]+)\]", r"\1", value)
    value = value.replace('"', "")
    return re.sub(r"\s*\.\s*", ".", value).strip(" ,;")


def _split_object_name(name: str) -> tuple[str, str]:
    clean = _clean_identifier(name)
    parts = [part for part in clean.split(".") if part]
    if len(parts) == 1:
        return "dbo", parts[0]
    if len(parts) == 2:
        return parts[0], parts[1]
    raise ValueError("Use object name as schema.name.")


def _definition_hash(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _span(data: Optional[dict[str, Any]]) -> Optional[SourceSpan]:
    if not data:
        return None
    return SourceSpan(**data)


def _parser_request(source: str, kind: str, name: str, server_major: Optional[int]) -> dict[str, Any]:
    settings = get_settings()
    body = json.dumps(
        {
            "source": source,
            "object_kind": kind,
            "object_name": name,
            "server_major_version": server_major,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{settings.tsql_parser_url}/parse",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(
            request, timeout=settings.sp_viewer_parser_timeout_seconds
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ParserUnavailableError(f"T-SQL parser service is unavailable: {exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ParserUnavailableError("T-SQL parser returned an invalid response.") from exc
    if not isinstance(payload, dict) or "success" not in payload:
        raise ParserUnavailableError("T-SQL parser response is missing its status.")
    return payload


def _fetch_object(conn: pyodbc.Connection, kind: str, name: str) -> dict[str, Any]:
    schema, bare_name = _split_object_name(name)
    expected_type = "V" if kind == "view" else "P"
    row = _fetchone(
        conn,
        """
        SELECT
            DB_NAME(), s.name, o.name, o.object_id, o.modify_date, m.definition,
            TRY_CONVERT(int, SERVERPROPERTY('ProductMajorVersion')),
            (SELECT MAX(all_objects.modify_date)
             FROM sys.objects AS all_objects
             WHERE all_objects.is_ms_shipped = 0)
        FROM sys.objects o
        JOIN sys.schemas s ON s.schema_id = o.schema_id
        LEFT JOIN sys.sql_modules m ON m.object_id = o.object_id
        WHERE s.name = ? AND o.name = ? AND o.type = ?
        """,
        (schema, bare_name, expected_type),
    )
    if row is None:
        label = "View" if kind == "view" else "Stored procedure"
        raise ObjectNotFoundError(f"{label} '{schema}.{bare_name}' was not found.")
    if row[5] is None:
        raise DefinitionPermissionError(
            f"Definition for '{schema}.{bare_name}' is unavailable. It may be encrypted, "
            "or the login may not have VIEW DEFINITION permission."
        )
    return {
        "database": str(row[0]),
        "schema": str(row[1]),
        "name": str(row[2]),
        "object_id": int(row[3]),
        "modified_at": _iso(row[4]),
        "definition": str(row[5]),
        "server_major_version": int(row[6]) if row[6] is not None else None,
        "catalog_modified_at": _iso(row[7]),
    }


def _sql_type(row: Any) -> str:
    name = str(row[5])
    max_length = row[6]
    precision = row[7]
    scale = row[8]
    if name in {"varchar", "char", "varbinary", "binary"}:
        return f"{name}({'max' if max_length == -1 else max_length})"
    if name in {"nvarchar", "nchar"}:
        length = "max" if max_length == -1 else int(max_length or 0) // 2
        return f"{name}({length})"
    if name in {"decimal", "numeric"}:
        return f"{name}({precision},{scale})"
    if name in {"datetime2", "datetimeoffset", "time"} and scale is not None:
        return f"{name}({scale})"
    return name


def _read_catalog(conn: pyodbc.Connection) -> tuple[dict[str, CatalogObject], dict[str, str]]:
    rows = _fetchall(
        conn,
        """
        SELECT
            DB_NAME(), s.name, o.name, o.type, c.column_id, t.name,
            c.max_length, c.precision, c.scale, c.is_nullable, c.name
        FROM sys.objects o
        JOIN sys.schemas s ON s.schema_id = o.schema_id
        JOIN sys.columns c ON c.object_id = o.object_id
        JOIN sys.types t ON t.user_type_id = c.user_type_id
        WHERE o.type IN ('U', 'V', 'IF', 'TF')
        ORDER BY s.name, o.name, c.column_id
        """,
    )
    grouped: dict[tuple[str, str, str, str], list[CatalogColumn]] = {}
    for row in rows:
        key = (str(row[0]), str(row[1]), str(row[2]), str(row[3]))
        grouped.setdefault(key, []).append(
            CatalogColumn(
                name=str(row[10]),
                data_type=_sql_type(row),
                is_nullable=bool(row[9]),
                ordinal=int(row[4]),
            )
        )
    catalog: dict[str, CatalogObject] = {}
    for (database, schema, name, raw_kind), columns in grouped.items():
        kind = "view" if raw_kind == "V" else "function" if raw_kind in {"IF", "TF"} else "table"
        item = CatalogObject(database, schema, name, kind, tuple(columns))
        catalog[f"{schema}.{name}".lower()] = item

    synonyms: dict[str, str] = {}
    try:
        synonym_rows = _fetchall(
            conn,
            """
            SELECT s.name, sy.name, sy.base_object_name
            FROM sys.synonyms sy
            JOIN sys.schemas s ON s.schema_id = sy.schema_id
            """,
        )
        synonyms = {
            f"{str(row[0])}.{str(row[1])}".lower(): _clean_identifier(str(row[2]))
            for row in synonym_rows
        }
    except pyodbc.Error:
        synonyms = {}
    return catalog, synonyms


def _resolve_catalog_object(
    raw_name: str,
    catalog: dict[str, CatalogObject],
    synonyms: dict[str, str],
    default_schema: str,
    current_database: str,
    seen_synonyms: Optional[set[str]] = None,
) -> tuple[Optional[CatalogObject], Optional[str]]:
    clean = _clean_identifier(raw_name)
    parts = [part for part in clean.split(".") if part]
    if not parts:
        return None, "EMPTY_IDENTIFIER"
    if len(parts) >= 4 and parts[-4].lower() not in {"", current_database.lower()}:
        return None, "CROSS_SERVER_METADATA_UNAVAILABLE"
    if len(parts) >= 3 and parts[-3].lower() != current_database.lower():
        return None, "CROSS_DATABASE_METADATA_UNAVAILABLE"
    if len(parts) >= 2:
        key = f"{parts[-2]}.{parts[-1]}".lower()
    else:
        preferred = f"{default_schema}.{parts[-1]}".lower()
        if preferred in catalog or preferred in synonyms:
            key = preferred
        else:
            matches = [candidate for candidate in catalog if candidate.endswith(f".{parts[-1].lower()}")]
            if len(matches) != 1:
                return None, "AMBIGUOUS_OR_MISSING_OBJECT"
            key = matches[0]
    if key in synonyms:
        seen = set() if seen_synonyms is None else set(seen_synonyms)
        if key in seen:
            return None, "SYNONYM_RECURSION"
        seen.add(key)
        target = synonyms[key]
        return _resolve_catalog_object(
            target,
            catalog,
            synonyms,
            default_schema,
            current_database,
            seen,
        )
    return catalog.get(key), None if key in catalog else "OBJECT_METADATA_NOT_FOUND"


def _column_for(item: CatalogObject, name: str) -> Optional[CatalogColumn]:
    return next((column for column in item.columns if column.name.lower() == name.lower()), None)


def _dependency_diagnostics(
    conn: pyodbc.Connection,
    qualified_name: str,
    resolved_objects: Iterable[CatalogObject],
) -> list[SpViewerDiagnostic]:
    diagnostics: list[SpViewerDiagnostic] = []
    try:
        rows = _fetchall(
            conn,
            """
            SELECT
                referenced_database_name, referenced_schema_name,
                referenced_entity_name, referenced_minor_name,
                is_ambiguous, is_incomplete, is_all_columns_found
            FROM sys.dm_sql_referenced_entities(?, 'OBJECT')
            """,
            (qualified_name,),
        )
    except pyodbc.Error as exc:
        return [
            SpViewerDiagnostic(
                code="DEPENDENCY_METADATA_UNAVAILABLE",
                severity="warning",
                scope="object",
                message=f"SQL Server dependency metadata could not be read: {exc}",
                remediation="Grant VIEW DEFINITION and retry, or review static results as partial.",
            )
        ]
    dependency_objects = {
        f"{str(row[1] or 'dbo')}.{str(row[2])}".lower()
        for row in rows
        if row[2]
    }
    for row in rows:
        if bool(row[4]) or bool(row[5]) or (row[6] is not None and not bool(row[6])):
            label = ".".join(str(part) for part in (row[1], row[2], row[3]) if part)
            diagnostics.append(
                SpViewerDiagnostic(
                    code="DEPENDENCY_INCOMPLETE",
                    severity="warning",
                    scope="object",
                    message=f"SQL Server reports incomplete or ambiguous dependency metadata for {label}.",
                    remediation="Qualify identifiers and remove late-bound references where possible.",
                )
            )
    for item in {obj.full_name.lower(): obj for obj in resolved_objects}.values():
        if item.full_name.lower() not in dependency_objects:
            diagnostics.append(
                SpViewerDiagnostic(
                    code="DEPENDENCY_MISMATCH",
                    severity="warning",
                    scope="object",
                    message=f"Parsed source references {item.full_name}, but SQL Server dependency metadata did not corroborate it.",
                    remediation="Review dynamic, deferred, synonym, or cross-database binding for this source.",
                )
            )
    return diagnostics


def _describe_first_result(
    conn: pyodbc.Connection, object_id: int
) -> tuple[list[dict[str, Any]], Optional[SpViewerDiagnostic]]:
    try:
        rows = _fetchall(
            conn,
            """
            SELECT
                column_ordinal, name, is_nullable, system_type_name,
                source_database, source_schema, source_table, source_column,
                error_type_desc, error_message
            FROM sys.dm_exec_describe_first_result_set_for_object(?, 1)
            ORDER BY column_ordinal
            """,
            (object_id,),
        )
    except pyodbc.Error as exc:
        return [], SpViewerDiagnostic(
            code="FIRST_RESULT_METADATA_UNAVAILABLE",
            severity="warning",
            scope="result-1",
            message=f"SQL Server could not describe the first result set: {exc}",
            remediation="Review temporary tables, dynamic SQL, conflicting paths, and metadata permissions.",
        )
    if rows and rows[0][8]:
        code = str(rows[0][8])
        return [], SpViewerDiagnostic(
            code=f"FIRST_RESULT_{code}",
            severity="warning",
            scope="result-1",
            message=str(rows[0][9] or f"SQL Server reported {code} for the first result set."),
            remediation="Treat the result as partial until the runtime-dependent construct is removed or isolated.",
        )
    return [
        {
            "ordinal": int(row[0]),
            "name": str(row[1]) if row[1] is not None else None,
            "is_nullable": bool(row[2]) if row[2] is not None else None,
            "data_type": str(row[3]) if row[3] is not None else None,
            "source_database": str(row[4]) if row[4] is not None else None,
            "source_schema": str(row[5]) if row[5] is not None else None,
            "source_table": str(row[6]) if row[6] is not None else None,
            "source_column": str(row[7]) if row[7] is not None else None,
        }
        for row in rows
        if row[0] is not None
    ], None


def _diagnostic_from_parser(data: dict[str, Any]) -> SpViewerDiagnostic:
    return SpViewerDiagnostic(
        code=str(data.get("code", "PARSER_DIAGNOSTIC")),
        severity=data.get("severity", "warning"),
        scope=str(data.get("scope", "object")),
        message=str(data.get("message", "Parser diagnostic")),
        remediation=str(data.get("remediation", "")),
        span=_span(data.get("span")),
    )


class _ResultResolver:
    def __init__(
        self,
        parsed_result: dict[str, Any],
        catalog: dict[str, CatalogObject],
        synonyms: dict[str, str],
        database: str,
        default_schema: str,
        intermediate_tables: dict[str, list[dict[str, Any]]],
    ) -> None:
        self.parsed_result = parsed_result
        self.catalog = catalog
        self.synonyms = synonyms
        self.database = database
        self.default_schema = default_schema
        self.intermediate_tables = {
            key: [row if isinstance(row, dict) else {"name": row[0], "data_type": row[1]}
                  for row in rows]
            for key, rows in intermediate_tables.items()
        }
        self.scopes = {scope["id"]: scope for scope in parsed_result.get("scopes", [])}
        self.scope_columns: dict[str, list[SpViewerOutputColumn]] = {}
        self.enriched_refs: dict[str, list[SpViewerTableRef]] = {}
        self.ref_catalog: dict[str, CatalogObject] = {}
        self.diagnostics: list[SpViewerDiagnostic] = []
        self.resolved_objects: list[CatalogObject] = []

    def _refs(self, scope_id: str) -> list[SpViewerTableRef]:
        if scope_id in self.enriched_refs:
            return self.enriched_refs[scope_id]
        scope = self.scopes.get(scope_id, {})
        output: list[SpViewerTableRef] = []
        for raw in scope.get("table_refs", []):
            kind = str(raw.get("kind", "unknown"))
            evidence = "unresolved"
            database: Optional[str] = None
            schema: Optional[str] = None
            table = str(raw.get("raw_name", "unknown"))
            source_scope_id = raw.get("source_scope_id")
            if source_scope_id:
                evidence = "statically_resolved"
                table = str(raw.get("raw_name", table))
            elif kind in {"temp", "table_var"}:
                if _clean_identifier(table).lower() in self.intermediate_tables:
                    evidence = "statically_resolved"
                else:
                    self.diagnostics.append(
                        SpViewerDiagnostic(
                            code="INTERMEDIATE_SCHEMA_UNRESOLVED",
                            severity="warning",
                            scope=str(self.parsed_result.get("id", "result")),
                            message=f"Schema propagation for intermediate source {table} could not be proven.",
                            remediation="Declare an explicit table schema or avoid runtime-dependent SELECT INTO shapes.",
                            span=_span(raw.get("span")),
                        )
                    )
            else:
                item, reason = _resolve_catalog_object(
                    table, self.catalog, self.synonyms, self.default_schema, self.database
                )
                if item is not None:
                    evidence = "database_verified"
                    database = item.database
                    schema = item.schema
                    table = item.name
                    kind = item.kind
                    self.ref_catalog[str(raw.get("id"))] = item
                    self.resolved_objects.append(item)
                    if item.kind in {"view", "function"}:
                        label = "view" if item.kind == "view" else "table-valued function"
                        self.diagnostics.append(
                            SpViewerDiagnostic(
                                code=(
                                    "VIEW_BASE_LINEAGE_NOT_EXPANDED"
                                    if item.kind == "view"
                                    else "FUNCTION_BODY_LINEAGE_NOT_EXPANDED"
                                ),
                                severity="warning",
                                scope=str(self.parsed_result.get("id", "result")),
                                message=(
                                    f"Live metadata verifies {item.full_name} as a {label}, but its internal base-object lineage is not expanded."
                                ),
                                remediation=(
                                    f"Analyze {item.full_name} separately before claiming base-table lineage coverage."
                                ),
                                span=_span(raw.get("span")),
                            )
                        )
                else:
                    self.diagnostics.append(
                        SpViewerDiagnostic(
                            code=reason or "OBJECT_METADATA_NOT_FOUND",
                            severity="warning",
                            scope=str(self.parsed_result.get("id", "result")),
                            message=f"Live metadata could not uniquely resolve source {table}.",
                            remediation="Use a fully qualified accessible object name.",
                            span=_span(raw.get("span")),
                        )
                    )
            output.append(
                SpViewerTableRef(
                    id=str(raw.get("id")),
                    database=database,
                    schema=schema,
                    table=table,
                    alias=str(raw.get("alias") or table.split(".")[-1]),
                    kind=kind if kind in {
                        "table", "view", "cte", "derived", "temp", "table_var", "function", "unknown"
                    } else "unknown",
                    evidence=evidence,
                    source_scope_id=source_scope_id,
                    span=_span(raw.get("span")),
                )
            )
        self.enriched_refs[scope_id] = output
        return output

    @staticmethod
    def _ref_matches(ref: SpViewerTableRef, qualifier: str) -> bool:
        qualifier = _clean_identifier(qualifier).lower()
        candidates = {
            ref.alias.lower(),
            ref.table.lower(),
            f"{ref.schema_name}.{ref.table}".lower() if ref.schema_name else "",
        }
        return qualifier in candidates or qualifier.split(".")[-1] in candidates

    def _columns_for_ref(self, ref: SpViewerTableRef) -> list[tuple[str, Optional[str], Optional[bool]]]:
        if ref.source_scope_id:
            return [
                (column.output_name, column.data_type, column.is_nullable)
                for column in self.resolve_scope(ref.source_scope_id)
            ]
        intermediate = self.intermediate_tables.get(_clean_identifier(ref.table).lower())
        if intermediate is not None:
            return [(row["name"], row.get("data_type"), None) for row in intermediate if row["name"] != "*"]
        item = next(
            (
                candidate
                for candidate in self.resolved_objects
                if candidate.name.lower() == ref.table.lower()
                and (not ref.schema_name or candidate.schema.lower() == ref.schema_name.lower())
            ),
            None,
        )
        return [] if item is None else [
            (column.name, column.data_type, column.is_nullable) for column in item.columns
        ]

    def _resolve_token(
        self, token: dict[str, Any], refs: list[SpViewerTableRef]
    ) -> tuple[list[SpViewerSourceColumn], Optional[str]]:
        qualifier = token.get("qualifier")
        column_name = str(token.get("column", ""))
        raw = str(token.get("raw", column_name))
        candidates = refs
        if qualifier:
            candidates = [ref for ref in refs if self._ref_matches(ref, str(qualifier))]
        else:
            candidates = [
                ref for ref in refs
                if any(name.lower() == column_name.lower() for name, _, _ in self._columns_for_ref(ref))
            ]
        matches: list[SpViewerSourceColumn] = []
        for ref in candidates:
            if ref.source_scope_id:
                source_output = next(
                    (
                        output
                        for output in self.resolve_scope(ref.source_scope_id)
                        if output.output_name.lower() == column_name.lower()
                    ),
                    None,
                )
                if source_output is None:
                    continue
                if source_output.source_columns:
                    matches.extend(source_output.source_columns)
                else:
                    matches.append(
                        SpViewerSourceColumn(
                            table=ref.table,
                            alias=ref.alias,
                            column=column_name,
                            raw=raw,
                            evidence=source_output.evidence,
                        )
                    )
                continue
            intermediate = self.intermediate_tables.get(_clean_identifier(ref.table).lower())
            if intermediate is not None:
                match = next((item for item in intermediate if item["name"].lower() == column_name.lower()), None)
                if match is not None:
                    source_scope_id = match.get("source_scope_id")
                    if source_scope_id:
                        scope_outputs = self.resolve_scope(source_scope_id)
                        source_output = next((column for column in scope_outputs
                                              if column.output_name.lower() == column_name.lower()), None)
                        if source_output is None and match.get("ordinal"):
                            source_output = next((column for column in scope_outputs
                                                  if column.ordinal == match["ordinal"]), None)
                        if source_output and source_output.source_columns:
                            matches.extend(source_output.source_columns)
                            continue
                    matches.append(
                        SpViewerSourceColumn(
                            table=ref.table,
                            alias=ref.alias,
                            column=match["name"],
                            raw=raw,
                            evidence="statically_resolved",
                        )
                    )
                continue
            item = next(
                (
                    candidate for candidate in self.resolved_objects
                    if candidate.name.lower() == ref.table.lower()
                    and (not ref.schema_name or candidate.schema.lower() == ref.schema_name.lower())
                ),
                None,
            )
            if item is None or _column_for(item, column_name) is None:
                continue
            matches.append(
                SpViewerSourceColumn(
                    database=item.database,
                    schema=item.schema,
                    table=item.name,
                    alias=ref.alias,
                    column=_column_for(item, column_name).name,
                    raw=raw,
                    evidence="database_verified",
                )
            )
        unique = {
            f"{item.database}|{item.schema_name}|{item.table}|{item.alias}|{item.column}".lower(): item
            for item in matches
        }
        if len(candidates) > 1 and len(unique) != 1:
            return [], f"Ambiguous column reference: {raw}"
        if len(unique) == 0:
            return [], f"Unresolved column reference: {raw}"
        return list(unique.values()), None

    def _wildcard(self, projection: dict[str, Any], refs: list[SpViewerTableRef]) -> list[SpViewerOutputColumn]:
        qualifier = projection.get("wildcard_qualifier")
        targets = refs if not qualifier else [ref for ref in refs if self._ref_matches(ref, str(qualifier))]
        if not targets:
            self.diagnostics.append(
                SpViewerDiagnostic(
                    code="WILDCARD_SOURCE_UNRESOLVED",
                    severity="warning",
                    scope=str(self.parsed_result.get("id")),
                    message=f"Wildcard source {qualifier or '*'} could not be resolved.",
                    remediation="Use a qualified wildcard and ensure metadata is accessible.",
                    span=_span(projection.get("span")),
                )
            )
            return [
                SpViewerOutputColumn(
                    id=f"{self.parsed_result.get('id')}-wildcard",
                    ordinal=0,
                    output_name=f"{qualifier + '.' if qualifier else ''}*",
                    expression=str(projection.get("expression", "*")),
                    kind="unknown",
                    evidence="unresolved",
                    formula_summary="Wildcard output could not be expanded from live metadata.",
                    unresolved_tokens=[f"{qualifier + '.' if qualifier else ''}*"],
                    span=_span(projection.get("span")),
                )
            ]
        output: list[SpViewerOutputColumn] = []
        for target in targets:
            for name, data_type, nullable in self._columns_for_ref(target):
                tokens, error = self._resolve_token(
                    {"qualifier": target.alias, "column": name, "raw": f"{target.alias}.{name}"}, refs
                )
                evidence = "statically_resolved" if tokens and not error else "unresolved"
                output.append(
                    SpViewerOutputColumn(
                        id=f"{self.parsed_result.get('id')}-wildcard-{target.id}-{name}",
                        ordinal=0,
                        output_name=name,
                        data_type=data_type,
                        is_nullable=nullable,
                        expression=f"{target.alias}.{name}",
                        kind="direct" if tokens else "unknown",
                        evidence=evidence,
                        source_columns=tokens,
                        source_tables=sorted({item.table for item in tokens}),
                        formula_summary=f"Direct column from {target.table}" if tokens else "Unresolved wildcard column",
                        unresolved_tokens=[] if tokens else [name],
                        span=_span(projection.get("span")),
                    )
                )
        return output

    @staticmethod
    def _kind(expression: str, sources: list[SpViewerSourceColumn], unresolved: list[str]) -> str:
        if re.search(r"\b(COUNT_BIG|COUNT|SUM|AVG|MIN|MAX|STDEV|STDEVP|VAR|VARP)\s*\(", expression, re.I):
            return "aggregate"
        if not sources:
            if unresolved:
                return "unknown"
            if re.search(r"@@?\w+", expression):
                return "variable"
            return "constant"
        compact = _clean_identifier(expression).lower()
        direct = {
            source.column.lower() for source in sources
        } | {
            _clean_identifier(source.raw).lower() for source in sources
        }
        if len(sources) == 1 and compact in direct:
            return "direct"
        return "derived"

    @staticmethod
    def _summary(kind: str, sources: list[SpViewerSourceColumn]) -> str:
        tables = sorted({source.table for source in sources})
        if kind == "direct":
            return f"Direct column from {tables[0]}" if tables else "Direct column"
        if kind == "aggregate":
            return f"Aggregate over {', '.join(tables)}" if tables else "Aggregate over result rows"
        if kind == "derived":
            return f"Calculated from {', '.join(tables)}" if tables else "Calculated expression"
        if kind == "variable":
            return "Procedure variable or parameter"
        if kind == "constant":
            return "Fixed or runtime constant value"
        return "Source could not be proven"

    def resolve_scope(self, scope_id: str) -> list[SpViewerOutputColumn]:
        if scope_id in self.scope_columns:
            return self.scope_columns[scope_id]
        # Break recursive CTE/derived cycles safely.
        self.scope_columns[scope_id] = []
        scope = self.scopes.get(scope_id, {})
        refs = self._refs(scope_id)
        output: list[SpViewerOutputColumn] = []
        for projection in scope.get("projections", []):
            if projection.get("is_wildcard"):
                output.extend(self._wildcard(projection, refs))
                continue
            sources: list[SpViewerSourceColumn] = []
            unresolved: list[str] = []
            for token in projection.get("source_columns", []):
                bound, error = self._resolve_token(token, refs)
                sources.extend(bound)
                if error:
                    unresolved.append(str(token.get("raw", token.get("column", "unknown"))))
            unique_sources = {
                f"{item.database}|{item.schema_name}|{item.table}|{item.alias}|{item.column}".lower(): item
                for item in sources
            }
            sources = list(unique_sources.values())
            expression = str(projection.get("expression", ""))
            kind = self._kind(expression, sources, unresolved)
            evidence = "unresolved" if unresolved or kind == "unknown" else "statically_resolved"
            data_type: Optional[str] = None
            nullable: Optional[bool] = None
            if kind == "direct" and len(sources) == 1:
                source = sources[0]
                intermediate = self.intermediate_tables.get(
                    _clean_identifier(source.table).lower()
                )
                if intermediate is not None:
                    match = next(
                        (
                            candidate
                            for candidate in intermediate
                            if candidate["name"].lower() == source.column.lower()
                        ),
                        None,
                    )
                    if match:
                        data_type = match.get("data_type")
                else:
                    item, _ = _resolve_catalog_object(
                        f"{source.schema_name}.{source.table}"
                        if source.schema_name
                        else source.table,
                        self.catalog,
                        self.synonyms,
                        self.default_schema,
                        self.database,
                    )
                    column = _column_for(item, source.column) if item else None
                    if column:
                        data_type = column.data_type
                        nullable = column.is_nullable
            output.append(
                SpViewerOutputColumn(
                    id=f"{self.parsed_result.get('id')}-{scope_id}-{projection.get('ordinal')}",
                    ordinal=0,
                    output_name=str(projection.get("output_name", "Unnamed column")),
                    data_type=data_type,
                    is_nullable=nullable,
                    expression=expression,
                    kind=kind,
                    evidence=evidence,
                    source_columns=sources,
                    source_tables=sorted({item.table for item in sources}),
                    formula_summary=self._summary(kind, sources),
                    unresolved_tokens=unresolved,
                    via_intermediates=sorted({
                        ref.table for ref in refs if ref.kind in {"temp", "table_var"}
                        and any(token.get("qualifier") and self._ref_matches(ref, str(token.get("qualifier")))
                                for token in projection.get("source_columns", []))
                    }),
                    span=_span(projection.get("span")),
                )
            )
        for ordinal, column in enumerate(output, 1):
            column.ordinal = ordinal
        self.scope_columns[scope_id] = output
        return output

    def _join(self, parsed: dict[str, Any], refs: list[SpViewerTableRef]) -> SpViewerJoin:
        predicate_columns: list[SpViewerSourceColumn] = []
        unresolved: list[str] = []
        for token in parsed.get("predicate_columns", []):
            bound, error = self._resolve_token(token, refs)
            predicate_columns.extend(bound)
            if error:
                unresolved.append(str(token.get("raw", token.get("column", "unknown"))))
        unique = {
            f"{item.database}|{item.schema_name}|{item.table}|{item.alias}|{item.column}".lower(): item
            for item in predicate_columns
        }
        condition = str(parsed.get("condition", ""))
        requires_predicate = "CROSS" not in str(parsed.get("join_type", "")).upper() and "APPLY" not in str(parsed.get("join_type", "")).upper()
        evidence = "statically_resolved"
        if unresolved or (requires_predicate and not condition):
            evidence = "unresolved"
            self.diagnostics.append(
                SpViewerDiagnostic(
                    code="JOIN_PREDICATE_UNRESOLVED",
                    severity="warning",
                    scope=str(self.parsed_result.get("id")),
                    message=f"Join predicate could not be completely bound: {', '.join(unresolved) or 'missing predicate'}.",
                    remediation="Qualify every join column and ensure all referenced objects are accessible.",
                    span=_span(parsed.get("span")),
                )
            )
        return SpViewerJoin(
            id=str(parsed.get("id")),
            scope_id=str(parsed.get("scope_id")),
            join_type=str(parsed.get("join_type", "JOIN")).replace("CROSSAPPLY", "CROSS APPLY").replace("OUTERAPPLY", "OUTER APPLY"),
            left_source=str(parsed.get("left_source", "")),
            right_source=str(parsed.get("right_source", "")),
            right_alias=parsed.get("right_alias"),
            condition=condition,
            predicate_columns=list(unique.values()),
            evidence=evidence,
            span=_span(parsed.get("span")),
        )

    def build(self) -> SpViewerResultSet:
        root_scope_id = str(self.parsed_result.get("root_scope_id"))
        columns = self.resolve_scope(root_scope_id)
        if any(
            str(scope.get("kind", "")).lower() == "set_branch"
            for scope in self.scopes.values()
        ):
            for column in columns:
                column.evidence = "unresolved"
                if "alternate set-operation branch" not in column.unresolved_tokens:
                    column.unresolved_tokens.append("alternate set-operation branch")
            self.diagnostics.append(
                SpViewerDiagnostic(
                    code="SET_OPERATION_BRANCH_LINEAGE_UNRESOLVED",
                    severity="warning",
                    scope=str(self.parsed_result.get("id")),
                    message="Alternate UNION/INTERSECT/EXCEPT branch lineage is present but cannot yet be merged into each output column without ambiguity.",
                    remediation="Treat column lineage as unresolved; SQL Server first-result metadata may still corroborate the output shape.",
                    span=_span(self.parsed_result.get("span")),
                )
            )
        all_refs: list[SpViewerTableRef] = []
        joins: list[SpViewerJoin] = []
        filters: list[str] = []
        group_by: list[str] = []
        having: list[str] = []
        order_by: list[str] = []
        for scope_id, scope in self.scopes.items():
            refs = self._refs(scope_id)
            all_refs.extend(refs)
            joins.extend(self._join(item, refs) for item in scope.get("joins", []))
            filters.extend(str(item) for item in scope.get("filters", []))
            group_by.extend(str(item) for item in scope.get("group_by", []))
            having.extend(str(item) for item in scope.get("having", []))
            order_by.extend(str(item) for item in scope.get("order_by", []))
        evidence = "unresolved" if any(
            item.evidence == "unresolved" for item in [*columns, *joins]
        ) or any(ref.evidence == "unresolved" for ref in all_refs) else "statically_resolved"
        return SpViewerResultSet(
            id=str(self.parsed_result.get("id")),
            ordinal=int(self.parsed_result.get("ordinal", 0)),
            title=str(self.parsed_result.get("title", "Result set")),
            path=str(self.parsed_result.get("path", "Always")),
            statement=str(self.parsed_result.get("statement", "")),
            output_columns=columns,
            table_refs=list({ref.id: ref for ref in all_refs}.values()),
            joins=joins,
            filters=list(dict.fromkeys(filters)),
            group_by=list(dict.fromkeys(group_by)),
            having=list(dict.fromkeys(having)),
            order_by=list(dict.fromkeys(order_by)),
            evidence=evidence,
            diagnostics=self.diagnostics,
            span=_span(self.parsed_result.get("span")),
        )


@dataclass(frozen=True)
class _ParsedResultUnit:
    result: dict[str, Any]
    owner: str
    owner_schema: str
    intermediate_tables: dict[str, list[dict[str, Any]]]

@dataclass(frozen=True)
class _ParsedScopeUnit:
    scopes: list[dict[str, Any]]
    owner: str
    owner_schema: str
    intermediate_tables: dict[str, list[dict[str, Any]]]


def _intermediate_tables(parsed: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    producing_scopes = {
        _clean_identifier(str(scope.get("name", ""))).lower(): str(scope.get("id"))
        for scope in parsed.get("analysis_scopes", [])
        if scope.get("kind") in {"select_into", "insert"} and scope.get("name")
    }
    return {
        _clean_identifier(str(item.get("name", ""))).lower(): [
            {"name": str(column.get("name", "")), "ordinal": column.get("ordinal"), "data_type": column.get("data_type"),
             "expression": str(column.get("expression", "")),
             "source_columns": list(column.get("source_columns") or []),
             "source_scope_id": producing_scopes.get(_clean_identifier(str(item.get("name", ""))).lower())}
            for column in item.get("columns", [])
        ]
        for item in parsed.get("intermediate_tables", []) if item.get("name")
    }


def _clear_spans(value: Any) -> None:
    if isinstance(value, dict):
        if "span" in value:
            value["span"] = None
        for child in value.values():
            _clear_spans(child)
    elif isinstance(value, list):
        for child in value:
            _clear_spans(child)


def _prefix_nested_result(
    raw: dict[str, Any],
    prefix: str,
    owner: str,
    call_path: str,
) -> dict[str, Any]:
    result = copy.deepcopy(raw)
    old_result_id = str(result.get("id", "result"))
    result["id"] = f"{prefix}-{old_result_id}"
    result["title"] = f"{owner} — {result.get('title', 'Result set')}"
    inner_path = str(result.get("path", "Always"))
    result["path"] = f"{call_path} > {owner} > {inner_path}"
    scope_map = {
        str(scope.get("id")): f"{prefix}-{scope.get('id')}"
        for scope in result.get("scopes", [])
    }
    result["root_scope_id"] = scope_map.get(
        str(result.get("root_scope_id")), str(result.get("root_scope_id"))
    )
    for scope in result.get("scopes", []):
        old_scope_id = str(scope.get("id"))
        scope["id"] = scope_map.get(old_scope_id, old_scope_id)
        for reference in scope.get("table_refs", []):
            reference["id"] = f"{prefix}-{reference.get('id')}"
            source_scope = reference.get("source_scope_id")
            if source_scope is not None:
                reference["source_scope_id"] = scope_map.get(
                    str(source_scope), str(source_scope)
                )
        for join in scope.get("joins", []):
            join["id"] = f"{prefix}-{join.get('id')}"
            join["scope_id"] = scope["id"]
    # The current API carries one source document (the selected root object).
    # Hiding child spans prevents a child offset from highlighting unrelated root SQL.
    _clear_spans(result)
    return result


def _expand_nested_results(
    conn: pyodbc.Connection,
    parsed: dict[str, Any],
    parser: Callable[[str, str, str, Optional[int]], dict[str, Any]],
    root_name: str,
    root_schema: str,
    server_major_version: Optional[int],
) -> tuple[list[_ParsedResultUnit], list[dict[str, Any]], list[_ParsedScopeUnit]]:
    units: list[_ParsedResultUnit] = []
    diagnostics: list[dict[str, Any]] = []
    scope_units: list[_ParsedScopeUnit] = []
    expansion_counter = 0

    def add_diagnostic(
        data: dict[str, Any], owner: str, clear_span: bool = False
    ) -> None:
        diagnostic = copy.deepcopy(data)
        if owner.lower() != root_name.lower():
            diagnostic["scope"] = f"{owner}:{diagnostic.get('scope', 'object')}"
        if clear_span:
            diagnostic["span"] = None
        diagnostics.append(diagnostic)

    def walk(
        current: dict[str, Any],
        owner: str,
        owner_schema: str,
        path_prefix: str,
        id_prefix: Optional[str],
        stack: set[str],
    ) -> None:
        nonlocal expansion_counter
        intermediates = _intermediate_tables(current)
        raw_scopes = copy.deepcopy(list(current.get("analysis_scopes", [])))
        if id_prefix is not None:
            _clear_spans(raw_scopes)
        if raw_scopes:
            scope_units.append(_ParsedScopeUnit(raw_scopes, owner, owner_schema, intermediates))
        nested_calls = list(current.get("nested_calls", []))
        nested_scopes = {
            f"exec:{_clean_identifier(str(call.get('name', '')))}".lower()
            for call in nested_calls
        }
        for diagnostic in current.get("diagnostics", []):
            is_nested_warning = (
                diagnostic.get("code") == "NESTED_EXEC_NOT_EXPANDED"
                and str(diagnostic.get("scope", "")).lower() in nested_scopes
            )
            if not is_nested_warning:
                add_diagnostic(diagnostic, owner, clear_span=id_prefix is not None)

        events: list[tuple[int, int, str, dict[str, Any]]] = []
        for index, result in enumerate(current.get("result_sets", [])):
            offset = int((result.get("span") or {}).get("start_offset", 2_147_483_647))
            events.append((offset, index, "result", result))
        for index, call in enumerate(nested_calls):
            offset = int((call.get("span") or {}).get("start_offset", 2_147_483_647))
            events.append((offset, index, "call", call))

        for _, event_index, event_kind, event in sorted(events, key=lambda item: (item[0], item[1])):
            if event_kind == "result":
                result = (
                    copy.deepcopy(event)
                    if id_prefix is None
                    else _prefix_nested_result(event, id_prefix, owner, path_prefix)
                )
                if id_prefix is None:
                    known = {str(scope.get("id")) for scope in result.get("scopes", [])}
                    result.setdefault("scopes", []).extend(
                        copy.deepcopy(scope) for scope in current.get("analysis_scopes", [])
                        if str(scope.get("id")) not in known
                    )
                units.append(
                    _ParsedResultUnit(result, owner, owner_schema, intermediates)
                )
                continue

            call_name = _clean_identifier(str(event.get("name", "")))[0:512]
            call_path = str(event.get("path") or path_prefix or "Always")
            if "literal dynamic SQL" in call_path:
                diagnostics.append(
                    {
                        "code": "NESTED_EXEC_IN_LITERAL_DYNAMIC_SQL",
                        "severity": "warning",
                        "scope": f"exec:{call_name}",
                        "message": f"Nested procedure {call_name} occurs inside literal dynamic SQL; call ordering and child source spans are not expanded.",
                        "remediation": "Analyze the called procedure separately before claiming complete coverage.",
                        "span": event.get("span") if id_prefix is None else None,
                    }
                )
                continue
            qualified = call_name if "." in call_name else f"{owner_schema}.{call_name}"
            normalized = qualified.lower()
            if normalized in stack:
                diagnostics.append(
                    {
                        "code": "NESTED_EXEC_RECURSION",
                        "severity": "warning",
                        "scope": f"exec:{qualified}",
                        "message": f"Nested procedure recursion cycle detected at {qualified}.",
                        "remediation": "Review the recursive call separately; recursive runtime result counts are unresolved.",
                        "span": event.get("span") if id_prefix is None else None,
                    }
                )
                continue
            try:
                child = _fetch_object(conn, "procedure", qualified)
                child_name = f"{child['schema']}.{child['name']}"
                child_parsed = parser(
                    child["definition"],
                    "procedure",
                    child_name,
                    child["server_major_version"],
                )
            except (
                ObjectNotFoundError,
                DefinitionPermissionError,
                ValueError,
                pyodbc.Error,
            ) as exc:
                diagnostics.append(
                    {
                        "code": "NESTED_EXEC_UNRESOLVED",
                        "severity": "warning",
                        "scope": f"exec:{qualified}",
                        "message": f"Nested procedure {qualified} could not be expanded: {exc}",
                        "remediation": "Ensure the same-database procedure exists and VIEW DEFINITION is granted.",
                        "span": event.get("span") if id_prefix is None else None,
                    }
                )
                continue
            if not child_parsed.get("success"):
                diagnostics.append(
                    {
                        "code": "NESTED_EXEC_PARSE_FAILED",
                        "severity": "warning",
                        "scope": f"exec:{child_name}",
                        "message": f"Nested procedure {child_name} was found but its definition did not parse.",
                        "remediation": "Analyze the child procedure and resolve its parser diagnostics.",
                        "span": event.get("span") if id_prefix is None else None,
                    }
                )
                for child_diagnostic in child_parsed.get("diagnostics", []):
                    add_diagnostic(child_diagnostic, child_name, clear_span=True)
                continue
            expansion_counter += 1
            child_prefix = f"nested-{expansion_counter}"
            diagnostics.append(
                {
                    "code": "NESTED_EXEC_STATICALLY_EXPANDED",
                    "severity": "info",
                    "scope": f"exec:{child_name}",
                    "message": f"Same-database nested procedure {child_name} was parsed without execution.",
                    "remediation": "Child result paths remain subject to their displayed evidence and diagnostics.",
                    "span": event.get("span") if id_prefix is None else None,
                }
            )
            walk(
                child_parsed,
                child_name,
                child["schema"],
                call_path,
                child_prefix,
                {*stack, normalized},
            )

    walk(parsed, root_name, root_schema, "Always", None, {root_name.lower()})
    return units, diagnostics, scope_units


def _verify_result(
    result: SpViewerResultSet,
    described: list[dict[str, Any]],
) -> Optional[SpViewerDiagnostic]:
    if not described:
        return SpViewerDiagnostic(
            code="FIRST_RESULT_NOT_CORROBORATED",
            severity="warning",
            scope=result.id,
            message="SQL Server returned no first-result metadata to corroborate this parsed result.",
            remediation="Review control paths and runtime-dependent statements.",
        )
    if len(described) != len(result.output_columns):
        return SpViewerDiagnostic(
            code="FIRST_RESULT_COLUMN_COUNT_MISMATCH",
            severity="error",
            scope=result.id,
            message=f"Parser found {len(result.output_columns)} columns but SQL Server describes {len(described)}.",
            remediation="Treat this result as unresolved and review wildcard or branch-dependent output.",
        )
    mismatches: list[str] = []
    for output, metadata in zip(result.output_columns, described):
        metadata_ordinal = metadata.get("ordinal")
        if metadata_ordinal is not None and output.ordinal != int(metadata_ordinal):
            mismatches.append(
                f"ordinal {output.ordinal} != SQL Server ordinal {metadata_ordinal}"
            )
        expected_name = metadata.get("name")
        if expected_name and output.output_name.lower() != str(expected_name).lower():
            mismatches.append(f"#{output.ordinal} {output.output_name!r} != {expected_name!r}")
        expected_type = metadata.get("data_type")
        if output.data_type and expected_type:
            parsed_type = re.sub(r"\s+", "", output.data_type).lower()
            server_type = re.sub(r"\s+", "", str(expected_type)).lower()
            if parsed_type != server_type:
                mismatches.append(
                    f"#{output.ordinal} type {output.data_type!r} != {expected_type!r}"
                )
        expected_nullable = metadata.get("is_nullable")
        if (
            output.is_nullable is not None
            and expected_nullable is not None
            and output.is_nullable != bool(expected_nullable)
        ):
            mismatches.append(
                f"#{output.ordinal} nullability {output.is_nullable} != {bool(expected_nullable)}"
            )
        if output.kind == "direct" and len(output.source_columns) == 1:
            source = output.source_columns[0]
            source_checks = (
                ("database", source.database, metadata.get("source_database")),
                ("schema", source.schema_name, metadata.get("source_schema")),
                ("table", source.table, metadata.get("source_table")),
                ("column", source.column, metadata.get("source_column")),
            )
            for label, parsed_value, server_value in source_checks:
                if (
                    parsed_value
                    and server_value
                    and str(parsed_value).lower() != str(server_value).lower()
                ):
                    mismatches.append(
                        f"#{output.ordinal} source {label} {parsed_value!r} != {server_value!r}"
                    )
    if mismatches:
        return SpViewerDiagnostic(
            code="FIRST_RESULT_METADATA_MISMATCH",
            severity="error",
            scope=result.id,
            message="SQL Server metadata disagrees with parsed output: "
            + "; ".join(mismatches[:8]),
            remediation="Treat the result as unresolved and review aliases, types, nullability, and control paths.",
        )
    for output, metadata in zip(result.output_columns, described):
        output.output_name = metadata.get("name") or output.output_name
        output.data_type = metadata.get("data_type") or output.data_type
        output.is_nullable = metadata.get("is_nullable")
        if output.evidence != "unresolved":
            output.evidence = "database_verified"
    if all(output.evidence == "database_verified" for output in result.output_columns):
        result.evidence = "database_verified"
    return None


def _coverage(result_sets: list[SpViewerResultSet], global_joins: Optional[list[SpViewerJoin]] = None) -> SpViewerCoverage:
    columns = [column for result in result_sets for column in result.output_columns]
    joins = global_joins if global_joins is not None else [join for result in result_sets for join in result.joins]
    return SpViewerCoverage(
        result_sets=len(result_sets),
        output_columns=len(columns),
        joins=len(joins),
        verified_result_sets=sum(result.evidence == "database_verified" for result in result_sets),
        resolved_result_sets=sum(result.evidence == "statically_resolved" for result in result_sets),
        unresolved_result_sets=sum(result.evidence == "unresolved" for result in result_sets),
        verified_columns=sum(column.evidence == "database_verified" for column in columns),
        resolved_columns=sum(column.evidence == "statically_resolved" for column in columns),
        unresolved_columns=sum(column.evidence == "unresolved" for column in columns),
        verified_joins=sum(join.evidence == "database_verified" for join in joins),
        resolved_joins=sum(join.evidence == "statically_resolved" for join in joins),
        unresolved_joins=sum(join.evidence == "unresolved" for join in joins),
    )


def analyze(
    conn: pyodbc.Connection,
    request: SpViewerAnalyzeRequest,
    parser: Callable[[str, str, str, Optional[int]], dict[str, Any]] = _parser_request,
) -> SpViewerAnalysisResponse:
    started = time.perf_counter()
    settings = get_settings()
    if request.source_mode == "draft" and (
        not request.source or not request.source.strip()
    ):
        raise InvalidDraftError("Draft analysis requires non-empty source.")
    if request.source_mode == "live" and request.source is not None:
        raise InvalidDraftError("Source may only be supplied in explicit draft mode.")

    live = _fetch_object(conn, request.object_kind, request.object_name)
    source = live["definition"] if request.source_mode == "live" else str(request.source)
    source_hash = _definition_hash(source)
    cache_key = ":".join(
        [
            request.session_id,
            live["database"],
            str(live["object_id"]),
            live["modified_at"] or "",
            live["catalog_modified_at"] or "",
            request.source_mode,
            source_hash,
            ANALYZER_VERSION,
        ]
    )
    if not request.force_refresh:
        cached = _cache.get(cache_key)
        if cached is not None:
            cached.cache.hit = True
            cached.elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "SP Viewer analysis cache hit status=%s elapsed_ms=%.2f",
                cached.status,
                cached.elapsed_ms,
            )
            return cached

    parsed = parser(
        source,
        request.object_kind,
        f"{live['schema']}.{live['name']}",
        live["server_major_version"],
    )
    qualified_name = f"{live['schema']}.{live['name']}"
    parsed_units, parsed_diagnostics, parsed_scope_units = _expand_nested_results(
        conn,
        parsed,
        parser,
        qualified_name,
        live["schema"],
        live["server_major_version"],
    )
    diagnostics = [
        _diagnostic_from_parser(item) for item in parsed_diagnostics
    ]
    catalog, synonyms = _read_catalog(conn)
    result_sets: list[SpViewerResultSet] = []
    result_owners: list[str] = []
    resolved_objects: dict[str, list[CatalogObject]] = {}
    if parsed.get("success"):
        for unit in parsed_units:
            resolver = _ResultResolver(
                unit.result,
                catalog,
                synonyms,
                live["database"],
                unit.owner_schema,
                unit.intermediate_tables,
            )
            result_sets.append(resolver.build())
            result_owners.append(unit.owner)
            diagnostics.extend(resolver.diagnostics)
            resolved_objects.setdefault(unit.owner, []).extend(
                resolver.resolved_objects
            )
    for ordinal, (result, owner) in enumerate(
        zip(result_sets, result_owners), 1
    ):
        result.ordinal = ordinal
        if owner.lower() == qualified_name.lower():
            result.title = re.sub(
                r"^Result Set \d+", f"Result Set {ordinal}", result.title
            )
        else:
            result.title = f"Result Set {ordinal} — nested {owner}"
        for join in result.joins:
            join.owner_procedure = owner
            join.path = result.path

    global_joins = [copy.deepcopy(join) for result in result_sets for join in result.joins]
    for scope_unit in parsed_scope_units:
        analysis_scopes = scope_unit.scopes
        inventory_resolver = _ResultResolver(
            {"id": "procedure-inventory", "scopes": analysis_scopes}, catalog, synonyms,
            live["database"], scope_unit.owner_schema, scope_unit.intermediate_tables,
        )
        for scope in analysis_scopes:
            refs = inventory_resolver._refs(str(scope.get("id")))
            for raw_join in scope.get("joins", []):
                join = inventory_resolver._join(raw_join, refs)
                join.owner_procedure = scope_unit.owner
                join.statement_kind = str(scope.get("kind", "select"))
                global_joins.append(join)
        diagnostics.extend(inventory_resolver.diagnostics)
    unique_joins: dict[str, SpViewerJoin] = {}
    for join in global_joins:
        key = "|".join((join.owner_procedure.lower(), join.join_type.lower(),
                        join.left_source.lower(), join.right_source.lower(), join.condition.lower()))
        unique_joins.setdefault(key, join)
    global_joins = list(unique_joins.values())

    if not result_sets and parsed.get("success"):
        diagnostics.append(
            SpViewerDiagnostic(
                code="NO_RETURNING_RESULT",
                severity="info",
                scope="object",
                message="No statically returning SELECT or OUTPUT statement was detected.",
                remediation="Confirm that this object is expected to return a rowset.",
            )
        )

    dependency_owners = {qualified_name, *resolved_objects.keys()}
    for owner in sorted(dependency_owners, key=str.lower):
        diagnostics.extend(
            _dependency_diagnostics(conn, owner, resolved_objects.get(owner, []))
        )

    if request.source_mode == "draft":
        diagnostics.append(
            SpViewerDiagnostic(
                code="DRAFT_NOT_DATABASE_VERIFIED",
                severity="warning",
                scope="object",
                message="Draft source does not match a deployed database definition and cannot be database verified.",
                remediation="Use Live definition mode for production verification.",
            )
        )
    elif result_sets:
        if request.object_kind == "procedure":
            described, describe_diagnostic = _describe_first_result(conn, live["object_id"])
        else:
            view_item = catalog.get(f"{live['schema']}.{live['name']}".lower())
            described = [
                {
                    "ordinal": column.ordinal,
                    "name": column.name,
                    "data_type": column.data_type,
                    "is_nullable": column.is_nullable,
                }
                for column in (view_item.columns if view_item else [])
            ]
            describe_diagnostic = None
        if describe_diagnostic:
            diagnostics.append(describe_diagnostic)
        else:
            mismatch = _verify_result(result_sets[0], described)
            if mismatch:
                diagnostics.append(mismatch)
                result_sets[0].evidence = "unresolved"

    # Detect a concurrent ALTER/drop-and-recreate after metadata calls and reject a mixed snapshot.
    current = _fetch_object(conn, request.object_kind, request.object_name)
    object_changed = (
        current["object_id"] != live["object_id"]
        or current["modified_at"] != live["modified_at"]
        or current["catalog_modified_at"] != live["catalog_modified_at"]
    )
    if request.source_mode == "live":
        object_changed = object_changed or _definition_hash(current["definition"]) != source_hash
    if object_changed:
        raise ObjectChangedError(
            "The object changed during analysis. Refresh and try again."
        )

    coverage = _coverage(result_sets, global_joins)
    has_error = any(item.severity == "error" for item in diagnostics)
    has_unresolved = (
        coverage.unresolved_result_sets > 0
        or coverage.unresolved_columns > 0
        or coverage.unresolved_joins > 0
        or any(item.severity == "warning" for item in diagnostics)
    )
    if not parsed.get("success") or (has_error and not result_sets):
        status = "failed"
    elif has_error or has_unresolved or request.source_mode == "draft":
        status = "partial"
    else:
        status = "verified"
    analyzed_at = dt.datetime.now(dt.timezone.utc).isoformat()
    response = SpViewerAnalysisResponse(
        analyzer_version=f"{ANALYZER_VERSION}+{parsed.get('analyzer_version', 'parser-unknown')}",
        analyzed_at=analyzed_at,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
        status=status,
        object=SpViewerObjectInfo(
            database=live["database"],
            schema=live["schema"],
            name=live["name"],
            kind=request.object_kind,
            object_id=live["object_id"],
            modified_at=live["modified_at"],
            definition_hash=source_hash,
            source_mode=request.source_mode,
            server_major_version=live["server_major_version"],
        ),
        result_sets=result_sets,
        joins=global_joins,
        diagnostics=diagnostics,
        coverage=coverage,
        cache=SpViewerCacheInfo(
            hit=False,
            key=hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:16],
            ttl_seconds=settings.sp_viewer_cache_ttl_seconds,
        ),
    )
    _cache.put(cache_key, response)
    logger.info(
        "SP Viewer analysis completed status=%s elapsed_ms=%.2f "
        "result_sets=%d columns=%d joins=%d diagnostics=%d",
        response.status,
        response.elapsed_ms,
        coverage.result_sets,
        coverage.output_columns,
        coverage.joins,
        len(diagnostics),
    )
    return copy.deepcopy(response)
