"""Strict contracts for Query Performance Lab static capabilities."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from models.scope import ScopeBinding
from models.schemas import QueryDocumentSpan


class StrictPerformanceModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        allow_inf_nan=False,
    )


class PerformanceCapabilityItem(StrictPerformanceModel):
    status: Literal[
        "available",
        "partial",
        "unavailable",
        "disabled_by_policy",
        "not_implemented",
    ]
    available: bool
    implemented: bool
    permission_required: str | None = None
    permission_granted: bool | None = None
    reason: str = Field(default="", max_length=1_000)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class PerformanceCapabilities(StrictPerformanceModel):
    parser: PerformanceCapabilityItem
    static_analysis: PerformanceCapabilityItem
    estimated_plan: PerformanceCapabilityItem
    actual_plan: PerformanceCapabilityItem
    query_store: PerformanceCapabilityItem
    wait_statistics: PerformanceCapabilityItem
    index_metadata: PerformanceCapabilityItem
    statistics_metadata: PerformanceCapabilityItem


class PerformanceQueryStoreState(StrictPerformanceModel):
    actual_state: str = ""
    desired_state: str = ""
    capture_mode: str = ""
    wait_stats_capture_mode: str = ""
    readonly_reason: int | None = None
    interval_length_minutes: int | None = Field(default=None, ge=0)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class PerformancePolicy(StrictPerformanceModel):
    deployment_enabled: Literal[True] = True
    principal_enabled: Literal[True] = True
    environment: Literal[
        "development", "test", "staging", "production", "unclassified"
    ]
    estimated_plan_environment_allowed: bool
    actual_plan_operator_enabled: bool
    actual_plan_confirmation_required: Literal[True] = True
    ordinary_run_unchanged: Literal[True] = True


class PerformanceLimits(StrictPerformanceModel):
    max_plan_bytes: int = Field(ge=64_000, le=100_000_000)
    max_operators: int = Field(ge=100, le=1_000_000)
    estimated_timeout_seconds: int = Field(ge=1, le=60)
    actual_timeout_seconds: int = Field(ge=1, le=300)
    query_store_history_days: int = Field(ge=1, le=365)
    max_query_store_intervals: int = Field(ge=1, le=10_000)
    history_retention_days: int = Field(ge=1, le=365)
    history_max_runs: int = Field(ge=1, le=1_000)
    max_static_signals: Literal[100] = 100


class PerformanceCapabilityReport(StrictPerformanceModel):
    scope: ScopeBinding
    context_generation: int = Field(ge=1)
    engine: Literal["sqlserver"]
    edition: str
    product_version: str
    engine_edition: int
    server_major_version: int | None = None
    compatibility_level: int | None = None
    platform: Literal[
        "sqlserver", "azure_sql_database", "azure_managed_instance"
    ]
    parser_version: str | None = None
    capabilities: PerformanceCapabilities
    query_store_state: PerformanceQueryStoreState
    policy: PerformancePolicy
    limits: PerformanceLimits
    limitations: list[str] = Field(default_factory=list, max_length=50)
    captured_at: datetime


class PerformancePreflightRequest(StrictPerformanceModel):
    sql: str = Field(min_length=1, max_length=2_000_000)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consistency_mode: Literal["client_nolock", "exact"] = "exact"
    workspace_id: str | None = Field(default=None, min_length=8, max_length=128)
    query_revision: int | None = Field(default=None, ge=1)


class PerformanceEvidenceRef(StrictPerformanceModel):
    id: str
    status: Literal[
        "statically_proven",
        "database_verified",
        "catalog_verified",
        "unresolved",
    ]
    source: Literal[
        "scriptdom", "result_description", "capability_snapshot"
    ]
    scope: ScopeBinding
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    captured_at: datetime
    limitations: list[str] = Field(default_factory=list, max_length=20)


class PerformanceCheck(StrictPerformanceModel):
    code: Literal[
        "leading_wildcard_literal",
        "cross_join",
        "implicit_conversion",
        "index_coverage",
    ]
    status: Literal[
        "passed_supported", "warning", "not_supported", "unresolved"
    ]
    evidence_ids: list[str] = Field(default_factory=list, max_length=10)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class PerformanceFinding(StrictPerformanceModel):
    id: str
    code: str
    severity: Literal["info", "warning"]
    blocking: Literal[False] = False
    provenance: Literal["static"]
    evidence_ids: list[str] = Field(default_factory=list, max_length=10)
    scope: ScopeBinding
    source_span: QueryDocumentSpan | None = None
    explanation: str = Field(min_length=1, max_length=1_000)
    recommendation: str = Field(min_length=1, max_length=1_000)
    risk: str = Field(min_length=1, max_length=1_000)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class PerformanceCoverage(StrictPerformanceModel):
    mode: Literal["static"]
    supported_checks: int = Field(ge=0)
    warning_checks: int = Field(ge=0)
    unsupported_checks: int = Field(ge=0)
    checked_join_edges: int = Field(ge=0)
    parser_signals: int = Field(ge=0)
    runtime_observed: Literal[False] = False


class PerformancePreflightResponse(StrictPerformanceModel):
    preflight_id: str
    status: Literal["ready_static", "warning", "partial"]
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consistency_mode: Literal["client_nolock", "exact"]
    workspace_id: str | None = None
    query_revision: int | None = Field(default=None, ge=1)
    binding: ScopeBinding
    context_generation: int = Field(ge=1)
    analyzer_version: str
    capabilities: PerformanceCapabilityReport
    evidence: list[PerformanceEvidenceRef] = Field(max_length=10)
    checks: list[PerformanceCheck] = Field(max_length=10)
    findings: list[PerformanceFinding] = Field(max_length=100)
    coverage: PerformanceCoverage
    limitations: list[str] = Field(default_factory=list, max_length=50)
    created_at: datetime
    expires_at: datetime


class PerformanceEstimatedPlanRequest(PerformancePreflightRequest):
    """Exact-source request; preflight is repeated inside the capture call."""


class PerformanceEstimatedMetric(StrictPerformanceModel):
    name: str = Field(min_length=1, max_length=100)
    value: float | None = None
    unit: Literal["rows", "cost_units", "kb", "count", "percent"]
    provenance: Literal["estimated_plan"] = "estimated_plan"
    scope: Literal["statement", "operator", "plan"]
    available: bool
    limitation: str = Field(default="", max_length=500)


class PerformancePlanObject(StrictPerformanceModel):
    server: str | None = Field(default=None, max_length=128)
    database: str | None = Field(default=None, max_length=128)
    schema_name: str | None = Field(
        default=None, alias="schema", max_length=128
    )
    table: str | None = Field(default=None, max_length=128)
    index: str | None = Field(default=None, max_length=128)
    alias: str | None = Field(default=None, max_length=128)


class PerformanceUnsupportedAttribute(StrictPerformanceModel):
    element: str = Field(min_length=1, max_length=100)
    attribute: str = Field(min_length=1, max_length=100)


class PerformancePlanDiagnostic(StrictPerformanceModel):
    code: str = Field(min_length=1, max_length=100)
    severity: Literal["info", "warning", "error"]
    message: str = Field(min_length=1, max_length=1_000)


class PerformanceEstimatedStatement(StrictPerformanceModel):
    statement_type: str = Field(min_length=1, max_length=100)
    statement_id: int | None = Field(default=None, ge=0)
    estimated_rows: PerformanceEstimatedMetric
    estimated_subtree_cost: PerformanceEstimatedMetric
    optimization_level: str | None = Field(default=None, max_length=100)
    early_abort_reason: str | None = Field(default=None, max_length=200)
    source_span: QueryDocumentSpan
    source_mapping: Literal["whole_validated_statement"]


class PerformanceEstimatedMemoryGrant(StrictPerformanceModel):
    serial_required_kb: PerformanceEstimatedMetric
    serial_desired_kb: PerformanceEstimatedMetric
    requested_kb: PerformanceEstimatedMetric
    granted_kb: PerformanceEstimatedMetric
    max_used_kb: PerformanceEstimatedMetric
    degree_of_parallelism: PerformanceEstimatedMetric


class PerformanceMissingIndexObservation(StrictPerformanceModel):
    object_name: str | None = Field(default=None, max_length=512)
    estimated_impact: PerformanceEstimatedMetric
    equality_columns: list[str] = Field(default_factory=list, max_length=256)
    inequality_columns: list[str] = Field(default_factory=list, max_length=256)
    include_columns: list[str] = Field(default_factory=list, max_length=256)
    limitation: Literal[
        "Optimizer observation only; this is not an unconditional index recommendation."
    ]


class PerformanceEstimatedOperator(StrictPerformanceModel):
    id: str = Field(min_length=1, max_length=200)
    parent_id: str | None = Field(default=None, max_length=200)
    node_id: int = Field(ge=0)
    physical_op: str = Field(default="", max_length=200)
    logical_op: str = Field(default="", max_length=200)
    object: PerformancePlanObject | None = None
    estimated_rows: PerformanceEstimatedMetric
    estimated_subtree_cost: PerformanceEstimatedMetric
    estimated_io_cost: PerformanceEstimatedMetric
    estimated_cpu_cost: PerformanceEstimatedMetric
    estimate_rebinds: PerformanceEstimatedMetric
    estimate_rewinds: PerformanceEstimatedMetric
    parallel: bool | None = None
    predicate_present: bool
    predicate_columns: list[str] = Field(default_factory=list, max_length=256)
    warnings: list[str] = Field(default_factory=list, max_length=100)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class PerformanceEstimatedPlan(StrictPerformanceModel):
    id: str = Field(min_length=1, max_length=200)
    status: Literal["complete", "partial", "oversized", "invalid"]
    complete: bool
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)
    namespace: str = Field(default="", max_length=500)
    statement: PerformanceEstimatedStatement | None = None
    memory_grant: PerformanceEstimatedMemoryGrant | None = None
    operators: list[PerformanceEstimatedOperator] = Field(
        default_factory=list, max_length=100_000
    )
    total_operator_count: int = Field(ge=0)
    operator_truncated: bool
    missing_index_observations: list[
        PerformanceMissingIndexObservation
    ] = Field(default_factory=list, max_length=1_000)
    unsupported_attributes: list[
        PerformanceUnsupportedAttribute
    ] = Field(default_factory=list, max_length=100)
    diagnostics: list[PerformancePlanDiagnostic] = Field(
        default_factory=list, max_length=100
    )
    raw_xml_returned: Literal[False] = False
    statement_text_returned: Literal[False] = False


class PerformanceEstimatedPlanResponse(StrictPerformanceModel):
    capture_id: str
    preflight_id: str
    status: Literal["complete", "partial"]
    mode: Literal["estimated_plan"]
    non_executing: Literal[True]
    result_rows_returned: Literal[0]
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consistency_mode: Literal["client_nolock", "exact"]
    workspace_id: str | None = None
    query_revision: int | None = Field(default=None, ge=1)
    binding: ScopeBinding
    context_generation: int = Field(ge=1)
    analyzer_version: str
    capabilities: PerformanceCapabilityReport
    plan: PerformanceEstimatedPlan
    showplan_reset_succeeded: bool
    connection_disposition: Literal["closed"]
    history_saved: Literal[True] = True
    limitations: list[str] = Field(default_factory=list, max_length=50)
    captured_at: datetime
    expires_at: datetime


class PerformanceActualPlanPreflightRequest(
    PerformancePreflightRequest
):
    max_rows: int = Field(default=10_000, ge=1, le=100_000)


class PerformanceActualPlanPreflightResponse(StrictPerformanceModel):
    preflight_id: str
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    workspace_id: str | None = None
    query_revision: int | None = Field(default=None, ge=1)
    binding: ScopeBinding
    context_generation: int = Field(ge=1)
    environment: Literal[
        "development", "test", "staging", "production", "unclassified"
    ]
    accessed_objects: list[str] = Field(default_factory=list, max_length=1_000)
    timeout_seconds: int = Field(ge=1, le=300)
    max_rows: int = Field(ge=1, le=100_000)
    max_plan_bytes: int = Field(ge=64_000, le=100_000_000)
    confirmation_phrase: str = Field(min_length=1, max_length=512)
    warnings: list[str] = Field(default_factory=list, max_length=20)
    expires_at: datetime


class PerformanceActualPlanConfirmationRequest(StrictPerformanceModel):
    preflight_id: str = Field(min_length=10, max_length=200)
    phrase: str = Field(min_length=1, max_length=512)


class PerformanceActualPlanConfirmationResponse(StrictPerformanceModel):
    token: str
    expires_at: datetime


class PerformanceActualPlanRequest(
    PerformanceActualPlanPreflightRequest
):
    preflight_id: str = Field(min_length=10, max_length=200)
    confirmation_token: str = Field(min_length=32, max_length=512)


class PerformanceActualMetric(StrictPerformanceModel):
    name: str = Field(min_length=1, max_length=100)
    value: float | None = None
    unit: Literal["rows", "count", "ms", "reads", "writes"]
    provenance: Literal["actual_plan"] = "actual_plan"
    scope: Literal["operator", "plan"]
    available: bool
    limitation: str = Field(default="", max_length=500)


class PerformanceActualOperator(PerformanceEstimatedOperator):
    actual_rows: PerformanceActualMetric
    actual_executions: PerformanceActualMetric
    elapsed_ms: PerformanceActualMetric
    cpu_ms: PerformanceActualMetric
    logical_reads: PerformanceActualMetric
    physical_reads: PerformanceActualMetric
    writes: PerformanceActualMetric


class PerformanceActualPlan(PerformanceEstimatedPlan):
    operators: list[PerformanceActualOperator] = Field(
        default_factory=list, max_length=100_000
    )


class PerformanceActualPlanResponse(StrictPerformanceModel):
    capture_id: str
    preflight_id: str
    status: Literal["complete", "partial"]
    mode: Literal["actual_plan"]
    query_executed: Literal[True] = True
    result_rows_retained: Literal[0] = 0
    result_rows_observed: int = Field(ge=0)
    result_truncated: bool
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consistency_mode: Literal["client_nolock", "exact"]
    workspace_id: str | None = None
    query_revision: int | None = Field(default=None, ge=1)
    binding: ScopeBinding
    context_generation: int = Field(ge=1)
    analyzer_version: str
    capabilities: PerformanceCapabilityReport
    plan: PerformanceActualPlan
    client_elapsed_ms: float = Field(ge=0)
    statistics_xml_reset_succeeded: bool
    connection_disposition: Literal["closed"]
    history_saved: Literal[False] = False
    limitations: list[str] = Field(default_factory=list, max_length=50)
    captured_at: datetime
    expires_at: datetime


class PerformanceQueryStoreMatchRequest(PerformancePreflightRequest):
    max_candidates: int = Field(default=20, ge=1, le=50)


class PerformanceQueryStoreWait(StrictPerformanceModel):
    category: str = Field(min_length=1, max_length=200)
    total_wait_ms: float = Field(ge=0)
    provenance: Literal["query_store_aggregate"] = "query_store_aggregate"


class PerformanceQueryStoreCandidate(StrictPerformanceModel):
    candidate_id: str = Field(min_length=1, max_length=200)
    query_id: int = Field(ge=0)
    plan_count: int = Field(ge=0)
    execution_count: int = Field(ge=0)
    avg_duration_ms: float | None = Field(default=None, ge=0)
    avg_cpu_ms: float | None = Field(default=None, ge=0)
    avg_logical_io_reads: float | None = Field(default=None, ge=0)
    interval_count: int = Field(ge=0)
    first_observed_at: datetime | None = None
    last_observed_at: datetime | None = None
    waits: list[PerformanceQueryStoreWait] = Field(
        default_factory=list, max_length=50
    )
    provenance: Literal["query_store_aggregate"] = (
        "query_store_aggregate"
    )
    limitations: list[str] = Field(default_factory=list, max_length=20)


class PerformanceQueryStoreMatchResponse(StrictPerformanceModel):
    status: Literal["no_match", "unique", "ambiguous", "partial"]
    auto_linked: bool
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    binding: ScopeBinding
    context_generation: int = Field(ge=1)
    match_evidence: Literal["exact_query_store_text_current_database"]
    candidates: list[PerformanceQueryStoreCandidate] = Field(
        default_factory=list, max_length=50
    )
    candidate_truncated: bool
    history_days: int = Field(ge=1, le=365)
    max_intervals: int = Field(ge=1, le=10_000)
    query_text_returned: Literal[False] = False
    limitations: list[str] = Field(default_factory=list, max_length=50)
    captured_at: datetime


class PerformanceHistorySummary(StrictPerformanceModel):
    capture_id: str
    status: Literal["complete", "partial"]
    evidence_tier: Literal["estimated_plan"]
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consistency_mode: Literal["client_nolock", "exact"]
    workspace_id: str | None = None
    query_revision: int | None = Field(default=None, ge=1)
    environment: Literal[
        "development", "test", "staging", "production", "unclassified"
    ]
    plan_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    complete: bool
    partial: bool
    operator_count: int = Field(ge=0)
    warning_count: int = Field(ge=0)
    created_at: datetime
    expires_at: datetime


class PerformanceHistoryPage(StrictPerformanceModel):
    items: list[PerformanceHistorySummary] = Field(max_length=100)
    next_cursor: str | None = None
    retention_days: int = Field(ge=1, le=365)
    max_runs: int = Field(ge=1, le=1_000)


class PerformanceHistoryDetail(StrictPerformanceModel):
    summary: PerformanceHistorySummary
    capture: PerformanceEstimatedPlanResponse
    preflight_status: Literal["ready_static", "warning", "partial"]
    checks: list[PerformanceCheck] = Field(max_length=10)
    findings: list[PerformanceFinding] = Field(max_length=100)
    coverage: PerformanceCoverage
    limitations: list[str] = Field(default_factory=list, max_length=50)


class PerformanceDeleteResponse(StrictPerformanceModel):
    capture_id: str
    deleted: Literal[True]


PerformanceComparisonMetricName = Literal[
    "statement_estimated_subtree_cost",
    "statement_estimated_rows",
    "serial_desired_memory_kb",
    "degree_of_parallelism",
    "operator_count",
]


class PerformanceComparisonRequest(StrictPerformanceModel):
    left_capture_id: str = Field(min_length=10, max_length=200)
    right_capture_id: str = Field(min_length=10, max_length=200)
    selected_metric: PerformanceComparisonMetricName

    @model_validator(mode="after")
    def different_captures(self):
        if self.left_capture_id == self.right_capture_id:
            raise ValueError("Choose two different estimated captures.")
        return self


class PerformanceMetricDelta(StrictPerformanceModel):
    metric: str = Field(min_length=1, max_length=100)
    unit: Literal["rows", "cost_units", "kb", "count", "percent"]
    provenance: Literal["estimated_plan"]
    left: float | None = None
    right: float | None = None
    absolute: float | None = None
    percent: float | None = None
    status: Literal[
        "available", "missing", "baseline_zero", "incompatible"
    ]
    direction: Literal["lower", "higher", "unchanged", "unavailable"]
    limitation: str = Field(default="", max_length=500)


class PerformanceComparisonMetrics(StrictPerformanceModel):
    statement_estimated_subtree_cost: PerformanceMetricDelta
    statement_estimated_rows: PerformanceMetricDelta
    serial_desired_memory_kb: PerformanceMetricDelta
    degree_of_parallelism: PerformanceMetricDelta
    operator_count: PerformanceMetricDelta


class PerformanceOperatorMetricDeltas(StrictPerformanceModel):
    estimated_rows: PerformanceMetricDelta
    estimated_subtree_cost: PerformanceMetricDelta
    estimated_io_cost: PerformanceMetricDelta
    estimated_cpu_cost: PerformanceMetricDelta


class PerformanceOperatorComparison(StrictPerformanceModel):
    key: str = Field(min_length=1, max_length=1_000)
    status: Literal["matched", "introduced", "resolved"]
    physical_op: str = Field(default="", max_length=200)
    logical_op: str = Field(default="", max_length=200)
    object: PerformancePlanObject | None = None
    metrics: PerformanceOperatorMetricDeltas
    parallel_changed: bool
    left_parallel: bool | None = None
    right_parallel: bool | None = None
    introduced_warnings: list[str] = Field(default_factory=list, max_length=100)
    resolved_warnings: list[str] = Field(default_factory=list, max_length=100)


class PerformanceContextDifference(StrictPerformanceModel):
    field: Literal[
        "environment",
        "catalog_stamp",
        "consistency_mode",
        "source_hash",
        "workspace_id",
        "query_revision",
        "plan_fingerprint",
    ]
    left: str | int | None = None
    right: str | int | None = None


class PerformanceComparisonResponse(StrictPerformanceModel):
    left_capture_id: str
    right_capture_id: str
    compatible: Literal[True]
    source_relation: Literal["exact_source", "workspace_revision_lineage"]
    evidence_tier: Literal["estimated_plan"]
    selected_metric: PerformanceComparisonMetricName
    selected_metric_delta: PerformanceMetricDelta
    assessment: Literal["not_verified"]
    no_global_score: Literal[True]
    structure_status: Literal["same_fingerprint", "changed"]
    metrics: PerformanceComparisonMetrics
    operators: list[PerformanceOperatorComparison] = Field(max_length=100_000)
    total_operator_changes: int = Field(ge=0)
    operator_comparison_truncated: bool
    introduced_warnings: list[str] = Field(default_factory=list, max_length=500)
    resolved_warnings: list[str] = Field(default_factory=list, max_length=500)
    context_differences: list[PerformanceContextDifference] = Field(
        default_factory=list, max_length=20
    )
    limitations: list[str] = Field(default_factory=list, max_length=50)
    created_at: datetime
