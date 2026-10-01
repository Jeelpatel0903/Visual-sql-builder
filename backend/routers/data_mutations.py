"""Safe table-data update and delete endpoints."""
import pyodbc
from fastapi import APIRouter, Header, HTTPException, Query, Request

from models.schemas import (
    DataMutationCapabilities,
    DataMutationExecuteRequest,
    DataMutationPreviewResponse,
    DataMutationRequest,
    DataMutationResult,
    DataMutationRowsRequest,
    DataMutationRowsResponse,
)
from services import data_mutation_service


router = APIRouter(prefix="/api/data-mutations", tags=["data-mutations"])


def _raise_service_error(error: Exception) -> None:
    if isinstance(error, KeyError):
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from error
    if isinstance(error, data_mutation_service.MutationConflictError):
        raise HTTPException(status_code=409, detail=str(error)) from error
    if isinstance(error, PermissionError):
        raise HTTPException(status_code=403, detail=str(error)) from error
    if isinstance(error, ValueError):
        raise HTTPException(status_code=422, detail=str(error)) from error
    if isinstance(error, pyodbc.Error):
        raise HTTPException(status_code=400, detail=f"Database operation failed: {error}") from error
    raise error


@router.get("/capabilities", response_model=DataMutationCapabilities)
def mutation_capabilities(
    schema: str = Query(..., min_length=1, max_length=128),
    table: str = Query(..., min_length=1, max_length=128),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return data_mutation_service.capabilities(
            x_database_session, schema, table
        )
    except Exception as exc:
        _raise_service_error(exc)
        raise


@router.post("/rows", response_model=DataMutationRowsResponse)
def mutation_rows(
    body: DataMutationRowsRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return data_mutation_service.rows(x_database_session, body)
    except Exception as exc:
        _raise_service_error(exc)
        raise


@router.post("/preview", response_model=DataMutationPreviewResponse)
def mutation_preview(
    body: DataMutationRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return data_mutation_service.preview(x_database_session, body)
    except Exception as exc:
        _raise_service_error(exc)
        raise


@router.post("/execute", response_model=DataMutationResult)
def mutation_execute(
    body: DataMutationExecuteRequest,
    request: Request,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return data_mutation_service.execute(
            x_database_session,
            body.confirmation_token,
            body.mutation,
            str(getattr(request.state, "correlation_id", "")),
        )
    except Exception as exc:
        _raise_service_error(exc)
        raise
