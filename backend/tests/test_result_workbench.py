"""Phase 1 contracts for Result Workbench descriptors."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from config import get_settings
from database import sqlite_store, workspace_store
from models.app_center import QueryRunCreate
from models.results import ResultDescriptor
from routers import query, results
from services import (
    feature_access_service,
    query_run_service,
    result_export_service,
    result_service,
)


_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


class ResultWorkbenchTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "RESULT_WORKBENCH_ENABLED",
                "RESULT_EXPORT_DIR",
                "RESULT_EXPORT_MAX_ROWS",
                "RESULT_EXPORT_MAX_BYTES",
            )
        }
        self.export_directory = tempfile.TemporaryDirectory()
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["RESULT_WORKBENCH_ENABLED"] = "true"
        os.environ["RESULT_EXPORT_DIR"] = self.export_directory.name
        os.environ["RESULT_EXPORT_MAX_ROWS"] = "100000"
        os.environ["RESULT_EXPORT_MAX_BYTES"] = "52428800"
        get_settings.cache_clear()
        sqlite_store.init_db()
        workspace_store.init_db()
        self.session = {
            "server": "sql01.example.test",
            "database": "Sales",
            "environment": "production",
            "context_generation": 4,
            "user": "alice",
        }
        with self.session_scope():
            self.identity = feature_access_service.resolve_identity("session")
        sqlite_store.replace_feature_preferences(
            self.identity["key"], {"result_workbench": True}
        )
        self.run_ids: list[str] = []

    def tearDown(self) -> None:
        with result_export_service._lock:
            result_export_service._jobs.clear()
        with query_run_service._lock:
            for run_id in self.run_ids:
                query_run_service._runs.pop(run_id, None)
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
        self.export_directory.cleanup()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(self.path + suffix)
            except (FileNotFoundError, PermissionError):
                pass

    def session_scope(self):
        return mock.patch.object(
            feature_access_service.sessions, "get", return_value=self.session
        )

    def add_run(
        self,
        *,
        truncated: bool = False,
        truncation_reason: str | None = None,
    ) -> str:
        run_id = f"run-{len(self.run_ids) + 1}"
        now = datetime.now(timezone.utc)
        sql = "SELECT Payload AS value, Hash AS value FROM dbo.Events"
        binding = {
            "installation_id": "install",
            "principal_key": self.identity["key"],
            "server_key": "server-key",
            "database_key": "database-key",
            "server_name": "sql01.example.test",
            "database_name": "Sales",
            "permission_fingerprint": None,
            "catalog_stamp": None,
            "environment": "production",
        }
        run = {
            "id": run_id,
            "user_key": self.identity["key"],
            "session_id": "session",
            "status": "completed",
            "columns": ["value", "value"],
            "pages": [[["", "00ff"], [None, "abcd"]]],
            "row_count": 2,
            "page_count": 1,
            "truncated": truncated,
            "truncation_reason": truncation_reason,
            "elapsed_ms": 12.5,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=5)).isoformat(),
            "descriptor_context": {
                "workspace_id": "workspace-browser-1",
                "workspace_revision": 3,
                "source_hash": hashlib.sha256(sql.encode()).hexdigest(),
                "binding": binding,
                "context_generation": 4,
                "output_columns": [
                    {
                        "ordinal": 1,
                        "name": "value",
                        "data_type": "nvarchar(100)",
                        "is_nullable": True,
                    },
                    {
                        "ordinal": 2,
                        "name": "value",
                        "data_type": "varbinary(32)",
                        "is_nullable": False,
                    },
                ],
                "stale_reason": None,
            },
            "sql": "",
            "params": None,
            "cancel": threading.Event(),
            "cursor": None,
            "connection": None,
        }
        with query_run_service._lock:
            query_run_service._runs[run_id] = run
        self.run_ids.append(run_id)
        return run_id

    def test_descriptor_preserves_duplicate_names_by_stable_ordinal(self) -> None:
        run_id = self.add_run()
        with self.session_scope():
            payload = query_run_service.descriptor(run_id, "session")
        descriptor = ResultDescriptor.model_validate(payload)

        self.assertEqual(["value", "value"], [item.name for item in descriptor.columns])
        self.assertEqual([0, 1], [item.ordinal for item in descriptor.columns])
        self.assertEqual(
            ["column-000000", "column-000001"],
            [item.id for item in descriptor.columns],
        )
        self.assertEqual("database_verified", descriptor.columns[0].metadata_status)
        self.assertEqual("hex_string", descriptor.columns[1].value_encoding)
        self.assertEqual("observed_exact", descriptor.coverage.evidence_status)
        self.assertTrue(descriptor.coverage.total_known)
        self.assertEqual(2, descriptor.coverage.total_rows)

        serialized = descriptor.model_dump(mode="json")
        self.assertNotIn("rows", serialized)
        self.assertNotIn("sql", serialized)
        self.assertNotIn("params", serialized)

    def test_truncated_coverage_never_claims_a_total(self) -> None:
        run_id = self.add_run(truncated=True, truncation_reason="row_limit")
        with self.session_scope():
            descriptor = query_run_service.descriptor(run_id, "session")

        self.assertEqual("truncated", descriptor["coverage"]["status"])
        self.assertEqual("unresolved", descriptor["coverage"]["evidence_status"])
        self.assertFalse(descriptor["coverage"]["total_known"])
        self.assertIsNone(descriptor["coverage"]["total_rows"])
        self.assertEqual("row_limit", descriptor["coverage"]["truncation_reason"])
        self.assertTrue(descriptor["coverage"]["limitations"])

    def test_descriptor_access_is_exact_session_scoped(self) -> None:
        run_id = self.add_run()
        with self.session_scope():
            self.assertIsNone(query_run_service.descriptor(run_id, "other-session"))
            with self.assertRaises(result_service.ResultError) as raised:
                result_service.get_descriptor("other-session", run_id)
        self.assertEqual("RESULT_NOT_FOUND", raised.exception.code)

    def test_disabled_deployment_does_not_expose_descriptors_or_preference(self) -> None:
        run_id = self.add_run()
        os.environ["RESULT_WORKBENCH_ENABLED"] = "false"
        get_settings.cache_clear()
        with self.session_scope():
            preferences = feature_access_service.get_preferences("session")
            with self.assertRaises(PermissionError):
                query_run_service.descriptor(run_id, "session")
        self.assertNotIn(
            "result_workbench",
            {item["key"] for item in preferences["features"]},
        )

    def test_query_run_creation_attaches_only_server_verified_context(self) -> None:
        validation = SimpleNamespace(
            status="verified",
            source_hash="a" * 64,
            diagnostics=[],
            output_columns=[
                SimpleNamespace(
                    model_dump=lambda **_: {
                        "ordinal": 1,
                        "name": "value",
                        "data_type": "int",
                        "is_nullable": False,
                    }
                )
            ],
        )
        captured: dict = {}
        with (
            mock.patch.object(query, "_require_query_builder"),
            mock.patch.object(query.query_document_service, "assert_safe_read_only"),
            mock.patch.object(
                query.feature_access_service, "is_enabled", return_value=True
            ),
            mock.patch.object(
                query.query_document_service, "validate", return_value=validation
            ),
            mock.patch.object(
                query.scope_binding_service,
                "resolve_scope",
                return_value=(self.session, {"principal_key": self.identity["key"]}),
            ),
            mock.patch.object(
                query.query_run_service,
                "create",
                side_effect=lambda **kwargs: captured.update(kwargs) or {"id": "run"},
            ),
        ):
            response = query.create_query_run(
                QueryRunCreate(sql="SELECT 1"),
                "session",
                "workspace-browser-1",
                2,
            )

        self.assertEqual({"id": "run"}, response)
        context = captured["descriptor_context"]
        self.assertEqual("a" * 64, context["source_hash"])
        self.assertEqual(4, context["context_generation"])
        self.assertEqual("workspace-browser-1", context["workspace_id"])
        self.assertEqual(2, context["workspace_revision"])
        self.assertNotIn("sql", context)

    def test_descriptor_route_is_registered_without_row_page_aliases(self) -> None:
        paths = {route.path for route in results.router.routes}
        self.assertEqual(
            {
                "/api/results/{run_id}/descriptor",
                "/api/results/{run_id}/exports",
                "/api/results/exports/{export_id}",
                "/api/results/exports/{export_id}/download",
            },
            paths,
        )

    def _export_job(
        self,
        job_id: str,
        *,
        format: str,
        max_rows: int = 100,
        cancelled: bool = False,
    ) -> dict:
        now = datetime.now(timezone.utc)
        event = threading.Event()
        if cancelled:
            event.set()
        return {
            "id": job_id,
            "run_id": "run-1",
            "session_id": "session",
            "status": "queued",
            "format": format,
            "max_rows": max_rows,
            "progress": 0,
            "row_count": 0,
            "bytes_written": 0,
            "message": "",
            "error_code": "",
            "created_at": now.isoformat(),
            "completed_at": None,
            "expires_at": (now + timedelta(minutes=15)).isoformat(),
            "download_available": False,
            "cancel": event,
            "cursor": None,
            "path": None,
        }

    def _run_export(self, job: dict, rows: list[tuple]) -> dict:
        class Cursor:
            description = [("value",), ("value",)]

            def __init__(self):
                self.remaining = list(rows)
                self.timeout = 0

            def execute(self, _sql):
                return self

            def fetchmany(self, size):
                batch = self.remaining[:size]
                self.remaining = self.remaining[size:]
                return batch

            def close(self):
                return None

        cursor = Cursor()
        connection = SimpleNamespace(
            cursor=lambda: cursor,
            rollback=lambda: None,
            close=lambda: None,
        )
        with result_export_service._lock:
            result_export_service._jobs[job["id"]] = job
        with (
            mock.patch.object(
                result_export_service,
                "_owned_descriptor",
                return_value={"source_hash": "a" * 64},
            ),
            mock.patch.object(
                result_export_service,
                "_validated_source",
                return_value=("SELECT value, value FROM dbo.Events", "client_nolock"),
            ),
            mock.patch.object(
                result_export_service.connection_service.sessions,
                "get",
                return_value={"params": {}, "database": "Sales"},
            ),
            mock.patch.object(
                result_export_service.connection_service,
                "open_connection",
                return_value=connection,
            ),
        ):
            result_export_service._execute(job["id"])
        return job

    def test_full_export_is_atomic_and_preserves_duplicate_json_columns(self) -> None:
        job = self._run_export(
            self._export_job("export-json", format="json"),
            [("=formula", 1), (None, 2)],
        )

        self.assertEqual("succeeded", job["status"])
        self.assertTrue(job["download_available"])
        self.assertEqual(2, job["row_count"])
        payload = json.loads(job["path"].read_text(encoding="utf-8"))
        self.assertEqual(["value", "value"], payload["columns"])
        self.assertEqual([["=formula", 1], [None, 2]], payload["rows"])
        self.assertFalse(
            any(name.endswith(".tmp") for name in os.listdir(self.export_directory.name))
        )

    def test_csv_neutralizes_spreadsheet_formulas(self) -> None:
        job = self._run_export(
            self._export_job("export-csv", format="csv"),
            [("=formula", "+command")],
        )

        content = job["path"].read_text(encoding="utf-8")
        self.assertIn("'=formula", content)
        self.assertIn("'+command", content)

    def test_cancel_and_row_limit_leave_no_partial_or_final_file(self) -> None:
        cancelled = self._run_export(
            self._export_job(
                "export-cancelled", format="csv", cancelled=True
            ),
            [("one", 1)],
        )
        limited = self._run_export(
            self._export_job("export-limited", format="json", max_rows=1),
            [("one", 1), ("two", 2)],
        )

        self.assertEqual("cancelled", cancelled["status"])
        self.assertEqual("failed", limited["status"])
        self.assertEqual("RESULT_EXPORT_ROW_LIMIT", limited["error_code"])
        self.assertEqual([], os.listdir(self.export_directory.name))


if __name__ == "__main__":
    unittest.main()
