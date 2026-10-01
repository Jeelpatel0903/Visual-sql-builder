"""Execute provider-owned aggregate-only Query Accuracy probes."""
from __future__ import annotations

from typing import Any

import pyodbc

from services.query_accuracy.probe_planner import ExactGrainProbePlan


class AccuracyProbeError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


_EXPECTED_COLUMNS = (
    "total_rows",
    "distinct_grain_groups",
    "duplicate_grain_groups",
    "duplicate_excess_rows",
    "null_grain_rows",
    "maximum_multiplicity",
)


def _is_timeout(exc: BaseException) -> bool:
    text = " ".join(str(exc).casefold().split())
    return any(value in text for value in ("timeout", "hyt00", "hyt01"))


def execute_exact_grain(
    connection: pyodbc.Connection,
    *,
    plan: ExactGrainProbePlan,
    timeout_seconds: int,
    on_cursor: Any = None,
) -> dict[str, int]:
    cursor = connection.cursor()
    if on_cursor is not None:
        on_cursor(cursor)
    try:
        cursor.timeout = timeout_seconds
        cursor.execute(plan.sql)
        names = tuple(
            str(item[0] or "").casefold()
            for item in (cursor.description or [])
        )
        row = cursor.fetchone()
        extra = cursor.fetchone()
        if names != _EXPECTED_COLUMNS or row is None or extra is not None:
            raise AccuracyProbeError(
                "QUERY_ACCURACY_PROBE_SHAPE_INVALID",
                "SQL Server returned an unexpected aggregate probe shape.",
                retryable=False,
            )
        values: dict[str, int] = {}
        for index, name in enumerate(_EXPECTED_COLUMNS):
            value = int(row[index])
            if value < 0:
                raise AccuracyProbeError(
                    "QUERY_ACCURACY_PROBE_VALUE_INVALID",
                    "SQL Server returned an invalid aggregate count.",
                    retryable=False,
                )
            values[name] = value
        return values
    except AccuracyProbeError:
        raise
    except pyodbc.Error as exc:
        raise AccuracyProbeError(
            (
                "QUERY_ACCURACY_PROBE_TIMEOUT"
                if _is_timeout(exc)
                else "QUERY_ACCURACY_PROBE_FAILED"
            ),
            (
                "The exact accuracy probe exceeded its timeout."
                if _is_timeout(exc)
                else "SQL Server could not complete the exact accuracy probe."
            ),
            retryable=True,
        ) from exc
    finally:
        if on_cursor is not None:
            on_cursor(None)
        try:
            cursor.close()
        except pyodbc.Error:
            pass
        try:
            connection.rollback()
        except pyodbc.Error:
            pass
