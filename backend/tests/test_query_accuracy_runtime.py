"""Adversarial contracts for bounded exact Query Accuracy observation."""
from __future__ import annotations

import hashlib
import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import mock

from config import get_settings
from models.query_accuracy import (
    AccuracyConfirmationRequest,
    AccuracyIntent,
    AccuracyPreflightRequest,
    AccuracyRunCreate,
)
from models.schemas import (
    QueryDocumentNode,
    QueryDocumentSpan,
    QueryDocumentV2,
    QueryDocumentValidateResponse,
    QueryOutputMetadata,
)
from services.query_accuracy import probe_planner, provider, service


_BINDING = {
    "installation_id": "install-runtime-test",
    "principal_key": "principal-runtime-test",
    "server_key": "server-runtime-test",
    "database_key": "database-runtime-test",
    "server_name": "sql01.example.test",
    "database_name": "Sales",
    "permission_fingerprint": None,
    "catalog_stamp": None,
    "environment": "test",
}
_INFO = {
    "server": "sql01.example.test",
    "database": "Sales",
    "environment": "test",
    "context_generation": 7,
    "user": "alice",
}


def _span() -> QueryDocumentSpan:
    return QueryDocumentSpan(
        start_line=1,
        start_column=1,
        end_line=1,
        end_column=2,
        start_offset=0,
        length=1,
    )


def _document(
    source_hash: str = "a" * 64,
    *,
    read_only: bool = True,
    lossless: bool = True,
    node_type: str = "table",
    database: str | None = None,
) -> QueryDocumentV2:
    return QueryDocumentV2(
        source_hash=source_hash,
        statement_type="SelectStatement",
        read_only=read_only,
        lossless=lossless,
        supports_visual_projection_edits=True,
        nodes=[
            QueryDocumentNode.model_validate({
                "id": "orders",
                "type": node_type,
                "schema": "sales",
                "table": "Orders",
                "alias": "o",
                "is_joined": False,
                "nolock_eligible": True,
                "has_nolock": False,
                "table_hints": [],
                "span": _span(),
                "database": database,
            })
        ],
        projections=[],
        joins=[],
        clauses=[],
        parameters=[],
    )


class ExactProbePlannerTests(unittest.TestCase):
    def test_planner_quotes_grain_and_builds_one_aggregate_only_shape(self) -> None:
        plan, reason = probe_planner.plan_exact_grain(
            source="SELECT Id AS [Order]]Id] FROM sales.Orders;",
            document=_document(),
            output_columns=[
                QueryOutputMetadata(ordinal=1, name="Order]Id")
            ],
            grain_ordinals=[1],
        )

        self.assertEqual("", reason)
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIn("q.[Order]]Id]", plan.sql)
        self.assertEqual(2, plan.sql.count("COUNT_BIG"))
        self.assertIn("duplicate_excess_rows", plan.sql)
        self.assertNotIn("SELECT *", plan.sql.upper())
        self.assertFalse(plan.sql.rstrip().endswith(";"))

    def test_planner_fails_closed_for_unsafe_or_ambiguous_shapes(self) -> None:
        cases = [
            (
                _document(read_only=False),
                [QueryOutputMetadata(ordinal=1, name="Id")],
                "read-only SELECT",
            ),
            (
                _document(node_type="cte"),
                [QueryOutputMetadata(ordinal=1, name="Id")],
                "non-physical",
            ),
            (
                _document(database="Archive"),
                [QueryOutputMetadata(ordinal=1, name="Id")],
                "Cross-database",
            ),
            (
                _document(),
                [
                    QueryOutputMetadata(ordinal=1, name="Id"),
                    QueryOutputMetadata(ordinal=2, name="id"),
                ],
                "duplicate display name",
            ),
        ]
        for document, outputs, expected in cases:
            with self.subTest(expected=expected):
                plan, reason = probe_planner.plan_exact_grain(
                    source="SELECT Id FROM sales.Orders",
                    document=document,
                    output_columns=outputs,
                    grain_ordinals=[1],
                )
                self.assertIsNone(plan)
                self.assertIn(expected, reason)

    def test_planner_does_not_infer_transient_parameter_values(self) -> None:
        document = _document()
        document.parameters = [SimpleNamespace(name="@CustomerId")]
        plan, reason = probe_planner.plan_exact_grain(
            source="SELECT Id FROM sales.Orders WHERE CustomerId=@CustomerId",
            document=document,
            output_columns=[QueryOutputMetadata(ordinal=1, name="Id")],
            grain_ordinals=[1],
        )
        self.assertIsNone(plan)
        self.assertIn("does not yet accept transient parameter values", reason)


class _Cursor:
    def __init__(self, rows: list[tuple[int, ...]], *, columns=None) -> None:
        self.rows = list(rows)
        self.description = [
            (name,) for name in (
                columns
                or (
                    "total_rows",
                    "distinct_grain_groups",
                    "duplicate_grain_groups",
                    "duplicate_excess_rows",
                    "null_grain_rows",
                    "maximum_multiplicity",
                )
            )
        ]
        self.timeout = 0
        self.executed = ""
        self.closed = False

    def execute(self, sql: str) -> None:
        self.executed = sql

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def close(self) -> None:
        self.closed = True


class _Connection:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor
        self.rollbacks = 0

    def cursor(self) -> _Cursor:
        return self._cursor

    def rollback(self) -> None:
        self.rollbacks += 1


class ExactProbeProviderTests(unittest.TestCase):
    def test_provider_returns_only_validated_counts_and_rolls_back(self) -> None:
        plan = probe_planner.ExactGrainProbePlan(
            sql="provider-owned-sql",
            grain_ordinals=(1,),
            grain_names=("Id",),
        )
        cursor = _Cursor([(10, 8, 2, 2, 1, 2)])
        connection = _Connection(cursor)

        result = provider.execute_exact_grain(
            connection,
            plan=plan,
            timeout_seconds=11,
        )

        self.assertEqual(10, result["total_rows"])
        self.assertEqual(2, result["duplicate_grain_groups"])
        self.assertEqual("provider-owned-sql", cursor.executed)
        self.assertEqual(11, cursor.timeout)
        self.assertTrue(cursor.closed)
        self.assertEqual(1, connection.rollbacks)

    def test_provider_rejects_extra_rows_and_still_rolls_back(self) -> None:
        plan = probe_planner.ExactGrainProbePlan(
            sql="provider-owned-sql",
            grain_ordinals=(1,),
            grain_names=("Id",),
        )
        connection = _Connection(
            _Cursor([(1, 1, 0, 0, 0, 1), (2, 2, 0, 0, 0, 1)])
        )

        with self.assertRaises(provider.AccuracyProbeError) as raised:
            provider.execute_exact_grain(
                connection,
                plan=plan,
                timeout_seconds=5,
            )

        self.assertEqual(
            "QUERY_ACCURACY_PROBE_SHAPE_INVALID", raised.exception.code
        )
        self.assertEqual(1, connection.rollbacks)


class AccuracyRuntimeServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "QUERY_ACCURACY_OBSERVATION_ENABLED",
                "QUERY_ACCURACY_EXACT_TIMEOUT_SECONDS",
            )
        }
        os.environ["QUERY_ACCURACY_OBSERVATION_ENABLED"] = "true"
        os.environ["QUERY_ACCURACY_EXACT_TIMEOUT_SECONDS"] = "17"
        get_settings.cache_clear()
        with service._runtime_lock:
            service._observation_preflights.clear()
            service._runs.clear()

    def tearDown(self) -> None:
        with service._runtime_lock:
            service._observation_preflights.clear()
            service._runs.clear()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()

    @staticmethod
    def request() -> AccuracyPreflightRequest:
        sql = "SELECT Id FROM sales.Orders"
        return AccuracyPreflightRequest(
            sql=sql,
            source_hash=hashlib.sha256(sql.encode()).hexdigest(),
            consistency_mode="exact",
            workspace_id="workspace-runtime",
            query_revision=3,
            intent=AccuracyIntent(
                expected_grain_ordinals=[1],
                checks=["grain_key_coverage"],
                observation_mode="exact",
            ),
        )

    @staticmethod
    def validation(
        request: AccuracyPreflightRequest,
    ) -> QueryDocumentValidateResponse:
        return QueryDocumentValidateResponse(
            analyzer_version="query-document-scriptdom-runtime-test-v2",
            success=True,
            source_hash=request.source_hash,
            document=_document(request.source_hash),
            diagnostics=[],
            status="verified",
            server_validated=True,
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

    def _preflight(self):
        request = self.request()
        with (
            mock.patch.object(service, "_require"),
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(_INFO, {**_BINDING}),
            ),
            mock.patch.object(
                service.query_document_service,
                "validate",
                return_value=self.validation(request),
            ),
            mock.patch.object(
                service.sessions,
                "connection_scope",
                return_value=nullcontext(object()),
            ),
            mock.patch.object(service.sessions, "get", return_value=_INFO),
            mock.patch.object(
                service.schema_service,
                "catalogue_stamp",
                return_value="catalog-runtime",
            ),
            mock.patch.object(
                service.schema_service,
                "catalogue_table_details",
                return_value={
                    "table": {
                        "schema": "sales",
                        "name": "Orders",
                        "columns": [{
                            "name": "Id",
                            "is_primary_key": True,
                            "is_unique": True,
                        }],
                    },
                    "relationships": [],
                },
            ),
        ):
            return request, service.preflight("session-runtime", request)

    def test_exact_observation_requires_phrase_and_consumes_token_once(self) -> None:
        request, preflight = self._preflight()
        self.assertTrue(preflight.runtime_observation.supported)
        self.assertEqual(1, preflight.runtime_observation.estimated_probe_count)
        self.assertEqual(17, preflight.runtime_observation.timeout_seconds)
        phrase = preflight.runtime_observation.confirmation_phrase
        assert phrase is not None

        with (
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(_INFO, {**_BINDING}),
            ),
            self.assertRaises(service.QueryAccuracyError) as mismatch,
        ):
            service.confirm(
                "session-runtime",
                AccuracyConfirmationRequest(
                    preflight_id=preflight.preflight_id,
                    phrase=phrase + " typo",
                ),
            )
        self.assertEqual(
            "QUERY_ACCURACY_CONFIRMATION_MISMATCH",
            mismatch.exception.code,
        )

        with mock.patch.object(
            service.scope_binding_service,
            "resolve_scope",
            return_value=(_INFO, {**_BINDING}),
        ):
            confirmation = service.confirm(
                "session-runtime",
                AccuracyConfirmationRequest(
                    preflight_id=preflight.preflight_id,
                    phrase=phrase,
                ),
            )

        create = AccuracyRunCreate.model_validate({
            **request.model_dump(mode="python"),
            "preflight_id": preflight.preflight_id,
            "confirmation_token": confirmation.token,
        })
        with (
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(_INFO, {**_BINDING}),
            ),
            mock.patch.object(service, "preflight", return_value=preflight),
            mock.patch.object(service._executor, "submit") as submit,
        ):
            queued = service.create_run("session-runtime", create)
        self.assertEqual("queued", queued.status)
        submit.assert_called_once()

        counts = {
            "total_rows": 10,
            "distinct_grain_groups": 8,
            "duplicate_grain_groups": 2,
            "duplicate_excess_rows": 2,
            "null_grain_rows": 1,
            "maximum_multiplicity": 2,
        }
        with (
            mock.patch.object(service, "_require"),
            mock.patch.object(
                service.sessions,
                "connection_scope",
                return_value=nullcontext(object()),
            ),
            mock.patch.object(service.sessions, "get", return_value=_INFO),
            mock.patch.object(
                service.provider,
                "execute_exact_grain",
                return_value=counts,
            ),
        ):
            service._execute_run(queued.id)

        with mock.patch.object(
            service.scope_binding_service,
            "resolve_scope",
            return_value=(_INFO, {**_BINDING}),
        ):
            finished = service.get_run("session-runtime", queued.id)
        self.assertEqual("succeeded", finished.status)
        self.assertEqual("warning", finished.gate_state)
        self.assertEqual(6, len(finished.metrics))
        self.assertTrue(finished.no_row_values_returned)
        self.assertEqual(10, finished.coverage.tested_rows)
        public = finished.model_dump(mode="json")
        self.assertNotIn("sql", public)
        self.assertNotIn("rows", public)
        self.assertNotIn("row_values", public)

        with (
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(_INFO, {**_BINDING}),
            ),
            mock.patch.object(service, "preflight", return_value=preflight),
            self.assertRaises(service.QueryAccuracyError) as reused,
        ):
            service.create_run("session-runtime", create)
        self.assertEqual(
            "QUERY_ACCURACY_CONFIRMATION_REQUIRED",
            reused.exception.code,
        )

    def test_run_lookup_is_database_owner_scoped(self) -> None:
        request, preflight = self._preflight()
        phrase = preflight.runtime_observation.confirmation_phrase
        assert phrase is not None
        with mock.patch.object(
            service.scope_binding_service,
            "resolve_scope",
            return_value=(_INFO, {**_BINDING}),
        ):
            confirmation = service.confirm(
                "session-runtime",
                AccuracyConfirmationRequest(
                    preflight_id=preflight.preflight_id,
                    phrase=phrase,
                ),
            )
        create = AccuracyRunCreate.model_validate({
            **request.model_dump(mode="python"),
            "preflight_id": preflight.preflight_id,
            "confirmation_token": confirmation.token,
        })
        with (
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(_INFO, {**_BINDING}),
            ),
            mock.patch.object(service, "preflight", return_value=preflight),
            mock.patch.object(service._executor, "submit"),
        ):
            queued = service.create_run("session-runtime", create)
        other = {**_BINDING, "database_key": "other-database"}
        with (
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=(_INFO, other),
            ),
            self.assertRaises(service.QueryAccuracyError) as raised,
        ):
            service.get_run("session-runtime", queued.id)
        self.assertEqual("QUERY_ACCURACY_RUN_NOT_FOUND", raised.exception.code)


if __name__ == "__main__":
    unittest.main()
