"""Encrypted semantic query history contracts."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.scope import ScopeBinding


class StrictHistoryModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


HistoryStatus = Literal[
    "running",
    "succeeded",
    "cancelled",
    "timed_out",
    "failed",
    "validation_failed",
    "blocked",
    "imported",
]


class QueryHistorySummary(StrictHistoryModel):
    id: str
    status: HistoryStatus
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    shape_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    binding: ScopeBinding
    consistency_mode: Literal["client_nolock", "exact"]
    workspace_id: str | None = None
    workspace_revision: int | None = Field(default=None, ge=1)
    parameter_profile_id: str | None = None
    parameter_profile_revision: int | None = Field(default=None, ge=1)
    row_count: int | None = Field(default=None, ge=0)
    truncated: bool = False
    truncation_reason: str | None = None
    duration_ms: float | None = Field(default=None, ge=0)
    duration_bucket: str
    row_bucket: str
    error_code: str
    exact_source_available: bool
    created_at: datetime
    finished_at: datetime | None = None


class QueryHistoryDetail(QueryHistorySummary):
    sql: str | None = Field(default=None, max_length=2_000_000)


class QueryHistoryPage(StrictHistoryModel):
    items: list[QueryHistorySummary] = Field(max_length=100)
    next_cursor: str | None = None
    retention_days: int = Field(ge=1, le=3650)
    max_entries: int = Field(ge=1, le=1_000_000)


class QueryHistoryDeleteRange(StrictHistoryModel):
    before: datetime | None = None
    after: datetime | None = None
    statuses: list[HistoryStatus] = Field(default_factory=list, max_length=8)


class QueryHistoryDeleteResult(StrictHistoryModel):
    deleted: int = Field(ge=0)


class QueryHistoryDiffRequest(StrictHistoryModel):
    left_id: str = Field(min_length=8, max_length=128)
    right_id: str = Field(min_length=8, max_length=128)


class QueryHistoryTextHunk(StrictHistoryModel):
    kind: Literal["equal", "insert", "delete", "replace"]
    left_start: int = Field(ge=0)
    left_length: int = Field(ge=0)
    right_start: int = Field(ge=0)
    right_length: int = Field(ge=0)


class QueryHistorySemanticChange(StrictHistoryModel):
    kind: Literal["added", "removed", "modified", "moved", "unresolved"]
    category: str
    before: str | None = None
    after: str | None = None
    evidence_status: Literal["statically_proven", "unresolved"]


class QueryHistoryDiffResponse(StrictHistoryModel):
    left_id: str
    right_id: str
    left_source_hash: str
    right_source_hash: str
    analyzer_version: str
    text_hunks: list[QueryHistoryTextHunk] = Field(max_length=20_000)
    semantic_changes: list[QueryHistorySemanticChange] = Field(max_length=10_000)
    supported_nodes: int = Field(ge=0)
    unresolved_nodes: int = Field(ge=0)
    summary: str
    equivalence_status: Literal[
        "exact_source",
        "format_or_alias_only",
        "structural_changes",
        "no_supported_semantic_change_detected",
        "unresolved",
    ]


class BrowserHistoryImportEntry(StrictHistoryModel):
    sql: str = Field(min_length=1, max_length=2_000_000)
    status: Literal["succeeded", "failed", "cancelled"] = "succeeded"
    row_count: int | None = Field(default=None, ge=0)
    duration_ms: float | None = Field(default=None, ge=0)
    created_at: datetime | None = None


class BrowserHistoryImportRequest(StrictHistoryModel):
    entries: list[BrowserHistoryImportEntry] = Field(max_length=500)


class BrowserHistoryImportResult(StrictHistoryModel):
    imported: int = Field(ge=0)
    skipped: int = Field(ge=0)
