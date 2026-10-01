"""pyodbc connection handling with encrypted, restart-safe sessions."""
import threading
import uuid
from contextlib import contextmanager
from typing import Any, Optional

import pyodbc

from config import get_settings
from database import sqlite_store
from models.schemas import ConnectionParams

_PREFERRED_DRIVERS = [
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "ODBC Driver 13 for SQL Server",
    "SQL Server Native Client 11.0",
    "SQL Server",
]


def _odbc_value(value: str) -> str:
    """Quote an ODBC attribute so names/passwords cannot alter the connection string."""
    return "{" + value.replace("}", "}}") + "}"


def detect_driver(requested: str = "") -> str:
    installed = pyodbc.drivers()
    if requested:
        if requested in installed:
            return requested
        raise ValueError(f"ODBC driver '{requested}' is not installed. Installed: {installed}")
    for name in _PREFERRED_DRIVERS:
        if name in installed:
            return name
    raise ValueError(f"No SQL Server ODBC driver found. Installed drivers: {installed}")


def build_connection_string(
    params: ConnectionParams,
    database_override: Optional[str] = None,
    application_name: str = "",
    application_intent_read_only: bool = False,
) -> str:
    driver = detect_driver(params.driver)
    database = database_override if database_override is not None else params.database
    parts = [f"DRIVER={_odbc_value(driver)}", f"SERVER={_odbc_value(params.server)}"]
    if application_name:
        parts.append(f"APP={_odbc_value(application_name[:128])}")
    if database:
        parts.append(f"DATABASE={_odbc_value(database)}")
    if params.auth_type == "windows":
        parts.append("Trusted_Connection=yes")
    else:
        parts.append(f"UID={_odbc_value(params.username)}")
        parts.append(f"PWD={_odbc_value(params.password)}")
    if params.trust_server_certificate:
        parts.append("TrustServerCertificate=yes")
    if application_intent_read_only:
        parts.append("ApplicationIntent=ReadOnly")
    parts.append("Encrypt=yes")
    return ";".join(parts) + ";"


def open_connection(
    params: ConnectionParams,
    database_override: Optional[str] = None,
    application_name: str = "",
    application_intent_read_only: bool = False,
) -> pyodbc.Connection:
    settings = get_settings()
    conn_str = build_connection_string(
        params,
        database_override,
        application_name,
        application_intent_read_only,
    )
    conn = pyodbc.connect(conn_str, timeout=settings.query_timeout_seconds)
    conn.timeout = settings.query_timeout_seconds
    return conn


def _current_database(connection: pyodbc.Connection) -> str:
    cursor = connection.cursor()
    try:
        row = cursor.execute("SELECT DB_NAME()").fetchone()
        database = str(row[0]).strip() if row and row[0] is not None else ""
        if not database:
            raise ValueError("SQL Server did not return the active database name.")
        return database
    finally:
        cursor.close()


def _list_accessible_databases(connection: pyodbc.Connection) -> list[str]:
    """Return online databases the current login can actually connect to."""
    cursor = connection.cursor()
    try:
        rows = cursor.execute(
            """SELECT name
               FROM sys.databases
               WHERE state = 0 AND HAS_DBACCESS(name) = 1
               ORDER BY name"""
        ).fetchall()
        return [str(row[0]) for row in rows if row and row[0] is not None]
    finally:
        cursor.close()


def test_connection(params: ConnectionParams) -> dict[str, Any]:
    """Try to connect; return version + visible databases."""
    conn = open_connection(params, database_override="master")
    try:
        cur = conn.cursor()
        try:
            version = cur.execute("SELECT @@VERSION").fetchone()[0]
        finally:
            cur.close()
        return {
            "server_version": version.split("\n")[0].strip(),
            "databases": _list_accessible_databases(conn),
        }
    finally:
        conn.close()


class SessionRegistry:
    """Holds live connections and lazily restores encrypted durable sessions."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}

    def create(self, params: ConnectionParams, database: Optional[str] = None) -> dict[str, Any]:
        conn = open_connection(params, database_override=database)
        session_id = str(uuid.uuid4())
        selected_database = database if database is not None else params.database
        if not selected_database:
            try:
                selected_database = _current_database(conn)
            except Exception:
                try:
                    conn.close()
                except pyodbc.Error:
                    pass
                raise
        info = {
            "id": session_id,
            "connection": conn,
            "params": params,
            "database": selected_database,
            "server": params.server,
            "environment": params.environment,
            "context_generation": 1,
            "operation_lock": threading.RLock(),
        }
        try:
            sqlite_store.save_active_session(
                session_id,
                params.model_dump(mode="json"),
                selected_database,
                params.server,
            )
        except Exception as exc:
            try:
                conn.close()
            except pyodbc.Error:
                pass
            raise ValueError("The connection succeeded, but its durable session could not be stored.") from exc
        with self._lock:
            self._sessions[session_id] = info
        return info

    def list_databases(self, session_id: str) -> list[str]:
        with self.connection_scope(session_id) as connection:
            return _list_accessible_databases(connection)

    def switch_database(self, session_id: str, database: str) -> dict[str, Any]:
        """Replace a session socket only after the requested database opens successfully."""
        target = database.strip()
        if not target:
            raise ValueError("Select a database.")
        info = self.get(session_id)
        replacement: Optional[pyodbc.Connection] = None
        with info["operation_lock"]:
            try:
                replacement = open_connection(info["params"], database_override=target)
                actual_database = _current_database(replacement)
                databases = _list_accessible_databases(replacement)
                rollback = getattr(replacement, "rollback", None)
                if callable(rollback):
                    rollback()
                if not sqlite_store.update_active_session_database(session_id, actual_database):
                    raise KeyError("Session was disconnected while switching databases.")

                with self._lock:
                    current = self._sessions.get(session_id)
                    if current is not info:
                        raise KeyError("Session was disconnected while switching databases.")
                    previous = current["connection"]
                    current["connection"] = replacement
                    current["database"] = actual_database
                    current["context_generation"] = (
                        int(current.get("context_generation", 1)) + 1
                    )
                    current.pop("user_identity", None)
                    replacement = None

                if previous is not None:
                    try:
                        previous.close()
                    except pyodbc.Error:
                        pass
                return {
                    "id": session_id,
                    "server": info["server"],
                    "database": actual_database,
                    "databases": databases,
                    "environment": info["environment"],
                    "context_generation": info["context_generation"],
                }
            finally:
                if replacement is not None:
                    try:
                        replacement.close()
                    except pyodbc.Error:
                        pass

    def get(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            info = self._sessions.get(session_id)
        if info is None:
            stored = sqlite_store.get_active_session(session_id)
            if stored is None:
                raise KeyError("Unknown or revoked session_id. Connect again.")
            try:
                params = ConnectionParams.model_validate(stored["params"])
            except (TypeError, ValueError) as exc:
                sqlite_store.delete_active_session(session_id)
                raise KeyError("Unknown or revoked session_id. Connect again.") from exc
            restored = {
                "id": session_id,
                "connection": None,
                "params": params,
                "database": stored["database"],
                "server": stored["server"],
                "environment": params.environment,
                "context_generation": int(stored.get("context_generation", 1)),
                "operation_lock": threading.RLock(),
            }
            with self._lock:
                # A concurrent request may already have restored the same session.
                info = self._sessions.setdefault(session_id, restored)
        return info

    def get_connection(self, session_id: str) -> pyodbc.Connection:
        info = self.get(session_id)
        conn: Optional[pyodbc.Connection] = info["connection"]
        if conn is not None:
            cursor = None
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT 1").fetchone()
                return conn
            except pyodbc.Error:
                try:
                    conn.close()
                except pyodbc.Error:
                    pass
                with self._lock:
                    current = self._sessions.get(session_id)
                    if current is not None and current["connection"] is conn:
                        current["connection"] = None
            finally:
                if cursor is not None:
                    try:
                        cursor.close()
                    except pyodbc.Error:
                        pass
        # Open lazily after a process restart, or reconnect a dropped SQL socket.
        try:
            conn = open_connection(info["params"], database_override=info["database"])
        except Exception:
            # Transient database/network failures do not revoke the durable session.
            raise
        with self._lock:
            current = self._sessions.get(session_id)
            if current is None:
                try:
                    conn.close()
                except pyodbc.Error:
                    pass
                raise KeyError("Session was disconnected while reconnecting.")
            existing = current["connection"]
            if existing is None:
                current["connection"] = conn
                return conn
        # If two requests restored the same session together, retain one socket
        # and close the redundant one rather than leaking pooled connections.
        try:
            conn.close()
        except pyodbc.Error:
            pass
        return existing

    @contextmanager
    def connection_scope(self, session_id: str):
        """Serialize one operation and always return the session to a clean transaction state."""
        info = self.get(session_id)
        lock = info["operation_lock"]
        with lock:
            connection = self.get_connection(session_id)
            try:
                yield connection
            finally:
                try:
                    # pyodbc defaults to autocommit=False. Metadata and SELECT statements
                    # can otherwise leave read locks open on this persistent connection.
                    rollback = getattr(connection, "rollback", None)
                    if callable(rollback):
                        rollback()
                except pyodbc.Error:
                    try:
                        connection.close()
                    except pyodbc.Error:
                        pass
                    with self._lock:
                        current = self._sessions.get(session_id)
                        if current is not None and current.get("connection") is connection:
                            current["connection"] = None

    def close(self, session_id: str) -> bool:
        with self._lock:
            info = self._sessions.pop(session_id, None)
        if info is not None and info["connection"] is not None:
            with info["operation_lock"]:
                try:
                    info["connection"].close()
                except pyodbc.Error:
                    pass
        revoked = sqlite_store.delete_active_session(session_id)
        return info is not None or revoked

    def close_all(self) -> None:
        """Close process-owned sockets without revoking restart-safe sessions."""
        with self._lock:
            infos = list(self._sessions.values())
            self._sessions.clear()
        for info in infos:
            if info["connection"] is None:
                continue
            with info["operation_lock"]:
                try:
                    info["connection"].close()
                except pyodbc.Error:
                    pass


sessions = SessionRegistry()
