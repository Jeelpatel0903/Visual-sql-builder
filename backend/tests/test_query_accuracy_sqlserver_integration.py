"""Opt-in SQL Server ground-truth tests for exact accuracy aggregates."""
from __future__ import annotations

import os
import unittest

import pyodbc

from models.schemas import (
    QueryDocumentNode,
    QueryDocumentSpan,
    QueryDocumentV2,
    QueryOutputMetadata,
)
from services.query_accuracy import probe_planner, provider


CONNECTION_STRING = os.getenv(
    "SCHEMA_EXPLORER_INTEGRATION_CONNECTION_STRING", ""
)


def _document() -> QueryDocumentV2:
    span = QueryDocumentSpan(
        start_line=1,
        start_column=1,
        end_line=1,
        end_column=2,
        start_offset=0,
        length=1,
    )
    return QueryDocumentV2(
        source_hash="a" * 64,
        statement_type="SelectStatement",
        read_only=True,
        lossless=True,
        supports_visual_projection_edits=True,
        nodes=[
            QueryDocumentNode.model_validate({
                "id": "orders",
                "type": "table",
                "schema": "sales",
                "table": "Orders",
                "alias": "o",
                "is_joined": False,
                "nolock_eligible": True,
                "has_nolock": False,
                "table_hints": [],
                "span": span,
            })
        ],
        projections=[],
        joins=[],
        clauses=[],
        parameters=[],
    )


@unittest.skipUnless(
    CONNECTION_STRING,
    "SQL Server integration connection string is not configured",
)
class ExactAccuracySqlServerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.connection = pyodbc.connect(CONNECTION_STRING, timeout=10)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.connection.close()

    def observe(self, source: str, name: str) -> dict[str, int]:
        plan, reason = probe_planner.plan_exact_grain(
            source=source,
            document=_document(),
            output_columns=[
                QueryOutputMetadata(ordinal=1, name=name)
            ],
            grain_ordinals=[1],
        )
        self.assertEqual("", reason)
        self.assertIsNotNone(plan)
        assert plan is not None
        return provider.execute_exact_grain(
            self.connection,
            plan=plan,
            timeout_seconds=10,
        )

    def test_unique_order_grain_matches_seeded_population(self) -> None:
        result = self.observe(
            "SELECT OrderId FROM sales.Orders;",
            "OrderId",
        )
        self.assertEqual({
            "total_rows": 3,
            "distinct_grain_groups": 3,
            "duplicate_grain_groups": 0,
            "duplicate_excess_rows": 0,
            "null_grain_rows": 0,
            "maximum_multiplicity": 1,
        }, result)

    def test_duplicate_customer_grain_matches_seeded_population(self) -> None:
        result = self.observe(
            "SELECT CustomerId FROM sales.Orders",
            "CustomerId",
        )
        self.assertEqual({
            "total_rows": 3,
            "distinct_grain_groups": 2,
            "duplicate_grain_groups": 1,
            "duplicate_excess_rows": 1,
            "null_grain_rows": 0,
            "maximum_multiplicity": 2,
        }, result)

    def test_null_grain_and_escaped_identifier_match_ground_truth(self) -> None:
        result = self.observe(
            """
            SELECT CASE WHEN OrderId = 2 THEN NULL ELSE CustomerId END
                AS [Odd]]Grain]
            FROM sales.Orders
            """,
            "Odd]Grain",
        )
        self.assertEqual(3, result["total_rows"])
        self.assertEqual(3, result["distinct_grain_groups"])
        self.assertEqual(1, result["null_grain_rows"])
        self.assertEqual(0, result["duplicate_grain_groups"])
        self.assertEqual(1, result["maximum_multiplicity"])


if __name__ == "__main__":
    unittest.main()
