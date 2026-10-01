"""Identity-first Team Query Library API."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query, Response, status

from models.team_library import (
    Team,
    TeamArtifact,
    TeamArtifactCreate,
    TeamArtifactDiff,
    TeamArtifactForkResult,
    TeamArtifactRevision,
    TeamArtifactRevisionCreate,
    TeamArtifactRevisionSummary,
    TeamArtifactStateRequest,
    TeamAuditEvent,
    TeamBundleImport,
    TeamComment,
    TeamCommentCreate,
    TeamCommentResolve,
    TeamCreate,
    TeamFolder,
    TeamFolderCreate,
    TeamFolderUpdate,
    TeamInvite,
    TeamInviteAccept,
    TeamInviteCreate,
    TeamInviteIssued,
    TeamLifecycleRequest,
    TeamLibraryCapability,
    TeamMember,
    TeamMemberUpsert,
    TeamReview,
    TeamReviewRequest,
    TeamTransferOwnership,
    TeamUpdate,
)
from services.team_library import service

router = APIRouter(prefix="/api/team-library", tags=["team-library"])


@router.get("/capability", response_model=TeamLibraryCapability)
def team_capability(
    x_database_session: str | None = Header(
        default=None, alias="X-Database-Session"
    ),
) -> TeamLibraryCapability:
    return service.capability(x_database_session)


@router.get("/teams", response_model=list[Team])
def list_teams(
    include_deleted: bool = False,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[Team]:
    return service.list_teams(
        x_database_session, include_deleted=include_deleted
    )


@router.post(
    "/teams", response_model=Team, status_code=status.HTTP_201_CREATED
)
def create_team(
    body: TeamCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Team:
    return service.create_team(x_database_session, body)


@router.put("/teams/{team_id}", response_model=Team)
def update_team(
    team_id: str,
    body: TeamUpdate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Team:
    return service.update_team(x_database_session, team_id, body)


@router.post("/teams/{team_id}/archive", response_model=Team)
def archive_team(
    team_id: str,
    body: TeamLifecycleRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Team:
    return service.set_team_archived(
        x_database_session, team_id, body, True
    )


@router.post("/teams/{team_id}/restore", response_model=Team)
def restore_team(
    team_id: str,
    body: TeamLifecycleRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Team:
    return service.set_team_archived(
        x_database_session, team_id, body, False
    )


@router.post("/teams/{team_id}/delete", response_model=Team)
def delete_team(
    team_id: str,
    body: TeamLifecycleRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Team:
    return service.set_team_deleted(
        x_database_session, team_id, body, True
    )


@router.post("/teams/{team_id}/restore-deleted", response_model=Team)
def restore_deleted_team(
    team_id: str,
    body: TeamLifecycleRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Team:
    return service.set_team_deleted(
        x_database_session, team_id, body, False
    )


@router.post("/teams/{team_id}/transfer", response_model=Team)
def transfer_team_ownership(
    team_id: str,
    body: TeamTransferOwnership,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Team:
    return service.transfer_ownership(x_database_session, team_id, body)


@router.get("/teams/{team_id}/members", response_model=list[TeamMember])
def list_team_members(
    team_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[TeamMember]:
    return service.list_members(x_database_session, team_id)


@router.put(
    "/teams/{team_id}/members/{actor_key}",
    response_model=list[TeamMember],
)
def upsert_team_member(
    team_id: str,
    actor_key: str,
    body: TeamMemberUpsert,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[TeamMember]:
    if body.actor_key != actor_key:
        raise service.TeamLibraryError(
            422,
            "TEAM_MEMBER_ID_MISMATCH",
            "The member actor key does not match the route.",
        )
    return service.upsert_member(x_database_session, team_id, body)


@router.delete(
    "/teams/{team_id}/members/{actor_key}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_team_member(
    team_id: str,
    actor_key: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Response:
    service.remove_member(x_database_session, team_id, actor_key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/teams/{team_id}/folders", response_model=list[TeamFolder])
def list_team_folders(
    team_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[TeamFolder]:
    return service.list_folders(x_database_session, team_id)


@router.post(
    "/teams/{team_id}/folders",
    response_model=TeamFolder,
    status_code=status.HTTP_201_CREATED,
)
def create_team_folder(
    team_id: str,
    body: TeamFolderCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamFolder:
    return service.create_folder(x_database_session, team_id, body)


@router.put(
    "/teams/{team_id}/folders/{folder_id}", response_model=TeamFolder
)
def update_team_folder(
    team_id: str,
    folder_id: str,
    body: TeamFolderUpdate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamFolder:
    return service.update_folder(
        x_database_session, team_id, folder_id, body
    )


@router.delete(
    "/teams/{team_id}/folders/{folder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_team_folder(
    team_id: str,
    folder_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Response:
    service.delete_folder(x_database_session, team_id, folder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/teams/{team_id}/artifacts", response_model=list[TeamArtifact]
)
def list_team_artifacts(
    team_id: str,
    q: str | None = Query(default=None, max_length=160),
    artifact_status: str | None = Query(
        default=None, alias="status", max_length=32
    ),
    folder_id: str | None = Query(default=None, max_length=128),
    include_deleted: bool = False,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[TeamArtifact]:
    return service.list_artifacts(
        x_database_session,
        team_id,
        query=q,
        status=artifact_status,
        folder_id=folder_id,
        include_deleted=include_deleted,
    )


@router.post(
    "/teams/{team_id}/artifacts",
    response_model=TeamArtifact,
    status_code=status.HTTP_201_CREATED,
)
def create_team_artifact(
    team_id: str,
    body: TeamArtifactCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.create_artifact(x_database_session, team_id, body)


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/revisions",
    response_model=TeamArtifact,
    status_code=status.HTTP_201_CREATED,
)
def add_team_artifact_revision(
    team_id: str,
    artifact_id: str,
    body: TeamArtifactRevisionCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.add_revision(
        x_database_session, team_id, artifact_id, body
    )


@router.get(
    "/teams/{team_id}/artifacts/{artifact_id}/revisions",
    response_model=list[TeamArtifactRevisionSummary],
)
def list_team_artifact_revisions(
    team_id: str,
    artifact_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[TeamArtifactRevisionSummary]:
    return service.list_revisions(
        x_database_session, team_id, artifact_id
    )


@router.get(
    "/teams/{team_id}/artifacts/{artifact_id}/revisions/{revision}",
    response_model=TeamArtifactRevision,
)
def get_team_artifact_revision(
    team_id: str,
    artifact_id: str,
    revision: int,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifactRevision:
    return service.get_revision(
        x_database_session, team_id, artifact_id, revision
    )


@router.get(
    "/teams/{team_id}/artifacts/{artifact_id}/diff",
    response_model=TeamArtifactDiff,
)
def diff_team_artifact_revisions(
    team_id: str,
    artifact_id: str,
    from_revision: int = Query(alias="from", ge=1),
    to_revision: int = Query(alias="to", ge=1),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifactDiff:
    return service.diff_revisions(
        x_database_session,
        team_id,
        artifact_id,
        from_revision,
        to_revision,
    )


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/submit",
    response_model=TeamArtifact,
)
def submit_team_artifact(
    team_id: str,
    artifact_id: str,
    body: TeamArtifactStateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.submit_review(
        x_database_session,
        team_id,
        artifact_id,
        body.expected_revision,
    )


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/reviews",
    response_model=TeamReview,
)
def review_team_artifact(
    team_id: str,
    artifact_id: str,
    body: TeamReviewRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamReview:
    return service.review(
        x_database_session, team_id, artifact_id, body
    )


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/publish",
    response_model=TeamArtifact,
)
def publish_team_artifact(
    team_id: str,
    artifact_id: str,
    body: TeamArtifactStateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.publish(
        x_database_session,
        team_id,
        artifact_id,
        body.expected_revision,
    )


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/archive",
    response_model=TeamArtifact,
)
def archive_team_artifact(
    team_id: str,
    artifact_id: str,
    body: TeamArtifactStateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.archive_artifact(
        x_database_session,
        team_id,
        artifact_id,
        body.expected_revision,
        True,
    )


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/unarchive",
    response_model=TeamArtifact,
)
def unarchive_team_artifact(
    team_id: str,
    artifact_id: str,
    body: TeamArtifactStateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.archive_artifact(
        x_database_session,
        team_id,
        artifact_id,
        body.expected_revision,
        False,
    )


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/delete",
    response_model=TeamArtifact,
)
def delete_team_artifact(
    team_id: str,
    artifact_id: str,
    body: TeamArtifactStateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.delete_artifact(
        x_database_session,
        team_id,
        artifact_id,
        body.expected_revision,
        True,
    )


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/restore",
    response_model=TeamArtifact,
)
def restore_team_artifact(
    team_id: str,
    artifact_id: str,
    body: TeamArtifactStateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.delete_artifact(
        x_database_session,
        team_id,
        artifact_id,
        body.expected_revision,
        False,
    )


@router.get(
    "/teams/{team_id}/artifacts/{artifact_id}/comments",
    response_model=list[TeamComment],
)
def list_team_comments(
    team_id: str,
    artifact_id: str,
    revision: int | None = Query(default=None, ge=1),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[TeamComment]:
    return service.list_comments(
        x_database_session, team_id, artifact_id, revision
    )


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/comments",
    response_model=TeamComment,
    status_code=status.HTTP_201_CREATED,
)
def create_team_comment(
    team_id: str,
    artifact_id: str,
    body: TeamCommentCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamComment:
    return service.create_comment(
        x_database_session, team_id, artifact_id, body
    )


@router.put(
    "/teams/{team_id}/artifacts/{artifact_id}/comments/{comment_id}",
    response_model=TeamComment,
)
def resolve_team_comment(
    team_id: str,
    artifact_id: str,
    comment_id: str,
    body: TeamCommentResolve,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamComment:
    return service.resolve_comment(
        x_database_session,
        team_id,
        artifact_id,
        comment_id,
        body.resolved,
    )


@router.get(
    "/teams/{team_id}/artifacts/{artifact_id}/bundle/{revision_number}"
)
def export_team_bundle(
    team_id: str,
    artifact_id: str,
    revision_number: int,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Response:
    content = service.export_artifact_bundle(
        x_database_session,
        team_id,
        artifact_id,
        revision_number,
    )
    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="team-query-{artifact_id}.vsbq"'
            ),
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/teams/{team_id}/bundles/import",
    response_model=TeamArtifact,
    status_code=status.HTTP_201_CREATED,
)
def import_team_bundle(
    team_id: str,
    body: TeamBundleImport,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifact:
    return service.import_artifact_bundle(
        x_database_session, team_id, body
    )


@router.get(
    "/teams/{team_id}/invites", response_model=list[TeamInvite]
)
def list_team_invites(
    team_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[TeamInvite]:
    return service.list_invites(x_database_session, team_id)


@router.post(
    "/teams/{team_id}/invites",
    response_model=TeamInviteIssued,
    status_code=status.HTTP_201_CREATED,
)
def create_team_invite(
    team_id: str,
    body: TeamInviteCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamInviteIssued:
    return service.create_invite(x_database_session, team_id, body)


@router.delete(
    "/teams/{team_id}/invites/{invite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_team_invite(
    team_id: str,
    invite_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Response:
    service.revoke_invite(x_database_session, team_id, invite_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/invites/accept", response_model=TeamInvite)
def accept_team_invite(
    body: TeamInviteAccept,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamInvite:
    return service.accept_invite(x_database_session, body)


@router.get(
    "/teams/{team_id}/audit", response_model=list[TeamAuditEvent]
)
def list_team_audit(
    team_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[TeamAuditEvent]:
    return service.list_audit(x_database_session, team_id)


@router.post(
    "/teams/{team_id}/artifacts/{artifact_id}/fork",
    response_model=TeamArtifactForkResult,
    status_code=status.HTTP_201_CREATED,
)
def fork_team_artifact(
    team_id: str,
    artifact_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> TeamArtifactForkResult:
    return service.fork_personal(
        x_database_session, team_id, artifact_id
    )
