from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

from config import get_settings
from database import query_history_store
from models.query_history import QueryHistoryDiffRequest
from routers import query_history
from services import query_history_service

_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


class QueryHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in ("SQLITE_PATH", "ENCRYPTION_KEY", "QUERY_HISTORY_V2_ENABLED")
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["QUERY_HISTORY_V2_ENABLED"] = "true"
        get_settings.cache_clear()
        query_history_store.init_db()
        self.binding = {
            "installation_id": "installation",
            "principal_key": "principal",
            "server_key": "server",
            "database_key": "database",
            "server_name": "sql01.example.test",
            "database_name": "Sales",
            "environment": "test",
            "permission_fingerprint": "permission",
            "catalog_stamp": "catalog",
        }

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

    def create(self, sql: str = "SELECT SecretColumn FROM dbo.SecretTable;") -> str:
        source_hash = hashlib.sha256(sql.encode()).hexdigest()
        return query_history_store.create(
            principal_key="principal",
            binding=self.binding,
            status="running",
            sql=sql,
            source_hash=source_hash,
            shape_hash="b" * 64,
            consistency_mode="exact",
            workspace_id=None,
            workspace_revision=None,
            parameter_profile_id=None,
        )

    def test_exact_source_is_encrypted_and_rows_have_no_storage_column(self) -> None:
        entry_id = self.create()
        query_history_store.finish(
            entry_id,
            "principal",
            status="succeeded",
            row_count=42,
            truncated=False,
            truncation_reason=None,
            duration_ms=12.5,
            error_code="",
        )
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT sql_encrypted FROM roadmap_query_history WHERE id = ?",
                (entry_id,),
            ).fetchone()
            columns = {
                item[1]
                for item in connection.execute(
                    "PRAGMA table_info(roadmap_query_history)"
                ).fetchall()
            }
        self.assertNotIn("SecretColumn", row[0])
        self.assertFalse({"rows", "result_rows", "parameter_values"} & columns)
        detail = query_history_store.get(entry_id, "principal")
        self.assertEqual("SELECT SecretColumn FROM dbo.SecretTable;", detail["sql"])
        self.assertEqual(42, detail["row_count"])

    def test_owner_scope_cursor_and_delete_are_enforced(self) -> None:
        first = self.create("SELECT 1;")
        second = self.create("SELECT 2;")
        items, cursor = query_history_store.list_entries(
            "principal", limit=1, cursor=None, status=None, query=""
        )
        self.assertEqual(1, len(items))
        self.assertIsNotNone(cursor)
        next_items, _ = query_history_store.list_entries(
            "principal", limit=1, cursor=cursor, status=None, query=""
        )
        self.assertEqual(1, len(next_items))
        self.assertNotEqual(items[0]["id"], next_items[0]["id"])
        self.assertIsNone(query_history_store.get(first, "other-principal"))
        self.assertFalse(query_history_store.delete(second, "other-principal"))

    def test_capture_failure_is_never_an_execution_failure(self) -> None:
        with (
            mock.patch.object(
                query_history_service.feature_access_service,
                "is_enabled",
                return_value=True,
            ),
            mock.patch.object(
                query_history_service.feature_access_service,
                "resolve_identity",
                return_value={"key": "principal"},
            ),
            mock.patch.object(
                query_history_service.scope_binding_service,
                "resolve_scope",
                return_value=({}, self.binding),
            ),
            mock.patch.object(
                query_history_service.query_history_store,
                "create",
                side_effect=OSError("disk full"),
            ),
        ):
            self.assertIsNone(query_history_service.begin_capture(
                "session", sql="SELECT 1;", consistency_mode="exact"
            ))

    def test_semantic_diff_uses_parser_contract_and_text_hunks(self) -> None:
        left = self.create("SELECT Id FROM dbo.Orders;")
        right = self.create("SELECT Id, Status FROM dbo.Orders;")
        parser = {
            "analyzer_version": "test",
            "success": True,
            "semantic_changes": [{
                "kind": "modified",
                "category": "projection",
                "before": "Id",
                "after": "Id, Status",
                "evidence_status": "statically_proven",
            }],
            "supported_nodes": 4,
            "unresolved_nodes": 0,
            "summary": "One supported structural change was detected.",
            "equivalence_status": "structural_changes",
        }
        with (
            mock.patch.object(
                query_history_service,
                "_require",
                return_value={"key": "principal"},
            ),
            mock.patch.object(
                query_history_service.query_document_service,
                "_server_context",
                return_value=(16, 160),
            ),
            mock.patch.object(
                query_history_service.query_document_service,
                "_parser_request",
                return_value=parser,
            ),
        ):
            response = query_history_service.diff(
                "session", QueryHistoryDiffRequest(left_id=left, right_id=right)
            )
        self.assertEqual("structural_changes", response.equivalence_status)
        self.assertEqual("projection", response.semantic_changes[0].category)
        self.assertGreater(len(response.text_hunks), 0)

    def test_route_surface_is_complete(self) -> None:
        self.assertEqual(
            {
                "/api/query-history",
                "/api/query-history/delete-range",
                "/api/query-history/diff",
                "/api/query-history/migrate-browser",
                "/api/query-history/{entry_id}",
                "/api/query-history/{entry_id}/reopen",
            },
            {route.path for route in query_history.router.routes},
        )


if __name__ == "__main__":
    unittest.main()
