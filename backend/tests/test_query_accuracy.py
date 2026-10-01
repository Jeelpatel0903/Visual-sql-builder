"""Static-only safety contracts for the Query Accuracy Gate foundation."""
from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from contextlib import nullcontext
from unittest import mock

from pydantic import ValidationError

from config import get_settings
from database import sqlite_store, workspace_store
from models.query_accuracy import AccuracyIntent, AccuracyPreflightRequest
from models.schemas import (
    QueryDocumentJoin,
    QueryDocumentNode,
    QueryDocumentSpan,
    QueryDocumentV2,
    QueryDocumentValidateResponse,
    QueryOutputMetadata,
)
from routers import query_accuracy
from services import feature_access_service, query_document_service
from services.query_accuracy import service, static_analysis


_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
_BINDING = {
    "installation_id": "install-test",
    "principal_key": "principal-test",
    "server_key": "server-test",
    "database_key": "database-test",
    "server_name": "sql01.example.test",
    "database_name": "Sales",
    "permission_fingerprint": None,
    "catalog_stamp": None,
    "environment": "test",
}


def _span(offset: int = 0) -> QueryDocumentSpan:
    return QueryDocumentSpan(
        start_line=1,
        start_column=offset + 1,
        end_line=1,
        end_column=offset + 2,
        start_offset=offset,
        length=1,
    )


def _node(identifier: str, table: str) -> QueryDocumentNode:
    return QueryDocumentNode.model_validate({
        "id": identifier,
        "type": "table",
        "schema": "sales",
        "table": table,
        "alias": identifier,
        "is_joined": True,
        "nolock_eligible": True,
        "has_nolock": False,
        "table_hints": [],
        "span": _span(),
    })


def _join(
    source: str,
    target: str,
    source_column: str = "CustomerId",
    target_column: str = "Id",
    *,
    join_type: str = "INNER",
) -> QueryDocumentJoin:
    predicates = (
        []
        if join_type == "CROSS"
        else [{
            "source_column": source_column,
            "target_column": target_column,
        }]
    )
    return QueryDocumentJoin(
        id=f"join-{source}-{target}",
        join_type=join_type,
        source_node=source,
        target_node=target,
        condition="" if join_type == "CROSS" else "equality",
        predicates=predicates,
        target_has_nolock=False,
        span=_span(20),
    )


def _document(
    nodes: list[QueryDocumentNode],
    joins: list[QueryDocumentJoin],
    source_hash: str = "a" * 64,
) -> QueryDocumentV2:
    return QueryDocumentV2(
        source_hash=source_hash,
        statement_type="SelectStatement",
        read_only=True,
        lossless=True,
        supports_visual_projection_edits=True,
        nodes=nodes,
        projections=[],
        joins=joins,
        clauses=[],
        parameters=[],
    )


def _relationship() -> dict:
    return {
        "id": "sales.Orders.FK_Orders_Customers",
        "name": "FK_Orders_Customers",
        "from_schema": "sales",
        "from_table": "Orders",
        "to_schema": "sales",
        "to_table": "Customers",
        "column_mappings": [{
            "ordinal": 1,
            "from_column": "CustomerId",
            "to_column": "Id",
        }],
        "source_nullable": False,
        "source_unique": False,
        "target_unique": True,
        "trusted": True,
        "cardinality": "many_to_one",
        "evidence": "database_foreign_key",
    }


def _details(table: str, *, relationships: list[dict] | None = None) -> dict:
    return {
        "table": {
            "schema": "sales",
            "name": table,
            "columns": [
                {
                    "name": "Id",
                    "is_primary_key": True,
                    "is_unique": True,
                },
                {
                    "name": "CustomerId",
                    "is_primary_key": False,
                    "is_unique": False,
                },
            ],
        },
        "relationships": relationships or [],
    }


def _analyze(
    document: QueryDocumentV2,
    catalog: dict[str, dict],
    *,
    intent: AccuracyIntent | None = None,
    output_columns: list[QueryOutputMetadata] | None = None,
) -> dict:
    return static_analysis.analyze(
        document=document,
        output_columns=output_columns or [],
        intent=intent or AccuracyIntent(),
        catalog_by_node=catalog,
        binding=_BINDING,
        parser_evidence_id="ev-parser",
        catalog_evidence_id="ev-catalog",
    )


class QueryAccuracyStaticAnalysisTests(unittest.TestCase):
    def test_many_to_one_relationship_passes_the_supported_join_check(self) -> None:
        orders = _node("orders", "Orders")
        customers = _node("customers", "Customers")
        result = _analyze(
            _document(
                [orders, customers],
                [_join("orders", "customers")],
            ),
            {
                "orders": _details("Orders", relationships=[_relationship()]),
                "customers": _details(
                    "Customers", relationships=[_relationship()]
                ),
            },
        )

        self.assertEqual("many_to_one", result["joins"][0]["classification"])
        self.assertEqual(
            "passed_supported_checks", result["gate_state"]
        )
        self.assertEqual([], result["findings"])

    def test_fk_source_metadata_wins_for_one_to_one_classification(self) -> None:
        orders = _node("orders", "Orders")
        customers = _node("customers", "Customers")
        source_relationship = {**_relationship(), "cardinality": "one_to_one"}
        result = _analyze(
            _document(
                [orders, customers],
                [_join("orders", "customers")],
            ),
            {
                "orders": _details(
                    "Orders", relationships=[source_relationship]
                ),
                # Target-side table details cannot prove FK-source uniqueness.
                "customers": _details(
                    "Customers", relationships=[_relationship()]
                ),
            },
        )

        self.assertEqual("one_to_one", result["joins"][0]["classification"])

    def test_reverse_relationship_warns_about_possible_fanout(self) -> None:
        customers = _node("customers", "Customers")
        orders = _node("orders", "Orders")
        result = _analyze(
            _document(
                [customers, orders],
                [_join("customers", "orders", "Id", "CustomerId")],
            ),
            {
                "orders": _details("Orders", relationships=[_relationship()]),
                "customers": _details(
                    "Customers", relationships=[_relationship()]
                ),
            },
        )

        self.assertEqual("one_to_many", result["joins"][0]["classification"])
        self.assertEqual("warning", result["gate_state"])
        self.assertEqual(
            "JOIN_ONE_TO_MANY_FANOUT_RISK",
            result["findings"][0]["code"],
        )
        self.assertFalse(result["findings"][0]["blocking"])

    def test_cross_join_is_static_warning_without_row_observation(self) -> None:
        left = _node("left", "Orders")
        right = _node("right", "Customers")
        result = _analyze(
            _document(
                [left, right],
                [_join("left", "right", join_type="CROSS")],
            ),
            {},
        )

        self.assertEqual("cross", result["joins"][0]["classification"])
        finding = result["findings"][0]
        self.assertEqual("JOIN_CROSS_PRODUCT_RISK", finding["code"])
        self.assertEqual("statically_proven", finding["evidence_status"])
        self.assertIn("does not observe row counts", finding["limitations"][0])

    def test_missing_relationship_metadata_is_unresolved_not_many_to_many(self) -> None:
        orders = _node("orders", "Orders")
        customers = _node("customers", "Customers")
        result = _analyze(
            _document(
                [orders, customers],
                [_join("orders", "customers")],
            ),
            {},
        )

        self.assertEqual("unresolved", result["joins"][0]["classification"])
        self.assertEqual("partial", result["gate_state"])
        self.assertNotEqual("many_to_many", result["joins"][0]["classification"])

    def test_expected_grain_requires_visible_key_coverage(self) -> None:
        orders = _node("orders", "Orders")
        output = [
            QueryOutputMetadata(
                ordinal=1,
                name="CustomerId",
                source_schema="sales",
                source_table="Orders",
                source_column="CustomerId",
            )
        ]
        result = _analyze(
            _document([orders], []),
            {"orders": _details("Orders")},
            intent=AccuracyIntent(
                expected_grain_ordinals=[1],
                checks=["grain_key_coverage"],
            ),
            output_columns=output,
        )

        self.assertEqual("warning", result["gate_state"])
        self.assertEqual(
            "EXPECTED_GRAIN_KEY_NOT_COVERED",
            result["findings"][0]["code"],
        )
        self.assertIn(
            "not proof",
            result["findings"][0]["limitations"][0],
        )

    def test_primary_key_grain_passes_with_an_explicit_limitation(self) -> None:
        orders = _node("orders", "Orders")
        result = _analyze(
            _document([orders], []),
            {"orders": _details("Orders")},
            intent=AccuracyIntent(
                expected_grain_ordinals=[1],
                checks=["grain_key_coverage"],
            ),
            output_columns=[
                QueryOutputMetadata(
                    ordinal=1,
                    name="Id",
                    source_schema="sales",
                    source_table="Orders",
                    source_column="Id",
                )
            ],
        )

        grain_check = next(
            item for item in result["checks"]
            if item["code"] == "grain_key_coverage"
        )
        self.assertEqual("passed_supported", grain_check["status"])
        self.assertIn("does not prove", grain_check["limitations"][0])

    def test_requested_future_checks_are_explicitly_not_supported(self) -> None:
        result = _analyze(
            _document([], []),
            {},
            intent=AccuracyIntent(checks=["distinct_masking"]),
        )

        check = next(
            item for item in result["checks"]
            if item["code"] == "distinct_masking"
        )
        self.assertEqual("not_supported", check["status"])
        self.assertEqual("partial", result["gate_state"])


class QueryAccuracyServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "QUERY_ACCURACY_GATE_ENABLED",
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["QUERY_ACCURACY_GATE_ENABLED"] = "true"
        get_settings.cache_clear()
        sqlite_store.init_db()
        workspace_store.init_db()
        self.session_info = {
            "server": "sql01.example.test",
            "database": "Sales",
            "environment": "test",
            "context_generation": 4,
            "user": "alice",
        }
        with self.session_scope():
            identity = feature_access_service.resolve_identity("session")
        sqlite_store.replace_feature_preferences(
            identity["key"], {"query_accuracy_gate": True}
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
            feature_access_service.sessions,
            "get",
            return_value=self.session_info,
        )

    @staticmethod
    def request(sql: str = "SELECT Id FROM sales.Orders") -> AccuracyPreflightRequest:
        return AccuracyPreflightRequest(
            sql=sql,
            source_hash=hashlib.sha256(sql.encode()).hexdigest(),
        )

    @staticmethod
    def validation(
        request: AccuracyPreflightRequest,
        *,
        verified: bool = True,
    ) -> QueryDocumentValidateResponse:
        node = _node("orders", "Orders")
        return QueryDocumentValidateResponse(
            analyzer_version="query-document-scriptdom-test-v2",
            success=verified,
            source_hash=request.source_hash,
            document=_document([node], [], request.source_hash),
            diagnostics=[],
            status="verified" if verified else "blocked",
            server_validated=verified,
            output_columns=[
                QueryOutputMetadata(
                    ordinal=1,
                    name="Id",
                    data_type="int",
                    is_nullable=False,
                    source_schema="sales",
                    source_table="Orders",
                    source_column="Id",
                )
            ],
        )

    def test_request_rejects_values_probes_scores_and_unknown_fields(self) -> None:
        base = {
            "sql": "SELECT Id FROM sales.Orders",
            "source_hash": "a" * 64,
        }
        for field, value in (
            ("values", {"secret": "classified"}),
            ("probe", True),
            ("score", 100),
        ):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                AccuracyPreflightRequest.model_validate({
                    **base,
                    field: value,
                })
        with self.assertRaises(ValidationError):
            AccuracyPreflightRequest.model_validate({
                **base,
                "intent": {"checks": []},
            })

    def test_deployment_flag_off_hides_and_blocks_preflight(self) -> None:
        os.environ["QUERY_ACCURACY_GATE_ENABLED"] = "false"
        get_settings.cache_clear()
        with self.session_scope():
            preferences = feature_access_service.get_preferences("session")
            with self.assertRaises(ValueError):
                feature_access_service.update_preferences(
                    "session", {"query_accuracy_gate": True}
                )
            with self.assertRaises(service.QueryAccuracyError) as raised:
                service.preflight("session", self.request())

        self.assertNotIn(
            "query_accuracy_gate",
            {item["key"] for item in preferences["features"]},
        )
        self.assertEqual(403, raised.exception.status)
        self.assertEqual(
            "QUERY_ACCURACY_GATE_DISABLED", raised.exception.code
        )

    def test_principal_preference_is_enforced_by_service(self) -> None:
        with self.session_scope():
            identity = feature_access_service.resolve_identity("session")
        sqlite_store.replace_feature_preferences(
            identity["key"], {"query_accuracy_gate": False}
        )
        with (
            self.session_scope(),
            self.assertRaises(service.QueryAccuracyError) as raised,
        ):
            service.preflight("session", self.request())

        self.assertEqual(403, raised.exception.status)
        self.assertEqual(
            "QUERY_ACCURACY_GATE_DISABLED", raised.exception.code
        )

    def test_stale_source_is_rejected_before_validation(self) -> None:
        request = self.request()
        request.source_hash = "b" * 64
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service, "validate"
            ) as validate,
            self.assertRaises(service.QueryAccuracyError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual(409, raised.exception.status)
        self.assertEqual("STALE_ACCURACY_SOURCE", raised.exception.code)
        validate.assert_not_called()

    def test_database_validation_is_required(self) -> None:
        request = self.request()
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "validate",
                return_value=self.validation(request, verified=False),
            ),
            self.assertRaises(service.QueryAccuracyError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual(422, raised.exception.status)
        self.assertEqual(
            "QUERY_ACCURACY_VALIDATION_REQUIRED", raised.exception.code
        )

    def test_context_switch_during_validation_invalidates_preflight(self) -> None:
        request = self.request()
        changed_info = {**self.session_info, "database": "Archive"}
        changed_info["context_generation"] = 5
        changed_binding = {
            **_BINDING,
            "database_key": "archive-database",
            "database_name": "Archive",
        }
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "validate",
                return_value=self.validation(request),
            ),
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                side_effect=[
                    (self.session_info, {**_BINDING}),
                    (changed_info, changed_binding),
                ],
            ),
            self.assertRaises(service.QueryAccuracyError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual(409, raised.exception.status)
        self.assertEqual(
            "QUERY_ACCURACY_CONTEXT_CHANGED", raised.exception.code
        )

    def test_session_expiry_during_catalog_read_fails_closed(self) -> None:
        request = self.request()
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "validate",
                return_value=self.validation(request),
            ),
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(self.session_info, {**_BINDING}),
            ),
            mock.patch.object(
                service.sessions,
                "connection_scope",
                side_effect=KeyError("expired"),
            ),
            self.assertRaises(service.QueryAccuracyError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual(401, raised.exception.status)
        self.assertEqual("DATABASE_SESSION_EXPIRED", raised.exception.code)

    def test_successful_preflight_contains_evidence_not_sql_rows_or_score(self) -> None:
        request = self.request()
        validation = self.validation(request)
        binding = {**_BINDING}
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service, "validate", return_value=validation
            ),
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(self.session_info, binding),
            ),
            mock.patch.object(
                service.sessions,
                "connection_scope",
                return_value=nullcontext(object()),
            ),
            mock.patch.object(
                service.schema_service,
                "catalogue_stamp",
                return_value="catalog-v1",
            ),
            mock.patch.object(
                service.schema_service,
                "catalogue_table_details",
                return_value=_details("Orders"),
            ),
        ):
            response = service.preflight("session", request)

        public = response.model_dump(mode="json")
        serialized = str(public).casefold()
        self.assertEqual("passed_supported_checks", response.gate_state)
        self.assertEqual("catalog-v1", response.binding.catalog_stamp)
        self.assertFalse(response.coverage.population_known)
        self.assertFalse(response.runtime_observation.supported)
        self.assertEqual(0, response.runtime_observation.estimated_probe_count)
        self.assertNotIn("'sql'", serialized)
        self.assertNotIn("'rows'", serialized)
        self.assertNotIn("'score'", serialized)
        self.assertTrue(
            all(not finding.blocking for finding in response.findings)
        )
        self.assertIn(
            "did not execute a query probe",
            " ".join(response.limitations),
        )

    def test_parser_outage_returns_stable_retryable_error(self) -> None:
        request = self.request()
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "validate",
                side_effect=(
                    query_document_service.QueryParserUnavailableError(
                        "version mismatch"
                    )
                ),
            ),
            self.assertRaises(service.QueryAccuracyError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual(503, raised.exception.status)
        self.assertEqual(
            "QUERY_ACCURACY_PARSER_UNAVAILABLE", raised.exception.code
        )
        self.assertTrue(raised.exception.retryable)

    def test_accuracy_runtime_contract_routes_are_registered(self) -> None:
        self.assertEqual(
            {
                "/api/query-accuracy/preflight",
                "/api/query-accuracy/confirmations",
                "/api/query-accuracy/runs",
                "/api/query-accuracy/runs/{run_id}",
                "/api/query-accuracy/runs/{run_id}/report",
            },
            {route.path for route in query_accuracy.router.routes},
        )


if __name__ == "__main__":
    unittest.main()
