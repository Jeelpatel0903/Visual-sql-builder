"""Connection Manager API: test, connect, disconnect, profile CRUD."""
import pyodbc
from fastapi import APIRouter, Header, HTTPException

from database import sqlite_store
from models.schemas import (
    ConnectionParams,
    ConnectionProfileCreate,
    ConnectionProfileOut,
    ConnectionProfileUpdate,
    ConnectionTestResult,
    ConnectRequest,
    ConnectResult,
    DatabaseListResult,
    DatabaseSwitchRequest,
    DatabaseSwitchResult,
)
from services import connection_service, feature_access_service
from services.connection_service import sessions
from services.schema_explorer import service as schema_explorer_service

router = APIRouter(prefix="/api", tags=["connection"])


def _feature_context(session_id: str) -> dict:
    """Feature identity is additive; a transient metadata failure must not hide a valid connection."""
    try:
        return feature_access_service.get_preferences(session_id)
    except (pyodbc.Error, ValueError, AttributeError, TypeError):
        return {"user": None, "features": []}


def _friendly_odbc_error(exc: Exception) -> str:
    text = str(exc)
    if "Login failed" in text:
        return "Login failed — check the username and password."
    if "server was not found" in text or "Unable to connect" in text or "timeout" in text.lower():
        return "Server not reachable — check the server name/port and that SQL Server allows remote connections."
    if "SSL" in text or "certificate" in text:
        return "TLS/certificate problem — try enabling 'Trust server certificate'."
    return text


def _resolve_params(req: ConnectRequest) -> ConnectionParams:
    if req.params is not None:
        return req.params
    if req.profile_id:
        profile = sqlite_store.get_profile(req.profile_id, include_password=True)
        if profile is None:
            raise HTTPException(status_code=404, detail="Saved connection not found")
        return ConnectionParams(
            server=profile["server"],
            database=profile["database"],
            auth_type=profile["auth_type"],
            username=profile["username"],
            password=profile["password"],
            driver=profile["driver"],
            trust_server_certificate=profile["trust_server_certificate"],
            environment=profile.get("environment", "unclassified"),
        )
    raise HTTPException(status_code=422, detail="Provide either 'params' or 'profile_id'")


@router.post("/test-connection", response_model=ConnectionTestResult)
def test_connection(params: ConnectionParams) -> ConnectionTestResult:
    try:
        info = connection_service.test_connection(params)
        return ConnectionTestResult(
            success=True,
            message="Connection successful",
            server_version=info["server_version"],
            databases=info["databases"],
        )
    except (pyodbc.Error, ValueError) as exc:
        return ConnectionTestResult(success=False, message=_friendly_odbc_error(exc))


@router.post("/connect", response_model=ConnectResult)
def connect(req: ConnectRequest) -> ConnectResult:
    params = _resolve_params(req)
    try:
        info = sessions.create(params, database=req.database)
        try:
            databases = sessions.list_databases(info["id"])
        except pyodbc.Error:
            databases = [info["database"]] if info["database"] else []
        feature_context = _feature_context(info["id"])
        return ConnectResult(
            success=True,
            message="Connected",
            session_id=info["id"],
            database=info["database"],
            server=info["server"],
            environment=info.get("environment", "unclassified"),
            context_generation=int(info.get("context_generation", 1)),
            databases=databases,
            user=feature_context["user"],
            features=feature_context["features"],
        )
    except (pyodbc.Error, ValueError) as exc:
        return ConnectResult(success=False, message=_friendly_odbc_error(exc))


def _disconnect(session_id: str) -> dict:
    closed = sessions.close(session_id)
    schema_explorer_service.close_session_connections(session_id)
    return {"success": closed}


@router.post("/disconnect")
def disconnect(x_database_session: str = Header(..., alias="X-Database-Session")) -> dict:
    """Revoke a session without putting its bearer id in URLs or access logs."""
    return _disconnect(x_database_session)


@router.post("/disconnect/{session_id}", deprecated=True)
def disconnect_legacy(session_id: str) -> dict:
    return _disconnect(session_id)


@router.get("/session", response_model=ConnectResult)
def resume_session(x_database_session: str = Header(..., alias="X-Database-Session")) -> dict:
    """Validate and transparently reopen a durable session after a restart."""
    try:
        info = sessions.get(x_database_session)
        databases = sessions.list_databases(x_database_session)
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Database session is no longer available.") from exc
    except (pyodbc.Error, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="The saved database session is valid, but SQL Server is temporarily unavailable.",
        ) from exc
    feature_context = _feature_context(x_database_session)
    return {
        "success": True,
        "session_id": info["id"],
        "database": info["database"],
        "server": info["server"],
        "environment": info.get("environment", "unclassified"),
        "context_generation": int(info.get("context_generation", 1)),
        "databases": databases,
        "user": feature_context["user"],
        "features": feature_context["features"],
    }


@router.get("/databases", response_model=DatabaseListResult)
def list_databases(
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> DatabaseListResult:
    try:
        info = sessions.get(x_database_session)
        databases = sessions.list_databases(x_database_session)
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Database session is no longer available.") from exc
    except (pyodbc.Error, ValueError) as exc:
        raise HTTPException(status_code=503, detail=_friendly_odbc_error(exc)) from exc
    return DatabaseListResult(
        database=info["database"],
        databases=databases,
        context_generation=int(info.get("context_generation", 1)),
    )


@router.put("/session/database", response_model=DatabaseSwitchResult)
def switch_database(
    body: DatabaseSwitchRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> DatabaseSwitchResult:
    try:
        info = sessions.switch_database(x_database_session, body.database)
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Database session is no longer available.") from exc
    except (pyodbc.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=_friendly_odbc_error(exc)) from exc
    schema_explorer_service.close_session_connections(x_database_session)
    return DatabaseSwitchResult(
        database=info["database"],
        databases=info["databases"],
        context_generation=int(info.get("context_generation", 1)),
    )


@router.get("/connections", response_model=list[ConnectionProfileOut])
def list_connections() -> list:
    return sqlite_store.list_profiles()


@router.post("/connections", response_model=ConnectionProfileOut, status_code=201)
def create_connection(body: ConnectionProfileCreate) -> dict:
    try:
        return sqlite_store.create_profile(body.model_dump())
    except Exception as exc:  # UNIQUE constraint, etc.
        raise HTTPException(status_code=409, detail=f"Could not save connection: {exc}") from exc


@router.put("/connections/{profile_id}", response_model=ConnectionProfileOut)
def update_connection(profile_id: str, body: ConnectionProfileUpdate) -> dict:
    updated = sqlite_store.update_profile(profile_id, body.model_dump(exclude_none=True))
    if updated is None:
        raise HTTPException(status_code=404, detail="Saved connection not found")
    return updated


@router.delete("/connections/{profile_id}", status_code=204)
def delete_connection(profile_id: str) -> None:
    if not sqlite_store.delete_profile(profile_id):
        raise HTTPException(status_code=404, detail="Saved connection not found")
