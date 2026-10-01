"""Schema Reader API."""
import pyodbc
from fastapi import APIRouter, Header, HTTPException, Query

from config import get_settings
from models.schemas import (
    CatalogueContextResponse,
    CatalogueProcedurePage,
    CatalogueTableDetails,
    CatalogueTablePage,
    SchemaResponse,
)
from services import feature_access_service, schema_service
from services.connection_service import sessions

router = APIRouter(prefix="/api", tags=["schema"])


def _require_catalogue(session_id: str) -> None:
    try:
        feature_access_service.require_feature(session_id, "query_builder")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/schema", response_model=SchemaResponse)
def get_schema(session_id: str) -> dict:
    try:
        enabled = any(
            feature_access_service.is_enabled(session_id, feature)
            for feature in ("query_builder", "sp_diagram", "sp_viewer", "sp_builder")
        )
        if not enabled:
            raise HTTPException(status_code=403, detail="Schema access is disabled in Feature Settings.")
        with sessions.connection_scope(session_id) as conn:
            return schema_service.read_schema(conn)
    except HTTPException:
        raise
    except KeyError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except pyodbc.Error as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read schema: {exc}") from exc


@router.get("/catalogue/context", response_model=CatalogueContextResponse)
def get_catalogue_context(
    session_id: str = Header(..., alias="X-Database-Session"),
) -> dict:
    _require_catalogue(session_id)
    settings = get_settings()
    try:
        with sessions.connection_scope(session_id) as conn:
            return schema_service.catalogue_context(
                conn,
                object_threshold=settings.large_database_object_threshold,
                column_threshold=settings.large_database_column_threshold,
                page_size=settings.catalogue_page_size,
            )
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    except pyodbc.Error as exc:
        raise HTTPException(status_code=503, detail="The SQL catalogue could not be read.") from exc


@router.get("/catalogue/tables", response_model=CatalogueTablePage)
def get_catalogue_tables(
    q: str = Query(default="", max_length=128),
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    session_id: str = Header(..., alias="X-Database-Session"),
) -> dict:
    _require_catalogue(session_id)
    try:
        with sessions.connection_scope(session_id) as conn:
            return schema_service.catalogue_tables(
                conn, query=q, cursor=cursor, limit=limit
            )
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    except pyodbc.Error as exc:
        raise HTTPException(status_code=503, detail="The table catalogue could not be read.") from exc


@router.get("/catalogue/procedures", response_model=CatalogueProcedurePage)
def get_catalogue_procedures(
    q: str = Query(default="", max_length=128),
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    session_id: str = Header(..., alias="X-Database-Session"),
) -> dict:
    _require_catalogue(session_id)
    try:
        with sessions.connection_scope(session_id) as conn:
            return schema_service.catalogue_procedures(
                conn, query=q, cursor=cursor, limit=limit
            )
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    except pyodbc.Error as exc:
        raise HTTPException(status_code=503, detail="The procedure catalogue could not be read.") from exc


@router.get("/catalogue/table", response_model=CatalogueTableDetails)
def get_catalogue_table(
    schema_name: str = Query(..., min_length=1, max_length=128),
    table_name: str = Query(..., min_length=1, max_length=128),
    session_id: str = Header(..., alias="X-Database-Session"),
) -> dict:
    _require_catalogue(session_id)
    try:
        with sessions.connection_scope(session_id) as conn:
            return schema_service.catalogue_table_details(
                conn, schema=schema_name, table=table_name
            )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except pyodbc.Error as exc:
        raise HTTPException(status_code=503, detail="The table metadata could not be read.") from exc
