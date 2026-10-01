"""Estimated SHOWPLAN isolation, policy, cleanup, and privacy coverage."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import pyodbc

from models.query_performance import (
    PerformanceCapabilityReport,
    PerformanceEstimatedPlanRequest,
    PerformancePreflightResponse,
)
from models.schemas import ConnectionParams
from services import connection_service
from services.query_performance import (
    plan_projection,
    service,
    sqlserver_provider,
)
from services.query_plan import parse_showplan_xml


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

_PLAN_XML = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">
  <BatchSequence><Batch><Statements>
    <StmtSimple StatementText="SELECT Id FROM sales.Customers WHERE Name = 'classified'"
      StatementId="1" StatementEstRows="2" StatementSubTreeCost="0.25"
      StatementOptmLevel="FULL">
      <QueryPlan DegreeOfParallelism="2">
        <MemoryGrantInfo SerialRequiredMemory="64" SerialDesiredMemory="128" />
        <RelOp NodeId="0" PhysicalOp="Index Seek" LogicalOp="Index Seek"
          EstimateRows="2" EstimatedTotalSubtreeCost="0.25"
          EstimateIO="0.1" EstimateCPU="0.01" Parallel="1">
          <IndexScan>
            <Object Database="[Sales]" Schema="[sales]" Table="[Customers]"
              Index="[IX_Customers_Name]" />
            <Predicate><ScalarOperator ScalarString="[Name]=('classified')">
              <Compare><ScalarOperator><Identifier>
                <ColumnReference Database="[Sales]" Schema="[sales]"
                  Table="[Customers]" Column="[Name]" />
              </Identifier></ScalarOperator><ScalarOperator>
                <Const ConstValue="'classified'" />
              </ScalarOperator></Compare>
            </ScalarOperator></Predicate>
          </IndexScan>
        </RelOp>
      </QueryPlan>
    </StmtSimple>
  </Statements></Batch></BatchSequence>
</ShowPlanXML>"""


def _item(
    *,
    status: str = "available",
    available: bool = True,
    implemented: bool = True,
    permission_granted: bool | None = True,
) -> dict:
    return {
        "status": status,
        "available": available,
        "implemented": implemented,
        "permission_required": "SHOWPLAN",
        "permission_granted": permission_granted,
        "reason": "",
        "limitations": [],
    }


def _report(
    *,
    environment: str = "test",
    estimated_status: str = "available",
    estimated_available: bool = True,
    showplan: bool = True,
) -> PerformanceCapabilityReport:
    binding = {**_BINDING, "environment": environment}
    ordinary = _item(permission_granted=None)
    return PerformanceCapabilityReport.model_validate({
        "scope": binding,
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
            "parser": ordinary,
            "static_analysis": ordinary,
            "estimated_plan": _item(
                status=estimated_status,
                available=estimated_available,
                permission_granted=showplan,
            ),
            "actual_plan": _item(
                status="disabled_by_policy",
                available=False,
                implemented=False,
                permission_granted=showplan,
            ),
            "query_store": _item(
                status="not_implemented",
                available=False,
                implemented=False,
            ),
            "wait_statistics": _item(
                status="not_implemented",
                available=False,
                implemented=False,
            ),
            "index_metadata": ordinary,
            "statistics_metadata": ordinary,
        },
        "query_store_state": {
            "actual_state": "",
            "desired_state": "",
            "capture_mode": "",
            "wait_stats_capture_mode": "",
            "readonly_reason": None,
            "interval_length_minutes": None,
            "limitations": [],
        },
        "policy": {
            "deployment_enabled": True,
            "principal_enabled": True,
            "environment": environment,
            "estimated_plan_environment_allowed": (
                environment in {"development", "test", "staging"}
            ),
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


def _preflight(report: PerformanceCapabilityReport, source: str):
    now = datetime.now(timezone.utc)
    source_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()
    return PerformancePreflightResponse.model_validate({
        "preflight_id": "performance-preflight-test",
        "status": "ready_static",
        "source_hash": source_hash,
        "consistency_mode": "exact",
        "workspace_id": None,
        "query_revision": None,
        "binding": report.scope,
        "context_generation": 4,
        "analyzer_version": "query-document-test",
        "capabilities": report,
        "evidence": [],
        "checks": [],
        "findings": [],
        "coverage": {
            "mode": "static",
            "supported_checks": 2,
            "warning_checks": 0,
            "unsupported_checks": 2,
            "checked_join_edges": 0,
            "parser_signals": 0,
            "runtime_observed": False,
        },
        "limitations": [],
        "created_at": now,
        "expires_at": now + timedelta(minutes=5),
    })


class _ProviderCursor:
    def __init__(
        self,
        *,
        database: str = "Sales",
        showplan: bool = True,
        fail_query: BaseException | None = None,
        fail_reset: bool = False,
    ) -> None:
        self.database = database
        self.showplan = showplan
        self.fail_query = fail_query
        self.fail_reset = fail_reset
        self.executed: list[str] = []
        self.queue: list[tuple | None] = []
        self.closed = False
        self.timeout = 0

    def execute(self, sql: str):
        self.executed.append(sql)
        normalized = " ".join(sql.split()).upper()
        if "DB_NAME()" in normalized and "HAS_PERMS_BY_NAME" in normalized:
            self.queue = [(self.database, int(self.showplan))]
        elif normalized == "SET SHOWPLAN_XML OFF":
            if self.fail_reset:
                raise pyodbc.Error("reset failed")
        elif normalized == "SET SHOWPLAN_XML ON":
            pass
        else:
            if self.fail_query is not None:
                raise self.fail_query
            self.queue = [(_PLAN_XML,), None]
        return self

    def fetchone(self):
        return self.queue.pop(0) if self.queue else None

    def close(self) -> None:
        self.closed = True


class _ProviderConnection:
    def __init__(self, cursor: _ProviderCursor) -> None:
        self.cursor_value = cursor

    def cursor(self) -> _ProviderCursor:
        return self.cursor_value


class EstimatedProviderTests(unittest.TestCase):
    def test_showplan_is_enabled_after_permission_check_and_always_reset(self):
        cursor = _ProviderCursor()
        parsed, reset = sqlserver_provider.capture_estimated_plan(
            _ProviderConnection(cursor),
            sql="SELECT Id FROM sales.Customers",
            expected_database="Sales",
            plan_id="plan-test",
            timeout_seconds=7,
            max_plan_bytes=1_000_000,
            max_operators=100,
        )

        self.assertTrue(reset)
        self.assertEqual("parsed", parsed["status"])
        self.assertEqual("", parsed["xml"])
        self.assertEqual("", parsed["statement_text"])
        self.assertEqual(7, cursor.timeout)
        self.assertIn("HAS_PERMS_BY_NAME", cursor.executed[0])
        self.assertEqual("SET SHOWPLAN_XML ON", cursor.executed[1])
        self.assertEqual(
            "SELECT Id FROM sales.Customers", cursor.executed[2]
        )
        self.assertEqual("SET SHOWPLAN_XML OFF", cursor.executed[3])
        self.assertTrue(cursor.closed)

    def test_query_timeout_still_resets_showplan(self):
        cursor = _ProviderCursor(
            fail_query=pyodbc.Error("HYT00 query timeout")
        )
        with self.assertRaises(
            sqlserver_provider.EstimatedPlanCaptureError
        ) as raised:
            sqlserver_provider.capture_estimated_plan(
                _ProviderConnection(cursor),
                sql="SELECT Id FROM sales.Customers",
                expected_database="Sales",
                plan_id="plan-test",
                timeout_seconds=7,
                max_plan_bytes=1_000_000,
                max_operators=100,
            )

        self.assertEqual(
            "QUERY_PERFORMANCE_ESTIMATED_PLAN_TIMEOUT",
            raised.exception.code,
        )
        self.assertEqual("SET SHOWPLAN_XML OFF", cursor.executed[-1])
        self.assertTrue(cursor.closed)

    def test_reset_failure_is_reported_for_connection_discard(self):
        cursor = _ProviderCursor(fail_reset=True)
        _, reset = sqlserver_provider.capture_estimated_plan(
            _ProviderConnection(cursor),
            sql="SELECT Id FROM sales.Customers",
            expected_database="Sales",
            plan_id="plan-test",
            timeout_seconds=7,
            max_plan_bytes=1_000_000,
            max_operators=100,
        )

        self.assertFalse(reset)
        self.assertTrue(cursor.closed)

    def test_permission_race_fails_before_showplan_state_is_enabled(self):
        cursor = _ProviderCursor(showplan=False)
        with self.assertRaises(
            sqlserver_provider.EstimatedPlanCaptureError
        ) as raised:
            sqlserver_provider.capture_estimated_plan(
                _ProviderConnection(cursor),
                sql="SELECT Id FROM sales.Customers",
                expected_database="Sales",
                plan_id="plan-test",
                timeout_seconds=7,
                max_plan_bytes=1_000_000,
                max_operators=100,
            )

        self.assertEqual(
            "QUERY_PERFORMANCE_SHOWPLAN_DENIED", raised.exception.code
        )
        self.assertNotIn("SET SHOWPLAN_XML ON", cursor.executed)
        self.assertNotIn("SET SHOWPLAN_XML OFF", cursor.executed)


class _OwnedConnection:
    def __init__(self) -> None:
        self.timeout = 0
        self.closed = False

    def close(self) -> None:
        self.closed = True


class EstimatedServiceTests(unittest.TestCase):
    source = "SELECT Id FROM sales.Customers"

    def setUp(self) -> None:
        self.report = _report()
        self.info = {
            "server": "sql01.example.test",
            "database": "Sales",
            "environment": "test",
            "context_generation": 4,
            "operation_lock": threading.RLock(),
            "params": ConnectionParams(
                server="sql01.example.test",
                database="Sales",
                username="alice",
                password="secret",
                environment="test",
            ),
        }
        self.request = PerformanceEstimatedPlanRequest(
            sql=self.source,
            source_hash=hashlib.sha256(
                self.source.encode("utf-8")
            ).hexdigest(),
        )
        self.parsed = parse_showplan_xml(
            _PLAN_XML,
            plan_id="plan-service",
            max_plan_bytes=1_000_000,
            max_operators=100,
            retain_xml=False,
            retain_statement_text=False,
        )

    def test_capture_rechecks_on_owned_connection_and_returns_no_sensitive_text(
        self,
    ) -> None:
        owned = _OwnedConnection()
        events: list[str] = []

        def read_capabilities(*_args, **_kwargs):
            events.append("capabilities")
            return self.report.model_dump(mode="python", by_alias=True)

        def capture(*_args, **_kwargs):
            events.append("capture")
            return self.parsed, True

        with (
            mock.patch.object(
                service,
                "preflight",
                return_value=_preflight(self.report, self.source),
            ),
            mock.patch.object(
                service,
                "_scope",
                return_value=(self.info, {**_BINDING}),
            ),
            mock.patch.object(
                service.connection_service,
                "open_connection",
                return_value=owned,
            ) as opener,
            mock.patch.object(
                service.schema_service,
                "catalogue_stamp",
                side_effect=lambda _connection: (
                    events.append("catalog") or "catalog-v1"
                ),
            ),
            mock.patch.object(
                service.capabilities,
                "read",
                side_effect=read_capabilities,
            ),
            mock.patch.object(
                service.sqlserver_provider,
                "capture_estimated_plan",
                side_effect=capture,
            ) as provider,
            mock.patch.object(
                service.query_performance_store,
                "save_capture",
            ) as save_capture,
        ):
            response = service.estimated_plan("session", self.request)

        self.assertEqual(["catalog", "capabilities", "capture"], events)
        self.assertTrue(owned.closed)
        self.assertTrue(
            opener.call_args.kwargs["application_intent_read_only"]
        )
        self.assertEqual(self.source, provider.call_args.kwargs["sql"])
        self.assertTrue(response.non_executing)
        self.assertEqual(0, response.result_rows_returned)
        self.assertEqual("closed", response.connection_disposition)
        self.assertFalse(response.plan.raw_xml_returned)
        self.assertFalse(response.plan.statement_text_returned)
        public = json.dumps(
            response.model_dump(mode="json", by_alias=True),
            sort_keys=True,
        )
        self.assertNotIn("classified", public)
        self.assertNotIn(self.source, public)
        self.assertNotIn("password", public.casefold())
        self.assertTrue(response.plan.operators[0].predicate_present)
        save_capture.assert_called_once()
        self.assertNotIn(
            self.source,
            json.dumps(save_capture.call_args.kwargs["response"]),
        )
        self.assertEqual(
            ["Sales.sales.Customers.Name"],
            response.plan.operators[0].predicate_columns,
        )

    def test_catalog_change_aborts_and_closes_before_showplan(self) -> None:
        owned = _OwnedConnection()
        with (
            mock.patch.object(
                service,
                "preflight",
                return_value=_preflight(self.report, self.source),
            ),
            mock.patch.object(
                service,
                "_scope",
                return_value=(self.info, {**_BINDING}),
            ),
            mock.patch.object(
                service.connection_service,
                "open_connection",
                return_value=owned,
            ),
            mock.patch.object(
                service.schema_service,
                "catalogue_stamp",
                return_value="catalog-v2",
            ),
            mock.patch.object(
                service.sqlserver_provider,
                "capture_estimated_plan",
            ) as provider,
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.estimated_plan("session", self.request)

        self.assertEqual(
            "QUERY_PERFORMANCE_CATALOG_CHANGED", raised.exception.code
        )
        self.assertTrue(owned.closed)
        provider.assert_not_called()

    def test_history_failure_is_stable_after_socket_discard(self) -> None:
        owned = _OwnedConnection()
        with (
            mock.patch.object(
                service,
                "preflight",
                return_value=_preflight(self.report, self.source),
            ),
            mock.patch.object(
                service,
                "_scope",
                return_value=(self.info, {**_BINDING}),
            ),
            mock.patch.object(
                service.connection_service,
                "open_connection",
                return_value=owned,
            ),
            mock.patch.object(
                service.schema_service,
                "catalogue_stamp",
                return_value="catalog-v1",
            ),
            mock.patch.object(
                service.capabilities,
                "read",
                return_value=self.report.model_dump(
                    mode="python", by_alias=True
                ),
            ),
            mock.patch.object(
                service.sqlserver_provider,
                "capture_estimated_plan",
                return_value=(self.parsed, True),
            ),
            mock.patch.object(
                service.query_performance_store,
                "save_capture",
                side_effect=sqlite3.Error("storage unavailable"),
            ),
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.estimated_plan("session", self.request)

        self.assertEqual(
            "QUERY_PERFORMANCE_HISTORY_UNAVAILABLE",
            raised.exception.code,
        )
        self.assertTrue(owned.closed)

    def test_production_policy_denial_opens_no_owned_connection(self) -> None:
        report = _report(
            environment="production",
            estimated_status="disabled_by_policy",
            estimated_available=False,
        )
        with (
            mock.patch.object(
                service,
                "preflight",
                return_value=_preflight(report, self.source),
            ),
            mock.patch.object(
                service.connection_service,
                "open_connection",
            ) as opener,
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.estimated_plan("session", self.request)

        self.assertEqual(
            "QUERY_PERFORMANCE_ESTIMATED_PLAN_POLICY_DENIED",
            raised.exception.code,
        )
        opener.assert_not_called()

    def test_capture_error_still_discards_owned_connection(self) -> None:
        owned = _OwnedConnection()
        with (
            mock.patch.object(
                service,
                "preflight",
                return_value=_preflight(self.report, self.source),
            ),
            mock.patch.object(
                service,
                "_scope",
                return_value=(self.info, {**_BINDING}),
            ),
            mock.patch.object(
                service.connection_service,
                "open_connection",
                return_value=owned,
            ),
            mock.patch.object(
                service.schema_service,
                "catalogue_stamp",
                return_value="catalog-v1",
            ),
            mock.patch.object(
                service.capabilities,
                "read",
                return_value=self.report.model_dump(
                    mode="python", by_alias=True
                ),
            ),
            mock.patch.object(
                service.sqlserver_provider,
                "capture_estimated_plan",
                side_effect=(
                    sqlserver_provider.EstimatedPlanCaptureError(
                        "QUERY_PERFORMANCE_ESTIMATED_PLAN_TIMEOUT",
                        "SQL Server did not produce the estimated plan before the timeout.",
                        retryable=True,
                        reset_succeeded=True,
                    )
                ),
            ),
            self.assertRaises(service.QueryPerformanceError) as raised,
        ):
            service.estimated_plan("session", self.request)

        self.assertEqual(504, raised.exception.status)
        self.assertTrue(owned.closed)

    def test_reset_failure_is_partial_limitation_but_socket_is_discarded(self):
        owned = _OwnedConnection()
        with (
            mock.patch.object(
                service,
                "preflight",
                return_value=_preflight(self.report, self.source),
            ),
            mock.patch.object(
                service,
                "_scope",
                return_value=(self.info, {**_BINDING}),
            ),
            mock.patch.object(
                service.connection_service,
                "open_connection",
                return_value=owned,
            ),
            mock.patch.object(
                service.schema_service,
                "catalogue_stamp",
                return_value="catalog-v1",
            ),
            mock.patch.object(
                service.capabilities,
                "read",
                return_value=self.report.model_dump(
                    mode="python", by_alias=True
                ),
            ),
            mock.patch.object(
                service.sqlserver_provider,
                "capture_estimated_plan",
                return_value=(self.parsed, False),
            ),
            mock.patch.object(
                service.query_performance_store,
                "save_capture",
            ),
        ):
            response = service.estimated_plan("session", self.request)

        self.assertFalse(response.showplan_reset_succeeded)
        self.assertTrue(owned.closed)
        self.assertIn("reset was not confirmed", " ".join(response.limitations))

    def test_read_only_intent_is_escaped_as_owned_connection_attribute(self):
        params = ConnectionParams(
            server="sql01;Trusted_Connection=yes",
            database="Sales",
            username="alice",
            password="p;wd",
        )
        with mock.patch.object(
            connection_service, "detect_driver", return_value="ODBC Driver 18"
        ):
            value = connection_service.build_connection_string(
                params,
                application_name="Estimated",
                application_intent_read_only=True,
            )

        self.assertIn("ApplicationIntent=ReadOnly", value)
        self.assertIn("SERVER={sql01;Trusted_Connection=yes}", value)
        self.assertIn("PWD={p;wd}", value)


class ProjectionTests(unittest.TestCase):
    def test_public_projection_omits_xml_statement_and_predicate_literals(self):
        parsed = parse_showplan_xml(
            _PLAN_XML,
            plan_id="projection",
            max_plan_bytes=1_000_000,
            retain_xml=False,
            retain_statement_text=False,
        )
        public = plan_projection.public_plan(
            parsed,
            plan_id="projection",
            source="SELECT Id FROM sales.Customers",
        )
        serialized = json.dumps(public, sort_keys=True)

        self.assertNotIn("classified", serialized)
        self.assertNotIn("StatementText", serialized)
        self.assertNotIn("ShowPlanXML", serialized)
        self.assertFalse(public["raw_xml_returned"])
        self.assertEqual(64, public["memory_grant"]["serial_required_kb"]["value"])


if __name__ == "__main__":
    unittest.main()
