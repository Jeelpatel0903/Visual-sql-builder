"""Actual-plan isolation, confirmation, bounds, and privacy coverage."""
from __future__ import annotations

import unittest
from datetime import timedelta
from unittest import mock

from services.query_performance import actual, plan_projection, service


ACTUAL_XML = """<?xml version="1.0" encoding="utf-16"?>
<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">
  <BatchSequence><Batch><Statements>
    <StmtSimple StatementType="SELECT" StatementId="1"
      StatementEstRows="2" StatementSubTreeCost="0.1">
      <QueryPlan>
        <RelOp NodeId="0" PhysicalOp="Table Scan" LogicalOp="Table Scan"
          EstimateRows="2" EstimatedTotalSubtreeCost="0.1"
          EstimateIO="0.01" EstimateCPU="0.001">
          <RunTimeInformation>
            <RunTimeCountersPerThread Thread="0" ActualRows="2"
              ActualExecutions="1" ActualElapsedms="3" ActualCPUms="2"
              ActualLogicalReads="4" ActualPhysicalReads="1"
              ActualWrites="0" />
          </RunTimeInformation>
          <TableScan>
            <Object Database="[Sales]" Schema="[dbo]" Table="[Events]" />
          </TableScan>
        </RelOp>
      </QueryPlan>
    </StmtSimple>
  </Statements></Batch></BatchSequence>
</ShowPlanXML>"""


class FakeActualCursor:
    def __init__(self, rows=None):
        self.timeout = 0
        self.description = None
        self.rows = list(rows or [(1,), (2,)])
        self.mode = ""
        self.executed: list[str] = []
        self.cancelled = False

    def execute(self, sql, *parameters):
        normalized = " ".join(str(sql).split())
        self.executed.append(normalized)
        if "HAS_PERMS_BY_NAME" in normalized:
            self.mode = "context"
            self.description = [("database",), ("showplan",)]
        elif normalized == "SELECT value FROM dbo.Events":
            self.mode = "data"
            self.description = [("value",)]
        elif normalized == "SET STATISTICS XML OFF":
            self.description = None
        return self

    def fetchone(self):
        if self.mode == "context":
            self.mode = "context-read"
            return ("Sales", 1)
        if self.mode == "plan":
            self.mode = "plan-read"
            return (ACTUAL_XML,)
        return None

    def fetchmany(self, size):
        batch = self.rows[:size]
        self.rows = self.rows[size:]
        return batch

    def nextset(self):
        if self.mode == "data":
            self.mode = "plan"
            self.description = [("Microsoft SQL Server XML Showplan",)]
            return True
        if self.mode in {"plan", "plan-read"}:
            self.description = None
            self.mode = "done"
            return False
        return False

    def cancel(self):
        self.cancelled = True

    def close(self):
        return None


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor


class ActualPlanTests(unittest.TestCase):
    def test_capture_drains_values_without_returning_them(self) -> None:
        cursor = FakeActualCursor()
        parsed, rows, truncated, elapsed, reset = (
            actual.capture_actual_plan(
                FakeConnection(cursor),
                sql="SELECT value FROM dbo.Events",
                parameters=[],
                expected_database="Sales",
                plan_id="actual-plan-1",
                timeout_seconds=10,
                max_rows=10,
                max_cell_bytes=1024,
                max_plan_bytes=1_000_000,
                max_operators=100,
            )
        )
        public = plan_projection.public_actual_plan(
            parsed,
            plan_id="actual-plan-1",
            source="SELECT value FROM dbo.Events",
        )

        self.assertEqual(2, rows)
        self.assertFalse(truncated)
        self.assertGreaterEqual(elapsed, 0)
        self.assertTrue(reset)
        self.assertEqual(2, public["operators"][0]["actual_rows"]["value"])
        self.assertEqual(
            "actual_plan",
            public["operators"][0]["actual_rows"]["provenance"],
        )
        serialized = str(public)
        self.assertNotIn(ACTUAL_XML, serialized)
        self.assertNotIn("RunTimeCountersPerThread", serialized)
        self.assertEqual(
            "SET STATISTICS XML OFF", cursor.executed[-1]
        )

    def test_row_limit_cancels_and_resets_statistics_xml(self) -> None:
        cursor = FakeActualCursor(rows=[(1,), (2,)])
        with self.assertRaises(actual.ActualPlanCaptureError) as raised:
            actual.capture_actual_plan(
                FakeConnection(cursor),
                sql="SELECT value FROM dbo.Events",
                parameters=[],
                expected_database="Sales",
                plan_id="actual-plan-2",
                timeout_seconds=10,
                max_rows=1,
                max_cell_bytes=1024,
                max_plan_bytes=1_000_000,
                max_operators=100,
            )

        self.assertEqual(
            "QUERY_PERFORMANCE_ACTUAL_ROW_LIMIT",
            raised.exception.code,
        )
        self.assertTrue(cursor.cancelled)
        self.assertEqual(
            "SET STATISTICS XML OFF", cursor.executed[-1]
        )

    def test_confirmation_token_is_exact_and_single_use(self) -> None:
        now = service._now()
        record = {
            "phrase": "RUN ACTUAL ABC ON Sales",
            "token_hash": None,
            "token_expires_at": None,
            "token_consumed": False,
            "expires_at": now + timedelta(minutes=5),
        }
        with mock.patch.object(
            service, "_actual_record", return_value=record
        ):
            response = service.confirm_actual_plan(
                "session",
                service.PerformanceActualPlanConfirmationRequest(
                    preflight_id="performance-actual-preflight-1",
                    phrase="RUN ACTUAL ABC ON Sales",
                ),
            )

        service._consume_actual_token(record, response.token)
        self.assertTrue(record["token_consumed"])
        with self.assertRaises(service.QueryPerformanceError) as raised:
            service._consume_actual_token(record, response.token)
        self.assertEqual(
            "QUERY_PERFORMANCE_ACTUAL_CONFIRMATION_REQUIRED",
            raised.exception.code,
        )


if __name__ == "__main__":
    unittest.main()
