"""Encrypted Semantic Query History API."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query

from models.query_history import (
    BrowserHistoryImportRequest,
    BrowserHistoryImportResult,
    QueryHistoryDeleteRange,
    QueryHistoryDeleteResult,
    QueryHistoryDetail,
    QueryHistoryDiffRequest,
    QueryHistoryDiffResponse,
    QueryHistoryPage,
)
from models.workspace import WorkspaceDetail
from services import query_history_service

router = APIRouter(prefix="/api/query-history", tags=["query-history"])


@router.get("", response_model=QueryHistoryPage)
def list_history(
    x_database_session: str = Header(..., alias="X-Database-Session"),
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=4_000),
    status: str | None = Query(default=None, max_length=50),
    query: str = Query(default="", max_length=500),
) -> QueryHistoryPage:
    return query_history_service.list_history(
        x_database_session,
        limit=limit,
        cursor=cursor,
        status=status,
        query=query,
    )


@router.post("/delete-range", response_model=QueryHistoryDeleteResult)
def delete_history_range(
    body: QueryHistoryDeleteRange,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> QueryHistoryDeleteResult:
    return query_history_service.delete_range(x_database_session, body)


@router.post("/diff", response_model=QueryHistoryDiffResponse)
def diff_history(
    body: QueryHistoryDiffRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> QueryHistoryDiffResponse:
    return query_history_service.diff(x_database_session, body)


@router.post("/migrate-browser", response_model=BrowserHistoryImportResult)
def migrate_browser_history(
    body: BrowserHistoryImportRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> BrowserHistoryImportResult:
    return query_history_service.migrate_browser(x_database_session, body)


@router.get("/{entry_id}", response_model=QueryHistoryDetail)
def get_history(
    entry_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> QueryHistoryDetail:
    return query_history_service.get_history(x_database_session, entry_id)


@router.delete("/{entry_id}", response_model=QueryHistoryDeleteResult)
def delete_history(
    entry_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> QueryHistoryDeleteResult:
    return query_history_service.delete_history(x_database_session, entry_id)


@router.post("/{entry_id}/reopen", response_model=WorkspaceDetail)
def reopen_history(
    entry_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    return query_history_service.reopen(x_database_session, entry_id)

