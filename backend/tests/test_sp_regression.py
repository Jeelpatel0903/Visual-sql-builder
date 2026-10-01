from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from config import get_settings
from database import sp_regression_store
from services.sp_regression.assertions import ResultAssertionCollector
from services.sp_regression import exports, preflight
from services.sp_regression import service as regression_service
from scripts import run_sp_regression

_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


def suite_payload() -> dict:
    return {
        "name": "Contract suite",
        "description": "Encrypted regression suite",
        "source": {
            "kind": "draft",
            "sql": "CREATE PROCEDURE dbo.SecretProc @Token nvarchar(20) AS SELECT @Token",
            "filename": "secret.sql",
            "definition_hash": "a" * 64,
        },
        "definition_hash": "a" * 64,
        "cases": [
            {
                "id": "case-1",
                "name": "Sensitive case",
                "parameters": [{"name": "@Token", "value": "never-plaintext"}],
                "tags": [],
                "timeout_seconds": 30,
                "requested_tier": "basic",
                "assertions": [
                    {
                        "id": "assert-1",
                        "kind": "value_equals",
                        "result_set": 0,
                        "column_ordinal": 0,
                        "expected": "never-plaintext",
                        "ordered": True,
                        "required": True,
                        "columns": [],
                    }
                ],
            }
        ],
        "fail_fast": True,
        "thresholds": {},
    }


class StoredProcedureRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.path = str(Path(self.directory.name) / "regression.db")
        self.previous = {
            key: os.environ.get(key)
            for key in ("SQLITE_PATH", "ENCRYPTION_KEY")
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        get_settings.cache_clear()
        sp_regression_store.init_db()

    def tearDown(self) -> None:
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
        self.directory.cleanup()

    def test_suite_source_parameters_and_expected_values_are_encrypted(self) -> None:
        created = sp_regression_store.create_suite(
            "principal", "server", suite_payload()
        )
        with closing(sqlite3.connect(self.path)) as connection:
            values = [
                str(item[0])
                for table, column in (
                    ("sp_regression_suite_revisions", "payload_encrypted"),
                    ("sp_regression_case_values", "values_encrypted"),
                    ("sp_regression_assertions", "payload_encrypted"),
                )
                for item in connection.execute(f"SELECT {column} FROM {table}")
            ]
        connection.close()
        encrypted = "\n".join(values)
        self.assertNotIn("SecretProc", encrypted)
        self.assertNotIn("never-plaintext", encrypted)
        self.assertIsNone(
            sp_regression_store.get_suite(
                created["id"], "other-principal", "server"
            )
        )

    def test_revisions_are_immutable_and_stale_update_fails(self) -> None:
        created = sp_regression_store.create_suite(
            "principal", "server", suite_payload()
        )
        changed = suite_payload()
        changed["name"] = "Revision two"
        updated = sp_regression_store.update_suite(
            created["id"], "principal", "server", 1, changed
        )
        self.assertEqual(2, updated["revision"])
        original = sp_regression_store.get_suite(
            created["id"], "principal", "server", revision=1
        )
        self.assertEqual("Contract suite", original["name"])
        with self.assertRaises(sp_regression_store.RegressionConflict):
            sp_regression_store.update_suite(
                created["id"], "principal", "server", 1, changed
            )

    def test_assertions_are_bounded_and_never_retain_raw_rows(self) -> None:
        collector = ResultAssertionCollector(
            "suite-1",
            [
                {
                    "id": "count",
                    "kind": "row_count",
                    "result_set": 0,
                    "expected": 2,
                    "required": True,
                },
                {
                    "id": "equal",
                    "kind": "value_equals",
                    "result_set": 0,
                    "column_ordinal": 0,
                    "expected": "secret",
                    "required": True,
                },
            ],
            value_assertions_allowed=True,
        )
        collector.observe(
            {
                "kind": "result_set_started",
                "result_set": 0,
                "columns": [
                    {
                        "ordinal": 0,
                        "name": "Token",
                        "type": "str",
                        "nullable": False,
                    }
                ],
            }
        )
        collector.observe(
            {"kind": "rows", "result_set": 0, "rows": [("secret",), ("secret",)]}
        )
        collector.observe(
            {"kind": "result_set_completed", "result_set": 0, "row_count": 2}
        )
        collector.observe(
            {"kind": "execution_completed", "result_set_count": 1, "message_count": 0}
        )
        result = collector.finalize()
        self.assertTrue(all(item["status"] == "passed" for item in result["assertions"]))
        self.assertFalse(result["raw_rows_retained"])
        self.assertNotIn("secret", str(result))

    def test_public_run_and_exports_contain_no_values(self) -> None:
        suite = sp_regression_store.create_suite(
            "principal", "server", suite_payload()
        )
        run = sp_regression_store.create_run(
            suite_id=suite["id"],
            suite_revision=1,
            principal_key="principal",
            snapshot={
                "suite": {**suite_payload(), "id": suite["id"], "revision": 1},
                "definition_hash": "a" * 64,
                "server": "server",
                "database": "test",
                "environment": "test",
            },
            case_count=1,
        )
        public = sp_regression_store.get_run(run["id"], "principal", detail=True)
        encoded = str(public)
        self.assertNotIn("never-plaintext", encoded)
        self.assertNotIn("CREATE PROCEDURE", encoded)
        exported = exports.export_json(public).decode("utf-8")
        self.assertNotIn("never-plaintext", exported)
        self.assertIn('"values_included": false', exported)

    def test_headless_runner_accepts_only_suite_identity_and_writes_report(
        self,
    ) -> None:
        report = Path(self.directory.name) / "junit.xml"
        responses = [
            {
                "safe_to_run": True,
                "preflight_id": "preflight",
                "confirmation_phrase": "RUN opaque",
            },
            {"token": "single-use-token"},
            {
                "id": "run-1",
                "status": "passed",
                "assertion_failures": 0,
                "rollback_verified": True,
            },
            b"<testsuite />",
        ]
        with mock.patch.object(
            run_sp_regression, "_request", side_effect=responses
        ) as request:
            code, run = run_sp_regression.execute(
                "https://ci.example/",
                "opaque-session",
                "suite-opaque-id",
                timeout_seconds=30,
                report=report,
                report_format="junit",
            )
        self.assertEqual(0, code)
        self.assertEqual("passed", run["status"])
        self.assertEqual(b"<testsuite />", report.read_bytes())
        all_arguments = str(request.call_args_list)
        self.assertNotIn("connection_string", all_arguments)
        self.assertNotIn("\"sql\"", all_arguments)

    def test_headless_runner_fails_closed_on_preflight_and_requires_notice(
        self,
    ) -> None:
        with mock.patch.object(
            run_sp_regression,
            "_request",
            return_value={"safe_to_run": False},
        ) as request:
            with self.assertRaises(run_sp_regression.HeadlessError):
                run_sp_regression.execute(
                    "https://ci.example/",
                    "opaque-session",
                    "suite-id",
                    timeout_seconds=30,
                    report=None,
                    report_format="json",
                )
        self.assertEqual(1, request.call_count)
        self.assertEqual(2, run_sp_regression.main(["suite-id"]))

    def test_production_preflight_is_blocked_before_any_run(self) -> None:
        stored = sp_regression_store.create_suite(
            "principal", "server", suite_payload()
        )
        suite = regression_service._detail(stored)
        with (
            mock.patch.object(
                regression_service,
                "require",
                return_value=(
                    {"key": "principal"},
                    {
                        "server": "server",
                        "database": "prod",
                        "params": {"opaque": True},
                    },
                    {"environment": "production"},
                ),
            ),
            mock.patch.object(
                regression_service, "get_suite", return_value=suite
            ),
            mock.patch.object(
                preflight.profiler_preflight,
                "preflight",
                side_effect=RuntimeError("blocked"),
            ),
        ):
            result = preflight.run("session", suite.id)
        self.assertFalse(result.safe_to_run)
        self.assertIn(
            "PRODUCTION_EXECUTION_PROHIBITED",
            {item["code"] for item in result.diagnostics},
        )

    def test_restart_marks_queued_run_interrupted_without_rerun(self) -> None:
        suite = sp_regression_store.create_suite(
            "principal", "server", suite_payload()
        )
        run = sp_regression_store.create_run(
            suite_id=suite["id"],
            suite_revision=1,
            principal_key="principal",
            snapshot={
                "suite": {**suite_payload(), "id": suite["id"], "revision": 1},
                "definition_hash": "a" * 64,
            },
            case_count=1,
        )
        self.assertEqual(1, sp_regression_store.recover_interrupted())
        recovered = sp_regression_store.get_run(
            run["id"], "principal", detail=True
        )
        self.assertEqual("interrupted", recovered["status"])
        self.assertEqual("REGRESSION_INTERRUPTED", recovered["error_code"])
