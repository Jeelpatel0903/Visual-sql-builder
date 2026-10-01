from __future__ import annotations

import unittest
import os
import decimal
import sqlite3
import tempfile
from contextlib import closing
from types import SimpleNamespace
from unittest import mock

from pydantic import ValidationError

from config import get_settings
from database import sqlite_store
from models.schemas import (
    CanvasState,
    QueryDocumentDiagnostic,
    QueryDocumentEditOperation,
    QueryDocumentResponse,
    SavedQueryCreate,
)
from services import query_builder_service, query_document_service, query_runner_service
from routers import query as query_router


class QueryBuilderV2Tests(unittest.TestCase):
    def test_query_builder_object_routes_are_removed(self) -> None:
        route_paths = {route.path for route in query_router.router.routes}
        self.assertNotIn("/api/query/analyze-object", route_paths)
        self.assertNotIn("/api/query/edit-object", route_paths)
        self.assertNotIn("/api/query/deploy-object", route_paths)

    def test_generated_joined_physical_sources_always_use_nolock(self) -> None:
        canvas = CanvasState.model_validate({
            "nodes": [
                {"id": "orders", "type": "table", "schema": "sales", "table": "Orders", "alias": "o"},
                {"id": "customers", "type": "table", "schema": "sales", "table": "Customers", "alias": "c"},
                {"id": "orphan", "type": "table", "schema": "sales", "table": "Regions", "alias": "r"},
            ],
            "joins": [{
                "id": "j1",
                "source_node": "orders",
                "target_node": "customers",
                "source_column": "CustomerId",
                "target_column": "Id",
                "join_type": "LEFT",
            }],
            "columns": [{"node_id": "orders", "column": "Id"}],
        })
        warnings: list[str] = []

        sql = query_builder_service.build_sql_with_warnings(canvas, warnings)

        self.assertIn("FROM [sales].[Orders] AS [o]", sql)
        self.assertNotIn("[Orders] AS [o] WITH (NOLOCK)", sql)
        self.assertIn("LEFT JOIN [sales].[Customers] AS [c] WITH (NOLOCK)", sql)
        self.assertIn("CROSS JOIN [sales].[Regions] AS [r] WITH (NOLOCK)", sql)

    def test_composite_join_renders_every_predicate(self) -> None:
        canvas = CanvasState.model_validate({
            "nodes": [
                {"id": "line", "type": "table", "schema": "sales", "table": "OrderLine", "alias": "l"},
                {"id": "price", "type": "table", "schema": "sales", "table": "Price", "alias": "p"},
            ],
            "joins": [{
                "id": "j1",
                "source_node": "line",
                "target_node": "price",
                "source_column": "ProductId",
                "target_column": "ProductId",
                "join_type": "LEFT",
                "predicates": [
                    {"source_column": "ProductId", "target_column": "ProductId"},
                    {"source_column": "CurrencyId", "target_column": "CurrencyId"},
                ],
            }],
            "columns": [{"node_id": "line", "column": "Id"}],
        })

        sql = query_builder_service.build_sql(canvas)

        self.assertIn(
            "ON [l].[ProductId] = [p].[ProductId] AND [l].[CurrencyId] = [p].[CurrencyId]",
            sql,
        )

    def test_disconnected_join_components_preserve_every_join(self) -> None:
        canvas = CanvasState.model_validate({
            "nodes": [
                {"id": "a", "schema": "dbo", "table": "A"},
                {"id": "b", "schema": "dbo", "table": "B"},
                {"id": "c", "schema": "dbo", "table": "C"},
            ],
            "joins": [{
                "id": "bc", "source_node": "b", "target_node": "c",
                "source_column": "CId", "target_column": "Id", "join_type": "INNER",
            }],
            "columns": [{"node_id": "a", "column": "Id"}],
        })
        warnings: list[str] = []

        sql = query_builder_service.build_sql_with_warnings(canvas, warnings)

        self.assertIn("CROSS JOIN [dbo].[B] WITH (NOLOCK)", sql)
        self.assertIn("INNER JOIN [dbo].[C] WITH (NOLOCK) ON [B].[CId] = [C].[Id]", sql)
        self.assertEqual(1, len(warnings))

    def test_reverses_outer_join_when_canvas_order_requires_reverse_traversal(self) -> None:
        canvas = CanvasState.model_validate({
            "nodes": [
                {"id": "customer", "schema": "dbo", "table": "Customer", "alias": "c"},
                {"id": "order", "schema": "dbo", "table": "Order", "alias": "o"},
            ],
            "joins": [{
                "id": "j", "source_node": "order", "target_node": "customer",
                "source_column": "CustomerId", "target_column": "Id", "join_type": "LEFT",
            }],
            "columns": [{"node_id": "customer", "column": "Id"}],
        })

        sql = query_builder_service.build_sql(canvas)

        self.assertIn("RIGHT JOIN [dbo].[Order] AS [o] WITH (NOLOCK)", sql)
        self.assertIn("ON [o].[CustomerId] = [c].[Id]", sql)

    def test_inner_cycle_becomes_an_additional_predicate_and_outer_cycle_is_rejected(self) -> None:
        payload = {
            "nodes": [
                {"id": "a", "schema": "dbo", "table": "A", "alias": "a"},
                {"id": "b", "schema": "dbo", "table": "B", "alias": "b"},
                {"id": "c", "schema": "dbo", "table": "C", "alias": "c"},
            ],
            "joins": [
                {"id": "ab", "source_node": "a", "target_node": "b", "source_column": "BId", "target_column": "Id", "join_type": "INNER"},
                {"id": "bc", "source_node": "b", "target_node": "c", "source_column": "CId", "target_column": "Id", "join_type": "INNER"},
                {"id": "ca", "source_node": "c", "target_node": "a", "source_column": "AId", "target_column": "Id", "join_type": "INNER"},
            ],
            "columns": [{"node_id": "a", "column": "Id"}],
        }
        sql = query_builder_service.build_sql(CanvasState.model_validate(payload))
        self.assertIn("WHERE [c].[AId] = [a].[Id]", sql)

        payload["joins"][2]["join_type"] = "LEFT"
        with self.assertRaisesRegex(ValueError, "Outer-join cycle"):
            query_builder_service.build_sql(CanvasState.model_validate(payload))

    def test_repeated_tables_receive_deterministic_unambiguous_aliases(self) -> None:
        canvas = CanvasState.model_validate({
            "nodes": [
                {"id": "employee", "schema": "hr", "table": "Employee"},
                {"id": "manager", "schema": "hr", "table": "Employee"},
            ],
            "joins": [{"id": "j", "source_node": "employee", "target_node": "manager", "source_column": "ManagerId", "target_column": "Id"}],
            "columns": [{"node_id": "employee", "column": "Name"}, {"node_id": "manager", "column": "Name", "alias": "ManagerName"}],
        })

        sql = query_builder_service.build_sql(canvas)

        self.assertIn("FROM [hr].[Employee]", sql)
        self.assertIn("JOIN [hr].[Employee] AS [Employee_2]", sql)
        self.assertIn("[Employee].[ManagerId] = [Employee_2].[Id]", sql)

    def test_empty_outputs_and_incomplete_filters_are_rejected(self) -> None:
        base = {"nodes": [{"id": "a", "schema": "dbo", "table": "A"}], "columns": []}
        with self.assertRaisesRegex(ValueError, "At least one output column"):
            query_builder_service.build_sql(CanvasState.model_validate(base))

        base["columns"] = [{"node_id": "a", "column": "Id"}]
        base["filters"] = [{"node_id": "a", "column": "Id", "operator": "IN", "value": "\n,  "}]
        with self.assertRaisesRegex(ValueError, "at least one value"):
            query_builder_service.build_sql(CanvasState.model_validate(base))

        base["filters"] = [{"node_id": "a", "column": "Created", "operator": "BETWEEN", "value": "2026-01-01", "value2": ""}]
        with self.assertRaisesRegex(ValueError, "both values"):
            query_builder_service.build_sql(CanvasState.model_validate(base))

    def test_every_exposed_scalar_function_has_a_valid_compiler_path(self) -> None:
        defaults = {
            "CAST": "int", "TRY_CAST": "int", "CONVERT": "int", "TRY_CONVERT": "int",
            "DATEADD": "day, 1", "DATEDIFF": "day, GETDATE()", "DATEPART": "day",
            "DATENAME": "month", "DATETRUNC": "month", "PATINDEX": "'%x%'",
            "HASHBYTES": "'SHA2_256'", "CHARINDEX": "'x'", "CONCAT_WS": "'-'",
        }
        for function in query_builder_service.SCALAR_FUNCTIONS:
            minimum = query_builder_service._ARG_COUNTS.get(function, (0, None))[0]
            args = defaults.get(function)
            if args is None and minimum:
                args = ", ".join("1" for _ in range(minimum))
            with self.subTest(function=function):
                rendered = query_builder_service._apply_func("[t].[c]", function, args)
                self.assertTrue(rendered.startswith(f"{function}("))

        self.assertEqual("CHARINDEX('x', [t].[c])", query_builder_service._apply_func("[t].[c]", "CHARINDEX", "'x'"))
        self.assertEqual("PATINDEX('%x%', [t].[c])", query_builder_service._apply_func("[t].[c]", "PATINDEX", "'%x%'"))
        self.assertEqual("CONCAT_WS('-', [t].[c])", query_builder_service._apply_func("[t].[c]", "CONCAT_WS", "'-'"))
        self.assertEqual("HASHBYTES('SHA2_256', [t].[c])", query_builder_service._apply_func("[t].[c]", "HASHBYTES", "'SHA2_256'"))

    def test_aggregate_grouping_and_distinct_ordering_are_validated(self) -> None:
        payload = {
            "nodes": [{"id": "a", "schema": "dbo", "table": "A"}],
            "columns": [
                {"node_id": "a", "column": "Category"},
                {"node_id": "a", "column": "Amount", "aggregate": "SUM"},
            ],
        }
        with self.assertRaisesRegex(ValueError, "must be grouped"):
            query_builder_service.build_sql(CanvasState.model_validate(payload))

        payload["group_by"] = [{"node_id": "a", "column": "Category"}]
        payload["distinct"] = True
        payload["order_by"] = [{"node_id": "a", "column": "Created", "direction": "DESC"}]
        with self.assertRaisesRegex(ValueError, "ORDER BY column"):
            query_builder_service.build_sql(CanvasState.model_validate(payload))

    def test_runner_refuses_calls_without_ast_verification(self) -> None:
        connection = mock.Mock()

        with self.assertRaisesRegex(ValueError, "AST-based"):
            query_runner_service.run_query(connection, "SELECT 1")

        connection.cursor.assert_not_called()

    def test_blocking_parser_diagnostic_cannot_be_executed(self) -> None:
        parsed = QueryDocumentResponse(
            analyzer_version="test",
            success=True,
            source_hash="a" * 64,
            document=None,
            diagnostics=[QueryDocumentDiagnostic(
                code="JOIN_NOLOCK_REQUIRED",
                severity="warning",
                blocking=True,
                message="Joined source requires WITH (NOLOCK).",
                remediation="Apply the fix.",
            )],
        )

        with mock.patch.object(query_document_service, "parse", return_value=parsed):
            with self.assertRaisesRegex(ValueError, "requires WITH"):
                query_document_service.assert_safe_read_only(
                    "SELECT 1",
                    session_id=None,
                    consistency_mode="client_nolock",
                )

    def test_runner_preserves_decimal_precision_and_marks_size_truncation(self) -> None:
        cursor = mock.Mock()
        cursor.description = [("Amount",)]
        cursor.fetchmany.return_value = [
            (decimal.Decimal("1234567890.123456789"),),
            (decimal.Decimal("2.50"),),
        ]
        connection = mock.Mock()
        connection.cursor.return_value = cursor
        settings = SimpleNamespace(
            max_query_rows=1000,
            query_timeout_seconds=30,
            max_query_result_bytes=40,
            max_query_cell_bytes=100,
            max_query_cells=100_000,
        )

        with mock.patch.object(query_runner_service, "get_settings", return_value=settings):
            result = query_runner_service.run_query(
                connection, "SELECT Amount", read_only_verified=True
            )

        self.assertEqual("1234567890.123456789", result["rows"][0][0])
        self.assertTrue(result["truncated"])
        self.assertEqual("result_size", result["truncation_reason"])
        cursor.close.assert_called_once()

    def test_runner_rejects_oversized_cells_with_an_actionable_error(self) -> None:
        cursor = mock.Mock()
        cursor.description = [("Payload",)]
        cursor.fetchmany.return_value = [("too large",)]
        connection = mock.Mock()
        connection.cursor.return_value = cursor
        settings = SimpleNamespace(
            max_query_rows=1000,
            query_timeout_seconds=30,
            max_query_result_bytes=100,
            max_query_cell_bytes=4,
            max_query_cells=100_000,
        )

        with mock.patch.object(query_runner_service, "get_settings", return_value=settings):
            with self.assertRaisesRegex(
                query_runner_service.QueryResultError,
                "MAX_QUERY_CELL_BYTES",
            ) as raised:
                query_runner_service.run_query(
                    connection, "SELECT Payload", read_only_verified=True
                )
        self.assertEqual("QUERY_RESULT_CELL_TOO_LARGE", raised.exception.error_code)
        cursor.close.assert_called_once()

    def test_runner_preserves_every_wide_result_column_in_ordinal_order(self) -> None:
        settings = SimpleNamespace(
            max_query_rows=1000,
            query_timeout_seconds=30,
            max_query_result_bytes=100_000_000,
            max_query_cell_bytes=500_000,
            max_query_cells=100_000,
        )

        for column_count in (500, 4_096):
            with self.subTest(column_count=column_count):
                names = ["Duplicate", "Duplicate"] + [
                    f"Column{index:04d}" for index in range(3, column_count + 1)
                ]
                cursor = mock.Mock()
                cursor.description = [(name,) for name in names]
                cursor.fetchmany.return_value = [tuple(range(column_count))]
                connection = mock.Mock()
                connection.cursor.return_value = cursor

                with mock.patch.object(
                    query_runner_service, "get_settings", return_value=settings
                ):
                    result = query_runner_service.run_query(
                        connection, "SELECT wide result", read_only_verified=True
                    )

                self.assertEqual(names, result["columns"])
                self.assertEqual(column_count, len(result["rows"][0]))
                self.assertEqual([0, 1], result["rows"][0][:2])
                self.assertFalse(result["truncated"])
                cursor.close.assert_called_once()

    def test_runner_returns_all_wide_column_metadata_for_zero_rows(self) -> None:
        names = [f"Column{index:04d}" for index in range(1, 4_097)]
        cursor = mock.Mock()
        cursor.description = [(name,) for name in names]
        cursor.fetchmany.return_value = []
        connection = mock.Mock()
        connection.cursor.return_value = cursor
        settings = SimpleNamespace(
            max_query_rows=1000,
            query_timeout_seconds=30,
            max_query_result_bytes=5_000_000,
            max_query_cell_bytes=500_000,
            max_query_cells=100_000,
        )

        with mock.patch.object(query_runner_service, "get_settings", return_value=settings):
            result = query_runner_service.run_query(
                connection, "SELECT wide empty result", read_only_verified=True
            )

        self.assertEqual(names, result["columns"])
        self.assertEqual([], result["rows"])
        self.assertEqual(0, result["row_count"])
        self.assertFalse(result["truncated"])

    def test_runner_caps_grid_cells_before_the_frontend_can_freeze(self) -> None:
        cursor = mock.Mock()
        cursor.description = [(f"Column{index:03d}",) for index in range(500)]
        row = tuple(range(500))
        cursor.fetchmany.return_value = [row, row]
        connection = mock.Mock()
        connection.cursor.return_value = cursor
        settings = SimpleNamespace(
            max_query_rows=1000,
            query_timeout_seconds=30,
            max_query_result_bytes=100_000,
            max_query_cell_bytes=100,
            max_query_cells=500,
        )

        with mock.patch.object(query_runner_service, "get_settings", return_value=settings):
            result = query_runner_service.run_query(
                connection, "SELECT wide result", read_only_verified=True
            )

        cursor.fetchmany.assert_called_once_with(2)
        self.assertEqual(500, len(result["columns"]))
        self.assertEqual([list(row)], result["rows"])
        self.assertEqual("cell_limit", result["truncation_reason"])

    def test_projection_edit_request_accepts_sql_server_column_boundary(self) -> None:
        operation = QueryDocumentEditOperation(
            type="add_projections",
            expressions=[f"c{index}" for index in range(4_096)],
        )
        self.assertEqual(4_096, len(operation.expressions))

        with self.assertRaises(ValidationError):
            QueryDocumentEditOperation(
                type="add_projections",
                expressions=[f"c{index}" for index in range(4_097)],
            )


class SavedQueryPersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temp.close()
        self.path = temp.name
        self.old_path = os.environ.get("SQLITE_PATH")
        self.old_key = os.environ.get("ENCRYPTION_KEY")
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
        get_settings.cache_clear()
        sqlite_store.init_db()
        self.session_patch = mock.patch.object(
            query_router.sessions, "get", return_value={"database": "Sales"}
        )
        self.session_patch.start()

    def tearDown(self) -> None:
        self.session_patch.stop()
        if self.old_path is None:
            os.environ.pop("SQLITE_PATH", None)
        else:
            os.environ["SQLITE_PATH"] = self.old_path
        if self.old_key is None:
            os.environ.pop("ENCRYPTION_KEY", None)
        else:
            os.environ["ENCRYPTION_KEY"] = self.old_key
        get_settings.cache_clear()
        try:
            os.unlink(self.path)
        except PermissionError:
            pass

    def test_saved_sql_is_encrypted_isolated_and_revisioned(self) -> None:
        created = sqlite_store.create_saved_query("workspace-a", "Sales", {
            "name": "Revenue",
            "sql": "SELECT SecretAmount FROM dbo.Revenue;",
            "consistency_mode": "exact",
            "layout": {"zoom": 1.2},
        })
        self.assertEqual(1, created["revision"])
        self.assertEqual([], sqlite_store.list_saved_queries("workspace-b", "Sales"))
        summary = sqlite_store.list_saved_queries("workspace-a", "Sales")[0]
        self.assertNotIn("sql", summary)

        with closing(sqlite3.connect(self.path)) as connection:
            stored = connection.execute(
                "SELECT sql_encrypted FROM saved_queries WHERE id = ?", (created["id"],)
            ).fetchone()[0]
        self.assertNotIn("SecretAmount", stored)

        updated = sqlite_store.update_saved_query("workspace-a", "Sales", created["id"], {
            "name": "Revenue",
            "sql": "SELECT SecretAmount, Tax FROM dbo.Revenue;",
            "consistency_mode": "exact",
            "layout": {"zoom": 1.4},
            "expected_revision": 1,
        })
        self.assertIsNotNone(updated)
        self.assertEqual(2, updated["revision"])
        revisions = sqlite_store.list_saved_query_revisions(
            "workspace-a", "Sales", created["id"]
        )
        self.assertEqual([2, 1], [item["revision"] for item in revisions])
        self.assertNotIn("sql", revisions[0])
        revision = sqlite_store.get_saved_query_revision(
            "workspace-a", "Sales", created["id"], 2
        )
        self.assertIsNotNone(revision)
        self.assertIn("Tax", revision["sql"])

        with self.assertRaises(sqlite_store.SavedQueryRevisionConflict):
            sqlite_store.update_saved_query("workspace-a", "Sales", created["id"], {
                "name": "Revenue",
                "sql": "SELECT 1;",
                "consistency_mode": "exact",
                "layout": {},
                "expected_revision": 1,
            })

    def test_saved_query_http_contract_lists_metadata_and_fetches_source_on_demand(self) -> None:
        created = query_router.create_saved_query(
            SavedQueryCreate(
                name="Orders",
                sql="SELECT Id FROM dbo.Orders;",
                consistency_mode="exact",
                layout={"positions": {}},
            ),
            x_database_session="session",
            x_workspace_id="workspace-a",
        )
        listed = query_router.list_saved_queries("session", "workspace-a")
        self.assertEqual("Orders", listed[0]["name"])
        self.assertNotIn("sql", listed[0])
        self.assertNotIn("layout", listed[0])

        fetched = query_router.get_saved_query(
            created["id"], "session", "workspace-a"
        )
        self.assertEqual("SELECT Id FROM dbo.Orders;", fetched["sql"])

        revisions = query_router.saved_query_revisions(
            created["id"], "session", "workspace-a"
        )
        self.assertNotIn("sql", revisions[0])
        revision = query_router.get_saved_query_revision(
            created["id"], 1, "session", "workspace-a"
        )
        self.assertEqual("SELECT Id FROM dbo.Orders;", revision["sql"])


if __name__ == "__main__":
    unittest.main()
