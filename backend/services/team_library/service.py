"""Team membership authorization and immutable query artifact workflows."""
from __future__ import annotations

import base64
import binascii
import difflib
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from config import get_settings
from database import team_library_store
from models.query_parameters import QueryParameterDefinition
from models.schemas import QueryDocumentParseRequest
from models.team_library import (
    Team,
    TeamArtifact,
    TeamArtifactCreate,
    TeamArtifactDiff,
    TeamArtifactForkResult,
    TeamArtifactRevision,
    TeamArtifactRevisionCreate,
    TeamArtifactRevisionSummary,
    TeamAuditEvent,
    TeamBundleImport,
    TeamComment,
    TeamCommentCreate,
    TeamFolder,
    TeamFolderCreate,
    TeamFolderUpdate,
    TeamInvite,
    TeamInviteAccept,
    TeamInviteCreate,
    TeamInviteIssued,
    TeamLifecycleRequest,
    TeamTransferOwnership,
    TeamUpdate,
    TeamCreate,
    TeamLibraryCapability,
    TeamMember,
    TeamMemberUpsert,
    TeamReview,
    TeamReviewRequest,
)
from models.workspace import WorkspaceCreate, WorkspacePayloadV1
from services import (
    feature_access_service,
    query_document_service,
    scope_binding_service,
    workspace_service,
)
from services.team_library import bundles


class TeamLibraryError(RuntimeError):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


TEAM_ACTION_ROLES: dict[str, frozenset[str]] = {
    "team.manage": frozenset({"owner"}),
    "member.read": frozenset(
        {"owner", "maintainer", "editor", "reviewer", "viewer"}
    ),
    "member.manage": frozenset({"owner"}),
    "folder.read": frozenset(
        {"owner", "maintainer", "editor", "reviewer", "viewer"}
    ),
    "folder.manage": frozenset({"owner", "maintainer"}),
    "artifact.read": frozenset(
        {"owner", "maintainer", "editor", "reviewer", "viewer"}
    ),
    "artifact.create_or_revise": frozenset({"owner", "editor"}),
    "artifact.submit": frozenset({"owner", "editor"}),
    "artifact.review": frozenset({"owner", "reviewer"}),
    "artifact.publish_or_archive": frozenset({"owner", "maintainer"}),
    "artifact.delete": frozenset({"owner"}),
    "comment.manage": frozenset({"owner", "editor", "reviewer"}),
    "invite.manage": frozenset({"owner"}),
    "bundle.import": frozenset({"owner", "editor"}),
    "audit.read": frozenset({"owner"}),
}


def capability(session_id: str | None) -> TeamLibraryCapability:
    settings = get_settings()
    deployment = settings.team_query_library_enabled
    identity_available = (
        deployment
        and settings.team_identity_mode == "unique_sql_principal"
        and bool(session_id)
    )
    identity = None
    if identity_available and session_id:
        try:
            identity = feature_access_service.resolve_identity(session_id)
        except Exception:
            identity_available = False
    reason = None
    if not deployment:
        reason = "Team Query Library is disabled by deployment policy."
    elif settings.team_identity_mode != "unique_sql_principal":
        reason = (
            "Team actions require an operator-attested unique SQL principal "
            "per human or an approved upstream identity provider."
        )
    elif not identity_available:
        reason = "An attributable authenticated actor is unavailable."
    return TeamLibraryCapability(
        deployment_enabled=deployment,
        identity_available=identity_available,
        identity_mode=(
            "unique_sql_principal"
            if settings.team_identity_mode == "unique_sql_principal"
            else "none"
        ),
        actor_key=identity["key"] if identity else None,
        actor_display_name=identity["display_name"] if identity else None,
        actions_available=identity_available,
        reason=reason,
        limitations=[
            "SQL permissions remain separate and every recipient must rebind and revalidate.",
            "Personal parameter values, results, history, credentials, and local UI state are never team artifacts.",
            "Published means process-approved; it does not prove business correctness.",
        ],
    )


def _actor(session_id: str) -> dict[str, str]:
    report = capability(session_id)
    if not report.actions_available:
        raise TeamLibraryError(
            403,
            "TEAM_IDENTITY_UNAVAILABLE",
            report.reason or "Team identity is unavailable.",
        )
    try:
        feature_access_service.require_feature(
            session_id, "team_query_library"
        )
        return feature_access_service.resolve_identity(session_id)
    except PermissionError as exc:
        raise TeamLibraryError(
            403,
            "TEAM_QUERY_LIBRARY_DISABLED",
            "Team Query Library is disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise TeamLibraryError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc


def _map_store_error(exc: Exception) -> TeamLibraryError:
    if isinstance(exc, team_library_store.TeamLibraryConflict):
        return TeamLibraryError(409, "TEAM_LIBRARY_CONFLICT", str(exc))
    if isinstance(exc, team_library_store.TeamLibraryCorrupt):
        return TeamLibraryError(
            409,
            "TEAM_LIBRARY_PAYLOAD_CORRUPT",
            "An encrypted team artifact failed its integrity check.",
        )
    return TeamLibraryError(
        500,
        "TEAM_LIBRARY_STORAGE_ERROR",
        "The team library operation could not be completed safely.",
    )


def _team(
    session_id: str,
    team_id: str,
    *,
    allow_deleted: bool = False,
) -> tuple[Team, dict[str, str]]:
    actor = _actor(session_id)
    try:
        item = team_library_store.get_team(team_id, actor["key"])
        if item is None:
            raise TeamLibraryError(
                404,
                "TEAM_NOT_FOUND",
                "The team was not found or the actor is not a member.",
            )
        team = Team.model_validate(item)
        if team.deleted_at is not None and not allow_deleted:
            raise TeamLibraryError(
                404,
                "TEAM_NOT_FOUND",
                "The team was not found or the actor is not a member.",
            )
        return team, actor
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def _require_role(team: Team, allowed: set[str]) -> None:
    if team.actor_role not in allowed:
        raise TeamLibraryError(
            403,
            "TEAM_ROLE_DENIED",
            "The current team role does not permit this action.",
        )


def _require_action(team: Team, action: str) -> None:
    allowed = TEAM_ACTION_ROLES.get(action)
    if allowed is None:
        raise RuntimeError(f"Unknown Team Library action policy: {action}")
    _require_role(team, set(allowed))


def create_team(session_id: str, body: TeamCreate) -> Team:
    actor = _actor(session_id)
    try:
        result = Team.model_validate(team_library_store.create_team(
            actor["key"],
            actor["display_name"],
            body.model_dump(mode="json"),
        ))
        _audit(
            result.id,
            actor["key"],
            "team.created",
            "team",
            result.id,
        )
        return result
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_teams(
    session_id: str, *, include_deleted: bool = False
) -> list[Team]:
    actor = _actor(session_id)
    try:
        return [
            Team.model_validate(item)
            for item in team_library_store.list_teams(
                actor["key"], include_deleted=include_deleted
            )
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def _audit(
    team_id: str,
    actor_key: str,
    action: str,
    target_kind: str,
    target_id: str | None = None,
) -> None:
    team_library_store.record_audit(
        team_id, actor_key, action, target_kind, target_id
    )


def update_team(
    session_id: str, team_id: str, body: TeamUpdate
) -> Team:
    team, actor = _team(session_id, team_id)
    _require_action(team, "team.manage")
    try:
        result = team_library_store.update_team(
            team_id,
            actor["key"],
            body.expected_membership_version,
            body.model_dump(
                mode="json", exclude={"expected_membership_version"}
            ),
        )
        if result is None:
            raise TeamLibraryError(
                404, "TEAM_NOT_FOUND", "The team was not found."
            )
        _audit(team_id, actor["key"], "team.updated", "team", team_id)
        return Team.model_validate(result)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def set_team_archived(
    session_id: str,
    team_id: str,
    body: TeamLifecycleRequest,
    archived: bool,
) -> Team:
    team, actor = _team(session_id, team_id)
    _require_action(team, "team.manage")
    try:
        result = team_library_store.set_team_archived(
            team_id,
            actor["key"],
            body.expected_membership_version,
            archived,
        )
        if result is None:
            raise TeamLibraryError(
                404, "TEAM_NOT_FOUND", "The team was not found."
            )
        _audit(
            team_id,
            actor["key"],
            "team.archived" if archived else "team.restored",
            "team",
            team_id,
        )
        return Team.model_validate(result)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def set_team_deleted(
    session_id: str,
    team_id: str,
    body: TeamLifecycleRequest,
    deleted: bool,
) -> Team:
    team, actor = _team(
        session_id, team_id, allow_deleted=True
    )
    _require_action(team, "team.manage")
    try:
        result = team_library_store.set_team_deleted(
            team_id,
            actor["key"],
            body.expected_membership_version,
            deleted,
        )
        if result is None:
            raise TeamLibraryError(
                404, "TEAM_NOT_FOUND", "The team was not found."
            )
        _audit(
            team_id,
            actor["key"],
            "team.deleted" if deleted else "team.delete_restored",
            "team",
            team_id,
        )
        return Team.model_validate(result)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def transfer_ownership(
    session_id: str, team_id: str, body: TeamTransferOwnership
) -> Team:
    team, actor = _team(session_id, team_id)
    _require_action(team, "team.manage")
    try:
        team_library_store.transfer_ownership(
            team_id,
            actor["key"],
            body.actor_key,
            body.expected_membership_version,
        )
        _audit(
            team_id,
            actor["key"],
            "team.ownership_transferred",
            "member",
            body.actor_key,
        )
        item = team_library_store.get_team(team_id, actor["key"])
        if item is None:
            raise TeamLibraryError(
                404, "TEAM_NOT_FOUND", "The team was not found."
            )
        return Team.model_validate(item)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_members(session_id: str, team_id: str) -> list[TeamMember]:
    team, _actor_value = _team(session_id, team_id)
    _require_action(team, "member.read")
    try:
        return [
            TeamMember.model_validate(item)
            for item in team_library_store.list_members(team_id)
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def upsert_member(
    session_id: str, team_id: str, body: TeamMemberUpsert
) -> list[TeamMember]:
    team, actor = _team(session_id, team_id)
    _require_action(team, "member.manage")
    try:
        team_library_store.upsert_member(
            team_id, body.actor_key, body.display_name, body.role
        )
        _audit(
            team_id,
            actor["key"],
            "member.upserted",
            "member",
            body.actor_key,
        )
        return list_members(session_id, team_id)
    except Exception as exc:
        raise _map_store_error(exc) from exc


def remove_member(
    session_id: str, team_id: str, actor_key: str
) -> None:
    team, actor = _team(session_id, team_id)
    _require_action(team, "member.manage")
    try:
        if not team_library_store.remove_member(team_id, actor_key):
            raise TeamLibraryError(
                404, "TEAM_MEMBER_NOT_FOUND", "The team member was not found."
            )
        _audit(
            team_id,
            actor["key"],
            "member.removed",
            "member",
            actor_key,
        )
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_folders(session_id: str, team_id: str) -> list[TeamFolder]:
    team, _actor_value = _team(session_id, team_id)
    _require_action(team, "folder.read")
    try:
        return [
            TeamFolder.model_validate(item)
            for item in team_library_store.list_folders(team_id)
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def create_folder(
    session_id: str, team_id: str, body: TeamFolderCreate
) -> TeamFolder:
    team, actor = _team(session_id, team_id)
    _require_action(team, "folder.manage")
    try:
        result = TeamFolder.model_validate(
            team_library_store.create_folder(
                team_id, body.name, body.parent_id
            )
        )
        _audit(
            team_id,
            actor["key"],
            "folder.created",
            "folder",
            result.id,
        )
        return result
    except Exception as exc:
        raise _map_store_error(exc) from exc


def update_folder(
    session_id: str,
    team_id: str,
    folder_id: str,
    body: TeamFolderUpdate,
) -> TeamFolder:
    team, actor = _team(session_id, team_id)
    _require_action(team, "folder.manage")
    try:
        item = team_library_store.update_folder(
            team_id, folder_id, body.name, body.parent_id
        )
        if item is None:
            raise TeamLibraryError(
                404, "TEAM_FOLDER_NOT_FOUND", "The folder was not found."
            )
        _audit(
            team_id,
            actor["key"],
            "folder.updated",
            "folder",
            folder_id,
        )
        return TeamFolder.model_validate(item)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def delete_folder(
    session_id: str, team_id: str, folder_id: str
) -> None:
    team, actor = _team(session_id, team_id)
    _require_action(team, "folder.manage")
    try:
        if not team_library_store.delete_folder(team_id, folder_id):
            raise TeamLibraryError(
                404, "TEAM_FOLDER_NOT_FOUND", "The folder was not found."
            )
        _audit(
            team_id,
            actor["key"],
            "folder.deleted",
            "folder",
            folder_id,
        )
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def _artifact(
    session_id: str, team_id: str, artifact_id: str
) -> tuple[TeamArtifact, Team, dict[str, str]]:
    team, actor = _team(session_id, team_id)
    try:
        item = team_library_store.get_artifact(artifact_id, team_id)
        if item is None:
            raise TeamLibraryError(
                404,
                "TEAM_ARTIFACT_NOT_FOUND",
                "The team artifact was not found.",
            )
        _require_action(team, "artifact.read")
        return TeamArtifact.model_validate(item), team, actor
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def _revision_from_workspace(
    session_id: str, workspace_id: str, revision: int
) -> tuple[dict[str, Any], str]:
    workspace = workspace_service.get_revision(
        session_id, workspace_id, revision
    )
    payload = workspace["payload"]
    # Explicit allowlist prevents personal profiles, values, results, history,
    # editor state, and local UI state from crossing the team boundary.
    shared = {
        "sql": payload["sql"],
        "consistency_mode": payload["consistency_mode"],
        "parameter_definitions": payload.get(
            "parameter_definitions", []
        ),
    }
    return shared, str(workspace["source_hash"])


def create_artifact(
    session_id: str, team_id: str, body: TeamArtifactCreate
) -> TeamArtifact:
    team, actor = _team(session_id, team_id)
    _require_action(team, "artifact.create_or_revise")
    if (
        body.folder_id is not None
        and team_library_store.get_folder(team_id, body.folder_id) is None
    ):
        raise TeamLibraryError(
            404, "TEAM_FOLDER_NOT_FOUND", "The folder was not found."
        )
    shared, source_hash = _revision_from_workspace(
        session_id, body.workspace_id, body.workspace_revision
    )
    try:
        result = TeamArtifact.model_validate(
            team_library_store.create_artifact(
                team_id,
                actor["key"],
                {
                    "name": body.name,
                    "description": body.description,
                    "tags": sorted(set(body.tags), key=str.casefold),
                },
                shared,
                source_hash,
                folder_id=body.folder_id,
            )
        )
        _audit(
            team_id,
            actor["key"],
            "artifact.created",
            "artifact",
            result.id,
        )
        return result
    except Exception as exc:
        raise _map_store_error(exc) from exc


def add_revision(
    session_id: str,
    team_id: str,
    artifact_id: str,
    body: TeamArtifactRevisionCreate,
) -> TeamArtifact:
    artifact, team, actor = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "artifact.create_or_revise")
    if artifact.revision != body.expected_revision:
        raise TeamLibraryError(
            409,
            "STALE_TEAM_ARTIFACT_REVISION",
            "The artifact changed after it was opened.",
        )
    shared, source_hash = _revision_from_workspace(
        session_id, body.workspace_id, body.workspace_revision
    )
    try:
        result = team_library_store.add_artifact_revision(
            artifact_id,
            team_id,
            body.expected_revision,
            actor["key"],
            shared,
            source_hash,
        )
        if result is None:
            raise TeamLibraryError(
                404, "TEAM_ARTIFACT_NOT_FOUND", "The artifact was not found."
            )
        validated = TeamArtifact.model_validate(result)
        _audit(
            team_id,
            actor["key"],
            "artifact.revised",
            "artifact",
            artifact_id,
        )
        return validated
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_artifacts(
    session_id: str,
    team_id: str,
    *,
    query: str | None = None,
    status: str | None = None,
    folder_id: str | None = None,
    include_deleted: bool = False,
) -> list[TeamArtifact]:
    team, _actor_value = _team(session_id, team_id)
    _require_action(team, "artifact.read")
    try:
        # Unfiltered browsing remains bounded. Search is allowed to inspect the
        # complete documented team limit so an artifact cannot become
        # undiscoverable merely because it falls outside the first 500 rows.
        # Metadata is encrypted at rest, so filtering happens only after the
        # authorized request decrypts it in-process.
        raw_items = (
            team_library_store.search_artifacts(
                team_id,
                query,
                include_deleted=include_deleted,
            )
            if query
            else team_library_store.list_artifacts(
                team_id,
                include_deleted=include_deleted,
                limit=500,
            )
        )
        if team.actor_role == "viewer":
            raw_items = [
                {
                    **item,
                    "revision": item["published_revision"],
                    "approved_revision": item["published_revision"],
                    "status": "published",
                }
                for item in raw_items
                if item["published_revision"] is not None
                and item["deleted_at"] is None
                and item["status"] != "archived"
            ]
        if status:
            raw_items = [
                item for item in raw_items if item["status"] == status
            ]
        if folder_id:
            raw_items = [
                item
                for item in raw_items
                if item["folder_id"] == folder_id
            ]
        if query:
            needle = query.casefold().strip()
            raw_items = [
                item
                for item in raw_items
                if needle in item["name"].casefold()
                or needle in item["description"].casefold()
                or any(
                    needle in tag.casefold() for tag in item["tags"]
                )
            ][:100]
        return [
            TeamArtifact.model_validate(item) for item in raw_items
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def get_revision(
    session_id: str,
    team_id: str,
    artifact_id: str,
    revision: int,
) -> TeamArtifactRevision:
    artifact, team, _actor_value = _artifact(
        session_id, team_id, artifact_id
    )
    if (
        team.actor_role == "viewer"
        and (
            artifact.deleted_at is not None
            or artifact.status == "archived"
            or artifact.published_revision != revision
        )
    ):
        raise TeamLibraryError(
            404,
            "TEAM_ARTIFACT_REVISION_NOT_FOUND",
            "The published team artifact revision was not found.",
        )
    try:
        item = team_library_store.get_artifact_revision(
            artifact_id, revision
        )
        if item is None:
            raise TeamLibraryError(
                404,
                "TEAM_ARTIFACT_REVISION_NOT_FOUND",
                "The team artifact revision was not found.",
            )
        return TeamArtifactRevision.model_validate(item)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def submit_review(
    session_id: str, team_id: str, artifact_id: str, expected_revision: int
) -> TeamArtifact:
    artifact, team, actor = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "artifact.submit")
    if artifact.revision != expected_revision:
        raise TeamLibraryError(
            409, "STALE_TEAM_ARTIFACT_REVISION", "The artifact changed."
        )
    try:
        result = team_library_store.set_artifact_state(
            artifact_id, team_id, expected_revision, "in_review"
        )
        validated = TeamArtifact.model_validate(result)
        _audit(
            team_id,
            actor["key"],
            "artifact.submitted",
            "artifact",
            artifact_id,
        )
        return validated
    except Exception as exc:
        raise _map_store_error(exc) from exc


def review(
    session_id: str,
    team_id: str,
    artifact_id: str,
    body: TeamReviewRequest,
) -> TeamReview:
    artifact, team, actor = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "artifact.review")
    if artifact.status != "in_review":
        raise TeamLibraryError(
            409,
            "TEAM_ARTIFACT_NOT_IN_REVIEW",
            "Submit the current revision for review first.",
        )
    if artifact.revision != body.expected_revision:
        raise TeamLibraryError(
            409, "STALE_TEAM_ARTIFACT_REVISION", "The artifact changed."
        )
    if (
        team.independent_approval
        and actor["key"] == artifact.owner_actor_key
        and body.decision == "approved"
    ):
        raise TeamLibraryError(
            403,
            "INDEPENDENT_REVIEW_REQUIRED",
            "The artifact owner cannot approve their own revision under this team policy.",
        )
    try:
        result = TeamReview.model_validate(
            team_library_store.add_review(
                artifact_id,
                artifact.revision,
                actor["key"],
                body.decision,
                body.comment,
            )
        )
        if body.decision == "changes_requested":
            team_library_store.set_artifact_state(
                artifact_id,
                team_id,
                artifact.revision,
                "changes_requested",
            )
        elif team_library_store.approval_count(
            artifact_id, artifact.revision
        ) >= team.required_reviewer_count:
            team_library_store.set_artifact_state(
                artifact_id,
                team_id,
                artifact.revision,
                "approved",
                approved_revision=artifact.revision,
            )
        _audit(
            team_id,
            actor["key"],
            f"review.{body.decision}",
            "artifact",
            artifact_id,
        )
        return result
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def publish(
    session_id: str, team_id: str, artifact_id: str, expected_revision: int
) -> TeamArtifact:
    artifact, team, actor = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "artifact.publish_or_archive")
    if (
        artifact.revision != expected_revision
        or artifact.status != "approved"
        or artifact.approved_revision != artifact.revision
    ):
        raise TeamLibraryError(
            409,
            "TEAM_ARTIFACT_NOT_APPROVED",
            "Only the exact approved current revision can be published.",
        )
    try:
        result = team_library_store.set_artifact_state(
            artifact_id,
            team_id,
            artifact.revision,
            "published",
            published_revision=artifact.revision,
        )
        validated = TeamArtifact.model_validate(result)
        _audit(
            team_id,
            actor["key"],
            "artifact.published",
            "artifact",
            artifact_id,
        )
        return validated
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_revisions(
    session_id: str, team_id: str, artifact_id: str
) -> list[TeamArtifactRevisionSummary]:
    artifact, team, _actor_value = _artifact(
        session_id, team_id, artifact_id
    )
    try:
        items = [
            TeamArtifactRevisionSummary.model_validate(item)
            for item in team_library_store.list_artifact_revisions(
                artifact_id
            )
        ]
        if team.actor_role == "viewer":
            items = [
                item
                for item in items
                if artifact.deleted_at is None
                and artifact.status != "archived"
                and item.revision == artifact.published_revision
            ]
        return items
    except Exception as exc:
        raise _map_store_error(exc) from exc


def diff_revisions(
    session_id: str,
    team_id: str,
    artifact_id: str,
    from_revision: int,
    to_revision: int,
) -> TeamArtifactDiff:
    before = get_revision(
        session_id, team_id, artifact_id, from_revision
    )
    after = get_revision(
        session_id, team_id, artifact_id, to_revision
    )
    unified = "".join(difflib.unified_diff(
        before.sql.splitlines(keepends=True),
        after.sql.splitlines(keepends=True),
        fromfile=f"revision-{from_revision}.sql",
        tofile=f"revision-{to_revision}.sql",
        n=3,
    ))
    if len(unified) > 2_000_000:
        raise TeamLibraryError(
            413,
            "TEAM_ARTIFACT_DIFF_TOO_LARGE",
            "The revision diff exceeds the 2 MB response limit.",
        )
    return TeamArtifactDiff(
        artifact_id=artifact_id,
        from_revision=from_revision,
        to_revision=to_revision,
        unified_diff=unified,
    )


def archive_artifact(
    session_id: str,
    team_id: str,
    artifact_id: str,
    expected_revision: int,
    archived: bool,
) -> TeamArtifact:
    artifact, team, actor = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "artifact.publish_or_archive")
    if artifact.revision != expected_revision:
        raise TeamLibraryError(
            409, "STALE_TEAM_ARTIFACT_REVISION", "The artifact changed."
        )
    target = "archived" if archived else "draft"
    try:
        result = team_library_store.set_artifact_state(
            artifact_id, team_id, expected_revision, target
        )
        if result is None:
            raise TeamLibraryError(
                404,
                "TEAM_ARTIFACT_NOT_FOUND",
                "The artifact was not found.",
            )
        _audit(
            team_id,
            actor["key"],
            "artifact.archived" if archived else "artifact.unarchived",
            "artifact",
            artifact_id,
        )
        return TeamArtifact.model_validate(result)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def delete_artifact(
    session_id: str,
    team_id: str,
    artifact_id: str,
    expected_revision: int,
    deleted: bool,
) -> TeamArtifact:
    artifact, team, actor = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "artifact.delete")
    if artifact.revision != expected_revision:
        raise TeamLibraryError(
            409, "STALE_TEAM_ARTIFACT_REVISION", "The artifact changed."
        )
    try:
        result = team_library_store.set_artifact_deleted(
            artifact_id, team_id, expected_revision, deleted
        )
        if result is None:
            raise TeamLibraryError(
                404,
                "TEAM_ARTIFACT_NOT_FOUND",
                "The artifact was not found.",
            )
        _audit(
            team_id,
            actor["key"],
            "artifact.deleted" if deleted else "artifact.restored",
            "artifact",
            artifact_id,
        )
        return TeamArtifact.model_validate(result)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_comments(
    session_id: str,
    team_id: str,
    artifact_id: str,
    revision: int | None = None,
) -> list[TeamComment]:
    _artifact_value, team, _actor_value = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "comment.manage")
    try:
        return [
            TeamComment.model_validate(item)
            for item in team_library_store.list_comments(
                team_id, artifact_id, revision
            )
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def create_comment(
    session_id: str,
    team_id: str,
    artifact_id: str,
    body: TeamCommentCreate,
) -> TeamComment:
    artifact, team, actor = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "comment.manage")
    if body.revision > artifact.revision:
        raise TeamLibraryError(
            404,
            "TEAM_ARTIFACT_REVISION_NOT_FOUND",
            "The target revision was not found.",
        )
    revision = get_revision(
        session_id, team_id, artifact_id, body.revision
    )
    has_start = body.start_offset is not None
    has_end = body.end_offset is not None
    if body.target_kind == "sql_span":
        if (
            not has_start
            or not has_end
            or body.end_offset <= body.start_offset
            or body.end_offset > len(revision.sql)
        ):
            raise TeamLibraryError(
                422,
                "INVALID_COMMENT_SPAN",
                "SQL span comments require a valid half-open source range.",
            )
    elif has_start or has_end:
        raise TeamLibraryError(
            422,
            "INVALID_COMMENT_TARGET",
            "Source offsets are only valid for SQL span comments.",
        )
    try:
        result = TeamComment.model_validate(
            team_library_store.create_comment(
                team_id,
                artifact_id,
                actor["key"],
                body.model_dump(mode="json"),
            )
        )
        _audit(
            team_id,
            actor["key"],
            "comment.created",
            "comment",
            result.id,
        )
        return result
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def resolve_comment(
    session_id: str,
    team_id: str,
    artifact_id: str,
    comment_id: str,
    resolved: bool,
) -> TeamComment:
    _artifact_value, team, actor = _artifact(
        session_id, team_id, artifact_id
    )
    _require_action(team, "comment.manage")
    try:
        item = team_library_store.set_comment_resolved(
            team_id, artifact_id, comment_id, resolved
        )
        if item is None:
            raise TeamLibraryError(
                404, "TEAM_COMMENT_NOT_FOUND", "The comment was not found."
            )
        _audit(
            team_id,
            actor["key"],
            "comment.resolved" if resolved else "comment.reopened",
            "comment",
            comment_id,
        )
        return TeamComment.model_validate(item)
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def create_invite(
    session_id: str, team_id: str, body: TeamInviteCreate
) -> TeamInviteIssued:
    team, actor = _team(session_id, team_id)
    _require_action(team, "invite.manage")
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(
        hours=body.expires_in_hours
    )
    try:
        item = team_library_store.create_invite(
            team_id,
            team_library_store.invite_token_hash(token),
            body.role,
            body.display_name,
            actor["key"],
            expires.isoformat(),
        )
        _audit(
            team_id,
            actor["key"],
            "invite.created",
            "invite",
            str(item["id"]),
        )
        return TeamInviteIssued.model_validate({**item, "token": token})
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_invites(
    session_id: str, team_id: str
) -> list[TeamInvite]:
    team, _actor_value = _team(session_id, team_id)
    _require_action(team, "invite.manage")
    try:
        return [
            TeamInvite.model_validate(item)
            for item in team_library_store.list_invites(team_id)
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def revoke_invite(
    session_id: str, team_id: str, invite_id: str
) -> None:
    team, actor = _team(session_id, team_id)
    _require_action(team, "invite.manage")
    try:
        if not team_library_store.revoke_invite(team_id, invite_id):
            raise TeamLibraryError(
                404,
                "TEAM_INVITE_NOT_FOUND",
                "The active invitation was not found.",
            )
        _audit(
            team_id,
            actor["key"],
            "invite.revoked",
            "invite",
            invite_id,
        )
    except TeamLibraryError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def accept_invite(
    session_id: str, body: TeamInviteAccept
) -> TeamInvite:
    actor = _actor(session_id)
    try:
        item = team_library_store.accept_invite(
            team_library_store.invite_token_hash(body.token),
            actor["key"],
            actor["display_name"],
        )
        _audit(
            str(item["team_id"]),
            actor["key"],
            "invite.accepted",
            "invite",
            str(item["id"]),
        )
        return TeamInvite.model_validate(item)
    except Exception as exc:
        raise _map_store_error(exc) from exc


def export_artifact_bundle(
    session_id: str,
    team_id: str,
    artifact_id: str,
    revision_number: int,
) -> bytes:
    artifact, _team_value, actor = _artifact(
        session_id, team_id, artifact_id
    )
    revision = get_revision(
        session_id, team_id, artifact_id, revision_number
    )
    try:
        value = bundles.export_bundle(
            artifact.model_dump(mode="json"),
            revision.model_dump(mode="json"),
        )
        _audit(
            team_id,
            actor["key"],
            "bundle.exported",
            "artifact",
            artifact_id,
        )
        return value
    except bundles.BundleError as exc:
        raise TeamLibraryError(
            422, "TEAM_BUNDLE_INVALID", str(exc)
        ) from exc
    except Exception as exc:
        raise _map_store_error(exc) from exc


def import_artifact_bundle(
    session_id: str, team_id: str, body: TeamBundleImport
) -> TeamArtifact:
    team, actor = _team(session_id, team_id)
    _require_action(team, "bundle.import")
    if (
        body.folder_id is not None
        and team_library_store.get_folder(team_id, body.folder_id) is None
    ):
        raise TeamLibraryError(
            404, "TEAM_FOLDER_NOT_FOUND", "The folder was not found."
        )
    try:
        raw = base64.b64decode(body.bundle_base64, validate=True)
        parsed = bundles.import_bundle(raw)
        definitions = [
            QueryParameterDefinition.model_validate(item)
            for item in parsed["parameter_definitions"]
        ]
        validation = query_document_service.validate(
            QueryDocumentParseRequest(
                sql=parsed["sql"],
                consistency_mode=parsed["consistency_mode"],
            )
        )
        if validation.status == "blocked":
            raise TeamLibraryError(
                422,
                "TEAM_BUNDLE_SQL_BLOCKED",
                "The imported SQL did not pass read-only parser validation.",
            )
        name = body.name or parsed["name"]
        if not isinstance(name, str) or not name.strip():
            raise TeamLibraryError(
                422,
                "TEAM_BUNDLE_NAME_REQUIRED",
                "The imported artifact requires a name.",
            )
        description = parsed["description"]
        tags = parsed["tags"]
        if not isinstance(description, str) or not isinstance(tags, list):
            raise bundles.BundleError(
                "The bundle artifact metadata is invalid."
            )
        artifact = TeamArtifact.model_validate(
            team_library_store.create_artifact(
                team_id,
                actor["key"],
                {
                    "name": name[:160],
                    "description": description[:2_000],
                    "tags": sorted(
                        {
                            str(tag)[:80]
                            for tag in tags[:20]
                            if str(tag).strip()
                        },
                        key=str.casefold,
                    ),
                },
                {
                    "sql": parsed["sql"],
                    "consistency_mode": parsed["consistency_mode"],
                    "parameter_definitions": [
                        item.model_dump(mode="json")
                        for item in definitions
                    ],
                },
                parsed["source_hash"],
                folder_id=body.folder_id,
                source_artifact_id=str(parsed["source_artifact_id"])[:128],
                source_revision=int(parsed["source_revision"]),
            )
        )
        _audit(
            team_id,
            actor["key"],
            "bundle.imported",
            "artifact",
            artifact.id,
        )
        return artifact
    except TeamLibraryError:
        raise
    except query_document_service.QueryParserUnavailableError as exc:
        raise TeamLibraryError(
            503,
            "TEAM_BUNDLE_PARSER_UNAVAILABLE",
            "The T-SQL parser is required to import a bundle safely.",
            retryable=True,
        ) from exc
    except (bundles.BundleError, binascii.Error, ValueError) as exc:
        raise TeamLibraryError(
            422, "TEAM_BUNDLE_INVALID", str(exc)
        ) from exc
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_audit(
    session_id: str, team_id: str
) -> list[TeamAuditEvent]:
    team, _actor_value = _team(session_id, team_id)
    _require_action(team, "audit.read")
    try:
        return [
            TeamAuditEvent.model_validate(item)
            for item in team_library_store.list_audit(team_id)
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def fork_personal(
    session_id: str, team_id: str, artifact_id: str
) -> TeamArtifactForkResult:
    artifact, _team_value, actor = _artifact(
        session_id, team_id, artifact_id
    )
    if (
        artifact.deleted_at is not None
        or artifact.status == "archived"
        or not artifact.published_revision
    ):
        raise TeamLibraryError(
            409,
            "TEAM_ARTIFACT_NOT_PUBLISHED",
            "No active published revision is available for a personal copy.",
        )
    revision = get_revision(
        session_id,
        team_id,
        artifact_id,
        artifact.published_revision,
    )
    try:
        recipient_validation = query_document_service.validate(
            QueryDocumentParseRequest(
                session_id=session_id,
                sql=revision.sql,
                consistency_mode=revision.consistency_mode,
            )
        )
    except query_document_service.QueryParserUnavailableError as exc:
        raise TeamLibraryError(
            503,
            "TEAM_ARTIFACT_RECIPIENT_VALIDATION_UNAVAILABLE",
            "Recipient database validation is unavailable; no personal copy was created.",
            retryable=True,
        ) from exc
    if (
        recipient_validation.status != "verified"
        or not recipient_validation.server_validated
    ):
        raise TeamLibraryError(
            403,
            "TEAM_ARTIFACT_RECIPIENT_VALIDATION_FAILED",
            "The published query is not valid under the recipient's current database permissions.",
        )
    info, _binding = scope_binding_service.resolve_scope(session_id)
    payload = WorkspacePayloadV1(
        sql=revision.sql,
        consistency_mode=revision.consistency_mode,
        active_parameter_profile_id=None,
        parameter_definitions=revision.parameter_definitions,
    )
    workspace = workspace_service.create_workspace(
        session_id,
        WorkspaceCreate(
            name=f"{artifact.name} (team copy)",
            context_generation=max(
                1, int(info.get("context_generation", 1))
            ),
            source_hash=hashlib.sha256(
                revision.sql.encode("utf-8")
            ).hexdigest(),
            payload=payload,
        ),
        f"team-fork-{artifact.id}-{uuid.uuid4()}",
    )
    result = TeamArtifactForkResult(
        workspace_id=str(workspace["id"]),
        workspace_revision=int(workspace["revision"]),
        source_artifact_id=artifact.id,
        source_revision=revision.revision,
    )
    _audit(
        team_id,
        actor["key"],
        "artifact.forked",
        "artifact",
        artifact_id,
    )
    return result
