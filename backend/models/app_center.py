"""Strict public contracts for productivity and internal runtime diagnostics."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

WorkspaceName = Literal[
    "app",
    "connection",
    "query_builder",
    "sp_diagram",
    "sp_viewer",
    "sp_builder",
    "schema_explorer",
    "insights",
    "ai_assistant",
    "feature_settings",
]
EventOutcome = Literal["observed", "success", "failure", "cancelled", "denied"]

ALLOWED_ACTIVITY_EVENTS = frozenset(
    {
        "app_session_started",
        "app_session_heartbeat",
        "app_session_ended",
        "feature_opened",
        "query_validated",
        "query_completed",
        "query_cancelled",
        "saved_query_reused",
        "sp_diagram_completed",
        "sp_viewer_completed",
        "schema_impact_completed",
        "tables_bulk_added",
        "mutation_previewed",
        "mutation_completed",
        "mutation_denied",
        "schema_export_completed",
        "background_task_completed",
        "runtime_component_restarted",
    }
)
ALLOWED_PERFORMANCE_METRICS = frozenset(
    {
        "api_latency_ms",
        "api_server_ms",
        "query_duration_ms",
        "first_paint_ms",
        "startup_window_ms",
        "startup_interactive_ms",
        "workspace_load_ms",
        "canvas_layout_ms",
        "long_task_ms",
        "heap_bytes",
        "working_set_bytes",
        "cpu_percent",
        "component_health",
    }
)
SAFE_DETAIL_KEYS = frozenset(
    {
        "row_count",
        "table_count",
        "warning_count",
        "retry_count",
        "status_code",
        "truncated",
        "safe_mode",
        "recovered",
        "surface",
        "app_version",
        "active_seconds",
        "idle_seconds",
    }
)
ALLOWED_ROUTE_TEMPLATES = frozenset(
    {
        "/api/ai",
        "/api/activity",
        "/api/catalogue",
        "/api/connect",
        "/api/connections",
        "/api/data-mutations",
        "/api/databases",
        "/api/diagnostics",
        "/api/disconnect",
        "/api/features",
        "/api/flow",
        "/api/generate-sql",
        "/api/health",
        "/api/observability",
        "/api/performance",
        "/api/productivity",
        "/api/queries/saved",
        "/api/query",
        "/api/query-runs",
        "/api/query-parameters",
        "/api/query-accuracy",
        "/api/query-performance",
        "/api/query-history",
        "/api/automations",
        "/api/team-library",
        "/api/visual-sql/v3",
        "/api/sp-regression",
        "/api/platform",
        "/api/run-query",
        "/api/schema",
        "/api/schema-explorer",
        "/api/session",
        "/api/sp",
        "/api/sp-viewer",
        "/api/tasks",
        "/api/test-connection",
        "/api/view",
        "/api/other",
    }
)


def _validated_timestamp(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("occurred_at must be an ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    parsed = parsed.astimezone(timezone.utc)
    if parsed > now + timedelta(days=2) or parsed < now - timedelta(days=401):
        raise ValueError("occurred_at is outside the accepted retention window.")
    return parsed.isoformat()


def _sanitized_reason(value: str) -> str:
    clean = re.sub(
        r"(?i)(password|pwd|token|secret|encryption[_ -]?key)\s*[:=]\s*[^\s,;]+",
        r"\1=[REDACTED]",
        value,
    )
    clean = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*", "Bearer [REDACTED]", clean)
    clean = re.sub(r"(?i)[A-Z]:\\Users\\[^\\\r\n]+", "%USERPROFILE%", clean)
    return clean[:240]


class ObservabilityPreferencesUpdate(BaseModel):
    enabled: bool = True
    notice_acknowledged: bool = True
    idle_threshold_seconds: int = Field(default=300, ge=60, le=3600)


class ActivityEventIn(BaseModel):
    kind: Literal["activity"] = "activity"
    event_type: str = Field(min_length=1, max_length=80)
    client_session_id: str = Field(min_length=8, max_length=128)
    workspace: WorkspaceName = "app"
    outcome: EventOutcome = "observed"
    object_name: str = Field(default="", max_length=256)
    correlation_id: str = Field(default="", max_length=128)
    workflow_key: str = Field(default="", max_length=128)
    duration_ms: Optional[float] = Field(default=None, ge=0, le=86_400_000)
    count: int = Field(default=1, ge=0, le=100_000)
    active_seconds: float = Field(default=0, ge=0, le=3600)
    idle_seconds: float = Field(default=0, ge=0, le=3600)
    recovered: bool = False
    surface: Literal["web", "desktop"] = "web"
    app_version: str = Field(default="", max_length=40)
    occurred_at: Optional[str] = Field(default=None, max_length=64)
    detail: dict[str, Any] = Field(default_factory=dict, max_length=20)

    @field_validator("event_type")
    @classmethod
    def allow_event(cls, value: str) -> str:
        if value not in ALLOWED_ACTIVITY_EVENTS:
            raise ValueError("Unsupported activity event.")
        return value

    @field_validator("detail")
    @classmethod
    def safe_detail(cls, value: dict[str, Any]) -> dict[str, Any]:
        if set(value) - SAFE_DETAIL_KEYS:
            raise ValueError("Activity detail contains unsupported fields.")
        for item in value.values():
            if not isinstance(item, (str, int, float, bool, type(None))):
                raise ValueError("Activity detail values must be scalar.")
        return value

    @field_validator("occurred_at")
    @classmethod
    def valid_time(cls, value: Optional[str]) -> Optional[str]:
        return _validated_timestamp(value)


class PerformanceEventIn(BaseModel):
    kind: Literal["performance"] = "performance"
    metric: str = Field(min_length=1, max_length=80)
    client_session_id: str = Field(min_length=8, max_length=128)
    component: Literal[
        "frontend", "backend", "parser", "sqlite", "sql_server", "desktop_host"
    ] = "frontend"
    value: float = Field(ge=0, le=10**15)
    unit: Literal["ms", "bytes", "percent", "ratio", "count"]
    outcome: EventOutcome = "observed"
    route_template: str = Field(default="", max_length=160)
    response_size_bucket: Literal["", "empty", "small", "medium", "large", "unknown"] = ""
    correlation_id: str = Field(default="", max_length=128)
    occurred_at: Optional[str] = Field(default=None, max_length=64)

    @field_validator("metric")
    @classmethod
    def allow_metric(cls, value: str) -> str:
        if value not in ALLOWED_PERFORMANCE_METRICS:
            raise ValueError("Unsupported performance metric.")
        return value

    @field_validator("route_template")
    @classmethod
    def safe_route(cls, value: str) -> str:
        if "?" in value or "://" in value:
            raise ValueError("Only normalized route templates are accepted.")
        if value and value not in ALLOWED_ROUTE_TEMPLATES:
            raise ValueError("Unsupported route template.")
        return value

    @field_validator("occurred_at")
    @classmethod
    def valid_time(cls, value: Optional[str]) -> Optional[str]:
        return _validated_timestamp(value)


class ObservabilityEventBatch(BaseModel):
    events: list[ActivityEventIn | PerformanceEventIn] = Field(
        min_length=1, max_length=100
    )


class ProductivityBaselinesUpdate(BaseModel):
    baselines: dict[str, int] = Field(default_factory=dict, max_length=32)


class RuntimeIncidentIn(BaseModel):
    installation_id: str = Field(default="", max_length=128)
    component: Literal["backend", "parser", "renderer", "gpu", "desktop_host", "sqlite"]
    incident_type: Literal[
        "exit", "health_timeout", "crash", "unresponsive", "memory", "recovery", "update"
    ]
    outcome: Literal["observed", "recovered", "failed", "safe_mode"]
    reason: str = Field(default="", max_length=240)
    app_version: str = Field(default="", max_length=40)
    recovery_attempted: bool = False
    recovery_succeeded: bool = False
    duration_ms: Optional[float] = Field(default=None, ge=0, le=86_400_000)
    correlation_id: str = Field(default="", max_length=128)
    occurred_at: Optional[str] = Field(default=None, max_length=64)

    @field_validator("reason")
    @classmethod
    def sanitize_reason(cls, value: str) -> str:
        return _sanitized_reason(value)

    @field_validator("occurred_at")
    @classmethod
    def valid_time(cls, value: Optional[str]) -> Optional[str]:
        return _validated_timestamp(value)


class QueryRunCreate(BaseModel):
    sql: str = Field(min_length=1, max_length=2_000_000)
    max_rows: Optional[int] = Field(default=None, ge=1, le=100_000)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"
