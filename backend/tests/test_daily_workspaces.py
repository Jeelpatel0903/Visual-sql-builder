"""Phase 1 safety and persistence coverage for Daily Workspace V3."""
from __future__ import annotations

import os
import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

from pydantic import ValidationError

from config import get_settings
from database import sqlite_store, workspace_store
from models.workspace import (
    WorkspaceCheckpoint,
    WorkspaceCreate,
    WorkspaceEditorPayload,
    WorkspacePayloadV1,
    WorkspaceRebindRequest,
    WorkspaceRestore,
    WorkspaceUpdate,
)
from models.schemas import QueryDocumentValidateResponse
from services import feature_access_service, workspace_service


_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


class DailyWorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "DAILY_WORKSPACE_V3_ENABLED",
                "WORKSPACE_CHECKPOINT_RETENTION",
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["DAILY_WORKSPACE_V3_ENABLED"] = "true"
        os.environ["WORKSPACE_CHECKPOINT_RETENTION"] = "2"
        get_settings.cache_clear()
        sqlite_store.init_db()
        workspace_store.init_db()
        self.session = {
            "server": "sql01.example.test",
            "database": "Sales",
            "environment": "production",
            "context_generation": 7,
            "user": "alice",
        }
        with mock.patch.object(
            feature_access_service.sessions, "get", return_value=self.session
        ):
            identity = feature_access_service.resolve_identity("session")
        sqlite_store.replace_feature_preferences(
            identity["key"], {"daily_workspace_v3": True}
        )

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

    @staticmethod
    def payload(sql: str = "SELECT SecretAmount FROM dbo.Revenue;") -> WorkspacePayloadV1:
        return WorkspacePayloadV1(
            sql=sql,
            consistency_mode="exact",
            editor=WorkspaceEditorPayload(anchor=len(sql), head=len(sql)),
        )

    @staticmethod
    def source_hash(sql: str) -> str:
        return hashlib.sha256(sql.encode("utf-8")).hexdigest()

    def service_session(self):
        return mock.patch.object(
            workspace_service.sessions, "get", return_value=self.session
        )

    def create(self, *, key: str = "create-key-0001") -> dict:
        sql = "SELECT SecretAmount FROM dbo.Revenue;"
        with self.service_session():
            return workspace_service.create_workspace(
                "session",
                WorkspaceCreate(
                    name="Revenue",
                    context_generation=7,
                    source_hash=self.source_hash(sql),
                    payload=self.payload(sql),
                ),
                key,
            )

    def test_migrations_are_checksummed_and_restart_safe(self) -> None:
        workspace_store.init_db()
        with closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute(
                """
                SELECT name, checksum, app_version
                FROM roadmap_schema_migrations
                ORDER BY name
                """
            ).fetchall()
        self.assertEqual(
            [
                "roadmap_001_core_identity_jobs",
                "roadmap_002_workspaces_revisions",
                "roadmap_002a_workspace_snippets",
                "roadmap_003_parameters_history",
                "roadmap_004_evidence_performance",
                "roadmap_005_automations",
                "roadmap_006_navigation_index",
                "roadmap_007_team_library",
                "roadmap_008_visual_sql_extensions",
                "roadmap_009_sp_regression",
            ],
            [row[0] for row in rows],
        )
        self.assertTrue(all(len(row[1]) == 64 for row in rows))
        self.assertTrue(all(row[2] == "1.0.0" for row in rows))
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute(
                """
                UPDATE roadmap_schema_migrations
                SET checksum = ?
                WHERE name = 'roadmap_002_workspaces_revisions'
                """,
                ("0" * 64,),
            )
            connection.commit()
        with self.assertRaises(workspace_store.MigrationChecksumMismatch):
            workspace_store.init_db()

    def test_workspace_api_contract_is_registered(self) -> None:
        from main import app

        paths = app.openapi()["paths"]
        self.assertIn("/api/workspaces", paths)
        self.assertIn("/api/workspaces/{workspace_id}/checkpoint", paths)
        self.assertIn("/api/workspaces/{workspace_id}/revisions", paths)
        self.assertIn(
            "/api/workspaces/{workspace_id}/revisions/{revision}", paths
        )
        self.assertIn("/api/workspaces/{workspace_id}/restore", paths)
        self.assertIn("/api/workspaces/{workspace_id}/rebind/preview", paths)
        self.assertIn("/api/workspaces/{workspace_id}/rebind", paths)
        self.assertIn("/api/workspaces/snippets", paths)
        self.assertIn(workspace_service.WorkspaceError, app.exception_handlers)

    def test_payload_is_encrypted_scoped_and_idempotent(self) -> None:
        created = self.create()
        replay = self.create()
        self.assertEqual(created["id"], replay["id"])
        self.assertEqual(1, created["revision"])
        self.assertEqual("production", created["binding"]["environment"])

        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                """
                SELECT payload_encrypted
                FROM roadmap_workspace_revisions
                WHERE workspace_id = ?
                """,
                (created["id"],),
            ).fetchone()
        self.assertIsNotNone(row)
        assert row is not None
        self.assertNotIn("SecretAmount", row[0])
        self.assertIsNone(
            workspace_store.get_workspace(
                created["id"],
                "another-principal",
                created["binding"]["server_key"],
            )
        )
        self.assertIsNone(
            workspace_store.get_workspace(
                created["id"],
                created["binding"]["principal_key"],
                "another-server",
            )
        )

        with self.service_session():
            with self.assertRaises(workspace_service.WorkspaceError) as raised:
                workspace_service.create_workspace(
                    "session",
                    WorkspaceCreate(
                        name="Different",
                        context_generation=7,
                        source_hash=self.source_hash("SELECT 2;"),
                        payload=self.payload("SELECT 2;"),
                    ),
                    "create-key-0001",
                )
        self.assertEqual("IDEMPOTENCY_KEY_REUSED", raised.exception.code)

    def test_conflicts_never_overwrite_and_checkpoint_retention_protects_saves(
        self,
    ) -> None:
        created = self.create()
        current = created
        for index in range(4):
            sql = f"SELECT {index};"
            body = WorkspaceCheckpoint(
                expected_revision=current["revision"],
                context_generation=7,
                source_hash=self.source_hash(sql),
                payload=self.payload(sql),
            )
            idempotency_key = f"checkpoint-{index:04d}"
            with self.service_session():
                current = workspace_service.checkpoint_workspace(
                    "session",
                    created["id"],
                    body,
                    idempotency_key,
                )
                if index == 0:
                    replay = workspace_service.checkpoint_workspace(
                        "session",
                        created["id"],
                        body,
                        idempotency_key,
                    )
                    self.assertEqual(current["revision"], replay["revision"])
        self.assertEqual("recoverable", current["state"])

        with self.service_session():
            revisions = workspace_service.list_revisions(
                "session", created["id"]
            )
        self.assertEqual(1, sum(item["reason"] == "explicit_save" for item in revisions))
        self.assertEqual(2, sum(item["reason"] == "autosave" for item in revisions))

        with self.service_session():
            with self.assertRaises(workspace_service.WorkspaceError) as raised:
                workspace_service.update_workspace(
                    "session",
                    created["id"],
                    WorkspaceUpdate(
                        expected_revision=1,
                        context_generation=7,
                        name="Stale",
                        source_hash=self.source_hash("SELECT stale;"),
                        payload=self.payload("SELECT stale;"),
                    ),
                    "stale-update-01",
                )
        self.assertEqual("STALE_ARTIFACT_REVISION", raised.exception.code)
        with self.service_session():
            fetched = workspace_service.get_workspace("session", created["id"])
        self.assertEqual("SELECT 3;", fetched["payload"]["sql"])

    def test_acknowledged_checkpoint_survives_store_restart(self) -> None:
        created = self.create()
        sql = "SELECT 42 AS RestartSafe;"
        with self.service_session():
            acknowledged = workspace_service.checkpoint_workspace(
                "session",
                created["id"],
                WorkspaceCheckpoint(
                    expected_revision=created["revision"],
                    context_generation=7,
                    source_hash=self.source_hash(sql),
                    payload=self.payload(sql),
                ),
                "restart-safe-checkpoint",
            )

        workspace_store.init_db()

        with self.service_session():
            recovered = workspace_service.get_workspace(
                "session", created["id"]
            )
        self.assertEqual(acknowledged["revision"], recovered["revision"])
        self.assertEqual(sql, recovered["payload"]["sql"])

    def test_restore_creates_a_new_recoverable_revision_without_execution(
        self,
    ) -> None:
        created = self.create()
        with self.service_session():
            saved = workspace_service.update_workspace(
                "session",
                created["id"],
                WorkspaceUpdate(
                    expected_revision=1,
                    context_generation=7,
                    name="Revenue",
                    source_hash=self.source_hash("SELECT 2;"),
                    payload=self.payload("SELECT 2;"),
                ),
                "explicit-save-02",
            )
            restored = workspace_service.restore_workspace(
                "session",
                created["id"],
                WorkspaceRestore(
                    expected_revision=saved["revision"],
                    context_generation=7,
                    revision=1,
                ),
                "restore-key-001",
            )
        self.assertEqual(3, restored["revision"])
        self.assertEqual("recoverable", restored["state"])
        self.assertEqual(
            "SELECT SecretAmount FROM dbo.Revenue;",
            restored["payload"]["sql"],
        )

    def test_encrypted_context_tampering_fails_closed(self) -> None:
        created = self.create()
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute(
                """
                UPDATE roadmap_workspaces
                SET database_key = ?
                WHERE id = ?
                """,
                ("tampered-database-key", created["id"]),
            )
            connection.commit()
        with self.service_session():
            with self.assertRaises(workspace_service.WorkspaceError) as raised:
                workspace_service.get_workspace("session", created["id"])
        self.assertEqual("WORKSPACE_PAYLOAD_CORRUPT", raised.exception.code)

    def test_flag_off_blocks_every_workspace_operation(self) -> None:
        os.environ["DAILY_WORKSPACE_V3_ENABLED"] = "false"
        get_settings.cache_clear()
        with self.service_session():
            exposed = feature_access_service.get_preferences("session")
            with self.assertRaises(workspace_service.WorkspaceError) as raised:
                workspace_service.list_workspaces("session")
        self.assertNotIn(
            "daily_workspace_v3",
            {item["key"] for item in exposed["features"]},
        )
        self.assertEqual(403, raised.exception.status)
        self.assertEqual("DAILY_WORKSPACE_V3_DISABLED", raised.exception.code)

    def test_saved_queries_remain_usable_with_workspace_flag_on_or_off(
        self,
    ) -> None:
        created = sqlite_store.create_saved_query(
            "legacy-workspace",
            "Sales",
            {
                "name": "Existing query",
                "sql": "SELECT 1;",
                "consistency_mode": "exact",
                "layout": {},
            },
        )
        os.environ["DAILY_WORKSPACE_V3_ENABLED"] = "false"
        get_settings.cache_clear()
        fetched = sqlite_store.get_saved_query(
            "legacy-workspace", "Sales", created["id"]
        )
        self.assertEqual("SELECT 1;", fetched["sql"])
        updated = sqlite_store.update_saved_query(
            "legacy-workspace",
            "Sales",
            created["id"],
            {
                "expected_revision": 1,
                "name": "Existing query",
                "sql": "SELECT 2;",
                "consistency_mode": "exact",
                "layout": {},
            },
        )
        self.assertEqual(2, updated["revision"])

        os.environ["DAILY_WORKSPACE_V3_ENABLED"] = "true"
        get_settings.cache_clear()
        reopened = sqlite_store.get_saved_query(
            "legacy-workspace", "Sales", created["id"]
        )
        self.assertEqual("SELECT 2;", reopened["sql"])

    def test_public_models_reject_control_names_and_invalid_editor_offsets(
        self,
    ) -> None:
        with self.assertRaises(ValidationError):
            WorkspaceCreate(
                name="Unsafe\nName",
                context_generation=7,
                source_hash=self.source_hash(
                    "SELECT SecretAmount FROM dbo.Revenue;"
                ),
                payload=self.payload(),
            )
        with self.assertRaises(ValidationError):
            WorkspacePayloadV1(
                sql="SELECT 1;",
                editor=WorkspaceEditorPayload(anchor=99, head=0),
            )
        with self.service_session():
            with self.assertRaises(workspace_service.WorkspaceError) as raised:
                workspace_service.create_workspace(
                    "session",
                    WorkspaceCreate(
                        name="Stale source",
                        context_generation=7,
                        source_hash=self.source_hash("SELECT old;"),
                        payload=self.payload("SELECT current;"),
                    ),
                    "source-mismatch-1",
                )
        self.assertEqual(
            "WORKSPACE_SOURCE_HASH_MISMATCH", raised.exception.code
        )

    def test_current_context_generation_is_rechecked_on_every_write(self) -> None:
        created = self.create()
        self.session["context_generation"] = 8
        sql = "SELECT 2;"
        with self.service_session():
            with self.assertRaises(workspace_service.WorkspaceError) as raised:
                workspace_service.checkpoint_workspace(
                    "session",
                    created["id"],
                    WorkspaceCheckpoint(
                        expected_revision=created["revision"],
                        context_generation=7,
                        source_hash=self.source_hash(sql),
                        payload=self.payload(sql),
                    ),
                    "stale-context-checkpoint",
                )
        self.assertEqual("STALE_WORKSPACE_CONTEXT", raised.exception.code)

    def test_rebind_previews_and_creates_a_non_running_target_copy(self) -> None:
        created = self.create()
        self.session["database"] = "Analytics"
        self.session["context_generation"] = 8
        validation = {
            "analyzer_version": "scriptdom-test",
            "success": True,
            "source_hash": created["source_hash"],
            "document": None,
            "diagnostics": [],
            "status": "verified",
            "server_validated": True,
            "server_major_version": 16,
            "compatibility_level": 160,
            "output_columns": [],
        }
        body = WorkspaceRebindRequest(
            expected_revision=created["revision"],
            context_generation=8,
        )
        with (
            self.service_session(),
            mock.patch.object(
                workspace_service.query_document_service,
                "validate",
                return_value=QueryDocumentValidateResponse.model_validate(
                    validation
                ),
            ) as validate,
        ):
            preview = workspace_service.preview_rebind(
                "session", created["id"], body
            )
            rebound = workspace_service.rebind_workspace(
                "session",
                created["id"],
                body,
                "rebind-idempotency-001",
            )
        self.assertEqual("ready", preview.status)
        self.assertEqual("Analytics", preview.target_binding.database_name)
        self.assertEqual("recoverable", rebound.workspace.state)
        self.assertEqual(
            "SELECT SecretAmount FROM dbo.Revenue;",
            rebound.workspace.payload.sql,
        )
        self.assertEqual({}, rebound.workspace.payload.canvas.state)
        validate.assert_called()


if __name__ == "__main__":
    unittest.main()
