"""Regression coverage for encrypted, restart-safe database sessions."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from unittest import mock

from config import get_settings
from database import sqlite_store
from models.schemas import ConnectionParams
from services.connection_service import SessionRegistry


class _Cursor:
    def execute(self, _sql: str):
        return self

    def fetchone(self):
        return (1,)

    def close(self) -> None:
        return None


class _Connection:
    def __init__(self) -> None:
        self.closed = False
        self.rollback_count = 0

    def cursor(self) -> _Cursor:
        return _Cursor()

    def close(self) -> None:
        self.closed = True

    def rollback(self) -> None:
        self.rollback_count += 1


class _DatabaseCursor:
    def __init__(self, connection: "_DatabaseConnection") -> None:
        self.connection = connection
        self.sql = ""

    def execute(self, sql: str):
        self.sql = sql
        self.connection.executed.append(sql)
        return self

    def fetchone(self):
        if "DB_NAME" in self.sql:
            return (self.connection.database,)
        return (1,)

    def fetchall(self):
        if "sys.databases" in self.sql:
            return [(name,) for name in self.connection.databases]
        return []

    def close(self) -> None:
        return None


class _DatabaseConnection(_Connection):
    def __init__(self, database: str, databases: list[str]) -> None:
        super().__init__()
        self.database = database
        self.databases = databases
        self.executed: list[str] = []

    def cursor(self) -> _DatabaseCursor:
        return _DatabaseCursor(self)


class DurableSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temp.close()
        self.path = temp.name
        self.old_path = os.environ.get("SQLITE_PATH")
        self.old_key = os.environ.get("ENCRYPTION_KEY")
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
        get_settings.cache_clear()
        sqlite_store.init_db()

    def tearDown(self) -> None:
        if self.old_path is None:
            os.environ.pop("SQLITE_PATH", None)
        else:
            os.environ["SQLITE_PATH"] = self.old_path
        if self.old_key is None:
            os.environ.pop("ENCRYPTION_KEY", None)
        else:
            os.environ["ENCRYPTION_KEY"] = self.old_key
        get_settings.cache_clear()
        try:
            os.unlink(self.path)
        except PermissionError:
            pass

    @staticmethod
    def _params() -> ConnectionParams:
        return ConnectionParams(
            server="sql.example.test",
            database="Payroll",
            auth_type="sql",
            username="reader",
            password="super-secret-password",
            driver="ODBC Driver 18 for SQL Server",
            trust_server_certificate=True,
        )

    def test_session_survives_process_socket_shutdown_and_reopens_lazily(self) -> None:
        first_connection = _Connection()
        registry = SessionRegistry()
        with mock.patch("services.connection_service.open_connection", return_value=first_connection):
            created = registry.create(self._params())
        session_id = created["id"]

        registry.close_all()
        self.assertTrue(first_connection.closed)

        # A fresh registry models a newly started backend process.
        restarted_registry = SessionRegistry()
        restored = restarted_registry.get(session_id)
        self.assertIsNone(restored["connection"])
        self.assertEqual(restored["database"], "Payroll")

        reopened = _Connection()
        with mock.patch("services.connection_service.open_connection", return_value=reopened) as opener:
            self.assertIs(restarted_registry.get_connection(session_id), reopened)
        opener.assert_called_once()

    def test_bearer_token_and_credentials_are_not_stored_in_plaintext(self) -> None:
        registry = SessionRegistry()
        with mock.patch("services.connection_service.open_connection", return_value=_Connection()):
            session_id = registry.create(self._params())["id"]

        with closing(sqlite3.connect(self.path)) as conn:
            row = conn.execute(
                "SELECT session_hash, connection_encrypted FROM active_database_sessions"
            ).fetchone()
        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row[0], hashlib.sha256(session_id.encode("utf-8")).hexdigest())
        self.assertNotIn(session_id, row[1])
        self.assertNotIn("super-secret-password", row[1])
        with open(self.path, "rb") as database_file:
            database_bytes = database_file.read()
        self.assertNotIn(session_id.encode(), database_bytes)
        self.assertNotIn(b"super-secret-password", database_bytes)

    def test_disconnect_revokes_persisted_session(self) -> None:
        registry = SessionRegistry()
        connection = _Connection()
        with mock.patch("services.connection_service.open_connection", return_value=connection):
            session_id = registry.create(self._params())["id"]

        self.assertTrue(registry.close(session_id))
        self.assertTrue(connection.closed)
        with self.assertRaises(KeyError):
            SessionRegistry().get(session_id)

    def test_connection_scope_serializes_parallel_requests_for_one_session(self) -> None:
        registry = SessionRegistry()
        connection = _Connection()
        with mock.patch("services.connection_service.open_connection", return_value=connection):
            session_id = registry.create(self._params())["id"]

        first_entered = threading.Event()
        release_first = threading.Event()
        second_entered = threading.Event()

        def first_request() -> None:
            with registry.connection_scope(session_id):
                first_entered.set()
                release_first.wait(timeout=2)

        def second_request() -> None:
            first_entered.wait(timeout=2)
            with registry.connection_scope(session_id):
                second_entered.set()

        first = threading.Thread(target=first_request)
        second = threading.Thread(target=second_request)
        first.start()
        self.assertTrue(first_entered.wait(timeout=2))
        second.start()
        self.assertFalse(second_entered.wait(timeout=0.1))
        release_first.set()
        first.join(timeout=2)
        second.join(timeout=2)
        self.assertTrue(second_entered.is_set())
        self.assertEqual(2, connection.rollback_count)

    def test_database_switch_is_atomic_and_persists_the_new_context(self) -> None:
        registry = SessionRegistry()
        original = _Connection()
        replacement = _DatabaseConnection("Reporting", ["master", "Payroll", "Reporting"])
        with mock.patch(
            "services.connection_service.open_connection",
            side_effect=[original, replacement],
        ):
            session_id = registry.create(self._params())["id"]
            switched = registry.switch_database(session_id, " Reporting ")

        self.assertEqual("Reporting", switched["database"])
        self.assertEqual(2, switched["context_generation"])
        self.assertEqual(["master", "Payroll", "Reporting"], switched["databases"])
        self.assertTrue(original.closed)
        self.assertFalse(replacement.closed)
        self.assertEqual("Reporting", registry.get(session_id)["database"])
        stored = sqlite_store.get_active_session(session_id)
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertEqual("Reporting", stored["database"])
        self.assertEqual(2, stored["context_generation"])
        self.assertTrue(any("HAS_DBACCESS(name) = 1" in sql for sql in replacement.executed))

    def test_failed_database_switch_keeps_the_original_session_usable(self) -> None:
        registry = SessionRegistry()
        original = _Connection()
        with mock.patch(
            "services.connection_service.open_connection",
            side_effect=[original, RuntimeError("Cannot open database")],
        ):
            session_id = registry.create(self._params())["id"]
            with self.assertRaisesRegex(RuntimeError, "Cannot open database"):
                registry.switch_database(session_id, "Missing")

        self.assertFalse(original.closed)
        self.assertIs(original, registry.get_connection(session_id))
        self.assertEqual("Payroll", registry.get(session_id)["database"])
        stored = sqlite_store.get_active_session(session_id)
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertEqual("Payroll", stored["database"])

    def test_empty_database_uses_the_server_default_database_name(self) -> None:
        params = self._params().model_copy(update={"database": ""})
        connection = _DatabaseConnection("DefaultDb", ["DefaultDb"])
        registry = SessionRegistry()
        with mock.patch("services.connection_service.open_connection", return_value=connection):
            info = registry.create(params)

        self.assertEqual("DefaultDb", info["database"])


if __name__ == "__main__":
    unittest.main()
