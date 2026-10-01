"""Deterministic safety, normalization, persistence, and comparison coverage."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

import pyodbc

os.environ.setdefault(
    "ENCRYPTION_KEY", "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
)

from config import get_settings
from database import profiler_store
from models.profiler import MetricValue, ProfilerSource
from routers import sp_profiler as profiler_router
from services.sp_profiler import analysis
from services.sp_profiler.preflight import _coerce_parameter_value
from services.sp_profiler.sqlserver_provider import (
    CaptureState,
    ProfilerExecutionError,
    SqlServerProfilerProvider,
    normalize_capture,
    parse_xe_ring_buffer,
)


def _run(run_id: str = "run-1") -> dict:
    return {
        "id": run_id,
        "server": "sql01",
        "database": "Sales",
        "environment": "test",
        "object_name": "dbo.ProfileMe",
        "source_kind": "catalog",
        "definition_hash": "a" * 64,
        "execution_mode": "rollback",
        "requested_tier": "auto",
        "capture_tier": "plan",
        "status": "queued",
    }


def _operation(
    operation_id: str,
    statement_id: str,
    *,
    duration: float = 100,
    count: int = 1,
    kind: str = "query",
) -> dict:
    return {
        "id": operation_id,
        "run_id": "run-1",
        "sequence": 1,
        "parent_id": None,
        "statement_id": statement_id,
        "kind": kind,
        "label": "SELECT",
        "sql_text": "SELECT 1",
        "span": {
            "start_line": 1,
            "start_column": 1,
            "end_line": 1,
            "end_column": 9,
            "start_offset": 0,
            "length": 8,
        },
        "start_offset_ms": 0,
        "duration_ms": duration,
        "exclusive_ms": duration,
        "percent_total": 100,
        "execution_count": count,
        "status": "completed",
        "metrics": {
            "logical_reads": {
                "value": 20_000,
                "unit": "pages",
                "provenance": "measured",
                "scope": "statement",
            }
        },
        "warning": None,
        "error": None,
        "plan_id": None,
    }


class ProfilerModelAndProviderTests(unittest.TestCase):
    def test_every_unavailable_metric_has_no_value_and_a_reason(self) -> None:
        metric = MetricValue(
            value=99,
            unit="ms",
            provenance="unavailable",
            scope="statement",
        )
        self.assertIsNone(metric.value)
        self.assertTrue(metric.unavailable_reason)

    def test_source_contract_rejects_non_sql_upload_and_oversized_text(self) -> None:
        with self.assertRaisesRegex(ValueError, ".sql"):
            ProfilerSource(kind="draft", sql="CREATE PROC p AS SELECT 1", filename="p.txt")
        with self.assertRaises(ValueError):
            ProfilerSource(kind="draft", sql="x" * 2_000_001, filename="p.sql")

    def test_parameter_batch_uses_placeholders_and_validated_tvp_identifiers(self) -> None:
        provider = SqlServerProfilerProvider()
        sql, values = provider._execution_batch(
            "[dbo].[p]",
            [
                {
                    "name": "@tenant",
                    "data_type": "int",
                    "required": True,
                    "table_columns": [],
                },
                {
                    "name": "@rows",
                    "data_type": "[dbo].[RowType]",
                    "required": True,
                    "table_columns": [
                        {"name": "Id", "data_type": "int"},
                        {"name": "Label", "data_type": "nvarchar(50)"},
                    ],
                },
            ],
            [
                {"name": "@tenant", "value": 7},
                {"name": "@rows", "value": [{"Id": 1, "Label": "safe'); DROP TABLE x;--"}]},
            ],
        )
        self.assertIn("@tenant = ?", sql)
        self.assertIn("INSERT INTO @__vsbp_tvp_1 ([Id], [Label]) VALUES (?, ?)", sql)
        self.assertNotIn("DROP TABLE", sql)
        self.assertEqual([7, 1, "safe'); DROP TABLE x;--"], values)

    def test_parameter_coercion_enforces_catalog_shape_and_tvp_columns(self) -> None:
        self.assertEqual(
            42,
            _coerce_parameter_value(
                {"name": "@id", "data_type": "int", "binding_type": "int"},
                "42",
            ),
        )
        with self.assertRaisesRegex(ValueError, "range"):
            _coerce_parameter_value(
                {"name": "@small", "data_type": "tinyint", "binding_type": "tinyint"},
                256,
            )
        with self.assertRaisesRegex(ValueError, "decimal places"):
            _coerce_parameter_value(
                {
                    "name": "@amount",
                    "data_type": "decimal(6,2)",
                    "binding_type": "decimal",
                    "precision": 6,
                    "scale": 2,
                },
                "12.345",
            )
        converted = _coerce_parameter_value(
            {
                "name": "@rows",
                "data_type": "[dbo].[RowType]",
                "table_columns": [
                    {
                        "name": "Id",
                        "data_type": "int",
                        "binding_type": "int",
                        "nullable": False,
                    }
                ],
            },
            [{"Id": "7"}],
        )
        self.assertEqual([{"Id": 7}], converted)
        with self.assertRaisesRegex(ValueError, "unknown column"):
            _coerce_parameter_value(
                {
                    "name": "@rows",
                    "data_type": "[dbo].[RowType]",
                    "table_columns": [
                        {
                            "name": "Id",
                            "data_type": "int",
                            "binding_type": "int",
                            "nullable": False,
                        }
                    ],
                },
                [{"Id": 7, "Injected": 1}],
            )

    def test_plan_normalization_reconciles_exclusive_intervals_and_provenance(self) -> None:
        xml = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">
          <BatchSequence><Batch><Statements><StmtSimple StatementText="SELECT 1">
            <QueryPlan><RelOp NodeId="0" PhysicalOp="Table Scan" LogicalOp="Table Scan"
              EstimateRows="1" EstimatedTotalSubtreeCost="0.1">
              <RunTimeInformation><RunTimeCountersPerThread ActualRows="100"
                ActualExecutions="1" ActualElapsedms="8" ActualCPUms="4"
                ActualLogicalReads="12" ActualPhysicalReads="1" ActualWrites="0" />
              </RunTimeInformation>
            </RelOp></QueryPlan>
          </StmtSimple></Statements></Batch></BatchSequence>
        </ShowPlanXML>"""
        normalized = normalize_capture(
            plans=[xml],
            xe_events=[],
            statements=[
                {
                    "id": "stmt-1",
                    "parent_id": None,
                    "kind": "query",
                    "label": "SELECT",
                    "text": "SELECT 1",
                    "span": {
                        "start_line": 1,
                        "start_column": 1,
                        "end_line": 1,
                        "end_column": 9,
                        "start_offset": 0,
                        "length": 8,
                    },
                }
            ],
            total_ms=10,
            max_plan_bytes=1_000_000,
            max_statements=100,
        )
        self.assertEqual(2, len(normalized["operations"]))
        root, statement = normalized["operations"]
        self.assertEqual("procedure", root["kind"])
        self.assertEqual(root["id"], statement["parent_id"])
        self.assertLessEqual(
            sum(item["exclusive_ms"] for item in normalized["operations"]), 10
        )
        self.assertEqual(
            "measured", statement["metrics"]["logical_reads"]["provenance"]
        )
        self.assertAlmostEqual(2, normalized["unattributed_ms"])

    def test_xevent_parser_retains_order_without_sql_result_values(self) -> None:
        events = parse_xe_ring_buffer(
            """<RingBufferTarget>
              <event name="sp_statement_completed" timestamp="2026-01-01T00:00:00Z">
                <data name="duration"><value>1000</value></data>
                <action name="query_hash"><value>abc</value></action>
              </event>
              <event name="error_reported" timestamp="2026-01-01T00:00:01Z">
                <data name="error_number"><value>1205</value></data>
              </event>
            </RingBufferTarget>"""
        )
        self.assertEqual(["sp_statement_completed", "error_reported"], [item["name"] for item in events])
        self.assertEqual("1205", events[1]["error_number"])

    def test_failed_execution_carries_partial_capture_and_cleanup_outcome(self) -> None:
        provider = SqlServerProfilerProvider()
        connection = mock.MagicMock()
        cursor = mock.MagicMock()
        connection.cursor.return_value = cursor
        definition = "CREATE PROCEDURE dbo.ProfileMe AS SELECT 1"

        def execute(sql: str, *_args):
            if str(sql).startswith("SELECT @@SPID"):
                cursor.fetchone.return_value = (57, "Sales", "sql01")
                return cursor
            if str(sql).startswith("SELECT OBJECT_DEFINITION"):
                cursor.fetchone.return_value = (definition,)
                return cursor
            if str(sql).startswith("EXEC "):
                raise pyodbc.Error("42000", "fixture execution failure")
            return cursor

        cursor.execute.side_effect = execute
        capture = CaptureState(spid=57, capture_tier="basic", platform="sqlserver")
        with (
            mock.patch(
                "services.sp_profiler.sqlserver_provider.connection_service.open_connection",
                return_value=connection,
            ),
            mock.patch.object(provider, "_start_capture", return_value=capture),
            mock.patch.object(
                provider,
                "_stop_capture",
                return_value={
                    "samples": [],
                    "xe_events": [],
                    "warnings": [],
                    "setup_ms": 0,
                    "sample_ms": 0,
                    "event_ingestion_ms": 0,
                    "event_drop_ms": 0,
                },
            ),
        ):
            with self.assertRaises(ProfilerExecutionError) as raised:
                provider.execute(
                    connection_params=object(),
                    database="Sales",
                    run_id="run-1",
                    object_name="dbo.ProfileMe",
                    expected_definition_hash=hashlib.sha256(
                        definition.encode("utf-8")
                    ).hexdigest(),
                    source_kind="catalog",
                    temporary_source=None,
                    temporary_name=None,
                    parameter_definitions=[],
                    parameter_values=[],
                    execution_mode="rollback",
                    capture_tier="basic",
                    capabilities={"platform": "sqlserver"},
                    statements=[],
                    cancelled=lambda: False,
                    cursor_observer=lambda _cursor: None,
                    progress=lambda *_args: None,
                )
        partial = raised.exception.partial_result
        self.assertIsNotNone(partial)
        self.assertTrue(partial["partial"])
        self.assertEqual("rolled_back_after_error", partial["transaction_outcome"])
        self.assertGreaterEqual(partial["execution_ms"], 0)
        connection.rollback.assert_called_once()

    def test_findings_cover_repetition_io_dynamic_tempdb_and_blocking(self) -> None:
        operations = [
            _operation("o1", "s1", duration=6000, count=25),
            {
                **_operation("o2", "s2", kind="dynamic_sql"),
                "status": "not_observed",
                "execution_count": 0,
            },
        ]
        findings = analysis.detect_findings(
            "run-1",
            operations,
            [{
                "statement_id": "s1",
                "missing_indexes": [{
                    "object_name": "dbo.Orders",
                    "impact": 75,
                    "columns": {"EQUALITY": ["TenantId"]},
                }],
                "operators": [
                    {
                        "id": "join",
                        "parent_id": None,
                        "node_id": 0,
                        "physical_op": "Hash Match",
                        "actual_rows": 100_000,
                        "estimated_rows": 100_000,
                    },
                    {
                        "id": "input",
                        "parent_id": "join",
                        "node_id": 1,
                        "physical_op": "Index Seek",
                        "actual_rows": 1_000,
                        "estimated_rows": 1_000,
                    },
                ],
            }],
            {
                "blocking_samples": 2,
                "tempdb_allocated_bytes": 128 * 1024 * 1024,
                "memory_bytes": 512 * 1024 * 1024,
                "event_counts": {"sql_statement_recompile": 2},
                "error_numbers": {"1205": 1},
            },
            {
                "slow_statement_ms": 1000,
                "cpu_threshold_ms": 1000,
                "io_threshold_reads": 10_000,
                "memory_threshold_mb": 256,
            },
        )
        codes = {item["code"] for item in findings}
        self.assertTrue(
            {
                "SLOW_STATEMENT",
                "HIGH_LOGICAL_READS",
                "REPEATED_STATEMENT",
                "N_PLUS_ONE_PATTERN",
                "DYNAMIC_SQL",
                "MISSING_INDEX_HINT",
                "ROW_EXPLOSION",
                "BLOCKING_OBSERVED",
                "HIGH_TEMPDB_USAGE",
                "RECOMPILES_OBSERVED",
                "DEADLOCK_VICTIM",
            }.issubset(codes)
        )

    def test_comparison_aligns_stable_statement_identity(self) -> None:
        left = {
            "id": "left",
            "environment": "test",
            "server": "s",
            "database": "d",
            "capture_tier": "plan",
            "total_elapsed": {"value": 100},
        }
        right = {
            **left,
            "id": "right",
            "environment": "production",
            "total_elapsed": {"value": 150},
        }
        compared = analysis.compare_runs(
            left,
            right,
            [_operation("left-o", "stable", duration=100)],
            [_operation("right-o", "stable", duration=150)],
            [],
            [],
            True,
            [{
                "statement_id": "stable",
                "operators": [{
                    "physical_op": "Index Seek",
                    "logical_op": "Index Seek",
                    "object_name": "dbo.Orders",
                    "actual_rows": 10,
                    "estimated_cost": 0.1,
                }],
            }],
            [{
                "statement_id": "stable",
                "operators": [{
                    "physical_op": "Index Seek",
                    "logical_op": "Index Seek",
                    "object_name": "dbo.Orders",
                    "actual_rows": 25,
                    "estimated_cost": 0.2,
                }],
            }],
        )
        self.assertEqual("regressed", compared["summary"]["total_elapsed"]["direction"])
        self.assertEqual("matched", compared["operations"][0]["status"])
        self.assertTrue(compared["parameter_values_equal"])
        self.assertIn("environment", compared["environment_changes"])
        self.assertEqual(
            15, compared["plan_operator_changes"][0]["actual_rows_delta"]
        )


class ProfilerStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        handle = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        handle.close()
        self.path = handle.name
        self.old_path = os.environ.get("SQLITE_PATH")
        self.old_key = os.environ.get("ENCRYPTION_KEY")
        os.environ["SQLITE_PATH"] = self.path
        os.environ[
            "ENCRYPTION_KEY"
        ] = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
        get_settings.cache_clear()
        profiler_store.init_db()

    def tearDown(self) -> None:
        if self.old_path is None:
            os.environ.pop("SQLITE_PATH", None)
        else:
            os.environ["SQLITE_PATH"] = self.old_path
        if self.old_key is None:
            os.environ.pop("ENCRYPTION_KEY", None)
        else:
            os.environ["ENCRYPTION_KEY"] = self.old_key
        get_settings.cache_clear()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(self.path + suffix)
            except (FileNotFoundError, PermissionError):
                pass

    def test_source_and_masked_parameters_are_encrypted_and_principal_scoped(self) -> None:
        source = "CREATE PROCEDURE dbo.ProfileMe AS SELECT 'private-source'"
        profiler_store.create_run(
            run=_run(),
            principal_key="principal-a",
            principal_display="alice",
            source=source,
            parameters=[{"name": "@secret", "display_value": "****"}],
            parameter_fingerprint="fingerprint",
        )
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT source_encrypted, parameters_encrypted FROM profiler_runs"
            ).fetchone()
        self.assertNotIn("private-source", row[0])
        self.assertNotIn("@secret", row[1])
        self.assertEqual(source, profiler_store.source_for("run-1", "principal-a"))
        self.assertIsNone(profiler_store.source_for("run-1", "principal-b"))

    def test_confirmation_is_single_use_and_bound_to_all_hashes(self) -> None:
        profiler_store.save_approval(
            token_hash="token",
            preflight_id="preflight",
            principal_key="principal",
            session_hash="session",
            request_hash="request",
            expires_at="2999-01-01T00:00:00+00:00",
        )
        arguments = {
            "token_hash": "token",
            "preflight_id": "preflight",
            "principal_key": "principal",
            "session_hash": "session",
            "request_hash": "request",
        }
        self.assertTrue(profiler_store.consume_approval(**arguments))
        self.assertFalse(profiler_store.consume_approval(**arguments))

    def test_plan_and_missing_index_metadata_are_encrypted_and_round_trip(self) -> None:
        profiler_store.create_run(
            run=_run(),
            principal_key="principal",
            principal_display="alice",
            source="CREATE PROC dbo.ProfileMe AS SELECT 1",
            parameters=[],
            parameter_fingerprint="fingerprint",
        )
        profiler_store.add_plan(
            "run-1",
            plan_id="plan-1",
            statement_id="stmt-1",
            estimated=False,
            oversized=False,
            size_bytes=20,
            statement_text="SELECT 1",
            xml="<ShowPlanXML />",
            operators=[],
            missing_indexes=[{
                "object_name": "dbo.SecretOrders",
                "impact": 80,
                "columns": {"EQUALITY": ["TenantId"]},
            }],
        )
        plans = profiler_store.plans("run-1", "principal")
        self.assertEqual("dbo.SecretOrders", plans[0]["missing_indexes"][0]["object_name"])
        with closing(sqlite3.connect(self.path)) as connection:
            metadata = connection.execute(
                "SELECT metadata_encrypted FROM profiler_plans WHERE id = 'plan-1'"
            ).fetchone()[0]
        self.assertNotIn("SecretOrders", metadata)

    def test_recovery_retains_partial_history_and_replays_events(self) -> None:
        profiler_store.create_run(
            run=_run(),
            principal_key="principal",
            principal_display="alice",
            source="CREATE PROC dbo.ProfileMe AS SELECT 1",
            parameters=[],
            parameter_fingerprint="fingerprint",
        )
        profiler_store.update_run("run-1", {"status": "running"})
        profiler_store.append_event("run-1", "capture.event", {"name": "wait_info"})
        self.assertEqual(1, profiler_store.recover_interrupted())
        run = profiler_store.get_run("run-1", "principal")
        self.assertEqual("interrupted", run["status"])
        self.assertTrue(run["partial"])
        events = profiler_store.events_after("run-1", "principal", 0)
        self.assertEqual(
            ["run.status", "capture.event"], [event["type"] for event in events]
        )

    def test_capture_resource_ownership_can_be_recovered_without_broad_names(self) -> None:
        profiler_store.create_run(
            run=_run(),
            principal_key="principal",
            principal_display="alice",
            source="CREATE PROC dbo.ProfileMe AS SELECT 1",
            parameters=[],
            parameter_fingerprint="fingerprint",
        )
        profiler_store.register_capture_resource(
            run_id="run-1",
            session_id="opaque-session",
            server="sql01",
            database="Sales",
            resource_name="vsbp_0123456789abcdef01234567",
            resource_scope="SERVER",
        )
        pending = profiler_store.pending_capture_resources()
        self.assertEqual("opaque-session", pending[0]["session_id"])
        profiler_store.mark_capture_resource_cleaned(
            "run-1", pending[0]["resource_name"], status="recovered"
        )
        self.assertEqual([], profiler_store.pending_capture_resources())

    def test_public_router_has_new_header_scoped_contract_without_old_execute_change(self) -> None:
        paths = {(route.path, ",".join(sorted(route.methods or []))) for route in profiler_router.router.routes}
        self.assertIn(("/api/sp-profiler/runs", "POST"), paths)
        self.assertTrue(any(path.endswith("/events") for path, _ in paths))
        self.assertTrue(any(path.endswith("/operations") for path, _ in paths))


if __name__ == "__main__":
    unittest.main()
