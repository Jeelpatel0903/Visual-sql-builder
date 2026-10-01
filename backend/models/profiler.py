"""Public contracts for Stored Procedure Profiler APIs."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

MetricProvenance = Literal[
    "measured", "sampled", "calculated", "estimated", "unavailable"
]
CaptureTier = Literal["auto", "basic", "plan", "observed", "full"]
ResolvedCaptureTier = Literal["basic", "plan", "observed", "full"]
ExecutionMode = Literal["rollback", "commit"]
RunStatus = Literal[
    "queued",
    "preparing",
    "running",
    "cancelling",
    "completed",
    "failed",
    "cancelled",
    "timed_out",
    "interrupted",
]


class MetricValue(BaseModel):
    value: Optional[float] = None
    unit: str
    provenance: MetricProvenance
    scope: str = "run"
    precision: Optional[float] = None
    unavailable_reason: Optional[str] = None

    @model_validator(mode="after")
    def validate_unavailable(self) -> "MetricValue":
        if self.provenance == "unavailable":
            self.value = None
            if not self.unavailable_reason:
                self.unavailable_reason = "SQL Server did not expose this metric."
        return self


class ProfilerSource(BaseModel):
    kind: Literal["catalog", "draft"]
    object_name: Optional[str] = Field(default=None, max_length=512)
    sql: Optional[str] = Field(default=None, max_length=2_000_000)
    filename: Optional[str] = Field(default=None, max_length=260)
    definition_hash: Optional[str] = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_source(self) -> "ProfilerSource":
        if self.kind == "catalog" and not (self.object_name or "").strip():
            raise ValueError("Select a catalog stored procedure.")
        if self.kind == "draft" and not (self.sql or "").strip():
            raise ValueError("Paste or upload a stored procedure definition.")
        if self.kind == "draft" and self.filename:
            filename = self.filename.replace("\\", "/").split("/")[-1]
            if not filename.casefold().endswith(".sql"):
                raise ValueError("Uploaded profiler source must be a .sql file.")
            self.filename = filename
        return self


class ProfilerParameter(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    value: Any = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        name = value.strip()
        if not name.startswith("@"):
            name = "@" + name
        if not name[1:].replace("_", "a").isalnum():
            raise ValueError("Parameter names may contain only letters, numbers, and underscores.")
        return name


class PreflightRequest(BaseModel):
    source: ProfilerSource
    parameters: list[ProfilerParameter] = Field(default_factory=list, max_length=1024)
    execution_mode: ExecutionMode = "rollback"
    requested_tier: CaptureTier = "auto"


class SourceSpan(BaseModel):
    start_line: int = Field(default=1, ge=1)
    start_column: int = Field(default=1, ge=1)
    end_line: int = Field(default=1, ge=1)
    end_column: int = Field(default=1, ge=1)
    start_offset: int = Field(default=0, ge=0)
    length: int = Field(default=0, ge=0)


class ProfilerParameterDefinition(BaseModel):
    name: str
    data_type: str
    has_default: bool = False
    default: Optional[str] = None
    is_output: bool = False
    is_readonly: bool = False
    required: bool = True
    max_length: Optional[int] = None
    precision: Optional[int] = None
    scale: Optional[int] = None
    table_columns: list[dict[str, Any]] = Field(default_factory=list)


class ProfilerStatementDefinition(BaseModel):
    id: str
    parent_id: Optional[str] = None
    kind: str
    label: str
    text: str = ""
    span: SourceSpan
    destructive: bool = False
    transaction_control: bool = False
    external_effect: bool = False
    dynamic: bool = False
    references: list[str] = Field(default_factory=list)


class CapabilityItem(BaseModel):
    available: bool
    reason: str = ""
    permission: Optional[str] = None


class CapabilityReport(BaseModel):
    engine: str = "sqlserver"
    edition: str = ""
    product_version: str = ""
    engine_edition: int = 0
    platform: Literal["sqlserver", "azure_sql_database", "azure_managed_instance"] = (
        "sqlserver"
    )
    highest_tier: ResolvedCaptureTier = "basic"
    actual_plans: CapabilityItem
    live_profiles: CapabilityItem
    extended_events: CapabilityItem
    execute_draft: CapabilityItem
    limitations: list[str] = Field(default_factory=list)


class PreflightDiagnostic(BaseModel):
    code: str
    severity: Literal["info", "warning", "error"]
    message: str
    remediation: str = ""
    statement_id: Optional[str] = None
    span: Optional[SourceSpan] = None


class PreflightResult(BaseModel):
    preflight_id: str
    expires_at: str
    request_hash: str
    object_name: str
    source_kind: Literal["catalog", "draft"]
    definition_hash: str
    database: str
    server: str
    environment: str
    safe_to_run: bool
    rollback_available: bool
    confirmation_required: bool
    confirmation_phrase: Optional[str] = None
    resolved_tier: ResolvedCaptureTier
    capabilities: CapabilityReport
    parameters: list[ProfilerParameterDefinition] = Field(default_factory=list)
    statements: list[ProfilerStatementDefinition] = Field(default_factory=list)
    offset_map: list[dict[str, int]] = Field(default_factory=list)
    diagnostics: list[PreflightDiagnostic] = Field(default_factory=list)


class ConfirmationRequest(BaseModel):
    preflight_id: str
    phrase: str = Field(min_length=1, max_length=1024)


class ConfirmationResponse(BaseModel):
    token: str
    expires_at: str


class CreateProfilerRunRequest(PreflightRequest):
    preflight_id: str
    confirmation_token: Optional[str] = None


class ProfilerRun(BaseModel):
    id: str
    status: RunStatus
    object_name: str
    source_kind: str
    definition_hash: str
    server: str
    database: str
    environment: str
    execution_mode: ExecutionMode
    requested_tier: CaptureTier
    capture_tier: ResolvedCaptureTier
    partial: bool = False
    progress: float = Field(default=0, ge=0, le=1)
    phase: str = ""
    message: str = ""
    error_code: str = ""
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    total_elapsed: MetricValue
    cpu_time: MetricValue
    wait_time: MetricValue
    logical_reads: MetricValue
    physical_reads: MetricValue
    writes: MetricValue
    memory: MetricValue
    rows_returned: MetricValue
    rows_affected: MetricValue
    statement_count: int = 0
    warning_count: int = 0
    error_count: int = 0
    most_expensive_operation: Optional[str] = None
    server_execution_ms: float = 0
    client_drain_ms: float = 0
    transaction_outcome: str = "not_started"
    unattributed_ms: float = 0
    overhead: dict[str, Any] = Field(default_factory=dict)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    labels: list[str] = Field(default_factory=list)


class ProfileOperation(BaseModel):
    id: str
    run_id: str
    sequence: int
    parent_id: Optional[str] = None
    statement_id: Optional[str] = None
    kind: str
    label: str
    sql_text: str = ""
    span: Optional[SourceSpan] = None
    start_offset_ms: float = 0
    duration_ms: float = 0
    exclusive_ms: float = 0
    percent_total: float = 0
    execution_count: int = 1
    status: str = "completed"
    metrics: dict[str, MetricValue] = Field(default_factory=dict)
    warning: Optional[str] = None
    error: Optional[str] = None
    plan_id: Optional[str] = None


class PlanOperator(BaseModel):
    id: str
    plan_id: str
    parent_id: Optional[str] = None
    node_id: int
    physical_op: str
    logical_op: str
    object_name: Optional[str] = None
    estimated_rows: Optional[float] = None
    actual_rows: Optional[float] = None
    actual_executions: Optional[float] = None
    estimated_cost: Optional[float] = None
    elapsed_ms: Optional[float] = None
    cpu_ms: Optional[float] = None
    logical_reads: Optional[float] = None
    physical_reads: Optional[float] = None
    writes: Optional[float] = None
    warning: Optional[str] = None


class ProfilerPlan(BaseModel):
    id: str
    run_id: str
    statement_id: Optional[str] = None
    estimated: bool = False
    oversized: bool = False
    size_bytes: int = 0
    statement_text: str = ""
    missing_indexes: list[dict[str, Any]] = Field(default_factory=list)
    operators: list[PlanOperator] = Field(default_factory=list)


class ProfilerFinding(BaseModel):
    id: str
    run_id: str
    code: str
    severity: Literal["info", "warning", "high", "critical"]
    title: str
    explanation: str
    recommendation: str
    risk: str
    statement_id: Optional[str] = None
    operation_id: Optional[str] = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class CursorPage(BaseModel):
    items: list[Any] = Field(default_factory=list)
    next_cursor: Optional[str] = None
    total: int = 0


class RunHistoryPage(BaseModel):
    items: list[ProfilerRun] = Field(default_factory=list)
    next_cursor: Optional[str] = None
    total: int = 0


class UpdateProfilerRunRequest(BaseModel):
    notes: Optional[str] = Field(default=None, max_length=10_000)
    labels: Optional[list[str]] = Field(default=None, max_length=20)

    @field_validator("labels")
    @classmethod
    def normalize_labels(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value is None:
            return None
        return list(dict.fromkeys(label.strip()[:64] for label in value if label.strip()))


class ComparisonRequest(BaseModel):
    left_run_id: str
    right_run_id: str


class MetricDelta(BaseModel):
    left: Optional[float] = None
    right: Optional[float] = None
    absolute: Optional[float] = None
    percent: Optional[float] = None
    unit: str
    direction: Literal["improved", "regressed", "unchanged", "unknown"]


class RunComparison(BaseModel):
    left_run_id: str
    right_run_id: str
    summary: dict[str, MetricDelta] = Field(default_factory=dict)
    operations: list[dict[str, Any]] = Field(default_factory=list)
    introduced_findings: list[ProfilerFinding] = Field(default_factory=list)
    resolved_findings: list[ProfilerFinding] = Field(default_factory=list)
    plan_operator_changes: list[dict[str, Any]] = Field(default_factory=list)
    environment_changes: dict[str, Any] = Field(default_factory=dict)
    parameter_values_equal: Optional[bool] = None


class ProfilerSettings(BaseModel):
    enabled: bool = True
    preferred_tier: CaptureTier = "auto"
    max_execution_seconds: int = Field(default=300, ge=1, le=86_400)
    retention_days: int = Field(default=30, ge=1, le=3650)
    max_history_runs: int = Field(default=200, ge=1, le=100_000)
    max_captured_statements: int = Field(default=100_000, ge=100, le=1_000_000)
    max_plan_bytes: int = Field(default=10_485_760, ge=64_000, le=100_000_000)
    sample_interval_ms: int = Field(default=250, ge=100, le=5_000)
    collect_actual_plans: bool = True
    collect_waits: bool = True
    collect_row_counts: bool = True
    automatic_bottlenecks: bool = True
    mask_parameter_values: bool = True
    mask_sql_text: bool = False
    rollback_first: bool = True
    slow_statement_ms: int = Field(default=1000, ge=1, le=86_400_000)
    cpu_threshold_ms: int = Field(default=1000, ge=1, le=86_400_000)
    io_threshold_reads: int = Field(default=10_000, ge=1)
    memory_threshold_mb: int = Field(default=256, ge=1)


class RoleAssignment(BaseModel):
    principal_key: str
    display_name: str
    role: Literal["profiler_user", "profiler_operator", "profiler_admin"]
    updated_at: str


class RoleAssignmentRequest(BaseModel):
    principal_key: str = Field(min_length=16, max_length=128)
    display_name: str = Field(min_length=1, max_length=256)
    role: Literal["profiler_user", "profiler_operator", "profiler_admin"]
