"""Strict contracts for static and bounded Query Accuracy evidence."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from models.scope import ScopeBinding
from models.schemas import QueryDocumentSpan

EvidenceStatus = Literal[
    "database_verified",
    "catalog_verified",
    "statically_proven",
    "unresolved",
]
AccuracyCheckCode = Literal[
    "join_cardinality",
    "grain_key_coverage",
    "outer_join_filter",
    "distinct_masking",
    "aggregate_multiplication",
]


class StrictAccuracyModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AccuracyIntent(StrictAccuracyModel):
    expected_grain_ordinals: list[int] = Field(
        default_factory=list, max_length=10
    )
    measure_ordinals: list[int] = Field(default_factory=list, max_length=20)
    checks: list[AccuracyCheckCode] = Field(
        default_factory=lambda: ["join_cardinality"],
        min_length=1,
        max_length=5,
    )
    observation_mode: Literal["static", "exact"] = "static"

    @field_validator(
        "expected_grain_ordinals", "measure_ordinals", "checks"
    )
    @classmethod
    def unique_items(cls, value: list) -> list:
        if len(value) != len(set(value)):
            raise ValueError("Accuracy intent entries must be unique.")
        return value

    @field_validator("expected_grain_ordinals", "measure_ordinals")
    @classmethod
    def valid_ordinals(cls, value: list[int]) -> list[int]:
        if any(item < 1 or item > 4_096 for item in value):
            raise ValueError("Output ordinals must be between 1 and 4096.")
        return value


class AccuracyPreflightRequest(StrictAccuracyModel):
    sql: str = Field(min_length=1, max_length=2_000_000)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consistency_mode: Literal["client_nolock", "exact"] = "exact"
    workspace_id: str | None = Field(default=None, min_length=8, max_length=128)
    query_revision: int | None = Field(default=None, ge=1)
    intent: AccuracyIntent = Field(default_factory=AccuracyIntent)


class AccuracyEvidenceCoverage(StrictAccuracyModel):
    mode: Literal["static"]
    checked_items: int = Field(ge=0)
    total_items: int = Field(ge=0)
    population_known: Literal[False] = False


class AccuracyEvidenceRef(StrictAccuracyModel):
    id: str
    status: EvidenceStatus
    source: Literal["scriptdom", "result_description", "catalog_snapshot"]
    scope: ScopeBinding
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    captured_at: datetime
    coverage: AccuracyEvidenceCoverage
    limitations: list[str] = Field(default_factory=list, max_length=20)


class AccuracyCheck(StrictAccuracyModel):
    code: AccuracyCheckCode
    status: Literal[
        "passed_supported",
        "warning",
        "unresolved",
        "not_requested",
        "not_supported",
    ]
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class AccuracyJoinClassification(StrictAccuracyModel):
    join_id: str
    source_node_id: str
    target_node_id: str
    classification: Literal[
        "one_to_one",
        "many_to_one",
        "one_to_many",
        "many_to_many",
        "cross",
        "ambiguous",
        "unresolved",
    ]
    evidence_id: str
    relationship_id: str | None = None
    trusted: bool | None = None
    limitations: list[str] = Field(default_factory=list, max_length=20)


class AccuracyFinding(StrictAccuracyModel):
    id: str
    code: str
    severity: Literal["info", "warning", "error"]
    blocking: Literal[False] = False
    evidence_status: EvidenceStatus
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    scope: ScopeBinding
    source_span: QueryDocumentSpan | None = None
    explanation: str = Field(min_length=1, max_length=1_000)
    remediation: str = Field(default="", max_length=1_000)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class AccuracyCoverage(StrictAccuracyModel):
    mode: Literal["static"]
    requested_checks: int = Field(ge=0)
    passed_supported_checks: int = Field(ge=0)
    warning_checks: int = Field(ge=0)
    unresolved_checks: int = Field(ge=0)
    classified_joins: int = Field(ge=0)
    total_joins: int = Field(ge=0)
    population_known: Literal[False] = False


class AccuracyRuntimeObservation(StrictAccuracyModel):
    supported: bool = False
    modes: list[Literal["static", "exact"]] = Field(
        default_factory=lambda: ["static"], max_length=2
    )
    required_permissions: list[str] = Field(
        default_factory=list, max_length=10
    )
    estimated_probe_count: int = Field(default=0, ge=0, le=20)
    timeout_seconds: int = Field(default=0, ge=0, le=30)
    reason: str = Field(min_length=1, max_length=1_000)
    confirmation_required: bool = False
    confirmation_phrase: str | None = Field(
        default=None, min_length=1, max_length=512
    )


class AccuracyPreflightResponse(StrictAccuracyModel):
    preflight_id: str
    gate_state: Literal[
        "passed_supported_checks", "warning", "partial"
    ]
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consistency_mode: Literal["client_nolock", "exact"]
    workspace_id: str | None = None
    query_revision: int | None = Field(default=None, ge=1)
    binding: ScopeBinding
    context_generation: int = Field(ge=1)
    analyzer_version: str
    evidence: list[AccuracyEvidenceRef] = Field(max_length=20)
    checks: list[AccuracyCheck] = Field(max_length=10)
    joins: list[AccuracyJoinClassification] = Field(max_length=10)
    findings: list[AccuracyFinding] = Field(max_length=100)
    coverage: AccuracyCoverage
    runtime_observation: AccuracyRuntimeObservation
    limitations: list[str] = Field(default_factory=list, max_length=50)
    created_at: datetime
    expires_at: datetime


class AccuracyConfirmationRequest(StrictAccuracyModel):
    preflight_id: str = Field(min_length=10, max_length=200)
    phrase: str = Field(min_length=1, max_length=512)


class AccuracyConfirmationResponse(StrictAccuracyModel):
    token: str
    expires_at: datetime


class AccuracyRunCreate(AccuracyPreflightRequest):
    preflight_id: str = Field(min_length=10, max_length=200)
    confirmation_token: str = Field(min_length=32, max_length=512)


class AccuracyMetric(StrictAccuracyModel):
    code: Literal[
        "total_rows",
        "distinct_grain_groups",
        "duplicate_grain_groups",
        "duplicate_excess_rows",
        "null_grain_rows",
        "maximum_multiplicity",
    ]
    value: int = Field(ge=0)
    unit: Literal["rows", "groups", "count"]
    evidence_status: Literal["observed_exact"]
    limitations: list[str] = Field(default_factory=list, max_length=10)


class AccuracyObservedCoverage(StrictAccuracyModel):
    mode: Literal["observed_exact"] = "observed_exact"
    tested_rows: int = Field(ge=0)
    population_known: Literal[True] = True
    completed_without_timeout: Literal[True] = True
    consistency_mode: Literal["exact"] = "exact"
    captured_at: datetime


class AccuracyRun(StrictAccuracyModel):
    id: str
    preflight_id: str
    status: Literal[
        "queued", "running", "succeeded", "failed", "cancelled", "stale"
    ]
    gate_state: Literal[
        "running", "passed_supported_checks", "warning", "partial", "stale"
    ]
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    workspace_id: str | None = None
    query_revision: int | None = Field(default=None, ge=1)
    binding: ScopeBinding
    context_generation: int = Field(ge=1)
    grain_ordinals: list[int] = Field(min_length=1, max_length=10)
    metrics: list[AccuracyMetric] = Field(
        default_factory=list, max_length=10
    )
    coverage: AccuracyObservedCoverage | None = None
    no_row_values_returned: Literal[True] = True
    message: str = Field(default="", max_length=1_000)
    error_code: str = Field(default="", max_length=100)
    created_at: datetime
    completed_at: datetime | None = None
    expires_at: datetime
