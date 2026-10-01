"""Catalog-resolved, parameterized UPDATE and DELETE workflows."""
from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

import pyodbc

from config import get_settings
from database import sqlite_store
from models.schemas import (
    DataMutationAssignment,
    DataMutationCapabilities,
    DataMutationColumn,
    DataMutationFilter,
    DataMutationRequest,
    DataMutationRowsRequest,
)
from services import feature_access_service
from services.connection_service import sessions
from services.query_runner_service import _jsonable


logger = logging.getLogger("uvicorn.error")


class MutationConflictError(ValueError):
    pass


class MutationPermissionError(PermissionError):
    pass


@dataclass
class PreparedMutation:
    qmark_sql: str
    preview_sql: str
    count_qmark_sql: str
    parameters: list[Any]
    count_parameters: list[Any]
    parameter_display: list[dict[str, Any]]
    capabilities: dict[str, Any]


class _Parameters:
    def __init__(self) -> None:
        self.values: list[Any] = []
        self.display: list[dict[str, Any]] = []

    def add(self, value: Any, data_type: str) -> tuple[str, str]:
        self.values.append(value)
        name = f"@p{len(self.values)}"
        self.display.append({
            "name": name,
            "value": _jsonable(value),
            "data_type": data_type,
        })
        return "?", name


def _q(identifier: str) -> str:
    return "[" + identifier.replace("]", "]]") + "]"


def _qualified(schema: str, table: str) -> str:
    return f"{_q(schema)}.{_q(table)}"


def _set_cursor_timeout(cursor: pyodbc.Cursor) -> None:
    """Apply a timeout when the installed ODBC cursor supports it."""
    try:
        cursor.timeout = get_settings().query_timeout_seconds
    except (AttributeError, pyodbc.Error):
        # Some pyodbc builds expose timeout only on the connection. The
        # connection already receives this timeout in open_connection().
        pass


def _fetchall(cursor: pyodbc.Cursor, sql: str, params: tuple[Any, ...] = ()) -> list[Any]:
    return cursor.execute(sql, params).fetchall() if params else cursor.execute(sql).fetchall()


def _capabilities(connection: pyodbc.Connection, schema: str, table: str) -> dict[str, Any]:
    cursor = connection.cursor()
    try:
        object_row = cursor.execute(
            """SELECT t.object_id
               FROM sys.tables t
               JOIN sys.schemas s ON s.schema_id = t.schema_id
               WHERE s.name = ? AND t.name = ? AND t.is_ms_shipped = 0""",
            (schema, table),
        ).fetchone()
        if object_row is None:
            raise ValueError(f"Table '{schema}.{table}' does not exist or is not visible.")
        object_id = int(object_row[0])

        column_rows = _fetchall(
            cursor,
            """SELECT c.name, TYPE_NAME(c.user_type_id), c.max_length,
                      c.precision, c.scale, c.is_nullable, c.is_identity,
                      c.is_computed, c.generated_always_type
               FROM sys.columns c
               WHERE c.object_id = ?
               ORDER BY c.column_id""",
            (object_id,),
        )
        columns: list[dict[str, Any]] = []
        by_name: dict[str, dict[str, Any]] = {}
        for row in column_rows:
            data_type = str(row[1]).lower()
            raw_length = int(row[2]) if row[2] is not None else None
            if raw_length == -1:
                max_length = None
            elif raw_length is not None and data_type in {"nchar", "nvarchar", "ntext"}:
                max_length = raw_length // 2
            else:
                max_length = raw_length
            is_rowversion = data_type in {"timestamp", "rowversion"}
            item = {
                "name": str(row[0]),
                "data_type": data_type,
                "max_length": max_length,
                "numeric_precision": int(row[3]) if row[3] is not None else None,
                "numeric_scale": int(row[4]) if row[4] is not None else None,
                "is_nullable": bool(row[5]),
                "is_identity": bool(row[6]),
                "is_computed": bool(row[7]),
                "is_generated": bool(row[8]),
                "is_rowversion": is_rowversion,
                "editable": not (bool(row[6]) or bool(row[7]) or bool(row[8]) or is_rowversion),
            }
            columns.append(item)
            by_name[item["name"].casefold()] = item

        key_rows = _fetchall(
            cursor,
            """SELECT i.name, i.is_primary_key, ic.key_ordinal, c.name, c.is_nullable
               FROM sys.indexes i
               JOIN sys.index_columns ic
                 ON ic.object_id = i.object_id AND ic.index_id = i.index_id
               JOIN sys.columns c
                 ON c.object_id = ic.object_id AND c.column_id = ic.column_id
               WHERE i.object_id = ?
                 AND i.is_unique = 1
                 AND i.is_disabled = 0
                 AND i.has_filter = 0
                 AND ic.is_included_column = 0
                 AND ic.key_ordinal > 0
               ORDER BY i.is_primary_key DESC, i.index_id, ic.key_ordinal""",
            (object_id,),
        )
        key_groups: dict[tuple[str, bool], list[tuple[int, str, bool]]] = {}
        for row in key_rows:
            key_groups.setdefault((str(row[0]), bool(row[1])), []).append(
                (int(row[2]), str(row[3]), bool(row[4]))
            )
        candidates = [
            [column for _, column, _ in sorted(items)]
            for (_, _), items in sorted(
                key_groups.items(),
                key=lambda pair: (not pair[0][1], len(pair[1]), pair[0][0]),
            )
            if all(not nullable for _, _, nullable in items)
        ]

        entity = _qualified(schema, table)
        permissions_row = cursor.execute(
            """SELECT
                   COALESCE(HAS_PERMS_BY_NAME(?, 'OBJECT', 'SELECT'), 0),
                   COALESCE(HAS_PERMS_BY_NAME(?, 'OBJECT', 'UPDATE'), 0),
                   COALESCE(HAS_PERMS_BY_NAME(?, 'OBJECT', 'DELETE'), 0)""",
            (entity, entity, entity),
        ).fetchone()
        permissions = {
            "select": bool(permissions_row[0]),
            "update": bool(permissions_row[1]),
            "delete": bool(permissions_row[2]),
        }
        return {
            "target": {"schema": schema, "table": table},
            "columns": columns,
            "key_candidates": candidates,
            "selected_key": candidates[0] if candidates else [],
            "permissions": permissions,
            "_by_name": by_name,
        }
    finally:
        cursor.close()


def capabilities(session_id: str, schema: str, table: str) -> dict[str, Any]:
    feature_access_service.require_feature(session_id, "query_builder")
    with sessions.connection_scope(session_id) as connection:
        result = _capabilities(connection, schema, table)
    result.pop("_by_name", None)
    return DataMutationCapabilities.model_validate(result).model_dump(by_alias=True)


def _column(capabilities_value: dict[str, Any], requested: str) -> dict[str, Any]:
    item = capabilities_value["_by_name"].get(requested.casefold())
    if item is None:
        raise ValueError(f"Column '{requested}' does not exist on the selected table.")
    return item


def _convert_value(value: Any, column: dict[str, Any], *, allow_null: bool = True) -> Any:
    if value is None:
        if allow_null and column["is_nullable"]:
            return None
        raise ValueError(f"Column '{column['name']}' does not allow NULL.")
    data_type = str(column["data_type"]).lower()
    try:
        if data_type == "bit":
            if isinstance(value, bool):
                return value
            normalized = str(value).strip().casefold()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off"}:
                return False
            raise ValueError
        if data_type in {"tinyint", "smallint", "int", "bigint"}:
            converted = int(str(value).strip())
            bounds = {
                "tinyint": (0, 255),
                "smallint": (-32_768, 32_767),
                "int": (-2_147_483_648, 2_147_483_647),
                "bigint": (-9_223_372_036_854_775_808, 9_223_372_036_854_775_807),
            }
            minimum, maximum = bounds[data_type]
            if converted < minimum or converted > maximum:
                raise ValueError(
                    f"Column '{column['name']}' is outside the range for {data_type}."
                )
            return converted
        if data_type in {"decimal", "numeric", "money", "smallmoney"}:
            converted = decimal.Decimal(str(value).strip())
            precision = column.get("numeric_precision")
            scale = column.get("numeric_scale")
            sign, digits, exponent = converted.as_tuple()
            fraction_digits = max(0, -exponent)
            integer_digits = max(0, len(digits) - fraction_digits + max(0, exponent))
            if scale is not None and fraction_digits > int(scale):
                raise ValueError(f"Column '{column['name']}' accepts at most {scale} decimal places.")
            if precision is not None and integer_digits + fraction_digits > int(precision):
                raise ValueError(f"Column '{column['name']}' exceeds precision {precision}.")
            return converted
        if data_type in {"float", "real"}:
            return float(str(value).strip())
        if data_type == "uniqueidentifier":
            return str(uuid.UUID(str(value).strip()))
        if data_type == "date":
            return dt.date.fromisoformat(str(value).strip())
        if data_type in {"datetime", "datetime2", "smalldatetime", "datetimeoffset"}:
            return dt.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if data_type == "time":
            return dt.time.fromisoformat(str(value).strip())
        if data_type in {"binary", "varbinary", "image"}:
            text = str(value).strip()
            if text.lower().startswith("0x"):
                text = text[2:]
            converted = bytes.fromhex(text)
            max_length = column.get("max_length")
            if max_length is not None and len(converted) > int(max_length):
                raise ValueError(
                    f"Value for '{column['name']}' exceeds the maximum length of {max_length} bytes."
                )
            return converted
    except (ValueError, TypeError, decimal.InvalidOperation) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith(("Column '", "Value for '")):
            raise
        raise ValueError(
            f"Value for '{column['name']}' is not valid for SQL type {data_type}."
        ) from exc

    converted = str(value)
    max_length = column.get("max_length")
    if max_length is not None and data_type in {
        "char", "varchar", "nchar", "nvarchar", "text", "ntext",
    } and len(converted) > int(max_length):
        raise ValueError(
            f"Value for '{column['name']}' exceeds the maximum length of {max_length}."
        )
    return converted


def _filters_sql(
    filters: list[DataMutationFilter],
    capabilities_value: dict[str, Any],
    parameters: _Parameters,
    *,
    required: bool,
) -> tuple[str, str]:
    if required and not filters:
        raise ValueError("At least one complete filter is required.")
    qmark_parts: list[str] = []
    preview_parts: list[str] = []
    for index, condition in enumerate(filters):
        column = _column(capabilities_value, condition.column)
        operator = condition.operator
        prefix = "" if index == 0 else f" {condition.conjunction} "
        column_sql = _q(column["name"])
        if operator in {"IS NULL", "IS NOT NULL"}:
            qmark_parts.append(f"{prefix}({column_sql} {operator})")
            preview_parts.append(f"{prefix}({column_sql} {operator})")
            continue
        if operator == "BETWEEN":
            first = _convert_value(condition.value, column, allow_null=False)
            second = _convert_value(condition.value2, column, allow_null=False)
            q1, p1 = parameters.add(first, column["data_type"])
            q2, p2 = parameters.add(second, column["data_type"])
            qmark_parts.append(f"{prefix}({column_sql} BETWEEN {q1} AND {q2})")
            preview_parts.append(f"{prefix}({column_sql} BETWEEN {p1} AND {p2})")
            continue
        if operator in {"IN", "NOT IN"}:
            raw_values = condition.value
            if isinstance(raw_values, str):
                values = [value.strip() for value in raw_values.split(",") if value.strip()]
            elif isinstance(raw_values, list):
                values = raw_values
            else:
                values = []
            if not values:
                raise ValueError(f"{operator} on '{column['name']}' requires at least one value.")
            placeholders = [
                parameters.add(
                    _convert_value(value, column, allow_null=False),
                    column["data_type"],
                )
                for value in values
            ]
            qmark_parts.append(
                f"{prefix}({column_sql} {operator} ({', '.join(item[0] for item in placeholders)}))"
            )
            preview_parts.append(
                f"{prefix}({column_sql} {operator} ({', '.join(item[1] for item in placeholders)}))"
            )
            continue
        if condition.value is None or (isinstance(condition.value, str) and not condition.value.strip()):
            raise ValueError(f"{operator} on '{column['name']}' requires a value.")
        converted = _convert_value(condition.value, column, allow_null=False)
        qmark, preview = parameters.add(converted, column["data_type"])
        qmark_parts.append(f"{prefix}({column_sql} {operator} {qmark})")
        preview_parts.append(f"{prefix}({column_sql} {operator} {preview})")
    return "".join(qmark_parts), "".join(preview_parts)


def _selected_keys_sql(
    selected_keys: list[dict[str, Any]],
    capabilities_value: dict[str, Any],
    parameters: _Parameters,
) -> tuple[str, str]:
    key_columns: list[str] = capabilities_value["selected_key"]
    if not key_columns:
        raise ValueError("Selected-row changes require a primary or non-null unique key.")
    if not selected_keys:
        raise ValueError("Select at least one record.")
    qmark_rows: list[str] = []
    preview_rows: list[str] = []
    for row_key in selected_keys:
        normalized = {str(key).casefold(): value for key, value in row_key.items()}
        qmark_columns: list[str] = []
        preview_columns: list[str] = []
        for key_column in key_columns:
            column = _column(capabilities_value, key_column)
            if key_column.casefold() not in normalized:
                raise ValueError(f"Selected row is missing key column '{key_column}'.")
            converted = _convert_value(
                normalized[key_column.casefold()], column, allow_null=False
            )
            qmark, preview = parameters.add(converted, column["data_type"])
            qmark_columns.append(f"{_q(key_column)} = {qmark}")
            preview_columns.append(f"{_q(key_column)} = {preview}")
        qmark_rows.append("(" + " AND ".join(qmark_columns) + ")")
        preview_rows.append("(" + " AND ".join(preview_columns) + ")")
    return "(" + " OR ".join(qmark_rows) + ")", "(" + " OR ".join(preview_rows) + ")"


def _prepare(connection: pyodbc.Connection, mutation: DataMutationRequest) -> PreparedMutation:
    capabilities_value = _capabilities(
        connection, mutation.target.schema_name, mutation.target.table
    )
    permission = "update" if mutation.operation == "update" else "delete"
    if not capabilities_value["permissions"]["select"]:
        raise MutationPermissionError("SELECT permission is required to preview affected records.")
    if not capabilities_value["permissions"][permission]:
        raise MutationPermissionError(
            f"The connected database principal does not have {permission.upper()} permission "
            "on this table."
        )

    parameters = _Parameters()
    set_qmark = ""
    set_preview = ""
    if mutation.operation == "update":
        if not mutation.assignments:
            raise ValueError("Select at least one column to update.")
        seen: set[str] = set()
        qmark_assignments: list[str] = []
        preview_assignments: list[str] = []
        for assignment in mutation.assignments:
            column = _column(capabilities_value, assignment.column)
            normalized = column["name"].casefold()
            if normalized in seen:
                raise ValueError(f"Column '{column['name']}' was selected more than once.")
            seen.add(normalized)
            if not column["editable"]:
                raise ValueError(f"Column '{column['name']}' cannot be updated.")
            value = None if assignment.is_null else assignment.value
            converted = _convert_value(value, column)
            qmark, preview = parameters.add(converted, column["data_type"])
            qmark_assignments.append(f"{_q(column['name'])} = {qmark}")
            preview_assignments.append(f"{_q(column['name'])} = {preview}")
        set_qmark = ", ".join(qmark_assignments)
        set_preview = ", ".join(preview_assignments)
    elif mutation.assignments:
        raise ValueError("DELETE operations cannot include update assignments.")

    where_parameter_start = len(parameters.values)
    if mutation.mode == "selected_rows":
        where_qmark, where_preview = _selected_keys_sql(
            mutation.selected_keys, capabilities_value, parameters
        )
        if mutation.filters:
            raise ValueError("Selected-row mode cannot also include a filter.")
    else:
        where_qmark, where_preview = _filters_sql(
            mutation.filters, capabilities_value, parameters, required=True
        )
        if mutation.selected_keys:
            raise ValueError("Filter mode cannot also include selected row keys.")

    table_sql = _qualified(mutation.target.schema_name, mutation.target.table)
    if mutation.operation == "update":
        qmark_sql = f"UPDATE {table_sql} SET {set_qmark} WHERE {where_qmark}"
        preview_sql = f"UPDATE {table_sql}\nSET {set_preview}\nWHERE {where_preview};"
    else:
        qmark_sql = f"DELETE FROM {table_sql} WHERE {where_qmark}"
        preview_sql = f"DELETE FROM {table_sql}\nWHERE {where_preview};"
    count_sql = f"SELECT COUNT_BIG(1) FROM {table_sql} WHERE {where_qmark}"
    return PreparedMutation(
        qmark_sql=qmark_sql,
        preview_sql=preview_sql,
        count_qmark_sql=count_sql,
        parameters=parameters.values,
        count_parameters=parameters.values[where_parameter_start:],
        parameter_display=parameters.display,
        capabilities=capabilities_value,
    )


def _request_hash(mutation: DataMutationRequest) -> str:
    raw = json.dumps(
        mutation.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def rows(session_id: str, request: DataMutationRowsRequest) -> dict[str, Any]:
    feature_access_service.require_feature(session_id, "query_builder")
    with sessions.connection_scope(session_id) as connection:
        capabilities_value = _capabilities(
            connection, request.target.schema_name, request.target.table
        )
        if not capabilities_value["permissions"]["select"]:
            raise MutationPermissionError("SELECT permission is required to preview table data.")
        parameters = _Parameters()
        where_qmark, _ = _filters_sql(
            request.filters, capabilities_value, parameters, required=False
        )
        table_sql = _qualified(request.target.schema_name, request.target.table)
        order_columns = capabilities_value["selected_key"]
        order_sql = (
            ", ".join(_q(column) for column in order_columns)
            if order_columns else "(SELECT NULL)"
        )
        sql = f"SELECT * FROM {table_sql}"
        if where_qmark:
            sql += f" WHERE {where_qmark}"
        sql += f" ORDER BY {order_sql} OFFSET ? ROWS FETCH NEXT ? ROWS ONLY"
        cursor = connection.cursor()
        try:
            _set_cursor_timeout(cursor)
            cursor.execute(
                sql,
                (*parameters.values, request.offset, request.limit + 1),
            )
            column_names = [str(item[0]) for item in cursor.description or []]
            fetched = cursor.fetchmany(request.limit + 1)
            result_rows = [
                {
                    column_names[index]: _jsonable(value)
                    for index, value in enumerate(row)
                }
                for row in fetched[:request.limit]
            ]
        finally:
            cursor.close()
    return {
        "columns": column_names,
        "rows": result_rows,
        "key_columns": capabilities_value["selected_key"],
        "offset": request.offset,
        "has_more": len(fetched) > request.limit,
    }


def preview(session_id: str, mutation: DataMutationRequest) -> dict[str, Any]:
    identity = feature_access_service.resolve_identity(session_id)
    info = sessions.get(session_id)
    try:
        feature_access_service.require_feature(session_id, "query_builder")
        with sessions.connection_scope(session_id) as connection:
            prepared = _prepare(connection, mutation)
            cursor = connection.cursor()
            try:
                _set_cursor_timeout(cursor)
                matched_count = int(
                    cursor.execute(
                        prepared.count_qmark_sql, tuple(prepared.count_parameters)
                    ).fetchone()[0]
                )
            finally:
                cursor.close()
        expires = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)
        token = sqlite_store.create_mutation_confirmation(
            identity["key"],
            session_id,
            str(info.get("database", "")),
            _request_hash(mutation),
            matched_count,
            expires.isoformat(),
        )
        return {
            "confirmation_token": token,
            "sql": prepared.preview_sql,
            "parameters": prepared.parameter_display,
            "matched_count": matched_count,
            "expires_at": expires.isoformat(),
        }
    except Exception as exc:
        _audit_failure(identity, info, mutation, "", exc)
        raise


def _audit_failure(
    identity: dict[str, str],
    info: dict[str, Any],
    mutation: DataMutationRequest,
    correlation_id: str,
    error: Exception,
) -> None:
    try:
        sqlite_store.audit_data_mutation(
            user_key=identity["key"],
            user_display=identity["display_name"],
            server=str(info.get("server", "")),
            database=str(info.get("database", "")),
            schema=mutation.target.schema_name,
            table=mutation.target.table,
            operation=mutation.operation,
            status="denied" if isinstance(error, PermissionError) else "failed",
            correlation_id=correlation_id,
            error_code=type(error).__name__,
        )
    except Exception:
        logger.exception("data_mutation_audit_failure correlation_id=%s", correlation_id)


def execute(
    session_id: str,
    token: str,
    mutation: DataMutationRequest,
    correlation_id: str = "",
) -> dict[str, Any]:
    identity = feature_access_service.resolve_identity(session_id)
    info = sessions.get(session_id)
    try:
        feature_access_service.require_feature(session_id, "query_builder")
        request_hash = _request_hash(mutation)
        confirmation = sqlite_store.get_mutation_confirmation(token)
        now = dt.datetime.now(dt.timezone.utc)
        if (
            confirmation is None
            or confirmation.get("used_at")
            or confirmation.get("user_key") != identity["key"]
            or confirmation.get("database_name") != str(info.get("database", ""))
            or confirmation.get("request_hash") != request_hash
            or dt.datetime.fromisoformat(str(confirmation["expires_at"])) < now
        ):
            raise MutationConflictError(
                "The confirmation is invalid, expired, or already used. Preview the change again."
            )

        with sessions.connection_scope(session_id) as connection:
            prepared = _prepare(connection, mutation)
            locking_count_sql = prepared.count_qmark_sql.replace(
                " FROM ",
                " FROM ",
                1,
            )
            table_sql = _qualified(mutation.target.schema_name, mutation.target.table)
            locking_count_sql = locking_count_sql.replace(
                f"FROM {table_sql}",
                f"FROM {table_sql} WITH (UPDLOCK, HOLDLOCK)",
                1,
            )
            cursor = connection.cursor()
            try:
                _set_cursor_timeout(cursor)
                current_count = int(
                    cursor.execute(
                        locking_count_sql, tuple(prepared.count_parameters)
                    ).fetchone()[0]
                )
                if current_count != int(confirmation["expected_count"]):
                    raise MutationConflictError(
                        "The matching records changed after preview. Preview the change again."
                    )
                if not sqlite_store.consume_mutation_confirmation(
                    token,
                    identity["key"],
                    session_id,
                    str(info.get("database", "")),
                    request_hash,
                ):
                    raise MutationConflictError(
                        "The confirmation was already used. Preview the change again."
                    )
                cursor.execute(
                    f"SET NOCOUNT ON; {prepared.qmark_sql}; SELECT CAST(@@ROWCOUNT AS bigint);",
                    tuple(prepared.parameters),
                )
                while cursor.description is None and cursor.nextset():
                    pass
                row = cursor.fetchone() if cursor.description is not None else None
                affected_count = int(row[0]) if row else current_count
                connection.commit()
            except Exception:
                try:
                    connection.rollback()
                except pyodbc.Error:
                    pass
                raise
            finally:
                cursor.close()

        audit_id = sqlite_store.audit_data_mutation(
            user_key=identity["key"],
            user_display=identity["display_name"],
            server=str(info.get("server", "")),
            database=str(info.get("database", "")),
            schema=mutation.target.schema_name,
            table=mutation.target.table,
            operation=mutation.operation,
            status="succeeded",
            affected_count=affected_count,
            correlation_id=correlation_id,
        )
        logger.info(
            "data_mutation_succeeded operation=%s table=%s.%s affected=%d user=%s correlation_id=%s",
            mutation.operation,
            mutation.target.schema_name,
            mutation.target.table,
            affected_count,
            identity["key"][:16],
            correlation_id,
        )
        return {
            "success": True,
            "message": f"{affected_count} record{'s' if affected_count != 1 else ''} affected.",
            "affected_count": affected_count,
            "audit_id": audit_id,
        }
    except Exception as exc:
        _audit_failure(identity, info, mutation, correlation_id, exc)
        raise
