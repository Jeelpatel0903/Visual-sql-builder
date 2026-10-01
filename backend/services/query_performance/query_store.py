"""Bounded, text-free SQL Server Query Store candidate lookup."""
from __future__ import annotations

from typing import Any

import pyodbc


class QueryStoreLookupError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


def _number(value: Any, divisor: float = 1.0) -> float | None:
    if value is None:
        return None
    return max(0.0, float(value) / divisor)


def find_candidates(
    connection: pyodbc.Connection,
    *,
    sql: str,
    history_days: int,
    max_intervals: int,
    max_candidates: int,
) -> tuple[list[dict[str, Any]], bool, list[str]]:
    cursor = connection.cursor()
    limitations = [
        "Query Store values are historical aggregates, not the current run.",
        "Exact stored text can still map to multiple Query Store query identities.",
        "Query text and plan XML are never returned.",
    ]
    try:
        state = cursor.execute(
            """
            SELECT
                COALESCE(actual_state_desc, ''),
                COALESCE(wait_stats_capture_mode_desc, '')
            FROM sys.database_query_store_options
            """
        ).fetchone()
        if state is None or str(state[0]).upper() not in {
            "READ_WRITE", "READ_ONLY"
        }:
            raise QueryStoreLookupError(
                "QUERY_PERFORMANCE_QUERY_STORE_UNAVAILABLE",
                "Query Store is not enabled for readable history.",
                retryable=False,
            )
        wait_capture = str(state[1] or "").upper() == "ON"
        top = max(1, min(51, max_candidates + 1))
        interval_cap = max(1, min(10_000, max_intervals))
        rows = cursor.execute(
            f"""
            WITH recent AS (
                SELECT TOP ({interval_cap})
                    runtime_stats_interval_id,
                    start_time,
                    end_time
                FROM sys.query_store_runtime_stats_interval
                WHERE end_time >= DATEADD(day, ?, SYSUTCDATETIME())
                ORDER BY end_time DESC
            )
            SELECT TOP ({top})
                q.query_id,
                COUNT(DISTINCT p.plan_id) AS plan_count,
                COALESCE(SUM(CASE WHEN
                    recent.runtime_stats_interval_id IS NOT NULL
                    THEN rs.count_executions ELSE 0 END), 0)
                    AS execution_count,
                CASE WHEN SUM(CASE WHEN
                    recent.runtime_stats_interval_id IS NOT NULL
                    THEN rs.count_executions ELSE 0 END) > 0
                    THEN SUM(CASE WHEN
                        recent.runtime_stats_interval_id IS NOT NULL
                        THEN rs.avg_duration * rs.count_executions
                        ELSE 0 END)
                        / SUM(CASE WHEN
                            recent.runtime_stats_interval_id IS NOT NULL
                            THEN rs.count_executions ELSE 0 END)
                        / 1000.0 END,
                CASE WHEN SUM(CASE WHEN
                    recent.runtime_stats_interval_id IS NOT NULL
                    THEN rs.count_executions ELSE 0 END) > 0
                    THEN SUM(CASE WHEN
                        recent.runtime_stats_interval_id IS NOT NULL
                        THEN rs.avg_cpu_time * rs.count_executions
                        ELSE 0 END)
                        / SUM(CASE WHEN
                            recent.runtime_stats_interval_id IS NOT NULL
                            THEN rs.count_executions ELSE 0 END)
                        / 1000.0 END,
                CASE WHEN SUM(CASE WHEN
                    recent.runtime_stats_interval_id IS NOT NULL
                    THEN rs.count_executions ELSE 0 END) > 0
                    THEN SUM(CASE WHEN
                        recent.runtime_stats_interval_id IS NOT NULL
                        THEN rs.avg_logical_io_reads * rs.count_executions
                        ELSE 0 END)
                        / SUM(CASE WHEN
                            recent.runtime_stats_interval_id IS NOT NULL
                            THEN rs.count_executions ELSE 0 END) END,
                COUNT(DISTINCT recent.runtime_stats_interval_id),
                MIN(recent.start_time),
                MAX(recent.end_time)
            FROM sys.query_store_query_text AS qt
            JOIN sys.query_store_query AS q
                ON q.query_text_id = qt.query_text_id
            LEFT JOIN sys.query_store_plan AS p
                ON p.query_id = q.query_id
            LEFT JOIN sys.query_store_runtime_stats AS rs
                ON rs.plan_id = p.plan_id
            LEFT JOIN recent
                ON recent.runtime_stats_interval_id =
                    rs.runtime_stats_interval_id
            WHERE qt.query_sql_text = ?
            GROUP BY q.query_id
            ORDER BY MAX(recent.end_time) DESC, q.query_id DESC
            """,
            -history_days,
            sql,
        ).fetchall()
        truncated = len(rows) > max_candidates
        candidates: list[dict[str, Any]] = []
        for row in rows[:max_candidates]:
            query_id = int(row[0])
            waits: list[dict[str, Any]] = []
            if wait_capture:
                try:
                    wait_rows = cursor.execute(
                        f"""
                        WITH recent AS (
                            SELECT TOP ({interval_cap})
                                runtime_stats_interval_id
                            FROM sys.query_store_runtime_stats_interval
                            WHERE end_time >= DATEADD(
                                day, ?, SYSUTCDATETIME()
                            )
                            ORDER BY end_time DESC
                        )
                        SELECT TOP (50)
                            ws.wait_category_desc,
                            COALESCE(SUM(
                                ws.total_query_wait_time_ms
                            ), 0)
                        FROM sys.query_store_wait_stats AS ws
                        JOIN sys.query_store_plan AS p
                            ON p.plan_id = ws.plan_id
                        JOIN recent
                            ON recent.runtime_stats_interval_id =
                                ws.runtime_stats_interval_id
                        WHERE p.query_id = ?
                        GROUP BY ws.wait_category_desc
                        ORDER BY SUM(
                            ws.total_query_wait_time_ms
                        ) DESC
                        """,
                        -history_days,
                        query_id,
                    ).fetchall()
                    waits = [
                        {
                            "category": str(item[0] or "Unknown")[:200],
                            "total_wait_ms": _number(item[1]) or 0,
                            "provenance": "query_store_aggregate",
                        }
                        for item in wait_rows
                    ]
                except pyodbc.Error:
                    limitations.append(
                        "Query Store wait aggregates were not permission-visible."
                    )
                    wait_capture = False
            candidates.append({
                "candidate_id": f"query-store-query-{query_id}",
                "query_id": query_id,
                "plan_count": max(0, int(row[1] or 0)),
                "execution_count": max(0, int(row[2] or 0)),
                "avg_duration_ms": _number(row[3]),
                "avg_cpu_ms": _number(row[4]),
                "avg_logical_io_reads": _number(row[5]),
                "interval_count": max(0, int(row[6] or 0)),
                "first_observed_at": row[7],
                "last_observed_at": row[8],
                "waits": waits,
                "provenance": "query_store_aggregate",
                "limitations": [
                    "Aggregates can combine multiple executions and plans.",
                    "Candidate identity is database-local Query Store state.",
                ],
            })
        return candidates, truncated, list(dict.fromkeys(limitations))
    except QueryStoreLookupError:
        raise
    except pyodbc.Error as exc:
        raise QueryStoreLookupError(
            "QUERY_PERFORMANCE_QUERY_STORE_FAILED",
            "Query Store history could not be read with the current database permissions.",
            retryable=True,
        ) from exc
    finally:
        try:
            cursor.close()
        except pyodbc.Error:
            pass
