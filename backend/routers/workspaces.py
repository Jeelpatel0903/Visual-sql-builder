"""Daily Workspace V3 API, disabled by default and enforced on every route."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query, Response, status

from models.workspace import (
    WorkspaceCheckpoint,
    WorkspaceCreate,
    WorkspaceDetail,
    WorkspaceRebindPreview,
    WorkspaceRebindRequest,
    WorkspaceRebindResult,
    WorkspaceRestore,
    WorkspaceRevisionDetail,
    WorkspaceRevisionSummary,
    WorkspaceSummary,
    WorkspaceUpdate,
)
from services import workspace_service

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


@router.get("", response_model=list[WorkspaceSummary])
def list_workspaces(
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[dict]:
    return workspace_service.list_workspaces(x_database_session)


@router.post("", response_model=WorkspaceDetail, status_code=status.HTTP_201_CREATED)
def create_workspace(
    body: WorkspaceCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> dict:
    return workspace_service.create_workspace(
        x_database_session, body, idempotency_key
    )


@router.get("/{workspace_id}", response_model=WorkspaceDetail)
def get_workspace(
    workspace_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    return workspace_service.get_workspace(x_database_session, workspace_id)


@router.put("/{workspace_id}", response_model=WorkspaceDetail)
def update_workspace(
    workspace_id: str,
    body: WorkspaceUpdate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> dict:
    return workspace_service.update_workspace(
        x_database_session, workspace_id, body, idempotency_key
    )


@router.post("/{workspace_id}/checkpoint", response_model=WorkspaceDetail)
def checkpoint_workspace(
    workspace_id: str,
    body: WorkspaceCheckpoint,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> dict:
    return workspace_service.checkpoint_workspace(
        x_database_session, workspace_id, body, idempotency_key
    )


@router.get(
    "/{workspace_id}/revisions",
    response_model=list[WorkspaceRevisionSummary],
)
def list_workspace_revisions(
    workspace_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[dict]:
    return workspace_service.list_revisions(x_database_session, workspace_id)


@router.get(
    "/{workspace_id}/revisions/{revision}",
    response_model=WorkspaceRevisionDetail,
)
def get_workspace_revision(
    workspace_id: str,
    revision: int,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    return workspace_service.get_revision(
        x_database_session, workspace_id, revision
    )


@router.post("/{workspace_id}/restore", response_model=WorkspaceDetail)
def restore_workspace(
    workspace_id: str,
    body: WorkspaceRestore,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> dict:
    return workspace_service.restore_workspace(
        x_database_session, workspace_id, body, idempotency_key
    )


@router.post(
    "/{workspace_id}/rebind/preview",
    response_model=WorkspaceRebindPreview,
)
def preview_workspace_rebind(
    workspace_id: str,
    body: WorkspaceRebindRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> WorkspaceRebindPreview:
    return workspace_service.preview_rebind(
        x_database_session, workspace_id, body
    )


@router.post(
    "/{workspace_id}/rebind",
    response_model=WorkspaceRebindResult,
    status_code=status.HTTP_201_CREATED,
)
def rebind_workspace(
    workspace_id: str,
    body: WorkspaceRebindRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> WorkspaceRebindResult:
    return workspace_service.rebind_workspace(
        x_database_session,
        workspace_id,
        body,
        idempotency_key,
    )


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(
    workspace_id: str,
    expected_revision: int = Query(..., ge=1),
    x_database_session: str = Header(..., alias="X-Database-Session"),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
) -> Response:
    workspace_service.delete_workspace(
        x_database_session,
        workspace_id,
        expected_revision,
        idempotency_key,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
