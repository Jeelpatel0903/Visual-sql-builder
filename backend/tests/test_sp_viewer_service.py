import os
import copy
import unittest

os.environ.setdefault("ENCRYPTION_KEY", "test-key-not-used-by-sp-viewer")
os.environ.setdefault("SP_VIEWER_CACHE_TTL_SECONDS", "1")

from models.schemas import SpViewerAnalyzeRequest
from services import sp_viewer_service


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rows = []

    def execute(self, sql, params=None):
        normalized = " ".join(sql.split())
        self.connection.commands.append((normalized, params))
        if "LEFT JOIN sys.sql_modules" in normalized:
            is_child = bool(params and str(params[1]).lower() == "usp_child")
            self.rows = [
                (
                    "TestDb",
                    "dbo",
                    "usp_Child" if is_child else "usp_Report",
                    84 if is_child else 42,
                    self.connection.modified_at,
                    self.connection.child_definition if is_child else self.connection.definition,
                    16,
                    self.connection.catalog_modified_at,
                )
            ]
        elif "JOIN sys.columns c" in normalized:
            self.rows = [
                ("TestDb", "dbo", "Orders", "U", 1, "int", 4, 10, 0, False, "Id"),
                ("TestDb", "dbo", "Orders", "U", 2, "int", 4, 10, 0, False, "CustomerId"),
                ("TestDb", "dbo", "Customers", "U", 1, "int", 4, 10, 0, False, "Id"),
                ("TestDb", "dbo", "Customers", "U", 2, "nvarchar", 200, 0, 0, True, "Name"),
            ]
        elif "FROM sys.synonyms" in normalized:
            self.rows = []
        elif "sys.dm_sql_referenced_entities" in normalized:
            self.rows = [
                (None, "dbo", "Orders", "Id", False, False, True),
                (None, "dbo", "Orders", "CustomerId", False, False, True),
                (None, "dbo", "Customers", "Id", False, False, True),
                (None, "dbo", "Customers", "Name", False, False, True),
            ]
        elif "sys.dm_exec_describe_first_result_set_for_object" in normalized:
            self.rows = self.connection.described_rows
        else:
            raise AssertionError(f"Unexpected SQL in SP Viewer test: {normalized}")
        return self

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class FakeConnection:
    definition = """CREATE PROCEDURE dbo.usp_Report AS
SELECT o.Id, c.Name AS Customer
FROM dbo.Orders AS o
INNER JOIN dbo.Customers AS c ON c.Id = o.CustomerId;"""
    child_definition = """CREATE PROCEDURE dbo.usp_Child AS
SELECT o.Id, c.Name AS Customer
FROM dbo.Orders AS o
INNER JOIN dbo.Customers AS c ON c.Id = o.CustomerId;"""
    modified_at = "2026-07-15T12:00:00"
    catalog_modified_at = "2026-07-15T12:00:00"

    def __init__(self):
        self.commands = []
        self.described_rows = [
            (1, "Id", False, "int", "TestDb", "dbo", "Orders", "Id", None, None),
            (2, "Customer", True, "nvarchar(100)", "TestDb", "dbo", "Customers", "Name", None, None),
        ]

    def cursor(self):
        return FakeCursor(self)


def parser_payload(unknown_column=False):
    first_column = "Missing" if unknown_column else "Id"
    return {
        "analyzer_version": "scriptdom-test",
        "success": True,
        "intermediate_tables": [],
        "diagnostics": [],
        "result_sets": [
            {
                "id": "result-1",
                "ordinal": 1,
                "title": "Result Set 1",
                "path": "Always",
                "statement": "SELECT o.Id, c.Name AS Customer FROM dbo.Orders o JOIN dbo.Customers c ON c.Id = o.CustomerId",
                "root_scope_id": "result-1-scope-1",
                "span": {"start_line": 2, "start_column": 1, "end_line": 4, "end_column": 60, "start_offset": 42, "length": 120},
                "scopes": [
                    {
                        "id": "result-1-scope-1",
                        "kind": "result",
                        "name": None,
                        "projections": [
                            {
                                "ordinal": 1,
                                "output_name": first_column,
                                "expression": f"o.{first_column}",
                                "is_wildcard": False,
                                "wildcard_qualifier": None,
                                "source_columns": [{"raw": f"o.{first_column}", "qualifier": "o", "column": first_column}],
                                "span": {"start_line": 2, "start_column": 8, "end_line": 2, "end_column": 12, "start_offset": 49, "length": 4},
                            },
                            {
                                "ordinal": 2,
                                "output_name": "Customer",
                                "expression": "c.Name",
                                "is_wildcard": False,
                                "wildcard_qualifier": None,
                                "source_columns": [{"raw": "c.Name", "qualifier": "c", "column": "Name"}],
                                "span": {"start_line": 2, "start_column": 14, "end_line": 2, "end_column": 32, "start_offset": 55, "length": 18},
                            },
                        ],
                        "table_refs": [
                            {"id": "ref-o", "raw_name": "dbo.Orders", "alias": "o", "kind": "table", "source_scope_id": None, "span": None},
                            {"id": "ref-c", "raw_name": "dbo.Customers", "alias": "c", "kind": "table", "source_scope_id": None, "span": None},
                        ],
                        "joins": [
                            {
                                "id": "join-1",
                                "scope_id": "result-1-scope-1",
                                "join_type": "INNER JOIN",
                                "left_source": "dbo.Orders",
                                "right_source": "dbo.Customers",
                                "right_alias": "c",
                                "condition": "c.Id = o.CustomerId",
                                "predicate_columns": [
                                    {"raw": "c.Id", "qualifier": "c", "column": "Id"},
                                    {"raw": "o.CustomerId", "qualifier": "o", "column": "CustomerId"},
                                ],
                                "span": None,
                            }
                        ],
                        "filters": [],
                        "group_by": [],
                        "having": [],
                        "order_by": [],
                        "span": None,
                    }
                ],
            }
        ],
    }


def intermediate_payload():
    payload = parser_payload()
    payload["intermediate_tables"] = [
        {
            "name": "#stage",
            "kind": "temp",
            "columns": [{"ordinal": 1, "name": "StageId", "data_type": "int"}],
        }
    ]
    scope = payload["result_sets"][0]["scopes"][0]
    scope["projections"] = [
        {
            "ordinal": 1,
            "output_name": "StageId",
            "expression": "s.StageId",
            "is_wildcard": False,
            "wildcard_qualifier": None,
            "source_columns": [
                {"raw": "s.StageId", "qualifier": "s", "column": "StageId"}
            ],
            "span": None,
        }
    ]
    scope["table_refs"] = [
        {
            "id": "ref-stage",
            "raw_name": "#stage",
            "alias": "s",
            "kind": "temp",
            "source_scope_id": None,
            "span": None,
        }
    ]
    scope["joins"] = []
    return payload


def self_join_payload():
    payload = copy.deepcopy(parser_payload())
    scope = payload["result_sets"][0]["scopes"][0]
    scope["projections"] = [
        {
            "ordinal": 1,
            "output_name": "Id",
            "expression": "Id",
            "is_wildcard": False,
            "wildcard_qualifier": None,
            "source_columns": [{"raw": "Id", "qualifier": None, "column": "Id"}],
            "span": None,
        }
    ]
    scope["table_refs"] = [
        {"id": "ref-child", "raw_name": "dbo.Orders", "alias": "child", "kind": "table", "source_scope_id": None, "span": None},
        {"id": "ref-parent", "raw_name": "dbo.Orders", "alias": "parent", "kind": "table", "source_scope_id": None, "span": None},
    ]
    scope["joins"] = []
    return payload


def nested_root_payload():
    return {
        "analyzer_version": "scriptdom-test",
        "success": True,
        "intermediate_tables": [],
        "result_sets": [],
        "nested_calls": [
            {
                "name": "dbo.usp_Child",
                "path": "Always",
                "span": {
                    "start_line": 2,
                    "start_column": 1,
                    "end_line": 2,
                    "end_column": 20,
                    "start_offset": 40,
                    "length": 20,
                },
            }
        ],
        "diagnostics": [
            {
                "code": "NESTED_EXEC_NOT_EXPANDED",
                "severity": "warning",
                "scope": "exec:dbo.usp_Child",
                "message": "Nested procedure may return results.",
                "remediation": "Expand it.",
                "span": None,
            }
        ],
    }


class SpViewerServiceTests(unittest.TestCase):
    def test_synonym_cycle_is_reported_instead_of_recursing(self):
        item, reason = sp_viewer_service._resolve_catalog_object(
            "dbo.a",
            {},
            {"dbo.a": "dbo.b", "dbo.b": "dbo.a"},
            "dbo",
            "TestDb",
        )
        self.assertIsNone(item)
        self.assertEqual("SYNONYM_RECURSION", reason)

    def test_live_result_is_verified_only_after_sql_server_match(self):
        connection = FakeConnection()

        def parser(*_args):
            return parser_payload()

        response = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                force_refresh=True,
            ),
            parser=parser,
        )

        self.assertEqual("verified", response.status)
        self.assertEqual("database_verified", response.result_sets[0].evidence)
        self.assertEqual(["database_verified", "database_verified"], [c.evidence for c in response.result_sets[0].output_columns])
        self.assertEqual("statically_resolved", response.result_sets[0].joins[0].evidence)
        self.assertEqual("nvarchar(100)", response.result_sets[0].output_columns[1].data_type)
        self.assertTrue(all(command.lstrip().upper().startswith("SELECT") for command, _ in connection.commands))

    def test_same_database_nested_procedure_is_statically_expanded_without_exec(self):
        connection = FakeConnection()

        def parser(_source, _kind, name, _version):
            return parser_payload() if name.lower() == "dbo.usp_child" else nested_root_payload()

        response = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                force_refresh=True,
            ),
            parser=parser,
        )

        self.assertEqual(1, len(response.result_sets))
        self.assertIn("nested dbo.usp_Child", response.result_sets[0].title)
        self.assertTrue(
            any(
                item.code == "NESTED_EXEC_STATICALLY_EXPANDED"
                for item in response.diagnostics
            )
        )
        self.assertFalse(
            any(item.code == "NESTED_EXEC_NOT_EXPANDED" for item in response.diagnostics)
        )
        self.assertTrue(
            all(command.lstrip().upper().startswith("SELECT") for command, _ in connection.commands)
        )

    def test_unknown_column_stays_unresolved_even_when_ordinal_exists(self):
        connection = FakeConnection()
        connection.described_rows[0] = (1, "Missing", False, "int", None, None, None, None, None, None)

        response = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                force_refresh=True,
            ),
            parser=lambda *_args: parser_payload(unknown_column=True),
        )

        self.assertEqual("partial", response.status)
        self.assertEqual("unresolved", response.result_sets[0].output_columns[0].evidence)
        self.assertEqual(1, response.coverage.unresolved_columns)

    def test_sql_server_type_mismatch_prevents_verified_claim(self):
        connection = FakeConnection()
        connection.described_rows[0] = (
            1,
            "Id",
            False,
            "bigint",
            "TestDb",
            "dbo",
            "Orders",
            "Id",
            None,
            None,
        )

        response = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                force_refresh=True,
            ),
            parser=lambda *_args: parser_payload(),
        )

        self.assertEqual("partial", response.status)
        self.assertEqual("unresolved", response.result_sets[0].evidence)
        self.assertTrue(
            any(item.code == "FIRST_RESULT_METADATA_MISMATCH" for item in response.diagnostics)
        )

    def test_concurrent_catalog_change_rejects_mixed_metadata_snapshot(self):
        connection = FakeConnection()

        def parser(*_args):
            connection.catalog_modified_at = "2026-07-15T12:01:00"
            return parser_payload()

        with self.assertRaises(sp_viewer_service.ObjectChangedError):
            sp_viewer_service.analyze(
                connection,
                SpViewerAnalyzeRequest(
                    session_id="test",
                    object_name="dbo.usp_Report",
                    force_refresh=True,
                ),
                parser=parser,
            )

    def test_draft_is_never_promoted_to_database_verified(self):
        connection = FakeConnection()
        response = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                source_mode="draft",
                source=connection.definition.replace("Customer", "CustomerName"),
                force_refresh=True,
            ),
            parser=lambda *_args: parser_payload(),
        )
        self.assertEqual("partial", response.status)
        self.assertTrue(any(item.code == "DRAFT_NOT_DATABASE_VERIFIED" for item in response.diagnostics))
        self.assertFalse(any(column.evidence == "database_verified" for column in response.result_sets[0].output_columns))

    def test_live_and_identical_draft_sources_never_share_verified_cache_entry(self):
        connection = FakeConnection()
        live = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                force_refresh=True,
            ),
            parser=lambda *_args: parser_payload(),
        )
        draft = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                source_mode="draft",
                source=connection.definition,
            ),
            parser=lambda *_args: parser_payload(),
        )

        self.assertEqual("verified", live.status)
        self.assertEqual("partial", draft.status)
        self.assertEqual("draft", draft.object.source_mode)
        self.assertFalse(draft.cache.hit)

    def test_declared_intermediate_column_type_is_propagated_without_guessing(self):
        connection = FakeConnection()
        response = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                source_mode="draft",
                source="CREATE PROCEDURE dbo.usp_Report AS SELECT StageId FROM #stage",
                force_refresh=True,
            ),
            parser=lambda *_args: intermediate_payload(),
        )

        column = response.result_sets[0].output_columns[0]
        self.assertEqual("int", column.data_type)
        self.assertEqual("statically_resolved", column.evidence)

    def test_unqualified_self_join_column_is_ambiguous(self):
        connection = FakeConnection()
        connection.described_rows = [
            (1, "Id", False, "int", None, None, None, None, None, None)
        ]
        response = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                force_refresh=True,
            ),
            parser=lambda *_args: self_join_payload(),
        )

        column = response.result_sets[0].output_columns[0]
        self.assertEqual("unresolved", column.evidence)
        self.assertEqual(["Id"], column.unresolved_tokens)
        self.assertEqual("partial", response.status)

    def test_set_operation_does_not_claim_incomplete_branch_lineage(self):
        connection = FakeConnection()
        payload = parser_payload()
        payload["result_sets"][0]["scopes"].append(
            {
                "id": "result-1-scope-2",
                "kind": "set_branch",
                "name": None,
                "projections": [],
                "table_refs": [],
                "joins": [],
                "filters": [],
                "group_by": [],
                "having": [],
                "order_by": [],
                "span": None,
            }
        )
        response = sp_viewer_service.analyze(
            connection,
            SpViewerAnalyzeRequest(
                session_id="test",
                object_name="dbo.usp_Report",
                force_refresh=True,
            ),
            parser=lambda *_args: payload,
        )

        self.assertEqual("partial", response.status)
        self.assertTrue(
            all(
                column.evidence == "unresolved"
                for column in response.result_sets[0].output_columns
            )
        )
        self.assertTrue(
            any(
                item.code == "SET_OPERATION_BRANCH_LINEAGE_UNRESOLVED"
                for item in response.diagnostics
            )
        )


if __name__ == "__main__":
    unittest.main()
