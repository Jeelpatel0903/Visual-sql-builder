"""Isolated, bounded SQL Server actual-plan capture.

The provider drains values without retaining them. The caller owns and always
closes the connection, including whenever STATISTICS XML reset is uncertain.
"""
from __future__ import annotations

import datetime
import decimal
import time
import uuid
from typing import Any

import pyodbc

from services.query_plan import parse_showplan_xml


class ActualPlanCaptureError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool,
        reset_succeeded: bool = True,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.reset_succeeded = reset_succeeded


def _is_timeout(exc: BaseException) -> bool:
    text = " ".join(str(exc).casefold().split())
    return any(token in text for token in ("timeout", "hyt00", "hyt01"))


def _bounded_cell_size(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    if isinstance(value, (bytes, bytearray, memoryview)):
        return len(value)
    if isinstance(
        value,
        (
            int,
            float,
            bool,
            decimal.Decimal,
            uuid.UUID,
            datetime.date,
            datetime.time,
            datetime.datetime,
        ),
    ):
        return len(str(value).encode("utf-8"))
    return len(str(value).encode("utf-8"))


def capture_actual_plan(
    connection: pyodbc.Connection,
    *,
    sql: str,
    parameters: list[Any],
    expected_database: str,
    plan_id: str,
    timeout_seconds: int,
    max_rows: int,
    max_cell_bytes: int,
    max_plan_bytes: int,
    max_operators: int,
) -> tuple[dict[str, Any], int, bool, float, bool]:
    """Execute one validated SELECT and return literal-free plan evidence."""
    cursor = connection.cursor()
    enabled = False
    reset_succeeded = True
    parsed: dict[str, Any] | None = None
    result_rows = 0
    result_truncated = False
    result_sets = 0
    started = time.perf_counter()
    pending_error: ActualPlanCaptureError | None = None
    try:
        cursor.timeout = timeout_seconds
        context = cursor.execute(
            """
            SELECT
                CONVERT(nvarchar(128), DB_NAME()),
                COALESCE(HAS_PERMS_BY_NAME(
                    DB_NAME(), 'DATABASE', 'SHOWPLAN'
                ), 0)
            """
        ).fetchone()
        current_database = (
            str(context[0]).strip()
            if context is not None and context[0] is not None
            else ""
        )
        if current_database.casefold() != expected_database.casefold():
            raise ActualPlanCaptureError(
                "QUERY_PERFORMANCE_CONTEXT_CHANGED",
                "The owned capture connection opened in a different database.",
                retryable=True,
            )
        if context is None or not bool(context[1]):
            raise ActualPlanCaptureError(
                "QUERY_PERFORMANCE_SHOWPLAN_DENIED",
                "SHOWPLAN permission is required for actual-plan capture.",
                retryable=False,
            )
        cursor.execute("SET NOCOUNT ON")
        cursor.execute("SET STATISTICS XML ON")
        enabled = True
        if parameters:
            cursor.execute(sql, *parameters)
        else:
            cursor.execute(sql)
        while True:
            description = cursor.description
            if description is not None:
                names = [str(item[0] or "").casefold() for item in description]
                is_plan = (
                    len(names) == 1
                    and "showplan" in names[0]
                )
                if is_plan:
                    row = cursor.fetchone()
                    extra = cursor.fetchone()
                    if (
                        parsed is not None
                        or row is None
                        or len(row) != 1
                        or row[0] is None
                        or extra is not None
                    ):
                        raise ActualPlanCaptureError(
                            "QUERY_PERFORMANCE_ACTUAL_PLAN_SHAPE_INVALID",
                            "SQL Server returned an unexpected actual-plan result shape.",
                            retryable=False,
                        )
                    parsed = parse_showplan_xml(
                        str(row[0]),
                        plan_id=plan_id,
                        max_plan_bytes=max_plan_bytes,
                        max_operators=max_operators,
                        retain_xml=False,
                        retain_statement_text=False,
                    )
                else:
                    result_sets += 1
                    if result_sets > 1:
                        raise ActualPlanCaptureError(
                            "QUERY_PERFORMANCE_ACTUAL_RESULT_SHAPE_INVALID",
                            "The validated SELECT returned an unexpected additional result set.",
                            retryable=False,
                        )
                    while True:
                        rows = cursor.fetchmany(256)
                        if not rows:
                            break
                        for row in rows:
                            if result_rows >= max_rows:
                                result_truncated = True
                                try:
                                    cursor.cancel()
                                except pyodbc.Error:
                                    pass
                                raise ActualPlanCaptureError(
                                    "QUERY_PERFORMANCE_ACTUAL_ROW_LIMIT",
                                    "Actual-plan capture stopped at the configured result-row ceiling.",
                                    retryable=False,
                                )
                            if any(
                                _bounded_cell_size(value) > max_cell_bytes
                                for value in row
                            ):
                                try:
                                    cursor.cancel()
                                except pyodbc.Error:
                                    pass
                                raise ActualPlanCaptureError(
                                    "QUERY_PERFORMANCE_ACTUAL_CELL_LIMIT",
                                    "Actual-plan capture stopped because a result cell exceeded the configured ceiling.",
                                    retryable=False,
                                )
                            result_rows += 1
            if not cursor.nextset():
                break
    except ActualPlanCaptureError as exc:
        pending_error = exc
    except pyodbc.Error as exc:
        pending_error = ActualPlanCaptureError(
            (
                "QUERY_PERFORMANCE_ACTUAL_PLAN_TIMEOUT"
                if _is_timeout(exc)
                else "QUERY_PERFORMANCE_ACTUAL_PLAN_FAILED"
            ),
            (
                "Actual-plan capture did not complete before its timeout."
                if _is_timeout(exc)
                else "SQL Server could not complete the actual-plan capture."
            ),
            retryable=True,
        )
    finally:
        elapsed_ms = max(0.0, (time.perf_counter() - started) * 1000)
        if enabled:
            try:
                cursor.execute("SET STATISTICS XML OFF")
            except pyodbc.Error:
                reset_succeeded = False
        try:
            cursor.close()
        except pyodbc.Error:
            reset_succeeded = False

    if pending_error is not None:
        pending_error.reset_succeeded = reset_succeeded
        raise pending_error
    if parsed is None:
        raise ActualPlanCaptureError(
            "QUERY_PERFORMANCE_ACTUAL_PLAN_MISSING",
            "SQL Server completed the query without returning an actual plan.",
            retryable=True,
            reset_succeeded=reset_succeeded,
        )
    return (
        parsed,
        result_rows,
        result_truncated,
        elapsed_ms,
        reset_succeeded,
    )
