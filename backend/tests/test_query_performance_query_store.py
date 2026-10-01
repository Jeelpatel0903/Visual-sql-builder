"""Query Store exact-match, ambiguity, aggregate, and privacy coverage."""
from __future__ import annotations

import unittest
from datetime import datetime, timezone

from services.query_performance import query_store


class Cursor:
    def __init__(self):
        now = datetime.now(timezone.utc)
        self.mode = ""
        self.main_rows = [
            (22, 2, 10, 1.5, 0.7, 4.0, 3, now, now),
            (21, 1, 5, 2.5, 1.2, 8.0, 2, now, now),
        ]
        self.executions: list[tuple[str, tuple]] = []
        self.closed = False

    def execute(self, sql, *parameters):
        normalized = " ".join(str(sql).split())
        self.executions.append((normalized, parameters))
        if "database_query_store_options" in normalized:
            self.mode = "state"
        elif "query_store_wait_stats" in normalized:
            self.mode = "wait"
        else:
            self.mode = "main"
        return self

    def fetchone(self):
        if self.mode == "state":
            return ("READ_WRITE", "ON")
        return None

    def fetchall(self):
        if self.mode == "main":
            return self.main_rows
        if self.mode == "wait":
            return [("CPU", 12.5)]
        return []

    def close(self):
        self.closed = True


class Connection:
    def __init__(self):
        self.cursor_value = Cursor()

    def cursor(self):
        return self.cursor_value


class QueryStoreTests(unittest.TestCase):
    def test_exact_lookup_returns_bounded_aggregates_without_text(self) -> None:
        connection = Connection()
        candidates, truncated, limitations = query_store.find_candidates(
            connection,
            sql="SELECT value FROM dbo.Events",
            history_days=30,
            max_intervals=100,
            max_candidates=1,
        )

        self.assertTrue(truncated)
        self.assertEqual(1, len(candidates))
        self.assertEqual(22, candidates[0]["query_id"])
        self.assertEqual(10, candidates[0]["execution_count"])
        self.assertEqual("CPU", candidates[0]["waits"][0]["category"])
        self.assertTrue(connection.cursor_value.closed)
        serialized = str((candidates, limitations))
        self.assertNotIn("SELECT value", serialized)
        main = next(
            item
            for item in connection.cursor_value.executions
            if "query_store_query_text" in item[0]
        )
        self.assertEqual(
            (-30, "SELECT value FROM dbo.Events"), main[1]
        )
        self.assertIn("qt.query_sql_text = ?", main[0])


if __name__ == "__main__":
    unittest.main()
