"""Result Workbench API, disabled by default."""
from __future__ import annotations

from fastapi import APIRouter, Header, Response, status
from fastapi.responses import FileResponse

from models.results import (
    ResultDescriptor,
    ResultExportCreate,
    ResultExportJob,
)
from services import result_export_service, result_service

router = APIRouter(prefix="/api/results", tags=["results"])


@router.get("/{run_id}/descriptor", response_model=ResultDescriptor)
def get_result_descriptor(
    run_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ResultDescriptor:
    return result_service.get_descriptor(x_database_session, run_id)


@router.post(
    "/{run_id}/exports",
    response_model=ResultExportJob,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_result_export(
    run_id: str,
    body: ResultExportCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ResultExportJob:
    return result_export_service.create(
        x_database_session, run_id, body
    )


@router.get("/exports/{export_id}", response_model=ResultExportJob)
def get_result_export(
    export_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ResultExportJob:
    return result_export_service.get(x_database_session, export_id)


@router.delete("/exports/{export_id}", response_model=ResultExportJob)
def cancel_result_export(
    export_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ResultExportJob:
    return result_export_service.cancel(x_database_session, export_id)


@router.get("/exports/{export_id}/download")
def download_result_export(
    export_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Response:
    path, filename, media_type = result_export_service.download(
        x_database_session, export_id
    )
    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        headers={"Cache-Control": "no-store"},
    )
