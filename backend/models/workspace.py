"""Typed contracts for Daily Workspace V3 persistence.

The payload models are deliberately versioned. SQL and editor/canvas content
remain inside the encrypted payload; list responses expose only bounded
metadata needed to render a tab/recovery index.
"""
from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from models.scope import Environment, ScopeBinding
from models.query_parameters import QueryParameterDefinition
from models.schemas import QueryDocumentValidateResponse

WorkspaceState = Literal[
    "empty",
    "loading",
    "clean",
    "dirty",
    "saving",
    "conflict",
    "unavailable",
    "recoverable",
]
WorkspaceRevisionReason = Literal[
    "autosave", "explicit_save", "recovery", "import", "restore"
]
ConsistencyMode = Literal["client_nolock", "exact"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkspaceDocumentPayload(StrictModel):
    analyzer_version: str = Field(default="", max_length=128)
    source_hash: str = Field(default="", max_length=128)


class WorkspaceCanvasPayload(StrictModel):
    version: int = Field(default=3, ge=1, le=100)
    state: dict[str, Any] = Field(default_factory=dict)
    positions: dict[str, Any] = Field(default_factory=dict)


class WorkspaceEditorPayload(StrictModel):
    anchor: int = Field(default=0, ge=0, le=2_000_000)
    head: int = Field(default=0, ge=0, le=2_000_000)
    folds: list[dict[str, int]] = Field(default_factory=list, max_length=10_000)


class WorkspaceUiPayload(StrictModel):
    panel_sizes: dict[str, float] = Field(default_factory=dict)
    mobile_view: str = Field(default="canvas", max_length=64)


class WorkspacePayloadV1(StrictModel):
    payload_version: Literal[1] = 1
    sql: str = Field(default="", max_length=2_000_000)
    consistency_mode: ConsistencyMode = "exact"
    document: WorkspaceDocumentPayload = Field(
        default_factory=WorkspaceDocumentPayload
    )
    canvas: WorkspaceCanvasPayload = Field(default_factory=WorkspaceCanvasPayload)
    editor: WorkspaceEditorPayload = Field(default_factory=WorkspaceEditorPayload)
    active_parameter_profile_id: str | None = Field(
        default=None, max_length=128
    )
    parameter_definitions: list[QueryParameterDefinition] = Field(
        default_factory=list, max_length=256
    )
    ui: WorkspaceUiPayload = Field(default_factory=WorkspaceUiPayload)

    @field_validator("editor")
    @classmethod
    def editor_offsets_fit_source(
        cls, editor: WorkspaceEditorPayload, info: Any
    ) -> WorkspaceEditorPayload:
        sql = str(info.data.get("sql", ""))
        if editor.anchor > len(sql) or editor.head > len(sql):
            raise ValueError("Editor selection is outside the SQL source.")
        return editor


def _validate_name(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("Workspace name cannot be blank.")
    if any(unicodedata.category(character) == "Cc" for character in normalized):
        raise ValueError("Workspace name cannot contain control characters.")
    return normalized


class WorkspaceCreate(StrictModel):
    name: str = Field(min_length=1, max_length=160)
    pinned: bool = False
    display_order: int = Field(default=0, ge=0, le=499)
    context_generation: int = Field(ge=1)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    payload: WorkspacePayloadV1 = Field(default_factory=WorkspacePayloadV1)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_name(value)


class WorkspaceUpdate(StrictModel):
    expected_revision: int = Field(ge=1)
    context_generation: int = Field(ge=1)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    name: str = Field(min_length=1, max_length=160)
    pinned: bool = False
    display_order: int = Field(default=0, ge=0, le=499)
    payload: WorkspacePayloadV1

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_name(value)


class WorkspaceCheckpoint(StrictModel):
    expected_revision: int = Field(ge=1)
    context_generation: int = Field(ge=1)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    payload: WorkspacePayloadV1


class WorkspaceRestore(StrictModel):
    expected_revision: int = Field(ge=1)
    context_generation: int = Field(ge=1)
    revision: int = Field(ge=1)


class WorkspaceRebindRequest(StrictModel):
    expected_revision: int = Field(ge=1)
    context_generation: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)

    @field_validator("name")
    @classmethod
    def validate_optional_name(cls, value: str | None) -> str | None:
        return _validate_name(value) if value is not None else value


class WorkspaceSummary(StrictModel):
    id: str
    name: str
    revision: int
    source_hash: str
    state: WorkspaceState
    pinned: bool
    display_order: int
    context_generation: int
    binding: ScopeBinding
    created_at: datetime
    updated_at: datetime
    last_opened_at: datetime


class WorkspaceDetail(WorkspaceSummary):
    payload: WorkspacePayloadV1


class WorkspaceRevisionSummary(StrictModel):
    workspace_id: str
    revision: int
    source_hash: str
    reason: WorkspaceRevisionReason
    created_at: datetime


class WorkspaceRevisionDetail(WorkspaceRevisionSummary):
    payload: WorkspacePayloadV1


class WorkspaceRebindPreview(StrictModel):
    source_workspace_id: str
    source_revision: int = Field(ge=1)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_binding: ScopeBinding
    target_binding: ScopeBinding
    target_context_generation: int = Field(ge=1)
    status: Literal["ready", "blocked", "empty", "same_binding"]
    validation: QueryDocumentValidateResponse | None = None
    limitations: list[str] = Field(default_factory=list, max_length=20)


class WorkspaceRebindResult(StrictModel):
    workspace: WorkspaceDetail
    preview: WorkspaceRebindPreview
