"""Encrypted personal snippet coverage for Daily Workspace V3."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

from config import get_settings
from database import sqlite_store, workspace_store
from models.snippets import (
    SnippetCreate,
    SnippetImport,
    SnippetPayload,
    SnippetPlaceholder,
    SnippetUpdate,
)
from services import feature_access_service, snippet_service
from services.workspace_service import WorkspaceError


_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


class WorkspaceSnippetTests(unittest.TestCase):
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
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["DAILY_WORKSPACE_V3_ENABLED"] = "true"
        get_settings.cache_clear()
        sqlite_store.init_db()
        workspace_store.init_db()
        self.session = {
            "server": "sql01.example.test",
            "database": "Sales",
            "context_generation": 3,
            "user": "alice",
        }
        with mock.patch.object(
            feature_access_service.sessions, "get", return_value=self.session
        ):
            identity = feature_access_service.resolve_identity("session")
        self.principal_key = identity["key"]
        sqlite_store.replace_feature_preferences(
            self.principal_key, {"daily_workspace_v3": True}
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

    def session_scope(self):
        return mock.patch.object(
            snippet_service.sessions, "get", return_value=self.session
        )

    @staticmethod
    def body(name: str = "By account") -> SnippetCreate:
        return SnippetCreate(
            name=name,
            description="Filter safely",
            payload=SnippetPayload(
                source="WHERE AccountId = ${AccountId}$0",
                placeholders=[
                    SnippetPlaceholder(
                        name="AccountId", order=1, default="@AccountId"
                    )
                ],
            ),
        )

    def test_snippet_payload_is_encrypted_and_summary_is_metadata_only(self) -> None:
        with self.session_scope():
            created = snippet_service.create_snippet(
                "session", self.body(), "snippet-create-0001"
            )
            summaries = snippet_service.list_snippets("session", "account")
            fetched = snippet_service.get_snippet(
                "session", str(created["id"])
            )
        self.assertEqual(1, len(summaries))
        self.assertNotIn("payload", summaries[0])
        self.assertEqual(
            "WHERE AccountId = ${AccountId}$0",
            fetched["payload"]["source"],
        )
        with closing(sqlite3.connect(self.path)) as connection:
            encrypted = connection.execute(
                "SELECT payload_encrypted FROM roadmap_snippets WHERE id = ?",
                (created["id"],),
            ).fetchone()[0]
        self.assertNotIn("AccountId", encrypted)

    def test_revision_conflict_and_idempotency_fail_closed(self) -> None:
        with self.session_scope():
            created = snippet_service.create_snippet(
                "session", self.body(), "snippet-create-0002"
            )
            replay = snippet_service.create_snippet(
                "session", self.body(), "snippet-create-0002"
            )
            updated = snippet_service.update_snippet(
                "session",
                str(created["id"]),
                SnippetUpdate(
                    **self.body().model_dump(),
                    expected_revision=1,
                ),
                "snippet-update-0001",
            )
            with self.assertRaises(WorkspaceError) as raised:
                snippet_service.update_snippet(
                    "session",
                    str(created["id"]),
                    SnippetUpdate(
                        **self.body("Stale name").model_dump(),
                        expected_revision=1,
                    ),
                    "snippet-update-0002",
                )
        self.assertEqual(created["id"], replay["id"])
        self.assertEqual(2, updated["revision"])
        self.assertEqual("STALE_ARTIFACT_REVISION", raised.exception.code)

    def test_import_renames_conflicts_and_export_round_trips(self) -> None:
        with self.session_scope():
            snippet_service.create_snippet(
                "session", self.body(), "snippet-create-0003"
            )
            imported = snippet_service.import_snippets(
                "session",
                SnippetImport(snippets=[self.body()]),
                "snippet-import-0001",
            )
            exported = snippet_service.export_snippets("session")
        self.assertEqual("By account (2)", imported.created[0].name)
        self.assertEqual(2, len(exported.snippets))


if __name__ == "__main__":
    unittest.main()
