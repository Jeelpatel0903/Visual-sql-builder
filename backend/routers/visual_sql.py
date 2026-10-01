"""QueryDocument V3 visual SQL API, disabled by default."""
from __future__ import annotations

from fastapi import APIRouter, Header

from models.visual_sql import (
    VisualSqlEditRequest,
    VisualSqlEditResponse,
    VisualSqlLayoutMigrateRequest,
    VisualSqlLayoutMigrateResponse,
    VisualSqlParseRequest,
    VisualSqlV3Response,
    VisualSqlValidationResponse,
)
from services import visual_sql_service

router = APIRouter(prefix="/api/visual-sql/v3", tags=["visual-sql-v3"])


@router.post("/parse", response_model=VisualSqlV3Response)
def parse_visual_sql(
    body: VisualSqlParseRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> VisualSqlV3Response:
    return visual_sql_service.parse(x_database_session, body)


@router.post("/capabilities", response_model=VisualSqlV3Response)
def visual_sql_capabilities(
    body: VisualSqlParseRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> VisualSqlV3Response:
    return visual_sql_service.capabilities(x_database_session, body)


@router.post("/edit", response_model=VisualSqlEditResponse)
def edit_visual_sql(
    body: VisualSqlEditRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> VisualSqlEditResponse:
    return visual_sql_service.edit(x_database_session, body)


@router.post("/validate", response_model=VisualSqlValidationResponse)
def validate_visual_sql(
    body: VisualSqlParseRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> VisualSqlValidationResponse:
    return visual_sql_service.validate(x_database_session, body)


@router.post(
    "/layout/migrate", response_model=VisualSqlLayoutMigrateResponse
)
def migrate_visual_sql_layout(
    body: VisualSqlLayoutMigrateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> VisualSqlLayoutMigrateResponse:
    return visual_sql_service.migrate_layout(x_database_session, body)
