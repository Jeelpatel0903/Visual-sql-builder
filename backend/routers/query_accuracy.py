"""Query Accuracy Gate static analysis and bounded exact observation API."""
from __future__ import annotations

from fastapi import APIRouter, Header, Path, status

from models.query_accuracy import (
    AccuracyConfirmationRequest,
    AccuracyConfirmationResponse,
    AccuracyPreflightRequest,
    AccuracyPreflightResponse,
    AccuracyRun,
    AccuracyRunCreate,
)
from services.query_accuracy import service

router = APIRouter(prefix="/api/query-accuracy", tags=["query-accuracy"])


@router.post("/preflight", response_model=AccuracyPreflightResponse)
def accuracy_preflight(
    body: AccuracyPreflightRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AccuracyPreflightResponse:
    return service.preflight(x_database_session, body)


@router.post(
    "/confirmations",
    response_model=AccuracyConfirmationResponse,
)
def accuracy_confirmation(
    body: AccuracyConfirmationRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AccuracyConfirmationResponse:
    return service.confirm(x_database_session, body)


@router.post(
    "/runs",
    response_model=AccuracyRun,
    status_code=status.HTTP_202_ACCEPTED,
)
def accuracy_run_create(
    body: AccuracyRunCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AccuracyRun:
    return service.create_run(x_database_session, body)


@router.get("/runs/{run_id}", response_model=AccuracyRun)
def accuracy_run_get(
    run_id: str = Path(..., min_length=10, max_length=200),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AccuracyRun:
    return service.get_run(x_database_session, run_id)


@router.get("/runs/{run_id}/report", response_model=AccuracyRun)
def accuracy_run_report(
    run_id: str = Path(..., min_length=10, max_length=200),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AccuracyRun:
    return service.get_run(x_database_session, run_id)


@router.delete("/runs/{run_id}", response_model=AccuracyRun)
def accuracy_run_cancel(
    run_id: str = Path(..., min_length=10, max_length=200),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AccuracyRun:
    return service.cancel_run(x_database_session, run_id)
