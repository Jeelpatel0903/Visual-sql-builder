"""Typed Query Parameters API, disabled by default."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query, Response, status

from models.query_parameters import (
    ParameterProfileCompatibilityRequest,
    ParameterProfileCompatibilityResponse,
    ParameterProfileCreate,
    ParameterProfileDetail,
    ParameterProfileDuplicateRequest,
    ParameterProfileDuplicateResponse,
    ParameterProfileSummary,
    ParameterProfileUpdate,
    QueryParameterDiscoverRequest,
    QueryParameterDiscoveryResponse,
    QueryParameterRunRequest,
    QueryParameterValidateRequest,
    QueryParameterValidationResponse,
)
from services import query_parameter_service

router = APIRouter(prefix="/api/query-parameters", tags=["query-parameters"])


@router.post("/discover", response_model=QueryParameterDiscoveryResponse)
def discover_query_parameters(
    body: QueryParameterDiscoverRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> QueryParameterDiscoveryResponse:
    return query_parameter_service.discover(x_database_session, body)


@router.post("/validate", response_model=QueryParameterValidationResponse)
def validate_query_parameters(
    body: QueryParameterValidateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> QueryParameterValidationResponse:
    return query_parameter_service.validate(x_database_session, body)


@router.post("/runs", status_code=202)
def run_parameterized_query(
    body: QueryParameterRunRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    return query_parameter_service.run(x_database_session, body)


@router.get("/profiles", response_model=list[ParameterProfileSummary])
def list_parameter_profiles(
    query_id: str = Query(min_length=1, max_length=128),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[ParameterProfileSummary]:
    return query_parameter_service.list_profiles(
        x_database_session, query_id
    )


@router.post(
    "/profiles",
    response_model=ParameterProfileDetail,
    status_code=status.HTTP_201_CREATED,
)
def create_parameter_profile(
    body: ParameterProfileCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ParameterProfileDetail:
    return query_parameter_service.create_profile(
        x_database_session, body
    )


@router.get(
    "/profiles/{profile_id}",
    response_model=ParameterProfileDetail,
)
def get_parameter_profile(
    profile_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ParameterProfileDetail:
    return query_parameter_service.get_profile(
        x_database_session, profile_id
    )


@router.put(
    "/profiles/{profile_id}",
    response_model=ParameterProfileDetail,
)
def update_parameter_profile(
    profile_id: str,
    body: ParameterProfileUpdate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ParameterProfileDetail:
    return query_parameter_service.update_profile(
        x_database_session, profile_id, body
    )


@router.delete(
    "/profiles/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_parameter_profile(
    profile_id: str,
    expected_revision: int = Query(ge=1),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Response:
    query_parameter_service.delete_profile(
        x_database_session, profile_id, expected_revision
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/profiles/{profile_id}/compatibility",
    response_model=ParameterProfileCompatibilityResponse,
)
def check_parameter_profile_compatibility(
    profile_id: str,
    body: ParameterProfileCompatibilityRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ParameterProfileCompatibilityResponse:
    return query_parameter_service.profile_compatibility(
        x_database_session, profile_id, body
    )


@router.post(
    "/profiles/{profile_id}/duplicate",
    response_model=ParameterProfileDuplicateResponse,
    status_code=status.HTTP_201_CREATED,
)
def duplicate_parameter_profile(
    profile_id: str,
    body: ParameterProfileDuplicateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> ParameterProfileDuplicateResponse:
    return query_parameter_service.duplicate_profile(
        x_database_session, profile_id, body.name
    )
