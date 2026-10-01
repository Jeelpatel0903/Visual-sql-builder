"""Phase 1 safety contracts for Typed Query Parameter discovery."""
from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from unittest import mock

from pydantic import ValidationError

from config import get_settings
from database import sqlite_store
from models.query_parameters import (
    ParserParameterBindResponse,
    QueryParameterDiscoverRequest,
    QueryParameterDiscoveryResponse,
    QueryParameterRunRequest,
    QueryParameterValidateRequest,
)
from models.schemas import (
    QueryDocumentParseRequest,
    QueryDocumentResponse,
    QueryOutputMetadata,
)
from routers import query, query_parameters
from services import (
    feature_access_service,
    query_document_service,
    query_parameter_service,
)


_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


class QueryParameterTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "QUERY_PARAMETERS_ENABLED",
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["QUERY_PARAMETERS_ENABLED"] = "true"
        get_settings.cache_clear()
        sqlite_store.init_db()
        self.session = {
            "server": "sql01.example.test",
            "database": "Sales",
            "environment": "test",
            "context_generation": 3,
            "user": "alice",
        }
        with self.session_scope():
            self.identity = feature_access_service.resolve_identity("session")
        sqlite_store.replace_feature_preferences(
            self.identity["key"], {"query_parameters": True}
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
            feature_access_service.sessions, "get", return_value=self.session
        )

    @staticmethod
    def parser_payload(*, unsupported: bool = False) -> dict:
        sql = "SELECT @FromDate WHERE @FromDate < @ToDate"
        diagnostic = (
            [
                {
                    "code": "QUERY_PARAMETER_CONTEXT_UNSUPPORTED",
                    "severity": "error",
                    "blocking": True,
                    "message": "A parameter is used in an unsupported context.",
                    "remediation": "Use scalar value positions.",
                    "span": {
                        "start_line": 1,
                        "start_column": 8,
                        "end_line": 1,
                        "end_column": 17,
                        "start_offset": 7,
                        "length": 9,
                    },
                }
            ]
            if unsupported
            else []
        )
        return {
            "analyzer_version": "query-document-scriptdom-test-v2",
            "success": not unsupported,
            "source_hash": hashlib.sha256(sql.encode()).hexdigest(),
            "document": {
                "source_hash": hashlib.sha256(sql.encode()).hexdigest(),
                "statement_type": "SelectStatement",
                "read_only": True,
                "lossless": True,
                "supports_visual_projection_edits": True,
                "nodes": [],
                "projections": [],
                "joins": [],
                "clauses": [],
                "parameters": [
                    {
                        "name": "@FromDate",
                        "canonical_name": "fromdate",
                        "occurrences": [
                            {
                                "ordinal": 0,
                                "span": {
                                    "start_line": 1,
                                    "start_column": 8,
                                    "end_line": 1,
                                    "end_column": 17,
                                    "start_offset": 7,
                                    "length": 9,
                                },
                                "context": "projection",
                                "allowed_context": not unsupported,
                            },
                            {
                                "ordinal": 1,
                                "span": {
                                    "start_line": 1,
                                    "start_column": 24,
                                    "end_line": 1,
                                    "end_column": 33,
                                    "start_offset": 23,
                                    "length": 9,
                                },
                                "context": "predicate",
                                "allowed_context": True,
                            },
                        ],
                        "contexts": ["projection", "predicate"],
                        "external": True,
                        "allowed_context": not unsupported,
                    }
                ],
            },
            "diagnostics": diagnostic,
        }

    def test_discovery_requests_ast_analysis_and_returns_no_source_or_values(
        self,
    ) -> None:
        captured: dict = {}

        def parser_request(path: str, body: dict) -> dict:
            captured.update({"path": path, "body": body})
            return self.parser_payload()

        with (
            mock.patch.object(
                query_document_service, "_server_context", return_value=(16, 160)
            ),
            mock.patch.object(
                query_document_service,
                "_parser_request",
                side_effect=parser_request,
            ),
        ):
            response = query_document_service.discover_parameters(
                QueryParameterDiscoverRequest(
                    sql="SELECT @FromDate WHERE @FromDate < @ToDate",
                    consistency_mode="exact",
                ),
                "session",
            )

        self.assertEqual("/query/parse", captured["path"])
        self.assertTrue(captured["body"]["discover_parameters"])
        self.assertEqual(16, captured["body"]["server_major_version"])
        self.assertEqual("statically_proven", response.evidence_status)
        self.assertEqual("fromdate", response.parameters[0].canonical_name)
        self.assertEqual([0, 1], [
            item.ordinal for item in response.parameters[0].occurrences
        ])
        public = response.model_dump(mode="json")
        self.assertNotIn("sql", public)
        self.assertNotIn("values", public)

    def test_unsupported_parameter_context_is_never_proven(self) -> None:
        with (
            mock.patch.object(
                query_document_service, "_server_context", return_value=(16, 160)
            ),
            mock.patch.object(
                query_document_service,
                "_parser_request",
                return_value=self.parser_payload(unsupported=True),
            ),
        ):
            response = query_document_service.discover_parameters(
                QueryParameterDiscoverRequest(sql="SELECT @Rows"),
                "session",
            )

        self.assertFalse(response.success)
        self.assertEqual("unresolved", response.evidence_status)
        self.assertTrue(response.diagnostics[0].blocking)

    def test_old_parser_contract_fails_closed(self) -> None:
        payload = self.parser_payload()
        payload["document"].pop("parameters")
        with (
            mock.patch.object(
                query_document_service, "_server_context", return_value=(16, 160)
            ),
            mock.patch.object(
                query_document_service,
                "_parser_request",
                return_value=payload,
            ),
            self.assertRaises(
                query_document_service.QueryParserUnavailableError
            ),
        ):
            query_document_service.discover_parameters(
                QueryParameterDiscoverRequest(sql="SELECT @Value"),
                "session",
            )

    def test_request_contract_rejects_runtime_values_and_unknown_fields(self) -> None:
        with self.assertRaises(ValidationError):
            QueryParameterDiscoverRequest.model_validate(
                {"sql": "SELECT @Secret", "values": {"secret": "classified"}}
            )

    def test_deployment_flag_off_hides_and_blocks_discovery(self) -> None:
        os.environ["QUERY_PARAMETERS_ENABLED"] = "false"
        get_settings.cache_clear()
        with self.session_scope():
            preferences = feature_access_service.get_preferences("session")
            with self.assertRaises(ValueError):
                feature_access_service.update_preferences(
                    "session", {"query_parameters": True}
                )
            with self.assertRaises(query_parameter_service.QueryParameterError) as raised:
                query_parameter_service.discover(
                    "session",
                    QueryParameterDiscoverRequest(sql="SELECT @Value"),
                )

        self.assertNotIn(
            "query_parameters",
            {item["key"] for item in preferences["features"]},
        )
        self.assertEqual(403, raised.exception.status)
        self.assertEqual("QUERY_PARAMETERS_DISABLED", raised.exception.code)

    def test_principal_preference_is_enforced_by_service(self) -> None:
        sqlite_store.replace_feature_preferences(
            self.identity["key"], {"query_parameters": False}
        )
        with self.session_scope():
            with self.assertRaises(query_parameter_service.QueryParameterError) as raised:
                query_parameter_service.discover(
                    "session",
                    QueryParameterDiscoverRequest(sql="SELECT @Value"),
                )
        self.assertEqual("QUERY_PARAMETERS_DISABLED", raised.exception.code)

    def test_enabled_service_returns_the_typed_discovery_contract(self) -> None:
        expected = QueryParameterDiscoveryResponse.model_validate({
            "analyzer_version": "test",
            "success": True,
            "source_hash": "a" * 64,
            "evidence_status": "statically_proven",
            "parameters": [],
            "diagnostics": [],
        })
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "discover_parameters",
                return_value=expected,
            ),
        ):
            response = query_parameter_service.discover(
                "session",
                QueryParameterDiscoverRequest(sql="SELECT @Value"),
            )
        self.assertIs(expected, response)

    def test_parser_outage_returns_stable_retryable_error(self) -> None:
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "discover_parameters",
                side_effect=query_document_service.QueryParserUnavailableError(
                    "version mismatch"
                ),
            ),
            self.assertRaises(query_parameter_service.QueryParameterError) as raised,
        ):
            query_parameter_service.discover(
                "session",
                QueryParameterDiscoverRequest(sql="SELECT @Value"),
            )

        self.assertEqual(503, raised.exception.status)
        self.assertEqual(
            "QUERY_PARAMETER_PARSER_UNAVAILABLE", raised.exception.code
        )
        self.assertTrue(raised.exception.retryable)

    def test_enabled_feature_extends_normal_parse_with_discovery(self) -> None:
        expected = QueryDocumentResponse(
            analyzer_version="test",
            success=False,
            source_hash="a" * 64,
            document=None,
            diagnostics=[],
        )
        with (
            mock.patch.object(query, "_require_query_builder"),
            mock.patch.object(
                query.feature_access_service, "is_enabled", return_value=True
            ),
            mock.patch.object(
                query.query_document_service, "parse", return_value=expected
            ) as parser,
        ):
            response = query.parse_query(
                QueryDocumentParseRequest(
                    session_id="session",
                    sql="SELECT @Value",
                    consistency_mode="exact",
                )
            )

        self.assertIs(expected, response)
        self.assertTrue(parser.call_args.kwargs["discover_parameters"])

    def test_validation_and_parameterized_run_routes_are_registered(self) -> None:
        self.assertEqual(
            {
                "/api/query-parameters/discover",
                "/api/query-parameters/validate",
                "/api/query-parameters/runs",
                "/api/query-parameters/profiles",
                "/api/query-parameters/profiles/{profile_id}",
                "/api/query-parameters/profiles/{profile_id}/compatibility",
                "/api/query-parameters/profiles/{profile_id}/duplicate",
            },
            {route.path for route in query_parameters.router.routes},
        )

    @staticmethod
    def typed_request(*, run: bool = False):
        model = QueryParameterRunRequest if run else QueryParameterValidateRequest
        return model.model_validate({
            "sql": (
                "SELECT * FROM dbo.Orders "
                "WHERE CreatedAt >= @FromDate AND Status IN (@Statuses) "
                "AND UpdatedAt >= @fromdate"
            ),
            "consistency_mode": "exact",
            "definitions": [
                {
                    "id": "from",
                    "name": "@FromDate",
                    "type": {"sql_name": "date"},
                    "nullable": False,
                    "required": True,
                },
                {
                    "id": "statuses",
                    "name": "@Statuses",
                    "type": {"sql_name": "nvarchar", "length": 20},
                    "nullable": False,
                    "required": True,
                    "is_list": True,
                    "sensitive": True,
                },
            ],
            "values": {
                "fromdate": {"state": "value", "value": "2026-01-01"},
                "@STATUSES": {
                    "state": "value",
                    "value": ["Open", "Ready"],
                },
            },
            **({"max_rows": 50} if run else {}),
        })

    @staticmethod
    def binding_payload() -> ParserParameterBindResponse:
        source = (
            "SELECT * FROM dbo.Orders "
            "WHERE CreatedAt >= @FromDate AND Status IN (@Statuses) "
            "AND UpdatedAt >= @fromdate"
        )
        return ParserParameterBindResponse.model_validate({
            "analyzer_version": "test",
            "success": True,
            "source_hash": hashlib.sha256(source.encode()).hexdigest(),
            "executable_source": (
                "SELECT * FROM dbo.Orders "
                "WHERE CreatedAt >= ? AND Status IN (?, ?) "
                "AND UpdatedAt >= ?"
            ),
            "ordered_bindings": [
                {"position": 0, "canonical_name": "fromdate", "list_index": None},
                {"position": 1, "canonical_name": "statuses", "list_index": 0},
                {"position": 2, "canonical_name": "statuses", "list_index": 1},
                {"position": 3, "canonical_name": "fromdate", "list_index": None},
            ],
            "changed_ranges": [],
            "diagnostics": [],
            "semantic_equivalence": True,
            "equivalence_status": "scriptdom_external_parameter_occurrences",
        })

    def test_validation_uses_structured_declarations_and_exposes_no_values(
        self,
    ) -> None:
        captured: dict = {}

        def describe(connection, sql, declarations):
            del connection
            captured.update({"sql": sql, "declarations": declarations})
            return [
                QueryOutputMetadata(
                    ordinal=1,
                    name="Id",
                    data_type="int",
                    is_nullable=False,
                )
            ]

        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "bind_parameters",
                return_value=self.binding_payload(),
            ),
            mock.patch.object(
                query_document_service,
                "_describe_first_result_set",
                side_effect=describe,
            ),
            mock.patch.object(
                query_parameter_service.sessions,
                "connection_scope",
            ) as scope,
        ):
            scope.return_value.__enter__.return_value = object()
            response = query_parameter_service.validate(
                "session", self.typed_request()
            )

        self.assertTrue(response.success)
        self.assertEqual("database_verified", response.evidence_status)
        self.assertEqual(4, response.marker_count)
        self.assertIn("@FromDate date", captured["declarations"])
        self.assertIn("@Statuses nvarchar(20)", captured["declarations"])
        public = response.model_dump_json()
        self.assertNotIn("2026-01-01", public)
        self.assertNotIn("Open", public)
        self.assertNotIn("executable_source", public)

    def test_run_binds_converted_values_in_parser_occurrence_order(self) -> None:
        captured: dict = {}

        def create(**kwargs):
            captured.update(kwargs)
            return {"id": "run-1", "status": "queued"}

        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "bind_parameters",
                return_value=self.binding_payload(),
            ),
            mock.patch.object(
                query_document_service,
                "_describe_first_result_set",
                return_value=[],
            ),
            mock.patch.object(
                query_parameter_service.sessions,
                "connection_scope",
            ) as scope,
            mock.patch.object(
                query_parameter_service.query_run_service,
                "create",
                side_effect=create,
            ),
            mock.patch.object(
                query_parameter_service.feature_access_service,
                "is_enabled",
                side_effect=lambda _session_id, key: key != "result_workbench",
            ),
        ):
            scope.return_value.__enter__.return_value = object()
            response = query_parameter_service.run(
                "session", self.typed_request(run=True)
            )

        self.assertEqual("run-1", response["id"])
        self.assertEqual(
            [
                "2026-01-01",
                "Open",
                "Ready",
                "2026-01-01",
            ],
            [
                value.isoformat() if hasattr(value, "isoformat") else value
                for value in captured["bound_values"]
            ],
        )
        self.assertNotIn("Open", captured["sql"])
        self.assertEqual(4, captured["sql"].count("?"))

    def test_invalid_values_are_sanitized_by_parameter_name(self) -> None:
        request = self.typed_request(run=True)
        request.values["fromdate"].value = "not-a-date"
        with (
            self.session_scope(),
            self.assertRaises(query_parameter_service.QueryParameterError) as raised,
        ):
            query_parameter_service.run("session", request)
        self.assertEqual("QUERY_PARAMETER_VALUE_INVALID", raised.exception.code)
        self.assertIn("@FromDate", raised.exception.message)
        self.assertNotIn("not-a-date", raised.exception.message)


if __name__ == "__main__":
    unittest.main()
