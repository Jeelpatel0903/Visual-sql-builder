from __future__ import annotations

import csv
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from config import get_settings
from database import automation_store
from models.automation import AutomationDefinitionCreate
from services.automation.export import (
    AutomationExportError,
    write_export,
)
from services.automation import manager

_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


def body() -> AutomationDefinitionCreate:
    return AutomationDefinitionCreate(
        name="Sensitive revenue export",
        query_artifact_id="workspace-1",
        query_revision=7,
        parameter_profile_id="profile-1",
        parameter_profile_revision=2,
        connection_profile_id="connection-1",
        expected_environment="test",
        output_format="csv",
        filename_template="{task}_{run_time}",
        schedule={
            "kind": "interval",
            "timezone": "Europe/London",
            "interval_minutes": 15,
            "misfire_policy": "skip",
            "concurrency_policy": "forbid_overlap",
        },
    )


class AutomationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.path = str(Path(self.directory.name) / "test.db")
        self.output = str(Path(self.directory.name) / "exports")
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "AUTOMATION_OUTPUT_DIR",
                "QUERY_AUTOMATION_ENABLED",
                "QUERY_AUTOMATION_PRODUCTION_ENABLED",
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["AUTOMATION_OUTPUT_DIR"] = self.output
        os.environ["QUERY_AUTOMATION_ENABLED"] = "true"
        os.environ["QUERY_AUTOMATION_PRODUCTION_ENABLED"] = "false"
        get_settings.cache_clear()
        automation_store.init_db()

    def tearDown(self) -> None:
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
        self.directory.cleanup()

    def create(self) -> dict:
        return automation_store.create_definition(
            "principal",
            "server",
            body().model_dump(mode="json"),
            "2026-08-01T00:00:00+00:00",
        )

    def test_definition_is_encrypted_owner_scoped_and_revision_bound(self) -> None:
        created = self.create()
        with closing(sqlite3.connect(self.path)) as connection:
            encrypted = connection.execute(
                """
                SELECT payload_encrypted FROM roadmap_automations
                WHERE id = ?
                """,
                (created["id"],),
            ).fetchone()[0]
        connection.close()
        self.assertNotIn("Sensitive revenue export", encrypted)
        self.assertNotIn("workspace-1", encrypted)
        self.assertIsNone(
            automation_store.get_definition(
                created["id"], "other-principal", "server"
            )
        )
        enabled = automation_store.set_state(
            created["id"],
            "principal",
            "server",
            1,
            "enabled",
            preflight_status="ready",
        )
        self.assertEqual(2, enabled["revision"])
        self.assertEqual("Sensitive revenue export", enabled["name"])
        with self.assertRaises(automation_store.AutomationConflict):
            automation_store.set_state(
                created["id"], "principal", "server", 1, "paused"
            )

    def test_production_policy_and_cross_principal_scope_fail_closed(
        self,
    ) -> None:
        created = self.create()
        self.assertIsNone(
            automation_store.get_definition(
                created["id"], "other-principal", "server"
            )
        )
        with mock.patch.object(
            manager,
            "_require",
            return_value=(
                {"key": "principal"},
                {"environment": "production"},
            ),
        ):
            report = manager.runtime_capabilities("session")
        self.assertFalse(report.production_enabled)
        self.assertFalse(report.run_now_available)

    def test_run_snapshot_has_no_rows_or_values_and_prevents_duplicates(self) -> None:
        created = self.create()
        first = automation_store.reserve_run(
            created,
            "principal",
            "2026-08-01T01:00:00+00:00",
            "idempotency-one",
        )
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                """
                SELECT snapshot_encrypted FROM roadmap_automation_runs
                WHERE id = ?
                """,
                (first["id"],),
            ).fetchone()
            columns = {
                item[1]
                for item in connection.execute(
                    "PRAGMA table_info(roadmap_automation_runs)"
                )
            }
        connection.close()
        self.assertNotIn("workspace-1", row[0])
        self.assertFalse(
            {"rows", "result_rows", "parameter_values", "sql"} & columns
        )
        automation_store.update_run(
            first["id"],
            "principal",
            status="succeeded",
            message="done",
            terminal=True,
        )
        with self.assertRaises(sqlite3.IntegrityError):
            automation_store.reserve_run(
                created,
                "principal",
                "2026-08-01T01:15:00+00:00",
                "idempotency-one",
            )

    def test_atomic_csv_neutralizes_formulas_and_stays_in_root(self) -> None:
        filename, size = write_export(
            task_name="../../Quarterly",
            run_id="run-1",
            filename_template="{task}_{run_time}",
            output_format="csv",
            columns=["Value"],
            rows=[["=1+1"], ["@cmd"], ["safe"]],
            max_bytes=100_000,
        )
        final = Path(self.output) / filename
        self.assertTrue(final.is_file())
        self.assertGreater(size, 0)
        self.assertEqual(Path(self.output).resolve(), final.parent.resolve())
        with final.open(encoding="utf-8", newline="") as handle:
            values = [row[0] for row in csv.reader(handle)]
        self.assertEqual(["Value", "'=1+1", "'@cmd", "safe"], values)
        self.assertEqual([], list(Path(self.output).glob("*.tmp")))

    def test_unknown_filename_variable_fails_before_finalization(self) -> None:
        with self.assertRaises(AutomationExportError):
            write_export(
                task_name="Task",
                run_id="run-1",
                filename_template="{arbitrary_path}",
                output_format="json",
                columns=[],
                rows=[],
                max_bytes=100_000,
            )
        self.assertFalse(list(Path(self.output).glob("*.json")))

    def test_queue_one_pending_occurrence_survives_restart_and_deduplicates(
        self,
    ) -> None:
        created = self.create()
        inserted = automation_store.enqueue_pending(
            created["id"],
            "principal",
            "2026-08-01T01:00:00+00:00",
            "scheduled-once",
        )
        duplicate = automation_store.enqueue_pending(
            created["id"],
            "principal",
            "2026-08-01T01:15:00+00:00",
            "scheduled-twice",
        )
        self.assertTrue(inserted)
        self.assertFalse(duplicate)
        automation_store.set_state(
            created["id"],
            "principal",
            "server",
            created["revision"],
            "enabled",
            preflight_status="ready",
        )
        # Re-initialization represents a new process and must not clear work.
        automation_store.init_db()
        pending = automation_store.list_pending()
        self.assertEqual(1, len(pending))
        self.assertEqual(
            "scheduled-once", pending[0]["_pending_idempotency_key"]
        )
        automation_store.delete_pending(created["id"], "principal")
        self.assertEqual([], automation_store.list_pending())

    def test_scheduler_disable_leaves_pending_work_undispatched(self) -> None:
        created = self.create()
        automation_store.set_state(
            created["id"],
            "principal",
            "server",
            created["revision"],
            "enabled",
            preflight_status="ready",
        )
        automation_store.enqueue_pending(
            created["id"],
            "principal",
            "2026-08-01T01:00:00+00:00",
            "disabled-scheduler-run",
        )
        os.environ["QUERY_AUTOMATION_ENABLED"] = "false"
        get_settings.cache_clear()

        with mock.patch.object(
            manager.sessions, "create"
        ) as create_session:
            manager.run_due_schedules()

        create_session.assert_not_called()
        pending = automation_store.list_pending()
        self.assertEqual(1, len(pending))
        self.assertEqual(
            "disabled-scheduler-run",
            pending[0]["_pending_idempotency_key"],
        )

    def test_retention_deletes_managed_artifact_then_clears_record(
        self,
    ) -> None:
        created = self.create()
        run = automation_store.reserve_run(
            created,
            "principal",
            "2026-08-01T01:00:00+00:00",
            "retention-run",
        )
        filename, size = write_export(
            task_name="Retention",
            run_id=run["id"],
            filename_template="{task}_{run_time}",
            output_format="csv",
            columns=["Value"],
            rows=[["safe"]],
            max_bytes=100_000,
        )
        automation_store.update_run(
            run["id"],
            "principal",
            status="succeeded",
            message="done",
            output_filename=filename,
            output_bytes=size,
            terminal=True,
        )
        expired = (
            datetime.now(timezone.utc) - timedelta(days=8)
        ).isoformat()
        connection = sqlite3.connect(self.path)
        try:
            connection.execute(
                "UPDATE roadmap_automation_runs SET finished_at = ? "
                "WHERE id = ?",
                (expired, run["id"]),
            )
            connection.commit()
        finally:
            connection.close()
        result = manager.cleanup()
        self.assertEqual(1, result["artifacts_deleted"])
        self.assertFalse((Path(self.output) / filename).exists())
        retained = automation_store.get_run(run["id"], "principal")
        self.assertIsNone(retained["output_filename"])
