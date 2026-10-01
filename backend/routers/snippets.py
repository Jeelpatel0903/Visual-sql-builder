"""Encrypted personal snippet API for Daily Workspace V3."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query, Response, status

from models.snippets import (
    SnippetCreate,
    SnippetDetail,
    SnippetExport,
    SnippetImport,
    SnippetImportResult,
    SnippetSummary,
    SnippetUpdate,
)
from services import snippet_service

router = APIRouter(
    prefix="/api/workspaces/snippets",
    tags=["workspace-snippets"],
)


@router.get("", response_model=list[SnippetSummary])
def list_snippets(
    query: str = Query(default="", max_length=160),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[dict]:
    return snippet_service.list_snippets(x_database_session, query)


@router.post("", response_model=SnippetDetail, status_code=status.HTTP_201_CREATED)
def create_snippet(
    body: SnippetCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> dict:
    return snippet_service.create_snippet(
        x_database_session, body, idempotency_key
    )


@router.get("/export", response_model=SnippetExport)
def export_snippets(
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> SnippetExport:
    return snippet_service.export_snippets(x_database_session)


@router.post("/import", response_model=SnippetImportResult)
def import_snippets(
    body: SnippetImport,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> SnippetImportResult:
    return snippet_service.import_snippets(
        x_database_session, body, idempotency_key
    )


@router.get("/{snippet_id}", response_model=SnippetDetail)
def get_snippet(
    snippet_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    return snippet_service.get_snippet(x_database_session, snippet_id)


@router.put("/{snippet_id}", response_model=SnippetDetail)
def update_snippet(
    snippet_id: str,
    body: SnippetUpdate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> dict:
    return snippet_service.update_snippet(
        x_database_session, snippet_id, body, idempotency_key
    )


@router.delete("/{snippet_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_snippet(
    snippet_id: str,
    expected_revision: int = Query(..., ge=1),
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> Response:
    snippet_service.delete_snippet(
        x_database_session,
        snippet_id,
        expected_revision,
        idempotency_key,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
