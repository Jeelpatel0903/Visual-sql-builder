"""Public contracts for rollback-first stored-procedure regression suites."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from models.profiler import CaptureTier, ProfilerParameter, ProfilerSource


AssertionKind = Literal[
    "result_set_count",
    "row_count",
    "shape",
    "no_messages",
    "value_null",
    "value_not_null",
    "value_equals",
    "value_range",
    "unique",
    "digest",
]


class RegressionAssertion(BaseModel):
    id: Optional[str] = None
    kind: AssertionKind
    result_set: int = Field(default=0, ge=0, le=63)
    column_ordinal: Optional[int] = Field(default=None, ge=0, le=4095)
    expected: Any = None
    minimum: Any = None
    maximum: Any = None
    columns: list[dict[str, Any]] = Field(default_factory=list, max_length=4096)
    ordered: bool = True
    required: bool = True

    @model_validator(mode="after")
    def validate_target(self) -> "RegressionAssertion":
        if self.kind.startswith("value_") and self.column_ordinal is None:
            raise ValueError("Value assertions require a column ordinal.")
        if self.kind in {"unique", "digest"} and self.column_ordinal is None:
            raise ValueError("Uniqueness and digest assertions require a column ordinal.")
        return self


class RegressionCase(BaseModel):
    id: Optional[str] = None
    name: str = Field(min_length=1, max_length=160)
    parameters: list[ProfilerParameter] = Field(default_factory=list, max_length=1024)
    tags: list[str] = Field(default_factory=list, max_length=20)
    timeout_seconds: int = Field(default=300, ge=1, le=300)
    requested_tier: CaptureTier = "auto"
    assertions: list[RegressionAssertion] = Field(default_factory=list, max_length=200)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(item.strip()[:64] for item in value if item.strip()))


class RegressionThresholds(BaseModel):
    minimum_observed_coverage: Optional[float] = Field(default=None, ge=0, le=100)
    elapsed_percent: Optional[float] = Field(default=None, ge=0, le=10_000)
    cpu_percent: Optional[float] = Field(default=None, ge=0, le=10_000)
    logical_reads_percent: Optional[float] = Field(default=None, ge=0, le=10_000)
    require_metrics: bool = False
    fail_on_plan_change: bool = False


class RegressionSuiteCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)
    source: ProfilerSource
    cases: list[RegressionCase] = Field(min_length=1, max_length=100)
    fail_fast: bool = True
    thresholds: RegressionThresholds = Field(default_factory=RegressionThresholds)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return " ".join(value.split())


class RegressionSuiteUpdate(RegressionSuiteCreate):
    expected_revision: int = Field(ge=1)


class RegressionSuiteSummary(BaseModel):
    id: str
    name: str
    description: str = ""
    revision: int
    status: Literal["draft", "validated", "enabled", "needs_review", "archived"]
    source_kind: Literal["catalog", "draft"]
    object_name: str
    definition_hash: str = ""
    case_count: int
    created_at: str
    updated_at: str


class RegressionSuiteDetail(RegressionSuiteSummary):
    source: ProfilerSource
    cases: list[RegressionCase]
    fail_fast: bool
    thresholds: RegressionThresholds


class RegressionSuiteStatusRequest(BaseModel):
    expected_revision: int = Field(ge=1)
    status: Literal["draft", "enabled", "archived"]


class RegressionDuplicateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class RegressionCasePreflight(BaseModel):
    case_id: str
    case_name: str
    safe_to_run: bool
    preflight_id: Optional[str] = None
    resolved_tier: str = "basic"
    estimated_seconds: int = 0
    diagnostics: list[dict[str, Any]] = Field(default_factory=list)


class RegressionPreflight(BaseModel):
    preflight_id: str
    suite_id: str
    suite_revision: int
    definition_hash: str
    environment: str
    safe_to_run: bool
    expires_at: str
    confirmation_phrase: str
    estimated_seconds: int
    concurrency: Literal["sequential"] = "sequential"
    cases: list[RegressionCasePreflight]
    diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    rollback_notice: str


class RegressionConfirmationRequest(BaseModel):
    preflight_id: str
    phrase: str = Field(min_length=1, max_length=1024)


class RegressionConfirmation(BaseModel):
    token: str
    expires_at: str


class RegressionRunCreate(BaseModel):
    preflight_id: str
    confirmation_token: str


RegressionRunStatus = Literal[
    "queued",
    "running",
    "passed",
    "failed",
    "partial",
    "cancelled",
    "interrupted",
]


class RegressionRun(BaseModel):
    id: str
    suite_id: str
    suite_revision: int
    status: RegressionRunStatus
    progress: float = Field(default=0, ge=0, le=1)
    current_case: Optional[int] = None
    case_count: int
    passed_cases: int = 0
    failed_cases: int = 0
    partial_cases: int = 0
    assertion_failures: int = 0
    observed_coverage: Optional[float] = None
    rollback_verified: bool = False
    message: str = ""
    error_code: str = ""
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class RegressionRunDetail(RegressionRun):
    snapshot: dict[str, Any] = Field(default_factory=dict)
    cases: list[dict[str, Any]] = Field(default_factory=list)
    coverage: list[dict[str, Any]] = Field(default_factory=list)
    comparison: dict[str, Any] = Field(default_factory=dict)


class RegressionBaselineCreate(BaseModel):
    run_id: str
    case_id: Optional[str] = None


class RegressionBaseline(BaseModel):
    id: str
    suite_id: str
    suite_revision: int
    run_id: str
    case_id: Optional[str] = None
    definition_hash: str
    capability_fingerprint: str
    created_at: str

