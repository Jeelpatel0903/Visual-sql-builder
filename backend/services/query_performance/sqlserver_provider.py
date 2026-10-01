"""Isolated SQL Server estimated-SHOWPLAN capture.

The caller owns and always closes the connection. This provider never returns
result rows and never exposes raw SQL or XML in an error.
"""
from __future__ import annotations

from typing import Any

import pyodbc

from services.query_plan import parse_showplan_xml


class EstimatedPlanCaptureError(RuntimeError):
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


def capture_estimated_plan(
    connection: pyodbc.Connection,
    *,
    sql: str,
    expected_database: str,
    plan_id: str,
    timeout_seconds: int,
    max_plan_bytes: int,
    max_operators: int,
) -> tuple[dict[str, Any], bool]:
    """Compile one validated SELECT under SHOWPLAN_XML on an owned connection."""
    cursor = connection.cursor()
    enabled = False
    reset_succeeded = True
    captured: dict[str, Any] | None = None
    pending_error: EstimatedPlanCaptureError | None = None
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
            raise EstimatedPlanCaptureError(
                "QUERY_PERFORMANCE_CONTEXT_CHANGED",
                "The owned capture connection opened in a different database.",
                retryable=True,
            )
        if context is None or not bool(context[1]):
            raise EstimatedPlanCaptureError(
                "QUERY_PERFORMANCE_SHOWPLAN_DENIED",
                "SHOWPLAN permission is required for estimated-plan capture.",
                retryable=False,
            )
        cursor.execute("SET SHOWPLAN_XML ON")
        enabled = True
        row = cursor.execute(sql).fetchone()
        extra = cursor.fetchone()
        if (
            row is None
            or len(row) != 1
            or row[0] is None
            or extra is not None
        ):
            raise EstimatedPlanCaptureError(
                "QUERY_PERFORMANCE_SHOWPLAN_SHAPE_INVALID",
                "SQL Server returned an unexpected estimated-plan shape.",
                retryable=False,
            )
        captured = parse_showplan_xml(
            str(row[0]),
            plan_id=plan_id,
            max_plan_bytes=max_plan_bytes,
            max_operators=max_operators,
            retain_xml=False,
            retain_statement_text=False,
        )
    except EstimatedPlanCaptureError as exc:
        pending_error = exc
    except pyodbc.Error as exc:
        pending_error = EstimatedPlanCaptureError(
            (
                "QUERY_PERFORMANCE_ESTIMATED_PLAN_TIMEOUT"
                if _is_timeout(exc)
                else "QUERY_PERFORMANCE_ESTIMATED_PLAN_FAILED"
            ),
            (
                "SQL Server did not produce the estimated plan before the timeout."
                if _is_timeout(exc)
                else "SQL Server could not produce an estimated plan."
            ),
            retryable=True,
        )
    finally:
        if enabled:
            try:
                cursor.execute("SET SHOWPLAN_XML OFF")
            except pyodbc.Error:
                reset_succeeded = False
        try:
            cursor.close()
        except pyodbc.Error:
            reset_succeeded = False

    if pending_error is not None:
        pending_error.reset_succeeded = reset_succeeded
        raise pending_error
    if captured is None:
        raise EstimatedPlanCaptureError(
            "QUERY_PERFORMANCE_ESTIMATED_PLAN_FAILED",
            "SQL Server did not return an estimated plan.",
            retryable=True,
            reset_succeeded=reset_succeeded,
        )
    return captured, reset_succeeded
