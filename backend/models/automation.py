"""Strict contracts for personal read-only query automation."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictAutomationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


AutomationStatus = Literal[
    "draft",
    "enabled",
    "paused",
    "disabled_by_policy",
    "needs_rebind",
    "needs_profile_review",
    "retired",
]


class AutomationSchedule(StrictAutomationModel):
    kind: Literal["manual", "one_time", "interval"] = "manual"
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    run_at: datetime | None = None
    interval_minutes: int | None = Field(default=None, ge=15, le=525_600)
    misfire_policy: Literal["skip", "run_once", "pause_for_review"] = "skip"
    concurrency_policy: Literal["forbid_overlap", "queue_one", "skip"] = (
        "forbid_overlap"
    )

    @model_validator(mode="after")
    def valid_schedule(self) -> "AutomationSchedule":
        if self.kind == "one_time" and self.run_at is None:
            raise ValueError("one-time schedules require run_at")
        if self.kind != "one_time" and self.run_at is not None:
            raise ValueError("run_at is valid only for one-time schedules")
        if self.kind == "interval" and self.interval_minutes is None:
            raise ValueError("interval schedules require interval_minutes")
        if self.kind != "interval" and self.interval_minutes is not None:
            raise ValueError(
                "interval_minutes is valid only for interval schedules"
            )
        return self


class AutomationLimits(StrictAutomationModel):
    max_rows: int = Field(default=100_000, ge=1, le=100_000)
    max_bytes: int = Field(
        default=100_000_000, ge=1_024, le=1_000_000_000
    )
    timeout_seconds: int = Field(default=60, ge=1, le=300)
    retention_days: int = Field(default=7, ge=1, le=90)


class AutomationDefinitionCreate(StrictAutomationModel):
    name: str = Field(min_length=1, max_length=120)
    query_artifact_id: str = Field(min_length=1, max_length=128)
    query_revision: int = Field(ge=1)
    parameter_profile_id: str | None = Field(
        default=None, min_length=1, max_length=128
    )
    parameter_profile_revision: int | None = Field(default=None, ge=1)
    connection_profile_id: str = Field(min_length=1, max_length=128)
    expected_environment: Literal[
        "development", "test", "staging", "production", "unclassified"
    ]
    output_format: Literal["csv", "json", "markdown", "xlsx"] = "csv"
    filename_template: str = Field(
        default="{task}_{run_time}", min_length=1, max_length=160
    )
    schedule: AutomationSchedule = Field(default_factory=AutomationSchedule)
    limits: AutomationLimits = Field(default_factory=AutomationLimits)

    @model_validator(mode="after")
    def valid_profile_reference(self) -> "AutomationDefinitionCreate":
        if (self.parameter_profile_id is None) != (
            self.parameter_profile_revision is None
        ):
            raise ValueError(
                "parameter profile id and revision must be supplied together"
            )
        return self


class AutomationDefinitionUpdate(AutomationDefinitionCreate):
    expected_revision: int = Field(ge=1)


class AutomationDefinition(AutomationDefinitionCreate):
    id: str
    revision: int = Field(ge=1)
    status: AutomationStatus
    next_run_at: datetime | None = None
    last_preflight_status: Literal[
        "not_run", "ready", "blocked"
    ] = "not_run"
    created_at: datetime
    updated_at: datetime


class AutomationPreflight(StrictAutomationModel):
    automation_id: str
    automation_revision: int = Field(ge=1)
    status: Literal["ready", "blocked"]
    source_hash: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    binding_database: str | None = None
    environment: str
    parameter_profile_complete: bool
    output_format: Literal["csv", "json", "markdown", "xlsx"]
    schedule_summary: str
    blockers: list[str] = Field(default_factory=list, max_length=100)
    limitations: list[str] = Field(default_factory=list, max_length=100)


class AutomationStateRequest(StrictAutomationModel):
    expected_revision: int = Field(ge=1)


class AutomationRunRequest(StrictAutomationModel):
    expected_revision: int = Field(ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


AutomationRunStatus = Literal[
    "reserved",
    "connecting",
    "validating",
    "executing",
    "exporting",
    "finalizing",
    "succeeded",
    "partial",
    "failed",
    "cancelled",
]


class AutomationRun(StrictAutomationModel):
    id: str
    automation_id: str
    automation_revision: int = Field(ge=1)
    status: AutomationRunStatus
    scheduled_for: datetime
    query_artifact_id: str
    query_revision: int = Field(ge=1)
    parameter_profile_id: str | None = None
    parameter_profile_revision: int | None = Field(default=None, ge=1)
    output_format: Literal["csv", "json", "markdown", "xlsx"]
    output_filename: str | None = None
    output_bytes: int | None = Field(default=None, ge=0)
    row_count: int | None = Field(default=None, ge=0)
    error_code: str = ""
    message: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None


class AutomationRuntimeCapabilities(StrictAutomationModel):
    run_now_available: bool
    scheduling_available: bool
    closed_app_scheduling_available: bool
    production_enabled: bool
    runtime_mode: Literal["web_always_on", "desktop_open_only"]
    output_root_managed: bool
    supported_formats: list[Literal["csv", "json", "markdown", "xlsx"]]
    limitations: list[str]
