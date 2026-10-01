"""Encrypted estimated history, ownership, retention, and comparison tests."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from config import get_settings
from database import query_performance_store
from database.sqlite_connection import transaction
from models.query_performance import (
    PerformanceComparisonRequest,
    PerformanceComparisonResponse,
)
from services.query_performance import comparison


_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


def _metric(
    name: str,
    value: float | None,
    unit: str,
    scope: str,
) -> dict:
    return {
        "name": name,
        "value": value,
        "unit": unit,
        "provenance": "estimated_plan",
        "scope": scope,
        "available": value is not None,
        "limitation": "" if value is not None else "Unavailable.",
    }


def _capture(
    capture_id: str,
    *,
    source_hash: str = "a" * 64,
    workspace_id: str | None = "workspace-history",
    query_revision: int | None = 1,
    cost: float | None = 1.0,
    estimated_rows: float | None = 10,
    created_at: datetime | None = None,
    environment: str = "test",
    catalog_stamp: str = "catalog-v1",
    warning: str | None = None,
    physical_op: str = "Index Seek",
) -> dict:
    created = created_at or datetime.now(timezone.utc)
    warnings = [warning] if warning else []
    operator = {
        "id": f"operator-{capture_id}",
        "parent_id": None,
        "node_id": 0,
        "physical_op": physical_op,
        "logical_op": physical_op,
        "object": {
            "server": None,
            "database": "Sales",
            "schema": "sales",
            "table": "Customers",
            "index": "IX_Customers",
            "alias": None,
        },
        "estimated_rows": _metric(
            "estimated_rows", estimated_rows, "rows", "operator"
        ),
        "estimated_subtree_cost": _metric(
            "estimated_subtree_cost", cost, "cost_units", "operator"
        ),
        "estimated_io_cost": _metric(
            "estimated_io_cost", 0.1, "cost_units", "operator"
        ),
        "estimated_cpu_cost": _metric(
            "estimated_cpu_cost", 0.01, "cost_units", "operator"
        ),
        "estimate_rebinds": _metric(
            "estimate_rebinds", None, "count", "operator"
        ),
        "estimate_rewinds": _metric(
            "estimate_rewinds", None, "count", "operator"
        ),
        "parallel": False,
        "predicate_present": True,
        "predicate_columns": ["Sales.sales.Customers.Name"],
        "warnings": warnings,
        "limitations": [],
    }
    return {
        "capture_id": capture_id,
        "preflight_id": f"preflight-{capture_id}",
        "status": "complete",
        "mode": "estimated_plan",
        "non_executing": True,
        "result_rows_returned": 0,
        "source_hash": source_hash,
        "consistency_mode": "exact",
        "workspace_id": workspace_id,
        "query_revision": query_revision,
        "binding": {
            "installation_id": "installation-test",
            "principal_key": "principal-one",
            "server_key": "server-one",
            "database_key": "database-one",
            "server_name": "sql01.example.test",
            "database_name": "Sales",
            "permission_fingerprint": None,
            "catalog_stamp": catalog_stamp,
            "environment": environment,
        },
        "context_generation": 4,
        "analyzer_version": "query-document-test",
        "capabilities": {},
        "plan": {
            "id": f"plan-{capture_id}",
            "status": "complete",
            "complete": True,
            "fingerprint": (
                "b" * 63 + ("1" if physical_op == "Index Seek" else "2")
            ),
            "size_bytes": 500,
            "namespace": (
                "http://schemas.microsoft.com/sqlserver/2004/07/showplan"
            ),
            "statement": {
                "statement_type": "StmtSimple",
                "statement_id": 1,
                "estimated_rows": _metric(
                    "estimated_rows",
                    estimated_rows,
                    "rows",
                    "statement",
                ),
                "estimated_subtree_cost": _metric(
                    "estimated_subtree_cost",
                    cost,
                    "cost_units",
                    "statement",
                ),
                "optimization_level": "FULL",
                "early_abort_reason": None,
                "source_span": {
                    "start_line": 1,
                    "start_column": 1,
                    "end_line": 1,
                    "end_column": 9,
                    "start_offset": 0,
                    "length": 8,
                },
                "source_mapping": "whole_validated_statement",
            },
            "memory_grant": {
                "serial_required_kb": _metric(
                    "serial_required_kb", 64, "kb", "plan"
                ),
                "serial_desired_kb": _metric(
                    "serial_desired_kb", 128, "kb", "plan"
                ),
                "requested_kb": _metric(
                    "requested_kb", None, "kb", "plan"
                ),
                "granted_kb": _metric(
                    "granted_kb", None, "kb", "plan"
                ),
                "max_used_kb": _metric(
                    "max_used_kb", None, "kb", "plan"
                ),
                "degree_of_parallelism": _metric(
                    "degree_of_parallelism", 2, "count", "plan"
                ),
            },
            "operators": [operator],
            "total_operator_count": 1,
            "operator_truncated": False,
            "missing_index_observations": [],
            "unsupported_attributes": [],
            "diagnostics": [],
            "raw_xml_returned": False,
            "statement_text_returned": False,
        },
        "showplan_reset_succeeded": True,
        "connection_disposition": "closed",
        "history_saved": True,
        "limitations": [],
        "captured_at": created.isoformat(),
        "expires_at": (created + timedelta(days=30)).isoformat(),
    }


def _preflight(code: str = "LEADING_WILDCARD_LITERAL") -> dict:
    return {
        "status": "warning",
        "checks": [],
        "findings": [{"code": code}],
        "coverage": {
            "mode": "static",
            "supported_checks": 2,
            "warning_checks": 1,
            "unsupported_checks": 2,
            "checked_join_edges": 0,
            "parser_signals": 1,
            "runtime_observed": False,
        },
        "limitations": [],
    }


class PerformanceHistoryStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "QUERY_PERFORMANCE_HISTORY_RETENTION_DAYS",
                "QUERY_PERFORMANCE_HISTORY_MAX_RUNS",
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["QUERY_PERFORMANCE_HISTORY_RETENTION_DAYS"] = "30"
        os.environ["QUERY_PERFORMANCE_HISTORY_MAX_RUNS"] = "200"
        get_settings.cache_clear()
        query_performance_store.init_db()

    def tearDown(self) -> None:
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(self.path + suffix)
            except (FileNotFoundError, PermissionError):
                pass

    def save(self, capture: dict, source: str = "SELECT 'classified'"):
        query_performance_store.save_capture(
            response=capture,
            preflight=_preflight(),
            source=source,
        )

    def test_source_plan_and_static_evidence_are_ciphertext_at_rest(self):
        capture = _capture("performance-capture-encrypted")
        self.save(capture)

        with transaction() as connection:
            row = connection.execute(
                "SELECT * FROM query_performance_runs"
            ).fetchone()
        serialized_row = "|".join(str(value) for value in tuple(row))
        self.assertNotIn("classified", serialized_row)
        self.assertNotIn("Customers", serialized_row)
        self.assertNotIn("LEADING_WILDCARD_LITERAL", serialized_row)
        self.assertNotIn("sql01.example.test", serialized_row)

        stored = query_performance_store.get_capture(
            capture_id=capture["capture_id"],
            principal_key="principal-one",
            database_key="database-one",
        )
        self.assertIsNotNone(stored)
        self.assertEqual(
            "Customers",
            stored["response"]["plan"]["operators"][0]["object"]["table"],
        )
        self.assertNotIn("source", stored)

    def test_owner_database_scoping_and_delete_are_enforced(self):
        capture = _capture("performance-capture-owned")
        self.save(capture)

        self.assertIsNone(query_performance_store.get_capture(
            capture_id=capture["capture_id"],
            principal_key="principal-two",
            database_key="database-one",
        ))
        self.assertIsNone(query_performance_store.get_capture(
            capture_id=capture["capture_id"],
            principal_key="principal-one",
            database_key="database-two",
        ))
        self.assertFalse(query_performance_store.delete_capture(
            capture_id=capture["capture_id"],
            principal_key="principal-two",
            database_key="database-one",
        ))
        self.assertTrue(query_performance_store.delete_capture(
            capture_id=capture["capture_id"],
            principal_key="principal-one",
            database_key="database-one",
        ))

    def test_cursor_is_opaque_and_bound_to_owner_scope(self):
        now = datetime.now(timezone.utc)
        self.save(_capture(
            "performance-capture-page-1",
            created_at=now - timedelta(seconds=1),
        ))
        self.save(_capture(
            "performance-capture-page-2",
            created_at=now,
        ))

        first = query_performance_store.list_captures(
            principal_key="principal-one",
            database_key="database-one",
            limit=1,
            cursor=None,
        )
        self.assertEqual(1, len(first["items"]))
        self.assertIsNotNone(first["next_cursor"])
        self.assertNotIn(
            "performance-capture",
            str(first["next_cursor"]),
        )
        second = query_performance_store.list_captures(
            principal_key="principal-one",
            database_key="database-one",
            limit=1,
            cursor=first["next_cursor"],
        )
        self.assertEqual(1, len(second["items"]))
        with self.assertRaises(ValueError):
            query_performance_store.list_captures(
                principal_key="principal-two",
                database_key="database-one",
                limit=1,
                cursor=first["next_cursor"],
            )

    def test_max_run_retention_preserves_newest_baselines(self):
        os.environ["QUERY_PERFORMANCE_HISTORY_MAX_RUNS"] = "2"
        get_settings.cache_clear()
        now = datetime.now(timezone.utc)
        for index in range(3):
            self.save(_capture(
                f"performance-capture-retention-{index}",
                created_at=now + timedelta(seconds=index),
            ))

        page = query_performance_store.list_captures(
            principal_key="principal-one",
            database_key="database-one",
            limit=10,
            cursor=None,
        )
        self.assertEqual(2, len(page["items"]))
        self.assertEqual(
            {
                "performance-capture-retention-1",
                "performance-capture-retention-2",
            },
            {item["capture_id"] for item in page["items"]},
        )


class EstimatedComparisonTests(unittest.TestCase):
    @staticmethod
    def record(capture: dict, finding: str = "STATIC") -> dict:
        return {
            "response": capture,
            "preflight": _preflight(finding),
        }

    def test_selected_estimate_has_delta_but_never_verified_improvement(self):
        left = _capture("performance-capture-left", cost=2.0)
        right = _capture("performance-capture-right", cost=1.0)
        result = comparison.compare(
            left_record=self.record(left, "OLD_WARNING"),
            right_record=self.record(right, "NEW_WARNING"),
            selected_metric="statement_estimated_subtree_cost",
        )
        validated = PerformanceComparisonResponse.model_validate(result)

        self.assertEqual(
            "lower", validated.selected_metric_delta.direction
        )
        self.assertEqual(-50, validated.selected_metric_delta.percent)
        self.assertEqual("not_verified", validated.assessment)
        self.assertTrue(validated.no_global_score)
        self.assertNotIn("score", result)
        self.assertIn(
            "static:NEW_WARNING", validated.introduced_warnings
        )
        self.assertIn(
            "static:OLD_WARNING", validated.resolved_warnings
        )

    def test_zero_and_missing_baselines_have_explicit_delta_states(self):
        zero = _capture("performance-capture-zero", cost=0)
        one = _capture("performance-capture-one", cost=1)
        result = comparison.compare(
            left_record=self.record(zero),
            right_record=self.record(one),
            selected_metric="statement_estimated_subtree_cost",
        )
        self.assertEqual(
            "baseline_zero",
            result["selected_metric_delta"]["status"],
        )
        self.assertIsNone(result["selected_metric_delta"]["percent"])

        missing = _capture("performance-capture-missing", cost=None)
        result = comparison.compare(
            left_record=self.record(missing),
            right_record=self.record(one),
            selected_metric="statement_estimated_subtree_cost",
        )
        self.assertEqual(
            "missing", result["selected_metric_delta"]["status"]
        )
        self.assertEqual(
            "unavailable", result["selected_metric_delta"]["direction"]
        )

    def test_changed_source_requires_strictly_newer_workspace_revision(self):
        left = _capture(
            "performance-capture-revision-1",
            source_hash="a" * 64,
            query_revision=1,
        )
        right = _capture(
            "performance-capture-revision-2",
            source_hash="c" * 64,
            query_revision=2,
        )
        result = comparison.compare(
            left_record=self.record(left),
            right_record=self.record(right),
            selected_metric="operator_count",
        )
        self.assertEqual(
            "workspace_revision_lineage", result["source_relation"]
        )
        self.assertIn(
            "source_hash",
            {item["field"] for item in result["context_differences"]},
        )

        with self.assertRaises(comparison.PerformanceComparisonError):
            comparison.compare(
                left_record=self.record(right),
                right_record=self.record(left),
                selected_metric="operator_count",
            )

    def test_unrelated_sources_are_incompatible(self):
        left = _capture(
            "performance-capture-unrelated-1",
            source_hash="a" * 64,
            workspace_id="workspace-one",
        )
        right = _capture(
            "performance-capture-unrelated-2",
            source_hash="c" * 64,
            workspace_id="workspace-two",
            query_revision=2,
        )
        with self.assertRaises(comparison.PerformanceComparisonError):
            comparison.compare(
                left_record=self.record(left),
                right_record=self.record(right),
                selected_metric="operator_count",
            )

    def test_request_rejects_same_capture_and_client_metric_payload(self):
        with self.assertRaises(ValueError):
            PerformanceComparisonRequest(
                left_capture_id="performance-capture-same",
                right_capture_id="performance-capture-same",
                selected_metric="operator_count",
            )
        with self.assertRaises(ValueError):
            PerformanceComparisonRequest.model_validate({
                "left_capture_id": "performance-capture-left",
                "right_capture_id": "performance-capture-right",
                "selected_metric": "operator_count",
                "metrics": {"elapsed_ms": 1},
            })


if __name__ == "__main__":
    unittest.main()
