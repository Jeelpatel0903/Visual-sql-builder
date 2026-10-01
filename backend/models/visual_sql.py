"""Strict QueryDocument V3 shadow-mode visual SQL contracts."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from models.schemas import (
    QueryChangedRange,
    QueryDocumentDiagnostic,
    QueryDocumentEditOperation,
    QueryDocumentV2,
    QueryDocumentValidateResponse,
    QueryDocumentSpan,
)


class StrictVisualSqlModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VisualCapability(StrictVisualSqlModel):
    view: Literal["supported", "partial", "summary", "hidden"]
    edit: Literal["supported", "preview_only", "source_locked"]
    operations: list[str] = Field(default_factory=list, max_length=100)
    reason_code: str
    message: str
    evidence_status: Literal["statically_proven", "unresolved"]


class QueryExpressionNodeV3(StrictVisualSqlModel):
    id: str
    parent_id: str | None = None
    kind: str
    label: str
    scope_id: str
    recursive: bool
    correlation_resolved: bool
    span: QueryDocumentSpan
    capability: VisualCapability


class QueryDocumentV3(StrictVisualSqlModel):
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    document_version: Literal[3]
    root_id: str | None = None
    read_only: bool
    lossless: bool
    nodes: list[QueryExpressionNodeV3] = Field(max_length=20_000)
    v2_fallback: QueryDocumentV2 | None = None


class VisualSqlParseRequest(StrictVisualSqlModel):
    sql: str = Field(min_length=1, max_length=2_000_000)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"


class VisualSqlV3Response(StrictVisualSqlModel):
    analyzer_version: str
    success: bool
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    document: QueryDocumentV3 | None = None
    diagnostics: list[QueryDocumentDiagnostic] = Field(max_length=1_024)


class VisualSqlEditRequest(VisualSqlParseRequest):
    base_source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_document_version: Literal[3]
    expected_analyzer_version: str = Field(min_length=1, max_length=200)
    node_id: str = Field(min_length=1, max_length=200)
    operation: QueryDocumentEditOperation


class VisualSqlEditResponse(StrictVisualSqlModel):
    analyzer_version: str
    success: bool
    source: str = Field(max_length=2_000_000)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    document: QueryDocumentV3 | None = None
    diagnostics: list[QueryDocumentDiagnostic] = Field(max_length=1_024)
    changed_ranges: list[QueryChangedRange] = Field(max_length=10_000)
    intended_ast_delta_proven: bool
    equivalence_status: str


class VisualSqlValidationResponse(StrictVisualSqlModel):
    visual: VisualSqlV3Response
    database: QueryDocumentValidateResponse
    status: Literal["verified", "valid", "blocked"]
    limitations: list[str]


class VisualSqlLayoutMigrateRequest(StrictVisualSqlModel):
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    from_version: Literal[2]
    positions: dict[str, dict[str, float]] = Field(default_factory=dict)


class VisualSqlLayoutMigrateResponse(StrictVisualSqlModel):
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    layout_version: Literal[3] = 3
    migrated_positions: dict[str, dict[str, float]]
    unresolved_ids: list[str]
    limitations: list[str]
