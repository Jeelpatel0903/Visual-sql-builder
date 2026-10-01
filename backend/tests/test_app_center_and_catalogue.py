"""Production contracts for privacy, maintenance and large catalogues."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from pydantic import ValidationError

from config import get_settings
from database import maintenance, runtime_store
from models.app_center import (
    ActivityEventIn,
    PerformanceEventIn,
    RuntimeIncidentIn,
)
from models.schema_explorer import TelemetryBatch
from routers.app_center import router as app_center_router
from services import (
    app_center_service,
    query_run_service,
    query_runner_service,
    schema_service,
)
from services.schema_explorer import service as schema_explorer_service


class _CatalogueCursor:
    def __init__(self, calls: list[tuple[str, tuple]]) -> None:
        self.calls = calls
        self.sql = ""

    def execute(self, sql: str, params: tuple = ()) -> "_CatalogueCursor":
        self.sql = sql
        self.calls.append((sql, tuple(params)))
        return self

    def fetchone(self):
        if "COUNT(*)" in self.sql:
            return (1,)
        if "DB_NAME()" in self.sql:
            return ("Sales",)
        return None

    def fetchall(self):
        if "OFFSET" in self.sql and "INFORMATION_SCHEMA.TABLES" in self.sql:
            return [("dbo", "Orders", "BASE TABLE")]
        return []

    def close(self) -> None:
        return None


class _CatalogueConnection:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def cursor(self) -> _CatalogueCursor:
        return _CatalogueCursor(self.calls)


class AppCenterContractsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.old_path = os.environ.get("SQLITE_PATH")
        self.old_key = os.environ.get("ENCRYPTION_KEY")
        self.old_backup_dir = os.environ.get("VSB_BACKUP_DIRECTORY")
        self.backup_dir = tempfile.mkdtemp(prefix="vsb-test-backups-")
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
        os.environ["VSB_BACKUP_DIRECTORY"] = self.backup_dir
        get_settings.cache_clear()
        runtime_store.init_db()

    def tearDown(self) -> None:
        if self.old_path is None:
            os.environ.pop("SQLITE_PATH", None)
        else:
            os.environ["SQLITE_PATH"] = self.old_path
        if self.old_key is None:
            os.environ.pop("ENCRYPTION_KEY", None)
        else:
            os.environ["ENCRYPTION_KEY"] = self.old_key
        if self.old_backup_dir is None:
            os.environ.pop("VSB_BACKUP_DIRECTORY", None)
        else:
            os.environ["VSB_BACKUP_DIRECTORY"] = self.old_backup_dir
        get_settings.cache_clear()
        try:
            os.unlink(self.path)
        except PermissionError:
            pass
        shutil.rmtree(self.backup_dir, ignore_errors=True)

    def test_preferences_and_activity_are_isolated_by_principal(self) -> None:
        runtime_store.update_preferences(
            "alice",
            enabled=False,
            notice_acknowledged=True,
            idle_threshold_seconds=600,
        )
        self.assertFalse(runtime_store.get_preferences("alice")["enabled"])
        self.assertTrue(runtime_store.get_preferences("bob")["enabled"])
        runtime_store.record_activity(
            user_key="alice",
            client_session_id="session-alice",
            event_type="feature_opened",
            workspace="query_builder",
            outcome="observed",
            server_name="sql01",
            database_name="Sales",
            object_name="",
            correlation_id="",
            workflow_key="",
            duration_ms=None,
            count_value=1,
            estimated_saved_seconds=0,
            detail={},
        )
        start = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        self.assertEqual(len(runtime_store.list_activity("alice", since=start, until=end, limit=10, before=None)), 1)
        self.assertEqual(runtime_store.list_activity("bob", since=start, until=end, limit=10, before=None), [])

    def test_time_saved_is_estimated_once_per_workflow_window(self) -> None:
        identity = {"key": "alice", "server": "sql01", "display_name": "Alice"}
        info = {"database": "Sales", "server": "sql01"}
        event = ActivityEventIn(
            event_type="query_completed",
            client_session_id="client-session",
            workspace="query_builder",
            outcome="success",
            workflow_key="sha256-signature",
            duration_ms=30_000,
        )
        with mock.patch.object(app_center_service, "identity_context", return_value=(identity, info)):
            app_center_service.record_events("session", [event])
            app_center_service.record_events("session", [event])
        with closing(sqlite3.connect(self.path)) as connection:
            credits = [
                row[0]
                for row in connection.execute(
                    "SELECT estimated_saved_seconds FROM activity_events ORDER BY occurred_at"
                ).fetchall()
            ]
        self.assertEqual(credits, [150.0, 0.0])

    def test_workspace_recovery_tables_are_purged_and_not_recreated(self) -> None:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute("CREATE TABLE workspace_drafts (legacy TEXT)")
            connection.execute("CREATE TABLE workspace_draft_revisions (legacy TEXT)")
            connection.execute(
                "INSERT INTO workspace_drafts(legacy) VALUES (?)",
                ("encrypted-recovery-payload",),
            )
        runtime_store.init_db()
        with closing(sqlite3.connect(self.path)) as connection:
            legacy_tables = {
                row[0]
                for row in connection.execute(
                    """SELECT name FROM sqlite_master
                       WHERE type = 'table' AND name LIKE 'workspace_draft%'"""
                ).fetchall()
            }
            marker = connection.execute(
                """SELECT 1 FROM app_schema_migrations
                   WHERE name = 'workspace-recovery-removed-v1'"""
            ).fetchone()
        self.assertEqual(legacy_tables, set())
        self.assertIsNotNone(marker)

    def test_workspace_recovery_api_is_not_registered(self) -> None:
        paths = {route.path for route in app_center_router.routes}
        self.assertFalse(any(path.startswith("/api/workspaces/drafts") for path in paths))

    def test_event_contracts_reject_raw_routes_and_sanitize_incidents(self) -> None:
        with self.assertRaises(ValidationError):
            PerformanceEventIn(
                metric="api_latency_ms",
                client_session_id="client-session",
                value=10,
                unit="ms",
                route_template="/api/connections/real-profile-id",
            )
        incident = RuntimeIncidentIn(
            component="backend",
            incident_type="crash",
            outcome="observed",
            reason=r"Password=hunter2 C:\Users\alice\AppData token=abc",
        )
        self.assertNotIn("hunter2", incident.reason)
        self.assertNotIn("alice", incident.reason)
        self.assertNotIn("token=abc", incident.reason)
        with self.assertRaises(ValidationError):
            TelemetryBatch(events=[{
                "name": "raw_user_interaction",
                "duration_ms": 1,
                "object_kind": "table",
                "query_text": "SELECT secret FROM dbo.Private",
            }])

    def test_deleting_analytics_preserves_preferences_and_incidents(self) -> None:
        runtime_store.update_preferences(
            "alice", enabled=True, notice_acknowledged=True, idle_threshold_seconds=300
        )
        runtime_store.record_incident(
            {
                "user_key": "alice",
                "component": "renderer",
                "incident_type": "crash",
                "outcome": "observed",
            }
        )
        runtime_store.update_daily_time("alice", datetime.now(timezone.utc).date().isoformat(), 30, 0)
        runtime_store.delete_observability_data("alice")
        self.assertTrue(runtime_store.get_preferences("alice")["enabled"])
        self.assertEqual(len(runtime_store.recent_incidents(
            "alice", (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        )), 1)

    def test_catalogue_search_is_parameterized_and_returns_paged_metadata(self) -> None:
        connection = _CatalogueConnection()
        page = schema_service.catalogue_tables(
            connection,
            query="Order%' OR 1=1--",
            cursor=0,
            limit=25,
        )
        self.assertEqual(page["total_count"], 1)
        self.assertEqual(page["items"][0]["columns"], [])
        for sql, params in connection.calls:
            self.assertNotIn("Order%' OR 1=1--", sql)
            if "INFORMATION_SCHEMA.TABLES" in sql:
                self.assertTrue(params)
        self.assertTrue(any("\\%" in str(value) for _, params in connection.calls for value in params))

    def test_observability_export_is_principal_scoped_and_excludes_runtime_secrets(self) -> None:
        runtime_store.record_activity(
            user_key="alice",
            client_session_id="client-alice",
            event_type="feature_opened",
            workspace="query_builder",
            outcome="success",
            server_name="sql01",
            database_name="Sales",
            object_name="dbo.Orders",
            correlation_id="corr-safe",
            workflow_key="",
            duration_ms=12,
            count_value=1,
            estimated_saved_seconds=0,
            detail={"source": "header"},
        )
        runtime_store.record_activity(
            user_key="bob",
            client_session_id="client-bob",
            event_type="feature_opened",
            workspace="schema_explorer",
            outcome="success",
            server_name="sql02",
            database_name="Private",
            object_name="dbo.Secret",
            correlation_id="corr-bob",
            workflow_key="",
            duration_ms=20,
            count_value=1,
            estimated_saved_seconds=0,
            detail={},
        )

        exported = runtime_store.export_observability_data("alice")
        serialized = str(exported)
        self.assertIn("dbo.Orders", serialized)
        self.assertNotIn("dbo.Secret", serialized)
        self.assertNotIn("corr-bob", serialized)
        self.assertNotIn("state_encrypted", serialized)

    def test_background_task_scope_limit_and_restart_interruption(self) -> None:
        first = runtime_store.create_task(
            user_key="alice",
            database_name="Sales",
            kind="schema_refresh",
            correlation_id="job-1",
            task_id="job-1",
            enforce_scope_limit=True,
        )
        self.assertEqual(first["status"], "queued")
        with self.assertRaisesRegex(RuntimeError, "TASK_CONCURRENCY_LIMIT"):
            runtime_store.create_task(
                user_key="alice",
                database_name="Sales",
                kind="schema_export",
                correlation_id="job-2",
                task_id="job-2",
                enforce_scope_limit=True,
            )
        runtime_store.init_db()
        interrupted = runtime_store.get_task("job-1", "alice")
        self.assertIsNotNone(interrupted)
        self.assertEqual(interrupted["status"], "interrupted")
        self.assertTrue(interrupted["retryable"])

    def test_reliability_requires_enough_samples_then_uses_documented_weights(self) -> None:
        now = datetime.now(timezone.utc)
        since = (now - timedelta(days=1)).isoformat()
        until = (now + timedelta(days=1)).isoformat()
        empty = runtime_store.reliability_samples("alice", since, until)
        self.assertIsNone(empty["crash_free_rate"])

        for index in range(5):
            runtime_store.upsert_usage_session(
                session_id=f"session-{index}",
                user_key="alice",
                surface="desktop",
                app_version="1.0.0",
                active_seconds=10,
                idle_seconds=0,
                event_type="app_session_ended",
            )
        for index in range(20):
            runtime_store.record_performance(
                user_key="alice",
                client_session_id="client",
                metric="component_health",
                component="backend",
                value=1,
                unit="ratio",
                outcome="observed",
                route_template="",
                response_size_bucket="",
                correlation_id=f"health-{index}",
            )
            runtime_store.record_performance(
                user_key="alice",
                client_session_id="client",
                metric="api_latency_ms",
                component="backend",
                value=50,
                unit="ms",
                outcome="success",
                route_template="/api/health/details",
                response_size_bucket="small",
                correlation_id=f"api-{index}",
            )
        samples = runtime_store.reliability_samples("alice", since, until)
        self.assertEqual(samples["crash_free_rate"], 1.0)
        self.assertEqual(samples["healthy_component_rate"], 1.0)
        self.assertEqual(samples["responsive_sample_rate"], 1.0)

    def test_query_pages_are_bound_to_the_exact_database_session(self) -> None:
        run = {
            "id": "run-one",
            "user_key": "alice",
            "session_id": "session-one",
            "status": "completed",
            "columns": ["PrivateValue"],
            "pages": [["secret"]],
            "row_count": 1,
            "page_count": 1,
            "truncated": False,
            "truncation_reason": None,
            "elapsed_ms": 1,
            "error_code": "",
            "message": "Query completed.",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
            "cancel": mock.Mock(),
            "cursor": None,
        }
        with query_run_service._lock:
            query_run_service._runs["run-one"] = run
        try:
            with mock.patch.object(
                query_run_service,
                "resolve_identity",
                return_value={"key": "alice"},
            ):
                self.assertIsNotNone(query_run_service.get("run-one", "session-one"))
                self.assertIsNone(query_run_service.get("run-one", "session-two"))
                self.assertIsNone(query_run_service.page("run-one", "session-two", 0))
                self.assertIsNone(query_run_service.cancel("run-one", "session-two"))
        finally:
            with query_run_service._lock:
                query_run_service._runs.pop("run-one", None)

    def test_empty_query_result_returns_a_valid_empty_page(self) -> None:
        now = datetime.now(timezone.utc)
        columns = [f"Column{index:04d}" for index in range(1, 4_097)]
        run = {
            "id": "run-empty",
            "user_key": "alice",
            "session_id": "session-one",
            "status": "completed",
            "columns": columns,
            "pages": [],
            "row_count": 0,
            "page_count": 0,
            "truncated": False,
            "truncation_reason": None,
            "elapsed_ms": 1,
            "error_code": "",
            "message": "Query completed.",
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=5)).isoformat(),
            "cancel": mock.Mock(),
            "cursor": None,
        }
        with query_run_service._lock:
            query_run_service._runs["run-empty"] = run
        try:
            with mock.patch.object(
                query_run_service,
                "resolve_identity",
                return_value={"key": "alice"},
            ):
                page = query_run_service.page("run-empty", "session-one", 0)
                self.assertEqual(page["columns"], columns)
                self.assertEqual(page["rows"], [])
                self.assertIsNone(page["next_cursor"])
                with self.assertRaisesRegex(IndexError, "QUERY_PAGE_NOT_FOUND"):
                    query_run_service.page("run-empty", "session-one", 1)
        finally:
            with query_run_service._lock:
                query_run_service._runs.pop("run-empty", None)

    def test_query_result_page_cursor_stops_at_the_last_page(self) -> None:
        now = datetime.now(timezone.utc)
        run = {
            "id": "run-pages",
            "user_key": "alice",
            "session_id": "session-one",
            "status": "completed",
            "columns": ["Id"],
            "pages": [[[1], [2]], [[3]]],
            "row_count": 3,
            "page_count": 2,
            "truncated": False,
            "truncation_reason": None,
            "elapsed_ms": 1,
            "error_code": "",
            "message": "Query completed.",
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=5)).isoformat(),
            "cancel": mock.Mock(),
            "cursor": None,
        }
        with query_run_service._lock:
            query_run_service._runs["run-pages"] = run
        try:
            with mock.patch.object(
                query_run_service,
                "resolve_identity",
                return_value={"key": "alice"},
            ):
                first = query_run_service.page("run-pages", "session-one", 0)
                second = query_run_service.page("run-pages", "session-one", 1)
                self.assertEqual(first["rows"], [[1], [2]])
                self.assertEqual(first["next_cursor"], 1)
                self.assertEqual(second["rows"], [[3]])
                self.assertIsNone(second["next_cursor"])
                with self.assertRaisesRegex(IndexError, "QUERY_PAGE_NOT_FOUND"):
                    query_run_service.page("run-pages", "session-one", 2)
        finally:
            with query_run_service._lock:
                query_run_service._runs.pop("run-pages", None)

    def test_async_query_run_preserves_actionable_result_errors(self) -> None:
        now = datetime.now(timezone.utc)
        cases = [
            (
                "expected",
                query_runner_service.QueryResultError(
                    "QUERY_RESULT_CELL_TOO_LARGE",
                    "A result cell exceeds MAX_QUERY_CELL_BYTES.",
                ),
                "QUERY_RESULT_CELL_TOO_LARGE",
                "A result cell exceeds MAX_QUERY_CELL_BYTES.",
            ),
            (
                "unexpected",
                RuntimeError("internal detail must not be exposed"),
                "QUERY_RUN_FAILED",
                "The query run could not be completed safely.",
            ),
        ]

        for suffix, failure, error_code, message in cases:
            with self.subTest(suffix=suffix):
                run_id = f"run-{suffix}"
                run = {
                    "id": run_id,
                    "user_key": "alice",
                    "session_id": "session-one",
                    "sql": "SELECT 1",
                    "max_rows": None,
                    "params": {"server": "sql01"},
                    "database": "Sales",
                    "status": "queued",
                    "columns": [],
                    "pages": [],
                    "row_count": 0,
                    "page_count": 0,
                    "truncated": False,
                    "truncation_reason": None,
                    "elapsed_ms": 0,
                    "error_code": "",
                    "message": "Waiting to run.",
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                    "expires_at": (now + timedelta(minutes=5)).isoformat(),
                    "cancel": mock.Mock(),
                    "cursor": None,
                    "connection": None,
                }
                connection = mock.Mock()
                with query_run_service._lock:
                    query_run_service._runs[run_id] = run
                try:
                    with (
                        mock.patch.object(
                            query_run_service.connection_service,
                            "open_connection",
                            return_value=connection,
                        ),
                        mock.patch.object(
                            query_run_service.query_runner_service,
                            "run_query",
                            side_effect=failure,
                        ),
                    ):
                        query_run_service._execute(run_id, True)

                    self.assertEqual("failed", run["status"])
                    self.assertEqual(error_code, run["error_code"])
                    self.assertEqual(message, run["message"])
                    self.assertEqual("", run["sql"])
                    self.assertIsNone(run["params"])
                    connection.close.assert_called_once()
                finally:
                    with query_run_service._lock:
                        query_run_service._runs.pop(run_id, None)

    def test_schema_explorer_telemetry_uses_the_central_allow_listed_store(self) -> None:
        with mock.patch.object(
            schema_explorer_service,
            "resolve_identity",
            return_value={"key": "alice"},
        ):
            schema_explorer_service.telemetry(
                "session",
                "workspace-safe",
                [{
                    "name": "object_graph_loaded",
                    "duration_ms": 25,
                    "object_kind": "table",
                    "node_count": 3,
                    "edge_count": 2,
                    "memory_bytes": 1024,
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                }],
            )
        with closing(sqlite3.connect(self.path)) as connection:
            metrics = [
                row[0]
                for row in connection.execute(
                    "SELECT metric FROM performance_events WHERE user_key = 'alice' ORDER BY metric"
                ).fetchall()
            ]
        self.assertEqual(metrics, ["canvas_layout_ms", "heap_bytes"])

    def test_corruption_recovery_restores_verified_backup_and_quarantines_sidecars(self) -> None:
        runtime_store.update_preferences(
            "alice",
            enabled=False,
            notice_acknowledged=True,
            idle_threshold_seconds=300,
        )
        backup = maintenance.create_backup("daily")
        self.assertIsNotNone(backup)
        Path(self.path).write_bytes(b"not-a-sqlite-database")
        Path(f"{self.path}-wal").write_bytes(b"stale-wal")
        Path(f"{self.path}-shm").write_bytes(b"stale-shm")

        recovered = maintenance.recover_if_needed()

        self.assertTrue(recovered["healthy"])
        self.assertTrue(recovered["recovered"])
        self.assertTrue(Path(str(recovered["quarantine"])).exists())
        # SQLite may remove invalid sidecars while opening the corrupt file. If
        # they survive that check, recovery quarantines them; in every case no
        # stale WAL/SHM is left beside the restored database.
        self.assertFalse(Path(f"{self.path}-wal").exists())
        self.assertFalse(Path(f"{self.path}-shm").exists())
        self.assertFalse(runtime_store.get_preferences("alice")["enabled"])


if __name__ == "__main__":
    unittest.main()
