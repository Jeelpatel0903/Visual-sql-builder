"""Safety coverage for feature preferences and data-mutation preparation."""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing, contextmanager
from unittest import mock

from config import get_settings
from database import sqlite_store
from models.schemas import DataMutationFilter, DataMutationRequest, DataMutationRowsRequest
from services import data_mutation_service, feature_access_service


def _column(
    name: str,
    data_type: str,
    *,
    nullable: bool = False,
    editable: bool = True,
    max_length: int | None = None,
    precision: int | None = None,
    scale: int | None = None,
) -> dict:
    return {
        "name": name,
        "data_type": data_type,
        "max_length": max_length,
        "numeric_precision": precision,
        "numeric_scale": scale,
        "is_nullable": nullable,
        "is_identity": False,
        "is_computed": False,
        "is_generated": False,
        "is_rowversion": False,
        "editable": editable,
    }


def _capabilities(*, update: bool = True, delete: bool = True) -> dict:
    columns = [
        _column("TenantId", "int", editable=False),
        _column("OrderId", "uniqueidentifier", editable=False),
        _column("Status", "nvarchar", max_length=128),
        _column("Amount", "decimal", precision=8, scale=2),
        _column("Enabled", "bit", nullable=True),
    ]
    return {
        "target": {"schema": "sales", "table": "Orders"},
        "columns": columns,
        "key_candidates": [["TenantId", "OrderId"]],
        "selected_key": ["TenantId", "OrderId"],
        "permissions": {"select": True, "update": update, "delete": delete},
        "_by_name": {item["name"].casefold(): item for item in columns},
    }


class _ExecutionCursor:
    def __init__(self, count: int, affected: int, fail_mutation: bool = False) -> None:
        self.count = count
        self.affected = affected
        self.fail_mutation = fail_mutation
        self.description = None
        self.timeout = 0
        self.last_sql = ""

    def execute(self, sql: str, _params: tuple = ()) -> "_ExecutionCursor":
        self.last_sql = sql
        if sql.startswith("SET NOCOUNT") and self.fail_mutation:
            raise ValueError("simulated execution failure")
        self.description = [("affected",)] if sql.startswith("SET NOCOUNT") else [("count",)]
        return self

    def fetchone(self) -> tuple[int]:
        return (self.affected if self.last_sql.startswith("SET NOCOUNT") else self.count,)

    def nextset(self) -> bool:
        return False

    def close(self) -> None:
        return None


class _ExecutionConnection:
    def __init__(self, count: int, affected: int, fail_mutation: bool = False) -> None:
        self.cursor_value = _ExecutionCursor(count, affected, fail_mutation)
        self.commits = 0
        self.rollbacks = 0

    def cursor(self) -> _ExecutionCursor:
        return self.cursor_value

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


class _NoTimeoutRowsCursor:
    """Matches pyodbc builds whose cursor rejects arbitrary attributes."""

    __slots__ = ("description",)

    def __init__(self) -> None:
        self.description = [("TenantId",), ("Status",)]

    def execute(self, _sql: str, _params: tuple = ()) -> "_NoTimeoutRowsCursor":
        return self

    def fetchmany(self, _limit: int) -> list[tuple[int, str]]:
        return [(7, "ready")]

    def close(self) -> None:
        return None


class _NoTimeoutRowsConnection:
    def cursor(self) -> _NoTimeoutRowsCursor:
        return _NoTimeoutRowsCursor()


class FeatureAndMutationSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temp.close()
        self.path = temp.name
        self.old_path = os.environ.get("SQLITE_PATH")
        self.old_explorer = os.environ.get("SCHEMA_EXPLORER_ENABLED")
        self.old_safe_mode = os.environ.get("VSB_SAFE_MODE")
        self.old_team_identity_mode = os.environ.get("TEAM_IDENTITY_MODE")
        self.roadmap_env_names = [
            "VSB_ROADMAP_FEATURES_DEFAULT_ENABLED",
            "DAILY_WORKSPACE_V3_ENABLED",
            "RESULT_WORKBENCH_ENABLED",
            "QUERY_PARAMETERS_ENABLED",
            "QUERY_ACCURACY_GATE_ENABLED",
            "QUERY_PERFORMANCE_LAB_ENABLED",
            "QUERY_HISTORY_V2_ENABLED",
            "QUERY_AUTOMATION_ENABLED",
            "GLOBAL_NAVIGATION_ENABLED",
            "TEAM_QUERY_LIBRARY_ENABLED",
            "COMPLEX_VISUAL_SQL_ENABLED",
            "SP_REGRESSION_TESTING_ENABLED",
        ]
        self.old_roadmap_env = {
            name: os.environ.get(name) for name in self.roadmap_env_names
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["SCHEMA_EXPLORER_ENABLED"] = "false"
        os.environ["TEAM_IDENTITY_MODE"] = "none"
        for name in self.roadmap_env_names:
            os.environ[name] = "false"
        get_settings.cache_clear()
        sqlite_store.init_db()

    def tearDown(self) -> None:
        if self.old_path is None:
            os.environ.pop("SQLITE_PATH", None)
        else:
            os.environ["SQLITE_PATH"] = self.old_path
        if self.old_explorer is None:
            os.environ.pop("SCHEMA_EXPLORER_ENABLED", None)
        else:
            os.environ["SCHEMA_EXPLORER_ENABLED"] = self.old_explorer
        if self.old_safe_mode is None:
            os.environ.pop("VSB_SAFE_MODE", None)
        else:
            os.environ["VSB_SAFE_MODE"] = self.old_safe_mode
        if self.old_team_identity_mode is None:
            os.environ.pop("TEAM_IDENTITY_MODE", None)
        else:
            os.environ["TEAM_IDENTITY_MODE"] = self.old_team_identity_mode
        for name, value in self.old_roadmap_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        get_settings.cache_clear()
        try:
            os.unlink(self.path)
        except PermissionError:
            pass

    def test_feature_defaults_persist_per_principal_and_honor_deployment_policy(self) -> None:
        sessions = {
            "alice": {"server": "sql01", "user": "alice"},
            "bob": {"server": "sql01", "user": "bob"},
            "alice-other-server": {"server": "sql02", "user": "alice"},
        }
        with mock.patch.object(
            feature_access_service.sessions,
            "get",
            side_effect=lambda session_id: sessions[session_id],
        ):
            defaults = feature_access_service.get_preferences("alice")
            enabled = {
                item["key"]: item["enabled"] for item in defaults["features"]
            }
            self.assertEqual(
                enabled,
                {
                    "query_builder": True,
                    "sp_diagram": True,
                    "sp_viewer": True,
                    "sp_builder": False,
                    "schema_explorer": False,
                    "insights": False,
                    "ai_assistant": False,
                    "sp_profiler": True,
                },
            )

            feature_access_service.update_preferences(
                "alice", {"query_builder": False, "insights": True, "schema_explorer": True}
            )
            alice = feature_access_service.get_preferences("alice")
            alice_settings = {item["key"]: item for item in alice["features"]}
            self.assertFalse(alice_settings["query_builder"]["enabled"])
            self.assertTrue(alice_settings["insights"]["enabled"])
            self.assertFalse(alice_settings["schema_explorer"]["enabled"])
            self.assertFalse(alice_settings["schema_explorer"]["available"])

            self.assertTrue(feature_access_service.is_enabled("bob", "query_builder"))
            self.assertFalse(feature_access_service.is_enabled("bob", "insights"))
            self.assertTrue(
                feature_access_service.is_enabled("alice-other-server", "query_builder")
            )

    def test_all_features_rollout_exposes_roadmap_modules_default_on(self) -> None:
        for name in self.roadmap_env_names:
            os.environ[name] = "true"
        os.environ["TEAM_IDENTITY_MODE"] = "unique_sql_principal"
        get_settings.cache_clear()
        try:
            with mock.patch.object(
                feature_access_service.sessions,
                "get",
                return_value={"server": "sql01", "user": "alice"},
            ):
                features = {
                    item["key"]: item
                    for item in feature_access_service.get_preferences("alice")[
                        "features"
                    ]
                }
            for key in feature_access_service.ROADMAP_FEATURE_KEYS:
                self.assertTrue(features[key]["available"], key)
                self.assertTrue(features[key]["default_enabled"], key)
                self.assertTrue(features[key]["enabled"], key)
        finally:
            os.environ.pop("TEAM_IDENTITY_MODE", None)
            get_settings.cache_clear()

    def test_roadmap_modules_can_be_available_but_default_off(self) -> None:
        os.environ["VSB_ROADMAP_FEATURES_DEFAULT_ENABLED"] = "false"
        for name in self.roadmap_env_names[1:]:
            os.environ[name] = "true"
        os.environ["TEAM_IDENTITY_MODE"] = "unique_sql_principal"
        get_settings.cache_clear()
        try:
            with mock.patch.object(
                feature_access_service.sessions,
                "get",
                return_value={"server": "sql01", "user": "alice"},
            ):
                features = {
                    item["key"]: item
                    for item in feature_access_service.get_preferences("alice")[
                        "features"
                    ]
                }
            for key in feature_access_service.ROADMAP_FEATURE_KEYS:
                self.assertTrue(features[key]["available"], key)
                self.assertFalse(features[key]["default_enabled"], key)
                self.assertFalse(features[key]["enabled"], key)
        finally:
            os.environ.pop("TEAM_IDENTITY_MODE", None)
            get_settings.cache_clear()

    def test_unknown_feature_settings_are_rejected(self) -> None:
        with mock.patch.object(
            feature_access_service.sessions,
            "get",
            return_value={"server": "sql01", "user": "alice"},
        ):
            with self.assertRaisesRegex(ValueError, "Unknown feature"):
                feature_access_service.update_preferences("alice", {"admin_console": True})

    def test_profiler_default_migration_enables_legacy_saved_preferences_once(self) -> None:
        with sqlite_store._conn() as connection:  # type: ignore[attr-defined]
            connection.execute(
                "DELETE FROM feature_schema_migrations "
                "WHERE name = 'sp-profiler-enabled-default-v1'"
            )
            connection.execute(
                """INSERT INTO user_feature_preferences
                   (user_key, feature_key, enabled, updated_at)
                   VALUES ('legacy-user', 'sp_profiler', 0, ?)""",
                (dt.datetime.now(dt.timezone.utc).isoformat(),),
            )

        sqlite_store.init_db()
        self.assertTrue(
            sqlite_store.get_feature_preferences("legacy-user")["sp_profiler"]
        )

        sqlite_store.replace_feature_preferences(
            "legacy-user", {"sp_profiler": False}
        )
        sqlite_store.init_db()
        self.assertFalse(
            sqlite_store.get_feature_preferences("legacy-user")["sp_profiler"]
        )

    def test_safe_mode_temporarily_forces_sql_only_without_losing_preferences(self) -> None:
        session = {"server": "sql01", "user": "alice"}
        with mock.patch.object(
            feature_access_service.sessions, "get", return_value=session
        ):
            feature_access_service.update_preferences(
                "alice", {"query_builder": False, "sp_builder": True}
            )
            os.environ["VSB_SAFE_MODE"] = "true"
            get_settings.cache_clear()
            safe = {
                item["key"]: item
                for item in feature_access_service.get_preferences("alice")["features"]
            }
            self.assertTrue(safe["query_builder"]["enabled"])
            self.assertFalse(safe["sp_builder"]["enabled"])
            self.assertFalse(safe["sp_builder"]["available"])

            os.environ["VSB_SAFE_MODE"] = "false"
            get_settings.cache_clear()
            normal = {
                item["key"]: item
                for item in feature_access_service.get_preferences("alice")["features"]
            }
            self.assertFalse(normal["query_builder"]["enabled"])
            self.assertTrue(normal["sp_builder"]["enabled"])

    def test_confirmation_tokens_are_session_bound_expiring_and_single_use(self) -> None:
        future = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)).isoformat()
        token = sqlite_store.create_mutation_confirmation(
            "user-1", "session-1", "Sales", "request-1", 4, future
        )

        self.assertFalse(
            sqlite_store.consume_mutation_confirmation(
                token, "user-1", "session-2", "Sales", "request-1"
            )
        )
        self.assertFalse(
            sqlite_store.consume_mutation_confirmation(
                token, "user-1", "session-1", "Sales", "tampered"
            )
        )
        self.assertFalse(
            sqlite_store.consume_mutation_confirmation(
                token, "user-1", "session-1", "Reporting", "request-1"
            )
        )
        self.assertTrue(
            sqlite_store.consume_mutation_confirmation(
                token, "user-1", "session-1", "Sales", "request-1"
            )
        )
        self.assertFalse(
            sqlite_store.consume_mutation_confirmation(
                token, "user-1", "session-1", "Sales", "request-1"
            )
        )

        expired = sqlite_store.create_mutation_confirmation(
            "user-1",
            "session-1",
            "Sales",
            "request-2",
            1,
            (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1)).isoformat(),
        )
        self.assertFalse(
            sqlite_store.consume_mutation_confirmation(
                expired, "user-1", "session-1", "Sales", "request-2"
            )
        )

    def test_update_preview_is_parameterized_and_count_excludes_assignments(self) -> None:
        order_id = str(uuid.uuid4())
        mutation = DataMutationRequest.model_validate({
            "operation": "update",
            "target": {"schema": "sales", "table": "Orders"},
            "mode": "selected_rows",
            "selected_keys": [{"TenantId": 7, "OrderId": order_id}],
            "assignments": [
                {"column": "Status", "value": "ready'; DROP TABLE x;--"},
                {"column": "Amount", "value": "123.45"},
            ],
        })

        with mock.patch.object(
            data_mutation_service, "_capabilities", return_value=_capabilities()
        ):
            prepared = data_mutation_service._prepare(mock.Mock(), mutation)

        self.assertEqual(
            prepared.qmark_sql,
            "UPDATE [sales].[Orders] SET [Status] = ?, [Amount] = ? "
            "WHERE (([TenantId] = ? AND [OrderId] = ?))",
        )
        self.assertNotIn("DROP TABLE", prepared.preview_sql)
        self.assertEqual(len(prepared.parameters), 4)
        self.assertEqual(prepared.count_parameters, [7, order_id])
        self.assertEqual(
            [item["name"] for item in prepared.parameter_display],
            ["@p1", "@p2", "@p3", "@p4"],
        )

    def test_row_preview_supports_pyodbc_cursors_without_timeout_attribute(self) -> None:
        connection = _NoTimeoutRowsConnection()

        @contextmanager
        def connection_scope(_session_id: str):
            yield connection

        request = DataMutationRowsRequest.model_validate({
            "target": {"schema": "sales", "table": "Orders"},
            "offset": 0,
            "limit": 100,
        })
        with (
            mock.patch.object(data_mutation_service.feature_access_service, "require_feature"),
            mock.patch.object(
                data_mutation_service.sessions,
                "connection_scope",
                side_effect=connection_scope,
            ),
            mock.patch.object(
                data_mutation_service,
                "_capabilities",
                return_value=_capabilities(),
            ),
        ):
            result = data_mutation_service.rows("session-1", request)

        self.assertEqual(result["rows"], [{"TenantId": 7, "Status": "ready"}])
        self.assertFalse(result["has_more"])

    def test_delete_requires_a_complete_filter_and_enforces_permissions(self) -> None:
        no_filter = DataMutationRequest.model_validate({
            "operation": "delete",
            "target": {"schema": "sales", "table": "Orders"},
            "mode": "filter",
        })
        with mock.patch.object(
            data_mutation_service, "_capabilities", return_value=_capabilities()
        ):
            with self.assertRaisesRegex(ValueError, "At least one complete filter"):
                data_mutation_service._prepare(mock.Mock(), no_filter)

        filtered = no_filter.model_copy(update={
            "filters": [DataMutationFilter(column="Status", operator="=", value="open")]
        })
        with mock.patch.object(
            data_mutation_service,
            "_capabilities",
            return_value=_capabilities(delete=False),
        ):
            with self.assertRaises(data_mutation_service.MutationPermissionError):
                data_mutation_service._prepare(mock.Mock(), filtered)

    def test_type_validation_covers_lengths_precision_boole_uuid_and_binary(self) -> None:
        with self.assertRaisesRegex(ValueError, "maximum length"):
            data_mutation_service._convert_value(
                "too-long", _column("Code", "varchar", max_length=3)
            )
        with self.assertRaisesRegex(ValueError, "decimal places"):
            data_mutation_service._convert_value(
                "1.234", _column("Amount", "decimal", precision=5, scale=2)
            )
        self.assertTrue(
            data_mutation_service._convert_value(
                "yes", _column("Enabled", "bit")
            )
        )
        with self.assertRaisesRegex(ValueError, "uniqueidentifier"):
            data_mutation_service._convert_value(
                "not-a-uuid", _column("Id", "uniqueidentifier")
            )
        self.assertEqual(
            data_mutation_service._convert_value(
                "0xCAFE", _column("Payload", "varbinary")
            ),
            b"\xca\xfe",
        )
        with self.assertRaisesRegex(ValueError, "range"):
            data_mutation_service._convert_value(
                "256", _column("Tiny", "tinyint")
            )
        with self.assertRaisesRegex(ValueError, "bytes"):
            data_mutation_service._convert_value(
                "0xCAFE", _column("Payload", "varbinary", max_length=1)
            )

    def test_audit_schema_cannot_store_values_filters_or_credentials(self) -> None:
        sqlite_store.audit_data_mutation(
            user_key="user-1",
            user_display="DOMAIN\\alice",
            server="sql01",
            database="Sales",
            schema="sales",
            table="Orders",
            operation="update",
            status="succeeded",
            affected_count=2,
            correlation_id="correlation-1",
        )
        with closing(sqlite3.connect(self.path)) as connection:
            columns = {
                row[1]
                for row in connection.execute(
                    "PRAGMA table_info(data_mutation_audit)"
                ).fetchall()
            }
            row = connection.execute(
                "SELECT * FROM data_mutation_audit"
            ).fetchone()

        self.assertIsNotNone(row)
        self.assertTrue(
            {"user_key", "server_name", "operation", "status", "affected_count"}
            <= columns
        )
        self.assertTrue(
            {"values", "filters", "password", "credentials"}.isdisjoint(columns)
        )

    def test_execution_rechecks_count_commits_once_and_rejects_replay(self) -> None:
        mutation = DataMutationRequest.model_validate({
            "operation": "delete",
            "target": {"schema": "sales", "table": "Orders"},
            "mode": "filter",
            "filters": [{"column": "Status", "operator": "=", "value": "closed"}],
        })
        identity = {
            "key": "user-1",
            "display_name": "alice",
            "database_user": "dbo",
            "server": "sql01",
        }
        token = sqlite_store.create_mutation_confirmation(
            identity["key"],
            "session-1",
            "Sales",
            data_mutation_service._request_hash(mutation),
            2,
            (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)).isoformat(),
        )
        prepared = data_mutation_service.PreparedMutation(
            qmark_sql="DELETE FROM [sales].[Orders] WHERE [Status] = ?",
            preview_sql="DELETE FROM [sales].[Orders] WHERE [Status] = @p1",
            count_qmark_sql="SELECT COUNT_BIG(1) FROM [sales].[Orders] WHERE [Status] = ?",
            parameters=["closed"],
            count_parameters=["closed"],
            parameter_display=[{"name": "@p1", "value": "closed", "data_type": "nvarchar"}],
            capabilities=_capabilities(),
        )
        connection = _ExecutionConnection(count=2, affected=2)

        @contextmanager
        def connection_scope(_session_id: str):
            yield connection

        patches = (
            mock.patch.object(data_mutation_service.feature_access_service, "resolve_identity", return_value=identity),
            mock.patch.object(data_mutation_service.feature_access_service, "require_feature"),
            mock.patch.object(data_mutation_service.sessions, "get", return_value={"server": "sql01", "database": "Sales"}),
            mock.patch.object(data_mutation_service.sessions, "connection_scope", side_effect=connection_scope),
            mock.patch.object(data_mutation_service, "_prepare", return_value=prepared),
        )
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            result = data_mutation_service.execute(
                "session-1", token, mutation, "correlation-1"
            )
            self.assertEqual(result["affected_count"], 2)
            self.assertEqual(connection.commits, 1)
            self.assertEqual(connection.rollbacks, 0)
            with self.assertRaises(data_mutation_service.MutationConflictError):
                data_mutation_service.execute(
                    "session-1", token, mutation, "correlation-2"
                )

        with closing(sqlite3.connect(self.path)) as audit_connection:
            statuses = [
                row[0]
                for row in audit_connection.execute(
                    "SELECT status FROM data_mutation_audit ORDER BY occurred_at"
                ).fetchall()
            ]
        self.assertEqual(statuses, ["succeeded", "failed"])

    def test_stale_preview_rolls_back_without_consuming_confirmation(self) -> None:
        mutation = DataMutationRequest.model_validate({
            "operation": "update",
            "target": {"schema": "sales", "table": "Orders"},
            "mode": "filter",
            "filters": [{"column": "Status", "operator": "=", "value": "open"}],
            "assignments": [{"column": "Status", "value": "closed"}],
        })
        identity = {
            "key": "user-1",
            "display_name": "alice",
            "database_user": "dbo",
            "server": "sql01",
        }
        request_hash = data_mutation_service._request_hash(mutation)
        token = sqlite_store.create_mutation_confirmation(
            identity["key"],
            "session-1",
            "Sales",
            request_hash,
            2,
            (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)).isoformat(),
        )
        prepared = data_mutation_service.PreparedMutation(
            qmark_sql="UPDATE [sales].[Orders] SET [Status] = ? WHERE [Status] = ?",
            preview_sql="UPDATE [sales].[Orders] SET [Status] = @p1 WHERE [Status] = @p2",
            count_qmark_sql="SELECT COUNT_BIG(1) FROM [sales].[Orders] WHERE [Status] = ?",
            parameters=["closed", "open"],
            count_parameters=["open"],
            parameter_display=[],
            capabilities=_capabilities(),
        )
        connection = _ExecutionConnection(count=3, affected=3)

        @contextmanager
        def connection_scope(_session_id: str):
            yield connection

        with (
            mock.patch.object(data_mutation_service.feature_access_service, "resolve_identity", return_value=identity),
            mock.patch.object(data_mutation_service.feature_access_service, "require_feature"),
            mock.patch.object(data_mutation_service.sessions, "get", return_value={"server": "sql01", "database": "Sales"}),
            mock.patch.object(data_mutation_service.sessions, "connection_scope", side_effect=connection_scope),
            mock.patch.object(data_mutation_service, "_prepare", return_value=prepared),
        ):
            with self.assertRaisesRegex(
                data_mutation_service.MutationConflictError, "changed after preview"
            ):
                data_mutation_service.execute("session-1", token, mutation)

        self.assertEqual(connection.commits, 0)
        self.assertEqual(connection.rollbacks, 1)
        confirmation = sqlite_store.get_mutation_confirmation(token)
        self.assertIsNotNone(confirmation)
        self.assertIsNone(confirmation["used_at"])


if __name__ == "__main__":
    unittest.main()
