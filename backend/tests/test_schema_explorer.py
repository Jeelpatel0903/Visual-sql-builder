"""Deterministic Schema Explorer tests that do not require a live SQL Server."""
from __future__ import annotations

import json
import copy
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from config import get_settings
from database import schema_explorer_store as store
from models.ai import AiContextPreviewRequest
from services import ai_grounding_service
from services.schema_explorer import service
from services.schema_explorer.provider import ProviderContext
from services.schema_explorer.sqlserver_provider import SqlServerMetadataProvider, _kind, _stable


class SchemaExplorerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.temp.close()
        self.previous_path = os.environ.get("SQLITE_PATH")
        self.previous_profile = os.environ.get("SCHEMA_EXPLORER_PROFILING_ENABLED")
        os.environ["SQLITE_PATH"] = self.temp.name
        os.environ["SCHEMA_EXPLORER_PROFILING_ENABLED"] = "true"
        os.environ.setdefault("ENCRYPTION_KEY", "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=")
        get_settings.cache_clear()
        store.init_db()
        self.snapshot = self._snapshot()
        store.save_snapshot(self.snapshot)

    def tearDown(self) -> None:
        get_settings.cache_clear()
        if self.previous_path is None:
            os.environ.pop("SQLITE_PATH", None)
        else:
            os.environ["SQLITE_PATH"] = self.previous_path
        if self.previous_profile is None:
            os.environ.pop("SCHEMA_EXPLORER_PROFILING_ENABLED", None)
        else:
            os.environ["SCHEMA_EXPLORER_PROFILING_ENABLED"] = self.previous_profile
        try:
            os.unlink(self.temp.name)
        except PermissionError:
            pass

    @staticmethod
    def _snapshot() -> dict:
        snapshot_id = "snapshot-1"
        scope = "scope-1"
        object_ids = {
            1: _stable(scope, "object", 1),
            2: _stable(scope, "object", 2),
            3: _stable(scope, "object", 3),
        }

        def obj(native_id: int, name: str) -> dict:
            metadata = {"constraints": [], "indexes": [], "triggers": [], "warnings": []}
            return {
                "id": object_ids[native_id], "snapshot_id": snapshot_id,
                "native_id": native_id, "kind": "table", "database_name": "TestDb",
                "schema_name": "dbo", "name": name, "qualified_name": f"TestDb.dbo.{name}",
                "description": None, "created_at": None, "modified_at": None,
                "row_count": 10, "data_size_bytes": 8192, "index_size_bytes": 0,
                "partition_count": 1, "metadata_json": json.dumps(metadata),
                "content_hash": f"object-{native_id}",
            }

        objects = [obj(1, "Customers"), obj(2, "Orders"), obj(3, "OrderLines")]
        customers_meta = json.loads(objects[0]["metadata_json"])
        customers_meta["constraints"] = [{
            "id": "constraint-customers-pk", "name": "PK_Customers",
            "kind": "PRIMARY_KEY_CONSTRAINT", "columns": ["CustomerId"],
            "definition": None, "trusted": True, "disabled": False,
        }]
        customers_meta["indexes"] = [{
            "id": "index-customers-pk", "name": "PK_Customers", "type": "CLUSTERED",
            "unique": True, "primary_key": True, "unique_constraint": False,
            "disabled": False, "filter_definition": None, "columns": ["CustomerId"],
            "included_columns": [], "usage": None,
        }]
        objects[0]["metadata_json"] = json.dumps(customers_meta)
        columns = []
        definitions = [
            (1, 1, "CustomerId", "int", 1, 0),
            (2, 1, "OrderId", "int", 1, 0),
            (2, 2, "CustomerId", "int", 0, 1),
            (3, 1, "OrderId", "int", 0, 1),
            (3, 2, "LineNo", "int", 1, 0),
        ]
        for object_native, column_native, name, data_type, primary, foreign in definitions:
            column_id = _stable(scope, "column", f"{object_native}:{column_native}")
            columns.append({
                "id": column_id, "snapshot_id": snapshot_id,
                "object_id": object_ids[object_native], "native_id": column_native,
                "name": name, "ordinal": column_native, "data_type": data_type,
                "max_length": 4, "precision": 10, "scale": 0, "nullable": 0,
                "default_value": None, "identity_flag": primary, "computed_flag": 0,
                "computed_definition": None, "primary_key_flag": primary,
                "foreign_key_flag": foreign, "unique_flag": primary,
                "sensitive_flag": 0, "sensitivity_label": None, "description": None,
                "metadata_json": json.dumps({"constraint_names": [], "index_names": []}),
                "content_hash": column_id,
            })
        customer_fk = {
            "id": _stable(scope, "relationship", 11), "snapshot_id": snapshot_id,
            "native_id": 11, "name": "FK_Orders_Customers", "source_id": object_ids[2],
            "target_id": object_ids[1], "source_name": "TestDb.dbo.Orders",
            "target_name": "TestDb.dbo.Customers",
            "mappings_json": json.dumps([{"source_column": "CustomerId", "target_column": "CustomerId"}]),
            "cardinality": "many-to-one", "delete_action": "NO_ACTION",
            "update_action": "NO_ACTION", "derived_flag": 0, "evidence": "catalog",
            "content_hash": "relationship-11",
        }
        lines_fk = {
            "id": _stable(scope, "relationship", 12), "snapshot_id": snapshot_id,
            "native_id": 12, "name": "FK_OrderLines_Orders", "source_id": object_ids[3],
            "target_id": object_ids[2], "source_name": "TestDb.dbo.OrderLines",
            "target_name": "TestDb.dbo.Orders",
            "mappings_json": json.dumps([{"source_column": "OrderId", "target_column": "OrderId"}]),
            "cardinality": "many-to-one", "delete_action": "CASCADE",
            "update_action": "NO_ACTION", "derived_flag": 0, "evidence": "catalog",
            "content_hash": "relationship-12",
        }
        search_items = []
        for item in objects:
            search_items.append({
                "item_id": item["id"], "snapshot_id": snapshot_id, "kind": "table",
                "name": item["name"], "qualified_name": item["qualified_name"],
                "database_name": "TestDb", "schema_name": "dbo", "parent_id": None,
                "parent_name": None, "data_type": None, "description": None,
                "search_text": item["qualified_name"].lower(), "flags_json": "[]",
            })
        for item in columns:
            parent = next(obj for obj in objects if obj["id"] == item["object_id"])
            search_items.append({
                "item_id": item["id"], "snapshot_id": snapshot_id, "kind": "column",
                "name": item["name"], "qualified_name": f"{parent['qualified_name']}.{item['name']}",
                "database_name": "TestDb", "schema_name": "dbo", "parent_id": parent["id"],
                "parent_name": parent["qualified_name"], "data_type": item["data_type"],
                "description": None, "search_text": f"{parent['qualified_name']} {item['name']} int".lower(),
                "flags_json": json.dumps(["PK"] if item["primary_key_flag"] else ["FK"] if item["foreign_key_flag"] else []),
            })
        return {
            "id": snapshot_id, "scope_key": scope, "permission_fingerprint": "permission-1",
            "provider": "sqlserver", "server_name": "test", "database_name": "TestDb",
            "database_id": 5, "catalog_stamp": "stamp-1",
            "capabilities": {"provider": "sqlserver", "engine_version": "16.0",
                             "metadata_read": True, "view_definition": True,
                             "performance_metadata": True, "sensitivity_classification": True,
                             "profiling": True, "sample_values": False, "partitions": True,
                             "dependencies": True, "missing_index_hints": True,
                             "usage_statistics": True, "cross_database": False, "unsupported": []},
            "warnings": [], "created_at": datetime.now(timezone.utc).isoformat(),
            "objects": objects, "columns": columns,
            "relationships": [customer_fk, lines_fk], "dependencies": [],
            "search_items": search_items,
        }

    @property
    def context(self) -> ProviderContext:
        return ProviderContext(
            provider="sqlserver", server_name="test", database_name="TestDb", database_id=5,
            scope_key="scope-1", permission_fingerprint="permission-1", databases=["TestDb"],
            schemas=["dbo"], capabilities=self.snapshot["capabilities"],
            permissions={"metadata_read": True, "profiling": True, "sample_values": False,
                         "performance": True, "export": True, "annotate": True, "share": True},
            warnings=[],
        )

    def test_search_returns_every_same_named_column(self) -> None:
        items, total = store.search_items("snapshot-1", "CustomerId", ["column"], [], "exact", 0, 50)
        self.assertEqual(total, 2)
        self.assertEqual({item["parent_name"] for item in items}, {
            "TestDb.dbo.Customers", "TestDb.dbo.Orders"
        })

    def test_second_migration_normalizes_constraints_and_indexes(self) -> None:
        constraints = store.object_constraints("snapshot-1", self.snapshot["objects"][0]["id"])
        indexes = store.object_indexes("snapshot-1", self.snapshot["objects"][0]["id"])
        with store._conn() as conn:  # type: ignore[attr-defined]  # migration assertion
            migrations = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
        self.assertIn("schema_explorer_002", migrations)
        self.assertEqual(constraints[0]["columns"], ["CustomerId"])
        self.assertTrue(indexes[0]["primary_key"])

    def test_module_reference_index_excludes_comments_and_string_literals(self) -> None:
        module = {
            "id": "procedure-1",
            "snapshot_id": "snapshot-1",
            "metadata_json": json.dumps({
                "module": {
                    "definition": (
                        "CREATE PROCEDURE dbo.Report AS\n"
                        "-- SecretCommentColumn\n"
                        "SELECT o.OrderId FROM dbo.Orders AS o "
                        "WHERE o.Note = 'SecretLiteralColumn';"
                    ),
                },
            }),
        }
        row = store._module_reference_row(module)  # type: ignore[attr-defined]
        tokens = set(json.loads(row["tokens_json"]))
        self.assertIn("orders", tokens)
        self.assertIn("orderid", tokens)
        self.assertNotIn("secretcommentcolumn", tokens)
        self.assertNotIn("secretliteralcolumn", tokens)

    def test_function_analysis_is_sanitized_and_cached_by_definition_hash(self) -> None:
        object_id = self.snapshot["objects"][0]["id"]
        bundle = ai_grounding_service.GroundingBundle(
            preview={},
            prompt_text="",
            database="TestDb",
            snapshot_id="snapshot-1",
            evidence={},
        )
        detail = {
            "id": object_id,
            "kind": "function",
            "qualified_name": "TestDb.dbo.CustomerFunction",
            "raw_metadata": {
                "module": {
                    "definition": (
                        "CREATE FUNCTION dbo.CustomerFunction() RETURNS TABLE AS "
                        "RETURN (SELECT CustomerId FROM dbo.Customers "
                        "WHERE Note = 'private-value')"
                    ),
                },
            },
            "capabilities": {"engine_version": "16.0"},
        }
        parsed = {
            "analyzer_version": "scriptdom-test",
            "success": True,
            "analysis_scopes": [{
                "id": "scope-1",
                "table_refs": [{
                    "raw_name": "dbo.Customers",
                    "alias": "Customers",
                    "kind": "table",
                    "source_scope_id": None,
                    "span": {},
                }],
                "projections": [{
                    "ordinal": 1,
                    "output_name": "CustomerId",
                    "is_wildcard": False,
                    "wildcard_qualifier": None,
                    "source_columns": [{
                        "qualifier": "Customers",
                        "column": "CustomerId",
                        "raw": "Customers.CustomerId",
                    }],
                    "expression": "'private-value'",
                    "span": {},
                }],
                "joins": [],
            }],
            "result_sets": [],
            "nested_calls": [],
            "diagnostics": [],
        }
        with mock.patch.object(
            ai_grounding_service.sp_viewer_service,
            "_parser_request",
            return_value=parsed,
        ) as parser:
            first = ai_grounding_service._analyze_function_or_trigger(
                bundle, detail
            )
            second = ai_grounding_service._analyze_function_or_trigger(
                bundle, detail
            )
        self.assertEqual(first["status"], "statically_resolved")
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        parser.assert_called_once()
        stored = store.get_module_analysis(
            "snapshot-1", object_id, first["definition_hash"]
        )
        self.assertNotIn("private-value", json.dumps(stored))
        self.assertEqual(
            stored["column_lineage"][0]["source_columns"][0]["column"],
            "CustomerId",
        )

    def test_grounding_uses_full_snapshot_and_redirects_other_database_scope(self) -> None:
        stored_snapshot = store.snapshot_by_id("snapshot-1")
        with mock.patch.object(
            ai_grounding_service.explorer_service,
            "ensure_current_snapshot",
            return_value=(self.context, stored_snapshot, False),
        ):
            bundle = ai_grounding_service.build_grounding(
                "session",
                AiContextPreviewRequest(
                    prompt="Document dbo.Orders",
                    task="document_object",
                    selection={"selected_objects": ["dbo.Orders"]},
                ),
            )
            cross_database = ai_grounding_service.build_grounding(
                "session",
                AiContextPreviewRequest(
                    prompt="Explain OtherDb.dbo.Orders",
                    task="schema_question",
                ),
            )
        self.assertEqual(bundle.snapshot_id, "snapshot-1")
        self.assertEqual(bundle.preview["catalog_object_count"], 3)
        self.assertTrue(any(
            item["qualified_name"] == "TestDb.dbo.Orders"
            for item in bundle.resolved_objects
        ))
        self.assertNotIn('"rows"', bundle.prompt_text)
        clarification = cross_database.artifacts[0]
        self.assertEqual(clarification["kind"], "clarification")
        self.assertEqual(
            clarification["candidates"][0]["kind"],
            "database_navigation",
        )
        self.assertEqual(cross_database.resolved_objects, [])

    def test_grounding_reuses_revalidated_conversation_focus_for_terse_follow_up(self) -> None:
        stored_snapshot = store.snapshot_by_id("snapshot-1")
        with mock.patch.object(
            ai_grounding_service.explorer_service,
            "ensure_current_snapshot",
            return_value=(self.context, stored_snapshot, False),
        ):
            bundle = ai_grounding_service.build_grounding(
                "session",
                AiContextPreviewRequest(
                    prompt="konsa table?",
                    task="schema_question",
                ),
                ["TestDb.dbo.Orders"],
            )
        self.assertEqual(
            bundle.resolved_objects[0]["qualified_name"],
            "TestDb.dbo.Orders",
        )
        self.assertTrue(
            json.loads(
                bundle.prompt_text.splitlines()[2]
            )["conversation_follow_up"]["active"]
        )

    def test_graph_artifact_is_returned_only_when_explicitly_requested(self) -> None:
        stored_snapshot = store.snapshot_by_id("snapshot-1")
        graph = {
            "root_id": self.snapshot["objects"][1]["id"],
            "snapshot_id": "snapshot-1",
            "nodes": [],
            "edges": [],
            "partial": False,
            "warnings": [],
        }
        with (
            mock.patch.object(
                ai_grounding_service.explorer_service,
                "ensure_current_snapshot",
                return_value=(self.context, stored_snapshot, False),
            ),
            mock.patch.object(
                ai_grounding_service.explorer_service,
                "graph",
                return_value=graph,
            ) as graph_call,
        ):
            plain = ai_grounding_service.build_grounding(
                "session",
                AiContextPreviewRequest(
                    prompt="Tell me about CustomerId",
                    task="schema_question",
                ),
            )
            requested = ai_grounding_service.build_grounding(
                "session",
                AiContextPreviewRequest(
                    prompt="/graph CustomerId",
                    task="schema_question",
                ),
            )
        self.assertFalse(any(
            item["kind"] == "graph" for item in plain.artifacts
        ))
        self.assertTrue(any(
            item["kind"] == "graph" for item in requested.artifacts
        ))
        graph_call.assert_called_once()

    def test_fourth_migration_repairs_legacy_padded_sql_server_object_kinds(self) -> None:
        object_id = self.snapshot["objects"][0]["id"]
        with store._conn() as conn:  # type: ignore[attr-defined]
            metadata = json.dumps({"type_code": "U ", "constraints": [], "indexes": []})
            conn.execute(
                "UPDATE explorer_objects SET kind = 'object', metadata_json = ? WHERE snapshot_id = ? AND id = ?",
                (metadata, "snapshot-1", object_id),
            )
            conn.execute(
                "UPDATE explorer_search_items SET kind = 'object' WHERE snapshot_id = ? AND item_id = ?",
                ("snapshot-1", object_id),
            )
            conn.execute("DELETE FROM schema_migrations WHERE name = 'schema_explorer_004'")
        store.init_db()
        self.assertEqual(store.object_row("snapshot-1", object_id)["kind"], "table")
        repaired = store.search_item("snapshot-1", object_id)
        self.assertEqual(repaired["kind"], "table")

    def test_stable_ids_preserve_renames_but_change_for_new_generations(self) -> None:
        before_rename = _stable("scope", "object", "42:2026-01-01T00:00:00")
        after_rename = _stable("scope", "object", "42:2026-01-01T00:00:00")
        recreated = _stable("scope", "object", "42:2026-07-16T00:00:00")
        self.assertEqual(before_rename, after_rename)
        self.assertNotEqual(before_rename, recreated)

    def test_sql_server_padded_object_type_codes_are_normalized(self) -> None:
        self.assertEqual(_kind("U "), "table")
        self.assertEqual(_kind("V "), "view")
        self.assertEqual(_kind("P "), "procedure")

    def test_partial_search_keeps_compound_identifier_infixes_complete(self) -> None:
        prefixed, prefix_total = store.search_items("snapshot-1", "cust", [], [], "partial", 0, 50)
        infixed, infix_total = store.search_items("snapshot-1", "ustomer", [], [], "partial", 0, 50)
        self.assertGreaterEqual(prefix_total, 3)
        self.assertGreaterEqual(infix_total, 3)
        self.assertTrue(any(item["name"] == "Customers" for item in prefixed))
        self.assertTrue(any(item["name"] == "Customers" for item in infixed))

    def test_search_ranks_exact_column_names_before_description_matches(self) -> None:
        items, total = store.search_items("snapshot-1", "CustomerId", ["table", "column"], [], "partial", 0, 50)
        self.assertEqual(total, 2)
        self.assertTrue(all(item["kind"] == "column" for item in items))

    def test_cross_database_search_combines_only_revalidated_indexed_snapshots(self) -> None:
        second = copy.deepcopy(self.snapshot)
        second["id"] = "snapshot-2"
        second["scope_key"] = "scope-2"
        second["permission_fingerprint"] = "permission-2"
        second["database_name"] = "OtherDb"
        for collection in ("objects", "columns", "relationships", "dependencies", "search_items"):
            for item in second[collection]:
                item["snapshot_id"] = "snapshot-2"
        for item in second["search_items"]:
            item["database_name"] = "OtherDb"
            item["qualified_name"] = item["qualified_name"].replace("TestDb.", "OtherDb.")
            item["search_text"] = item["search_text"].replace("testdb.", "otherdb.")
        store.save_snapshot(second)
        other_context = ProviderContext(
            provider="sqlserver", server_name="test", database_name="OtherDb", database_id=6,
            scope_key="scope-2", permission_fingerprint="permission-2", databases=["TestDb", "OtherDb"],
            schemas=["dbo"], capabilities=self.snapshot["capabilities"], permissions=self.context.permissions,
            warnings=[],
        )
        with service._context_lock:
            service._indexed_database_names["session"] = {"TestDb", "OtherDb"}
        try:
            with mock.patch.object(
                service, "get_context",
                side_effect=lambda _session, database=None: other_context if database == "OtherDb" else self.context,
            ):
                result = service.search("session", "CustomerId", ["column"], [], "exact", None, 50, "*")
        finally:
            with service._context_lock:
                service._indexed_database_names.pop("session", None)
        self.assertEqual(result["total"], 4)
        self.assertEqual({item["database"] for item in result["items"]}, {"TestDb", "OtherDb"})

    def test_explorer_framework_errors_use_safe_envelopes(self) -> None:
        import asyncio
        from fastapi.exceptions import RequestValidationError
        from starlette.exceptions import HTTPException
        from starlette.requests import Request
        from main import explorer_http_error_handler, validation_error_handler

        request = Request({"type": "http", "method": "GET", "path": "/api/schema-explorer/search",
                           "headers": [], "query_string": b"", "server": ("test", 80),
                           "client": ("test", 1), "scheme": "http", "root_path": ""})
        request.state.correlation_id = "correlation-test"
        validation = asyncio.run(validation_error_handler(request, RequestValidationError([])))
        missing = asyncio.run(explorer_http_error_handler(request, HTTPException(404)))
        validation_body = json.loads(validation.body)
        missing_body = json.loads(missing.body)
        self.assertEqual(validation.status_code, 422)
        self.assertEqual(validation_body["code"], "VALIDATION_ERROR")
        self.assertEqual(validation_body["correlation_id"], "correlation-test")
        self.assertNotIn("detail", validation_body)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing_body["code"], "NOT_FOUND")

    def test_refresh_and_profile_polling_contract_routes_are_exposed(self) -> None:
        from main import app

        paths = app.openapi()["paths"]
        self.assertIn("/api/schema-explorer/refresh/{job_id}", paths)
        self.assertEqual(set(paths["/api/schema-explorer/refresh/{job_id}"]), {"get", "delete"})
        self.assertIn("/api/schema-explorer/profile/{job_id}", paths)
        self.assertEqual(set(paths["/api/schema-explorer/profile/{job_id}"]), {"get", "delete"})

    def test_graph_traversal_preserves_direction_and_depth(self) -> None:
        root = self.snapshot["objects"][0]["id"]
        with mock.patch.object(service, "_snapshot_for", return_value=(self.context, store.snapshot_by_id("snapshot-1"))):
            graph = service.graph("session", root, 2)
        self.assertEqual(len(graph["nodes"]), 3)
        self.assertEqual(len([edge for edge in graph["edges"] if edge["kind"] == "relationship"]), 2)
        self.assertFalse(graph["partial"])

    def test_graph_limits_return_a_paginated_continuation_cluster(self) -> None:
        root = self.snapshot["objects"][1]["id"]
        current_snapshot = store.snapshot_by_id("snapshot-1")
        with mock.patch.object(service, "_snapshot_for", return_value=(self.context, current_snapshot)):
            first = service.graph("session", root, 1, node_limit=2)
            cluster = next(node for node in first["nodes"] if node["kind"] == "cluster")
            cursor = int(cluster["id"].split("|")[2])
            second = service.graph("session", root, 1, node_limit=2, neighbor_offset=cursor)
        self.assertTrue(first["partial"])
        self.assertEqual(cluster["cluster_count"], 1)
        self.assertEqual(len([node for node in second["nodes"] if node["kind"] != "cluster"]), 2)

    def test_generated_join_sql_uses_catalogue_relationships_and_quoting(self) -> None:
        ids = [self.snapshot["objects"][0]["id"], self.snapshot["objects"][1]["id"]]
        with mock.patch.object(service, "_snapshot_for", return_value=(self.context, store.snapshot_by_id("snapshot-1"))):
            result = service.generate_sql("session", "join", ids, 100)
        self.assertIn("FROM [dbo].[Customers] AS t0", result["sql"])
        self.assertIn("INNER JOIN [dbo].[Orders] AS t1", result["sql"])
        self.assertIn("[CustomerId]", result["sql"])
        self.assertFalse(result["executable"])

    def test_workspace_layouts_are_isolated_and_share_tokens_are_revocable(self) -> None:
        layout = store.create_layout("workspace-a", {
            "name": "Customers", "database_scope": "scope-1", "root_id": "root",
            "state": {"positions": {}},
        })
        self.assertEqual(len(store.list_layouts("workspace-a", "scope-1")), 1)
        self.assertEqual(store.list_layouts("workspace-b", "scope-1"), [])
        shared = store.share_layout(layout["id"], "workspace-a")
        self.assertIsNotNone(store.shared_layout(shared["share_token"]))
        self.assertTrue(store.revoke_layout(layout["id"], "workspace-a"))
        self.assertIsNone(store.shared_layout(shared["share_token"]))

    def test_history_and_workspace_artifacts_are_permission_filtered(self) -> None:
        stronger = copy.deepcopy(self.snapshot)
        stronger["id"] = "snapshot-stronger"
        stronger["permission_fingerprint"] = "permission-stronger"
        for collection in ("objects", "columns", "relationships", "dependencies", "search_items"):
            for item in stronger[collection]:
                item["snapshot_id"] = stronger["id"]
        store.save_snapshot(stronger)
        history = store.snapshot_history("scope-1", "permission-1")
        self.assertEqual([item["id"] for item in history], ["snapshot-1"])

        visible_id = self.snapshot["objects"][0]["id"]
        store.upsert_artifact("workspace-a", "scope-1", {
            "kind": "favourite", "target_id": visible_id, "name": "Visible", "value": {},
        })
        store.upsert_artifact("workspace-a", "scope-1", {
            "kind": "favourite", "target_id": "hidden-object", "name": "Hidden", "value": {},
        })
        with mock.patch.object(service, "_snapshot_for", return_value=(self.context, store.snapshot_by_id("snapshot-1"))):
            artifacts = service.list_artifacts("session", "workspace-a", None, None)
        self.assertEqual([item["name"] for item in artifacts], ["Visible"])

    def test_job_records_do_not_persist_bearer_session_identifiers(self) -> None:
        job = store.create_job("refresh", "workspace-a", "database-session-secret", "scope-1")
        stored = store.get_job(job["id"], "workspace-a")
        self.assertIsNotNone(stored)
        self.assertNotEqual(stored["session_id"], "database-session-secret")
        self.assertEqual(len(stored["session_id"]), 64)

    def test_diagnostics_are_computed_safely_and_cached_per_snapshot(self) -> None:
        snapshot = store.snapshot_by_id("snapshot-1")
        service._diagnostics_cache.clear()  # type: ignore[attr-defined]
        with mock.patch.object(service, "_snapshot_for", return_value=(self.context, snapshot)):
            first = service.diagnostics("session")
            with mock.patch.object(store, "all_objects", side_effect=AssertionError("cache miss")):
                second = service.diagnostics("session")
        self.assertEqual(first, second)
        self.assertEqual(first["snapshot_id"], "snapshot-1")

    def test_rate_limit_returns_a_retryable_safe_error(self) -> None:
        from routers.schema_explorer import _RateLimiter

        limiter = _RateLimiter()
        with mock.patch("routers.schema_explorer.time.monotonic", return_value=100.0):
            limiter.check("session", "search", 2, 60)
            limiter.check("session", "search", 2, 60)
            with self.assertRaises(service.ExplorerError) as raised:
                limiter.check("session", "search", 2, 60)
        self.assertEqual(raised.exception.code, "RATE_LIMITED")
        self.assertTrue(raised.exception.retryable)

    def test_feature_flag_disables_explorer_api(self) -> None:
        from routers.schema_explorer import _enabled

        previous = os.environ.get("SCHEMA_EXPLORER_ENABLED")
        os.environ["SCHEMA_EXPLORER_ENABLED"] = "false"
        get_settings.cache_clear()
        try:
            with self.assertRaises(service.ExplorerError) as raised:
                _enabled()
            self.assertEqual(raised.exception.code, "FEATURE_DISABLED")
        finally:
            if previous is None:
                os.environ.pop("SCHEMA_EXPLORER_ENABLED", None)
            else:
                os.environ["SCHEMA_EXPLORER_ENABLED"] = previous
            get_settings.cache_clear()

    def test_sensitive_profile_is_blocked_before_query(self) -> None:
        provider = SqlServerMetadataProvider()
        column = store.all_columns("snapshot-1")[0]
        column["sensitive_flag"] = 1
        with self.assertRaises(PermissionError):
            provider.profile_column(mock.Mock(), store.all_objects("snapshot-1")[0], column, False)

    def test_profile_quotes_catalogue_identifiers(self) -> None:
        class Cursor:
            timeout = 0
            sql = ""

            def execute(self, sql: str):
                self.sql = sql
                return self

            def fetchone(self):
                return [10, 2, 5, 1, 9, 4.0, 1, 5.5]

            def fetchall(self):
                return [[4, 8], [8, 2]]

        cursor = Cursor()
        connection = mock.Mock()
        connection.cursor.return_value = cursor
        provider = SqlServerMetadataProvider()
        obj = {"schema_name": "odd]schema", "name": "table]name", "row_count": 10}
        column = {"id": "column", "name": "value]name", "sensitive_flag": 0}
        result = provider.profile_column(connection, obj, column, False)
        self.assertIn("[odd]]schema].[table]]name]", cursor.sql)
        self.assertIn("[value]]name]", cursor.sql)
        self.assertEqual(result["null_percentage"], 20.0)

        obj["row_count"] = None
        sampled = provider.profile_column(connection, obj, column, False)
        self.assertIn("SELECT TOP (10000)", cursor.sql)
        self.assertIn("TABLESAMPLE (10000 ROWS)", cursor.sql)
        self.assertFalse(sampled["exact"])


if __name__ == "__main__":
    unittest.main()
