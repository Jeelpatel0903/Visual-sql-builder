"""Execute SQL against an active session with safety limits."""
import datetime
import decimal
import json
import math
import time
import uuid
from typing import Any, Callable, Optional

import pyodbc

from config import get_settings


class QueryResultError(ValueError):
    """An expected, user-actionable failure while materializing a result."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        # Decimal-as-text keeps the exact SQL value instead of rounding through IEEE-754.
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, uuid.UUID):
        return str(value)
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    # pyodbc extensions and vendor-specific scalar values must not reach the JSON
    # encoder as arbitrary objects. Their string form is the safest lossless display.
    try:
        return str(value)
    except Exception:
        return f"<{type(value).__name__}>"


def _encoded_size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def run_query(
    conn: pyodbc.Connection,
    sql: str,
    max_rows: int | None = None,
    *,
    read_only_verified: bool = False,
    cursor_observer: Optional[Callable[[Optional[pyodbc.Cursor]], None]] = None,
    cancelled: Optional[Callable[[], bool]] = None,
    timeout_seconds: int | None = None,
    result_byte_limit: int | None = None,
    bound_values: list[Any] | None = None,
) -> dict:
    settings = get_settings()
    limit = min(max_rows or settings.max_query_rows, settings.max_query_rows)

    if not sql or not sql.strip():
        raise ValueError("Query is empty.")
    if not read_only_verified:
        raise ValueError("The query must pass AST-based read-only validation before execution.")

    cursor = conn.cursor()
    if cursor_observer:
        cursor_observer(cursor)
    try:
        cursor.timeout = timeout_seconds or settings.query_timeout_seconds
    except (AttributeError, pyodbc.Error):
        pass

    started = time.perf_counter()
    try:
        if cancelled and cancelled():
            raise InterruptedError("Query was cancelled.")
        if bound_values:
            cursor.execute(sql, *bound_values)
        else:
            cursor.execute(sql)
        if cancelled and cancelled():
            raise InterruptedError("Query was cancelled.")
        if cursor.description is None:
            raise QueryResultError(
                "QUERY_RESULT_MISSING",
                "The validated SELECT did not return a result set.",
            )
        columns = [d[0] for d in cursor.description]
        cell_limited_rows = max(1, settings.max_query_cells // max(1, len(columns)))
        effective_limit = min(limit, cell_limited_rows)
        fetched = cursor.fetchmany(effective_limit + 1)
        elapsed_ms = (time.perf_counter() - started) * 1000

        truncated = len(fetched) > effective_limit
        truncation_reason = (
            "cell_limit" if truncated and effective_limit < limit
            else "row_limit" if truncated
            else None
        )
        rows: list[list[Any]] = []
        result_bytes = _encoded_size(columns)
        for source_row in fetched[:effective_limit]:
            if cancelled and cancelled():
                raise InterruptedError("Query was cancelled.")
            row = [_jsonable(value) for value in source_row]
            cell_sizes = [_encoded_size(value) for value in row]
            if any(size > settings.max_query_cell_bytes for size in cell_sizes):
                raise QueryResultError(
                    "QUERY_RESULT_CELL_TOO_LARGE",
                    "A result cell exceeds the configured display limit. "
                    "Select a smaller value (for example LEFT(column, n)) or "
                    "increase MAX_QUERY_CELL_BYTES.",
                )
            row_bytes = sum(cell_sizes) + len(row) + 2
            if result_bytes + row_bytes > (
                result_byte_limit or settings.max_query_result_bytes
            ):
                truncated = True
                truncation_reason = "result_size"
                break
            rows.append(row)
            result_bytes += row_bytes
        return {
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "truncation_reason": truncation_reason,
            "elapsed_ms": round(elapsed_ms, 1),
        }
    finally:
        if cursor_observer:
            cursor_observer(None)
        cursor.close()
