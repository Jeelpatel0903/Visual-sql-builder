"""Canonical domain contracts shared by all roadmap features."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.scope import ScopeBinding

T = TypeVar("T")

ArtifactKind = Literal[
    "workspace",
    "query",
    "parameter_profile",
    "result_view",
    "automation",
    "snippet",
    "team_query",
    "regression_suite",
]
OwnerScope = Literal["principal", "workspace", "team"]
EvidenceStatus = Literal[
    "database_verified",
    "catalog_verified",
    "statically_proven",
    "observed_exact",
    "observed_sampled",
    "estimated",
    "inferred",
    "unresolved",
]
EvidenceSource = Literal[
    "result_description",
    "catalog_snapshot",
    "scriptdom",
    "runtime_probe",
    "execution_plan",
    "query_store",
    "profiler",
    "user_assertion",
]
JobStatus = Literal[
    "queued",
    "running",
    "cancelling",
    "cancelled",
    "succeeded",
    "partial",
    "failed",
    "expired",
]


class StrictDomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _utc(value: datetime | None, label: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must include a UTC offset.")
    return value.astimezone(timezone.utc)


def validate_artifact_name(value: str) -> str:
    normalized = " ".join(value.split())
    if not normalized or len(normalized) > 160:
        raise ValueError("Artifact names must contain 1 to 160 characters.")
    if any(ord(character) < 32 or ord(character) == 127 for character in normalized):
        raise ValueError("Artifact names cannot contain control characters.")
    return normalized


class ArtifactIdentity(StrictDomainModel):
    id: str
    kind: ArtifactKind
    owner_scope: OwnerScope
    owner_id: str
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None

    @field_validator("id")
    @classmethod
    def opaque_id(cls, value: str) -> str:
        try:
            uuid.UUID(value)
        except ValueError as exc:
            raise ValueError("Durable identities must be opaque UUIDs.") from exc
        return value

    @field_validator("owner_id")
    @classmethod
    def opaque_owner_id(cls, value: str) -> str:
        if not value or len(value) > 256:
            raise ValueError("Owner identities must be bounded opaque identifiers.")
        return value

    @model_validator(mode="after")
    def timestamps(self) -> "ArtifactIdentity":
        self.created_at = _utc(self.created_at, "created_at")  # type: ignore[assignment]
        self.updated_at = _utc(self.updated_at, "updated_at")  # type: ignore[assignment]
        self.deleted_at = _utc(self.deleted_at, "deleted_at")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at.")
        return self


class QuerySourceIdentity(StrictDomainModel):
    raw_source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    normalized_shape_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    parser_version: str = Field(min_length=1, max_length=80)
    statement_count: int = Field(ge=1, le=100_000)
    statement_kind: Literal["select"] = "select"
    consistency_mode: Literal["client_nolock", "exact"]


class EvidenceCoverage(StrictDomainModel):
    numerator: int | None = Field(default=None, ge=0)
    denominator: int | None = Field(default=None, ge=0)
    sample_count: int | None = Field(default=None, ge=0)
    complete: bool = False
    unit: str = Field(default="", max_length=40)

    @model_validator(mode="after")
    def valid_ratio(self) -> "EvidenceCoverage":
        if (
            self.numerator is not None
            and self.denominator is not None
            and self.numerator > self.denominator
        ):
            raise ValueError("Evidence numerator cannot exceed its denominator.")
        return self


class EvidenceScope(StrictDomainModel):
    installation_id: str
    server_key: str
    database_key: str
    principal_key: str


class EvidenceRef(StrictDomainModel):
    id: str
    status: EvidenceStatus
    source: EvidenceSource
    scope: EvidenceScope
    source_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    snapshot_id: str | None = None
    captured_at: datetime
    expires_at: datetime | None = None
    coverage: EvidenceCoverage = Field(default_factory=EvidenceCoverage)
    limitations: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("limitations")
    @classmethod
    def safe_limitations(cls, value: list[str]) -> list[str]:
        return [item[:500] for item in value]

    @model_validator(mode="after")
    def timestamps(self) -> "EvidenceRef":
        self.captured_at = _utc(self.captured_at, "captured_at")  # type: ignore[assignment]
        self.expires_at = _utc(self.expires_at, "expires_at")
        return self


class SourceSpan(StrictDomainModel):
    start_line: int = Field(ge=1)
    start_column: int = Field(ge=1)
    end_line: int = Field(ge=1)
    end_column: int = Field(ge=1)
    start_offset: int = Field(ge=0)
    length: int = Field(ge=0)


class Diagnostic(StrictDomainModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,79}$")
    severity: Literal["info", "warning", "error"]
    blocking: bool
    message: str = Field(min_length=1, max_length=1000)
    remediation: str = Field(default="", max_length=1000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=2000)
    source_span: SourceSpan | None = None
    field_path: str | None = Field(default=None, max_length=256)


class FieldError(StrictDomainModel):
    field_path: str = Field(max_length=256)
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,79}$")
    message: str = Field(max_length=500)


class ApiErrorPayload(StrictDomainModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,79}$")
    message: str = Field(min_length=1, max_length=1000)
    correlation_id: str = Field(max_length=128)
    retryable: bool = False
    remediation: str = Field(default="", max_length=1000)
    field_errors: list[FieldError] = Field(default_factory=list, max_length=100)
    details: dict[str, Any] = Field(default_factory=dict, max_length=50)


class BackgroundJob(StrictDomainModel):
    id: str
    kind: Literal[
        "export",
        "accuracy_analysis",
        "plan_capture",
        "query_store_analysis",
        "automation_run",
        "history_maintenance",
        "navigation_index",
        "regression_run",
    ]
    owner_principal_key: str
    binding: ScopeBinding
    status: JobStatus
    phase: str = Field(min_length=1, max_length=80)
    progress: float | None = Field(default=None, ge=0, le=100)
    message: str = Field(default="", max_length=1000)
    artifact_id: str | None = None
    artifact_revision: int | None = Field(default=None, ge=1)
    source_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    created_at: datetime
    started_at: datetime | None = None
    updated_at: datetime
    finished_at: datetime | None = None
    expires_at: datetime
    correlation_id: str = Field(max_length=128)
    error_code: str | None = Field(default=None, max_length=80)
    retryable: bool = False

    @model_validator(mode="after")
    def validate_job(self) -> "BackgroundJob":
        for field in (
            "created_at",
            "started_at",
            "updated_at",
            "finished_at",
            "expires_at",
        ):
            setattr(self, field, _utc(getattr(self, field), field))
        if self.finished_at is not None and self.status not in {
            "cancelled",
            "succeeded",
            "partial",
            "failed",
            "expired",
        }:
            raise ValueError("Only terminal jobs may have finished_at.")
        return self


class PageEnvelope(StrictDomainModel, Generic[T]):
    items: list[T] = Field(default_factory=list)
    next_cursor: str | None = Field(default=None, max_length=4096)
    partial: bool = False
    warnings: list[Diagnostic] = Field(default_factory=list, max_length=100)


_JOB_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled", "failed", "expired"}),
    "running": frozenset({"cancelling", "cancelled", "succeeded", "partial", "failed"}),
    "cancelling": frozenset({"cancelled", "failed"}),
    "cancelled": frozenset(),
    "succeeded": frozenset(),
    "partial": frozenset(),
    "failed": frozenset(),
    "expired": frozenset(),
}


def require_job_transition(current: JobStatus, target: JobStatus) -> None:
    if target == current:
        return
    if target not in _JOB_TRANSITIONS[current]:
        raise ValueError(f"Invalid background-job transition: {current} -> {target}.")
