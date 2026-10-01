"""Opt-in large-catalogue performance acceptance.

Run with RUN_SCHEMA_EXPLORER_PERF=1. The fixture matches the production
acceptance floor without requiring a live SQL Server.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

from config import get_settings
from database import schema_explorer_store as store
from services.schema_explorer import service
from services.schema_explorer.provider import ProviderContext


@unittest.skipUnless(os.getenv("RUN_SCHEMA_EXPLORER_PERF") == "1", "large catalogue benchmark is opt-in")
class SchemaExplorerPerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.temp.close()
        cls.previous_path = os.environ.get("SQLITE_PATH")
        os.environ["SQLITE_PATH"] = cls.temp.name
        get_settings.cache_clear()
        store.init_db()
        cls.snapshot = cls._make_snapshot()
        store.save_snapshot(cls.snapshot)
        cls.context = ProviderContext(
            provider="sqlserver", server_name="perf", database_name="PerfDb", database_id=9,
            scope_key="perf-scope", permission_fingerprint="perf-permissions", databases=["PerfDb"],
            schemas=["dbo"], capabilities=cls.snapshot["capabilities"],
            permissions={"metadata_read": True, "profiling": False, "sample_values": False,
                         "performance": False, "export": True, "annotate": True, "share": True},
            warnings=[],
        )

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.previous_path is None:
            os.environ.pop("SQLITE_PATH", None)
        else:
            os.environ["SQLITE_PATH"] = cls.previous_path
        get_settings.cache_clear()
        try:
            os.unlink(cls.temp.name)
        except PermissionError:
            pass

    @staticmethod
    def _make_snapshot() -> dict:
        snapshot_id = "perf-snapshot"
        objects = []
        columns = []
        relationships = []
        search_items = []
        metadata = json.dumps({"constraints": [], "indexes": [], "triggers": [], "warnings": []})
        for table_number in range(5_000):
            object_id = f"object-{table_number:05d}"
            name = f"Table{table_number:05d}"
            qualified = f"PerfDb.dbo.{name}"
            objects.append({
                "id": object_id, "snapshot_id": snapshot_id, "native_id": table_number + 1,
                "kind": "table", "database_name": "PerfDb", "schema_name": "dbo", "name": name,
                "qualified_name": qualified, "description": f"Performance table {table_number}",
                "created_at": None, "modified_at": None, "row_count": 1000,
                "data_size_bytes": 8192, "index_size_bytes": 4096, "partition_count": 1,
                "metadata_json": metadata, "content_hash": f"object-{table_number}",
            })
            search_items.append({
                "item_id": object_id, "snapshot_id": snapshot_id, "kind": "table", "name": name,
                "qualified_name": qualified, "database_name": "PerfDb", "schema_name": "dbo",
                "parent_id": None, "parent_name": None, "data_type": None,
                "description": f"Performance table {table_number}",
                "search_text": f"{qualified} performance table {table_number}".lower(), "flags_json": "[]",
            })
            for ordinal in range(1, 11):
                column_id = f"column-{table_number:05d}-{ordinal:02d}"
                column_name = f"Column{ordinal:02d}"
                columns.append({
                    "id": column_id, "snapshot_id": snapshot_id, "object_id": object_id,
                    "native_id": ordinal, "name": column_name, "ordinal": ordinal, "data_type": "int",
                    "max_length": 4, "precision": 10, "scale": 0, "nullable": 1,
                    "default_value": None, "identity_flag": 0, "computed_flag": 0,
                    "computed_definition": None, "primary_key_flag": int(ordinal == 1),
                    "foreign_key_flag": int(ordinal == 2), "unique_flag": int(ordinal == 1),
                    "sensitive_flag": 0, "sensitivity_label": None, "description": None,
                    "metadata_json": "{}", "content_hash": column_id,
                })
                search_items.append({
                    "item_id": column_id, "snapshot_id": snapshot_id, "kind": "column",
                    "name": column_name, "qualified_name": f"{qualified}.{column_name}",
                    "database_name": "PerfDb", "schema_name": "dbo", "parent_id": object_id,
                    "parent_name": qualified, "data_type": "int", "description": None,
                    "search_text": f"{qualified} {column_name} int".lower(), "flags_json": "[]",
                })
        for relation_number in range(20_000):
            source = relation_number % 5_000
            target = (source + 1 + relation_number // 5_000) % 5_000
            relationships.append({
                "id": f"relationship-{relation_number:05d}", "snapshot_id": snapshot_id,
                "native_id": relation_number + 1, "name": f"FK_{relation_number:05d}",
                "source_id": f"object-{source:05d}", "target_id": f"object-{target:05d}",
                "source_name": f"PerfDb.dbo.Table{source:05d}",
                "target_name": f"PerfDb.dbo.Table{target:05d}",
                "mappings_json": '[{"source_column":"Column02","target_column":"Column01"}]',
                "cardinality": "many-to-one", "delete_action": "NO_ACTION",
                "update_action": "NO_ACTION", "derived_flag": 0, "evidence": "catalog",
                "content_hash": f"relationship-{relation_number}",
            })
        capabilities = {"provider": "sqlserver", "engine_version": "16.0", "metadata_read": True,
                        "view_definition": True, "performance_metadata": False,
                        "sensitivity_classification": True, "profiling": False, "sample_values": False,
                        "partitions": True, "dependencies": True, "missing_index_hints": False,
                        "usage_statistics": False, "cross_database": False, "unsupported": []}
        return {"id": snapshot_id, "scope_key": "perf-scope", "permission_fingerprint": "perf-permissions",
                "provider": "sqlserver", "server_name": "perf", "database_name": "PerfDb",
                "database_id": 9, "catalog_stamp": "perf", "capabilities": capabilities,
                "warnings": [], "created_at": datetime.now(timezone.utc).isoformat(), "objects": objects,
                "columns": columns, "relationships": relationships, "dependencies": [],
                "search_items": search_items}

    @staticmethod
    def _p95(samples: list[float]) -> float:
        return sorted(samples)[max(0, int(len(samples) * 0.95) - 1)]

    def test_cached_service_targets(self) -> None:
        snapshot = store.snapshot_by_id("perf-snapshot")
        root_id = "object-02500"
        with mock.patch.object(service, "_snapshot_for", return_value=(self.context, snapshot)):
            service.search("session", "Table025", [], [], "partial", None, 50, None)
            search_times = []
            detail_times = []
            graph_times = []
            for _ in range(20):
                started = time.perf_counter()
                service.search("session", "Table025", [], [], "partial", None, 50, None)
                search_times.append(time.perf_counter() - started)
                started = time.perf_counter()
                service.object_detail("session", root_id)
                detail_times.append(time.perf_counter() - started)
                started = time.perf_counter()
                service.graph("session", root_id, 1)
                graph_times.append(time.perf_counter() - started)
        self.assertLess(self._p95(search_times), 0.250)
        self.assertLess(self._p95(detail_times), 0.500)
        self.assertLess(self._p95(graph_times), 0.750)


if __name__ == "__main__":
    unittest.main()
