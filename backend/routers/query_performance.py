"""Query Performance Lab static capability API, disabled by default."""
from __future__ import annotations

from fastapi import APIRouter, Header, Path, Query

from models.query_performance import (
    PerformanceActualPlanConfirmationRequest,
    PerformanceActualPlanConfirmationResponse,
    PerformanceActualPlanPreflightRequest,
    PerformanceActualPlanPreflightResponse,
    PerformanceActualPlanRequest,
    PerformanceActualPlanResponse,
    PerformanceCapabilityReport,
    PerformanceComparisonRequest,
    PerformanceComparisonResponse,
    PerformanceDeleteResponse,
    PerformanceEstimatedPlanRequest,
    PerformanceEstimatedPlanResponse,
    PerformanceHistoryDetail,
    PerformanceHistoryPage,
    PerformanceQueryStoreMatchRequest,
    PerformanceQueryStoreMatchResponse,
    PerformancePreflightRequest,
    PerformancePreflightResponse,
)
from services.query_performance import service

router = APIRouter(
    prefix="/api/query-performance", tags=["query-performance"]
)


@router.get("/capabilities", response_model=PerformanceCapabilityReport)
def performance_capabilities(
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceCapabilityReport:
    return service.get_capabilities(x_database_session)


@router.post("/preflight", response_model=PerformancePreflightResponse)
def performance_preflight(
    body: PerformancePreflightRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformancePreflightResponse:
    return service.preflight(x_database_session, body)


@router.post(
    "/estimated-plan",
    response_model=PerformanceEstimatedPlanResponse,
)
def performance_estimated_plan(
    body: PerformanceEstimatedPlanRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceEstimatedPlanResponse:
    return service.estimated_plan(x_database_session, body)


@router.post(
    "/actual-plan/preflight",
    response_model=PerformanceActualPlanPreflightResponse,
)
def performance_actual_plan_preflight(
    body: PerformanceActualPlanPreflightRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceActualPlanPreflightResponse:
    return service.actual_plan_preflight(x_database_session, body)


@router.post(
    "/actual-plan/confirmations",
    response_model=PerformanceActualPlanConfirmationResponse,
)
def performance_actual_plan_confirmation(
    body: PerformanceActualPlanConfirmationRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceActualPlanConfirmationResponse:
    return service.confirm_actual_plan(x_database_session, body)


@router.post(
    "/actual-plan",
    response_model=PerformanceActualPlanResponse,
)
def performance_actual_plan(
    body: PerformanceActualPlanRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceActualPlanResponse:
    return service.actual_plan(x_database_session, body)


@router.post(
    "/query-store/matches",
    response_model=PerformanceQueryStoreMatchResponse,
)
def performance_query_store_matches(
    body: PerformanceQueryStoreMatchRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceQueryStoreMatchResponse:
    return service.query_store_matches(x_database_session, body)


@router.get("/runs", response_model=PerformanceHistoryPage)
def performance_history(
    x_database_session: str = Header(..., alias="X-Database-Session"),
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=2_000),
) -> PerformanceHistoryPage:
    return service.list_history(
        x_database_session,
        limit=limit,
        cursor=cursor,
    )


@router.get("/runs/{capture_id}", response_model=PerformanceHistoryDetail)
def performance_history_detail(
    capture_id: str = Path(..., min_length=10, max_length=200),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceHistoryDetail:
    return service.get_history(x_database_session, capture_id)


@router.delete(
    "/runs/{capture_id}",
    response_model=PerformanceDeleteResponse,
)
def performance_history_delete(
    capture_id: str = Path(..., min_length=10, max_length=200),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceDeleteResponse:
    return service.delete_history(x_database_session, capture_id)


@router.post(
    "/comparisons",
    response_model=PerformanceComparisonResponse,
)
def performance_comparison(
    body: PerformanceComparisonRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> PerformanceComparisonResponse:
    return service.compare_history(x_database_session, body)
