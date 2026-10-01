"""Static capability and safety contracts for Query Performance Lab."""
from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from unittest import mock

from pydantic import ValidationError

from config import get_settings
from database import sqlite_store, workspace_store
from models.query_performance import (
    PerformanceCapabilityReport,
    PerformancePreflightRequest,
)
from models.schemas import (
    QueryDocumentJoin,
    QueryDocumentNode,
    QueryDocumentParseRequest,
    QueryDocumentSpan,
    QueryDocumentV2,
    QueryOutputMetadata,
    QueryPerformanceSignal,
    QueryDocumentValidateResponse,
)
from routers import query_performance
from services import feature_access_service, query_document_service
from services.query_performance import capabilities, service, static_analysis


_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
_BINDING = {
    "installation_id": "installation-test",
    "principal_key": "principal-test",
    "server_key": "server-test",
    "database_key": "database-test",
    "server_name": "sql01.example.test",
    "database_name": "Sales",
    "permission_fingerprint": None,
    "catalog_stamp": "catalog-v1",
    "environment": "test",
}


def _span(offset: int = 0, length: int = 10) -> QueryDocumentSpan:
    return QueryDocumentSpan(
        start_line=1,
        start_column=offset + 1,
        end_line=1,
        end_column=offset + length + 1,
        start_offset=offset,
        length=length,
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


def _document(
    source_hash: str,
    *,
    signal: bool = False,
    cross_join: bool = False,
) -> QueryDocumentV2:
    nodes = [_node("customers", "Customers")]
    joins: list[QueryDocumentJoin] = []
    if cross_join:
        nodes.append(_node("orders", "Orders"))
        joins.append(QueryDocumentJoin(
            id="join-1",
            join_type="CROSS",
            source_node="customers",
            target_node="orders",
            condition="",
            predicates=[],
            target_has_nolock=False,
            span=_span(30, 20),
        ))
    signals = (
        [
            QueryPerformanceSignal(
                code="LEADING_WILDCARD_LITERAL",
                severity="warning",
                explanation=(
                    "A column LIKE predicate starts with a literal wildcard."
                ),
                recommendation=(
                    "Review whether prefix-search semantics are valid."
                ),
                span=_span(50, 18),
                limitations=[
                    "Static structure does not prove the chosen execution plan."
                ],
            )
        ]
        if signal
        else []
    )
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
        performance_signals=signals,
    )


def _capability_item(
    *,
    status: str = "available",
    available: bool = True,
    implemented: bool = True,
) -> dict:
    return {
        "status": status,
        "available": available,
        "implemented": implemented,
        "permission_required": None,
        "permission_granted": None,
        "reason": "",
        "limitations": [],
    }


def _capability_report() -> PerformanceCapabilityReport:
    return PerformanceCapabilityReport.model_validate({
        "scope": _BINDING,
        "context_generation": 4,
        "engine": "sqlserver",
        "edition": "Developer Edition",
        "product_version": "16.0.1000",
        "engine_edition": 3,
        "server_major_version": 16,
        "compatibility_level": 160,
        "platform": "sqlserver",
        "parser_version": "query-document-test",
        "capabilities": {
            "parser": _capability_item(),
            "static_analysis": _capability_item(),
            "estimated_plan": _capability_item(
                status="available",
                available=True,
                implemented=True,
            ),
            "actual_plan": _capability_item(
                status="disabled_by_policy",
                available=False,
                implemented=False,
            ),
            "query_store": _capability_item(
                status="not_implemented",
                available=False,
                implemented=False,
            ),
            "wait_statistics": _capability_item(
                status="not_implemented",
                available=False,
                implemented=False,
            ),
            "index_metadata": _capability_item(),
            "statistics_metadata": _capability_item(),
        },
        "query_store_state": {
            "actual_state": "READ_WRITE",
            "desired_state": "READ_WRITE",
            "capture_mode": "AUTO",
            "wait_stats_capture_mode": "ON",
            "readonly_reason": 0,
            "interval_length_minutes": 60,
            "limitations": [],
        },
        "policy": {
            "deployment_enabled": True,
            "principal_enabled": True,
            "environment": "test",
            "estimated_plan_environment_allowed": True,
            "actual_plan_operator_enabled": False,
            "actual_plan_confirmation_required": True,
            "ordinary_run_unchanged": True,
        },
        "limits": {
            "max_plan_bytes": 10_485_760,
            "max_operators": 100_000,
            "estimated_timeout_seconds": 15,
            "actual_timeout_seconds": 60,
            "query_store_history_days": 30,
            "max_query_store_intervals": 1_000,
            "history_retention_days": 30,
            "history_max_runs": 200,
            "max_static_signals": 100,
        },
        "limitations": [],
        "captured_at": "2026-07-29T12:00:00Z",
    })


class _CapabilityCursor:
    def __init__(self, rows: list[tuple]) -> None:
        self.rows = rows
        self.closed = False

    def execute(self, _sql: str):
        return self

    def fetchone(self):
        return self.rows.pop(0)

    def close(self) -> None:
        self.closed = True


class _CapabilityConnection:
    def __init__(self, rows: list[tuple]) -> None:
        self.cursor_value = _CapabilityCursor(rows)

    def cursor(self) -> _CapabilityCursor:
        return self.cursor_value


def _all_keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {
            key
            for nested in value.values()
            for key in _all_keys(nested)
        }
    if isinstance(value, list):
        return {
            key for nested in value for key in _all_keys(nested)
        }
    return set()


class PerformanceStaticAndCapabilityTests(unittest.TestCase):
    def test_static_findings_are_nonblocking_and_evidence_limited(self) -> None:
        result = static_analysis.analyze(
            document=_document("a" * 64, signal=True, cross_join=True),
            binding=_BINDING,
            parser_evidence_id="evidence-parser",
        )

        self.assertEqual("warning", result["status"])
        self.assertEqual(
            {"LEADING_WILDCARD_LITERAL", "CROSS_JOIN_WORK_RISK"},
            {item["code"] for item in result["findings"]},
        )
        self.assertTrue(
            all(not item["blocking"] for item in result["findings"])
        )
        unsupported = {
            item["code"]
            for item in result["checks"]
            if item["status"] == "not_supported"
        }
        self.assertEqual(
            {"implicit_conversion", "index_coverage"}, unsupported
        )
        self.assertFalse(result["coverage"]["runtime_observed"])

    def test_no_signal_passes_only_the_two_supported_static_checks(self) -> None:
        result = static_analysis.analyze(
            document=_document("a" * 64),
            binding=_BINDING,
            parser_evidence_id="evidence-parser",
        )

        self.assertEqual("ready_static", result["status"])
        self.assertEqual(2, result["coverage"]["supported_checks"])
        self.assertEqual(2, result["coverage"]["unsupported_checks"])

    def test_capability_provider_separates_permissions_policy_and_implementation(
        self,
    ) -> None:
        connection = _CapabilityConnection([
            (
                "Developer Edition",
                "16.0.1000",
                3,
                16,
                160,
                1,
                0,
                1,
                0,
                0,
                0,
            ),
            ("READ_WRITE", "READ_WRITE", "AUTO", "ON", 0, 60),
        ])
        report = capabilities.read(
            connection,
            scope={**_BINDING},
            context_generation=4,
            parser_available=True,
            parser_version="parser-test",
            parser_reason="",
        )

        self.assertEqual(
            "available",
            report["capabilities"]["estimated_plan"]["status"],
        )
        self.assertTrue(
            report["capabilities"]["estimated_plan"]["implemented"]
        )
        self.assertTrue(
            report["capabilities"]["estimated_plan"]["permission_granted"]
        )
        self.assertEqual(
            "disabled_by_policy",
            report["capabilities"]["actual_plan"]["status"],
        )
        self.assertEqual(
            "partial", report["capabilities"]["index_metadata"]["status"]
        )
        self.assertEqual(
            "READ_WRITE", report["query_store_state"]["actual_state"]
        )
        self.assertTrue(connection.cursor_value.closed)

    def test_estimated_capability_is_policy_disabled_in_production(
        self,
    ) -> None:
        connection = _CapabilityConnection([
            (
                "Enterprise Edition",
                "16.0.1000",
                3,
                16,
                160,
                1,
                1,
                0,
                0,
                0,
                0,
            ),
        ])
        report = capabilities.read(
            connection,
            scope={**_BINDING, "environment": "production"},
            context_generation=4,
            parser_available=True,
            parser_version="parser-test",
            parser_reason="",
        )

        estimated = report["capabilities"]["estimated_plan"]
        self.assertEqual("disabled_by_policy", estimated["status"])
        self.assertFalse(estimated["available"])
        self.assertTrue(estimated["implemented"])
        self.assertTrue(estimated["permission_granted"])
        self.assertFalse(
            report["policy"]["estimated_plan_environment_allowed"]
        )

    def test_parser_request_uses_explicit_performance_discovery_contract(
        self,
    ) -> None:
        captured: dict = {}
        source_hash = hashlib.sha256(b"SELECT 1").hexdigest()

        def parser_request(path: str, body: dict) -> dict:
            captured.update({"path": path, "body": body})
            return {
                "analyzer_version": "query-document-test",
                "success": True,
                "source_hash": source_hash,
                "document": _document(source_hash).model_dump(
                    mode="json", by_alias=True
                ),
                "diagnostics": [],
            }

        with (
            mock.patch.object(
                query_document_service,
                "_server_context",
                return_value=(16, 160),
            ),
            mock.patch.object(
                query_document_service,
                "_parser_request",
                side_effect=parser_request,
            ),
        ):
            parsed = query_document_service.parse(
                QueryDocumentParseRequest(
                    sql="SELECT 1", consistency_mode="exact"
                ),
                discover_performance=True,
            )

        self.assertTrue(parsed.success)
        self.assertEqual("/query/parse", captured["path"])
        self.assertTrue(captured["body"]["discover_performance"])

    def test_old_parser_contract_fails_closed_for_performance_discovery(
        self,
    ) -> None:
        source_hash = hashlib.sha256(b"SELECT 1").hexdigest()
        document = _document(source_hash).model_dump(
            mode="json", by_alias=True
        )
        document.pop("performance_signals")
        with (
            mock.patch.object(
                query_document_service,
                "_server_context",
                return_value=(16, 160),
            ),
            mock.patch.object(
                query_document_service,
                "_parser_request",
                return_value={
                    "analyzer_version": "old-parser",
                    "success": True,
                    "source_hash": source_hash,
                    "document": document,
                    "diagnostics": [],
                },
            ),
            self.assertRaises(
                query_document_service.QueryParserUnavailableError
            ),
        ):
            query_document_service.parse(
                QueryDocumentParseRequest(
                    sql="SELECT 1", consistency_mode="exact"
                ),
                discover_performance=True,
            )


class QueryPerformanceServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "QUERY_PERFORMANCE_LAB_ENABLED",
                "QUERY_PERFORMANCE_ACTUAL_PLAN_ENABLED",
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["QUERY_PERFORMANCE_LAB_ENABLED"] = "true"
        os.environ["QUERY_PERFORMANCE_ACTUAL_PLAN_ENABLED"] = "false"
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
            identity["key"], {"query_performance_lab": True}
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
    def request(
        sql: str = "SELECT Id FROM sales.Customers"
    ) -> PerformancePreflightRequest:
        return PerformancePreflightRequest(
            sql=sql,
            source_hash=hashlib.sha256(sql.encode()).hexdigest(),
        )

    @staticmethod
    def validation(
        request: PerformancePreflightRequest,
        *,
        verified: bool = True,
        signal: bool = True,
    ) -> QueryDocumentValidateResponse:
        return QueryDocumentValidateResponse(
            analyzer_version="query-document-test",
            success=verified,
            source_hash=request.source_hash,
            document=_document(request.source_hash, signal=signal),
            diagnostics=[],
            status="verified" if verified else "blocked",
            server_validated=verified,
            server_major_version=16,
            compatibility_level=160,
            output_columns=[
                QueryOutputMetadata(
                    ordinal=1,
                    name="Id",
                    data_type="int",
                    is_nullable=False,
                    source_schema="sales",
                    source_table="Customers",
                    source_column="Id",
                )
            ],
        )

    def test_request_rejects_values_plan_xml_and_client_capabilities(self) -> None:
        base = {
            "sql": "SELECT 1",
            "source_hash": "a" * 64,
        }
        for field, value in (
            ("values", {"secret": "classified"}),
            ("plan_xml", "<ShowPlanXML />"),
            ("capabilities", {"showplan": True}),
        ):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                PerformancePreflightRequest.model_validate({
                    **base,
                    field: value,
                })

    def test_deployment_flag_off_hides_and_blocks(self) -> None:
        os.environ["QUERY_PERFORMANCE_LAB_ENABLED"] = "false"
        get_settings.cache_clear()
        with self.session_scope():
            preferences = feature_access_service.get_preferences("session")
            with self.assertRaises(ValueError):
                feature_access_service.update_preferences(
                    "session", {"query_performance_lab": True}
                )
            with self.assertRaises(service.QueryPerformanceError) as raised:
                service.preflight("session", self.request())

        self.assertNotIn(
            "query_performance_lab",
            {item["key"] for item in preferences["features"]},
        )
        self.assertEqual(403, raised.exception.status)
        self.assertEqual(
            "QUERY_PERFORMANCE_LAB_DISABLED", raised.exception.code
        )

    def test_principal_preference_is_enforced(self) -> None:
        with self.session_scope():
            identity = feature_access_service.resolve_identity("session")
        sqlite_store.replace_feature_preferences(
            identity["key"], {"query_performance_lab": False}
        )
        with (
            self.session_scope(),
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.get_capabilities("session")

        self.assertEqual(403, raised.exception.status)

    def test_stale_source_is_rejected_before_validation(self) -> None:
        request = self.request()
        request.source_hash = "b" * 64
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service, "validate"
            ) as validate,
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual("STALE_PERFORMANCE_SOURCE", raised.exception.code)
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
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual(422, raised.exception.status)
        self.assertEqual(
            "QUERY_PERFORMANCE_VALIDATION_REQUIRED", raised.exception.code
        )

    def test_context_switch_during_validation_invalidates_preflight(self) -> None:
        request = self.request()
        changed_info = {
            **self.session_info,
            "database": "Archive",
            "context_generation": 5,
        }
        changed_binding = {
            **_BINDING,
            "database_name": "Archive",
            "database_key": "archive-key",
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
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual(
            "QUERY_PERFORMANCE_CONTEXT_CHANGED", raised.exception.code
        )

    def test_successful_preflight_returns_no_sql_rows_values_or_plan_xml(
        self,
    ) -> None:
        request = self.request()
        report = _capability_report()
        with (
            self.session_scope(),
            mock.patch.object(
                query_document_service,
                "validate",
                return_value=self.validation(request),
            ) as validate,
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(self.session_info, {**_BINDING}),
            ),
            mock.patch.object(
                service,
                "_database_capabilities",
                return_value=report,
            ),
        ):
            response = service.preflight("session", request)

        validate.assert_called_once()
        self.assertTrue(
            validate.call_args.kwargs["discover_performance"]
        )
        public = response.model_dump(mode="json")
        self.assertTrue(
            {"sql", "rows", "values", "xml", "plan_xml"}.isdisjoint(
                _all_keys(public)
            )
        )
        self.assertEqual("warning", response.status)
        self.assertFalse(response.coverage.runtime_observed)
        self.assertTrue(
            all(not finding.blocking for finding in response.findings)
        )
        self.assertTrue(
            response.capabilities.policy.ordinary_run_unchanged
        )
        self.assertIn(
            "no SHOWPLAN", " ".join(response.limitations)
        )

    def test_parser_outage_has_stable_retryable_error(self) -> None:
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
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.preflight("session", request)

        self.assertEqual(503, raised.exception.status)
        self.assertEqual(
            "QUERY_PERFORMANCE_PARSER_UNAVAILABLE", raised.exception.code
        )
        self.assertTrue(raised.exception.retryable)

    def test_only_current_rollout_routes_are_registered(
        self,
    ) -> None:
        self.assertEqual(
            {
                "/api/query-performance/capabilities",
                "/api/query-performance/preflight",
                "/api/query-performance/estimated-plan",
                "/api/query-performance/actual-plan/preflight",
                "/api/query-performance/actual-plan/confirmations",
                "/api/query-performance/actual-plan",
                "/api/query-performance/query-store/matches",
                "/api/query-performance/runs",
                "/api/query-performance/runs/{capture_id}",
                "/api/query-performance/comparisons",
            },
            {route.path for route in query_performance.router.routes},
        )


if __name__ == "__main__":
    unittest.main()
