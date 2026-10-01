"""Strict, identity-first Team Query Library contracts."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.query_parameters import QueryParameterDefinition


class StrictTeamModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


TeamRole = Literal[
    "owner", "maintainer", "editor", "reviewer", "viewer"
]


class TeamLibraryCapability(StrictTeamModel):
    deployment_enabled: bool
    identity_available: bool
    identity_mode: Literal["none", "unique_sql_principal"]
    actor_key: str | None = None
    actor_display_name: str | None = None
    actions_available: bool
    reason: str | None = None
    limitations: list[str] = Field(default_factory=list)


class TeamCreate(StrictTeamModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2_000)
    independent_approval: bool = True
    required_reviewer_count: int = Field(default=1, ge=1, le=10)


class Team(TeamCreate):
    id: str
    membership_version: int = Field(ge=1)
    actor_role: TeamRole
    archived: bool
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class TeamUpdate(TeamCreate):
    expected_membership_version: int = Field(ge=1)


class TeamLifecycleRequest(StrictTeamModel):
    expected_membership_version: int = Field(ge=1)


class TeamTransferOwnership(TeamLifecycleRequest):
    actor_key: str = Field(min_length=16, max_length=128)


class TeamMember(StrictTeamModel):
    actor_key: str
    display_name: str
    role: TeamRole
    joined_at: datetime


class TeamMemberUpsert(StrictTeamModel):
    actor_key: str = Field(min_length=16, max_length=128)
    display_name: str = Field(min_length=1, max_length=160)
    role: TeamRole


class TeamFolderCreate(StrictTeamModel):
    name: str = Field(min_length=1, max_length=160)
    parent_id: str | None = Field(default=None, max_length=128)


class TeamFolderUpdate(StrictTeamModel):
    name: str = Field(min_length=1, max_length=160)
    parent_id: str | None = Field(default=None, max_length=128)


class TeamFolder(StrictTeamModel):
    id: str
    team_id: str
    parent_id: str | None = None
    name: str
    depth: int = Field(ge=0, le=10)
    created_at: datetime
    updated_at: datetime


class TeamArtifactCreate(StrictTeamModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2_000)
    workspace_id: str = Field(min_length=1, max_length=128)
    workspace_revision: int = Field(ge=1)
    tags: list[str] = Field(default_factory=list, max_length=20)
    folder_id: str | None = Field(default=None, max_length=128)


class TeamArtifactRevisionCreate(StrictTeamModel):
    expected_revision: int = Field(ge=1)
    workspace_id: str = Field(min_length=1, max_length=128)
    workspace_revision: int = Field(ge=1)


class TeamArtifactRevision(StrictTeamModel):
    artifact_id: str
    revision: int = Field(ge=1)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    sql: str = Field(max_length=2_000_000)
    consistency_mode: Literal["client_nolock", "exact"]
    parameter_definitions: list[QueryParameterDefinition] = Field(
        default_factory=list, max_length=256
    )
    created_by: str
    created_at: datetime


class TeamArtifactRevisionSummary(StrictTeamModel):
    artifact_id: str
    revision: int = Field(ge=1)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_by: str
    created_at: datetime


class TeamArtifactDiff(StrictTeamModel):
    artifact_id: str
    from_revision: int = Field(ge=1)
    to_revision: int = Field(ge=1)
    unified_diff: str = Field(max_length=2_000_000)


class TeamArtifact(StrictTeamModel):
    id: str
    team_id: str
    name: str
    description: str
    tags: list[str]
    status: Literal[
        "draft", "in_review", "changes_requested", "approved",
        "published", "archived"
    ]
    revision: int = Field(ge=1)
    approved_revision: int | None = Field(default=None, ge=1)
    published_revision: int | None = Field(default=None, ge=1)
    owner_actor_key: str
    folder_id: str | None = None
    source_artifact_id: str | None = None
    source_revision: int | None = Field(default=None, ge=1)
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class TeamReview(StrictTeamModel):
    id: str
    artifact_id: str
    revision: int = Field(ge=1)
    reviewer_actor_key: str
    decision: Literal["approved", "changes_requested"]
    comment: str = Field(default="", max_length=4_000)
    created_at: datetime


class TeamReviewRequest(StrictTeamModel):
    expected_revision: int = Field(ge=1)
    decision: Literal["approved", "changes_requested"]
    comment: str = Field(default="", max_length=4_000)


class TeamArtifactStateRequest(StrictTeamModel):
    expected_revision: int = Field(ge=1)


class TeamArtifactForkResult(StrictTeamModel):
    workspace_id: str
    workspace_revision: int
    source_artifact_id: str
    source_revision: int
    requires_apply_and_validation: bool = True


class TeamCommentCreate(StrictTeamModel):
    revision: int = Field(ge=1)
    body: str = Field(min_length=1, max_length=8_000)
    parent_id: str | None = Field(default=None, max_length=128)
    target_kind: Literal["artifact", "sql_span", "visual_node"] = "artifact"
    target_id: str | None = Field(default=None, max_length=256)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)


class TeamComment(TeamCommentCreate):
    id: str
    artifact_id: str
    author_actor_key: str
    resolved: bool = False
    created_at: datetime
    updated_at: datetime


class TeamCommentResolve(StrictTeamModel):
    resolved: bool = True


class TeamInviteCreate(StrictTeamModel):
    display_name: str = Field(min_length=1, max_length=160)
    role: Literal["maintainer", "editor", "reviewer", "viewer"]
    expires_in_hours: int = Field(default=72, ge=1, le=24 * 30)


class TeamInvite(StrictTeamModel):
    id: str
    team_id: str
    display_name: str
    role: Literal["maintainer", "editor", "reviewer", "viewer"]
    invited_by: str
    expires_at: datetime
    revoked_at: datetime | None = None
    accepted_at: datetime | None = None
    created_at: datetime


class TeamInviteIssued(TeamInvite):
    token: str = Field(min_length=32, max_length=512)


class TeamInviteAccept(StrictTeamModel):
    token: str = Field(min_length=32, max_length=512)


class TeamBundleImport(StrictTeamModel):
    bundle_base64: str = Field(min_length=1, max_length=28_000_000)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    folder_id: str | None = Field(default=None, max_length=128)


class TeamAuditEvent(StrictTeamModel):
    id: str
    team_id: str
    actor_key: str
    action: str
    target_kind: str
    target_id: str | None = None
    created_at: datetime
