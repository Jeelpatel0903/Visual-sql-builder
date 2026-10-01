"""Opt-in SQL Server 2022 provider integration tests.

Start integration/schema-explorer/docker-compose.yml and set the connection
string variables documented in docs/schema-explorer.md.
"""
from __future__ import annotations

import json
import os
import unittest

import pyodbc

from services.schema_explorer.sqlserver_provider import SqlServerMetadataProvider


CONNECTION_STRING = os.getenv("SCHEMA_EXPLORER_INTEGRATION_CONNECTION_STRING", "")
LIMITED_CONNECTION_STRING = os.getenv("SCHEMA_EXPLORER_LIMITED_CONNECTION_STRING", "")


@unittest.skipUnless(CONNECTION_STRING, "SQL Server integration connection string is not configured")
class SqlServerMetadataProviderIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.provider = SqlServerMetadataProvider()
        cls.connection = pyodbc.connect(CONNECTION_STRING, timeout=10)
        cls.context = cls.provider.context(cls.connection)
        cls.snapshot = cls.provider.collect_snapshot(cls.connection, cls.context)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.connection.close()

    def test_normalizes_rich_sql_server_catalogue(self) -> None:
        by_name = {obj["name"]: obj for obj in self.snapshot["objects"]}
        self.assertTrue({
            "Customers", "Orders", "Inventory", "Employees", "Enrollments",
            "OrderSummary", "GetCustomerOrders", "CustomerOrderCount",
            "OrdersForCustomer", "TR_Orders_Audit", "PartitionedEvents",
        }.issubset(by_name))
        self.assertGreaterEqual(by_name["PartitionedEvents"]["partition_count"], 1)
        order_metadata = json.loads(by_name["Orders"]["metadata_json"])
        self.assertTrue(any(index["included_columns"] for index in order_metadata["indexes"]))
        self.assertTrue(any(warning["code"] == "DUPLICATE_INDEX" for warning in order_metadata["warnings"]))

    def test_preserves_composite_and_self_referencing_foreign_keys(self) -> None:
        relationships = {rel["name"]: rel for rel in self.snapshot["relationships"]}
        composite = json.loads(relationships["FK_Inventory_Warehouses"]["mappings_json"])
        self.assertEqual(
            [(item["source_column"], item["target_column"]) for item in composite],
            [("RegionCode", "RegionCode"), ("WarehouseCode", "WarehouseCode")],
        )
        self_reference = relationships["FK_Employees_Manager"]
        self.assertEqual(self_reference["source_id"], self_reference["target_id"])

    def test_classification_precedes_name_pattern_detection(self) -> None:
        email = next(column for column in self.snapshot["columns"] if column["name"] == "Email")
        national_insurance = next(
            column for column in self.snapshot["columns"] if column["name"] == "NationalInsurance"
        )
        self.assertTrue(email["sensitive_flag"])
        self.assertNotEqual(email["sensitivity_label"], "Name-pattern match")
        self.assertTrue(national_insurance["sensitive_flag"])

    @unittest.skipUnless(LIMITED_CONNECTION_STRING, "limited-principal connection string is not configured")
    def test_limited_principal_cannot_reuse_inaccessible_metadata(self) -> None:
        with pyodbc.connect(LIMITED_CONNECTION_STRING, timeout=10) as connection:
            context = self.provider.context(connection)
            snapshot = self.provider.collect_snapshot(connection, context)
        names = {obj["name"] for obj in snapshot["objects"]}
        self.assertIn("Customers", names)
        self.assertNotIn("Employees", names)
        self.assertNotEqual(context.permission_fingerprint, self.context.permission_fingerprint)


if __name__ == "__main__":
    unittest.main()
