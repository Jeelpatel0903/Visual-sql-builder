"""Typed Result Workbench descriptor contracts.

Descriptors contain bounded metadata only. Query rows remain in the existing
in-memory query-run pages and are never included in these models.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.scope import ScopeBinding


class StrictResultModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResultColumnDescriptor(StrictResultModel):
    id: str
    ordinal: int = Field(ge=0)
    name: str | None = None
    sql_type: str | None = None
    nullable: bool | None = None
    metadata_status: Literal[
        "database_verified", "runtime_observed", "unresolved"
    ]
    sensitivity: Literal["unavailable"] = "unavailable"
    value_encoding: Literal["json_scalar", "hex_string"] = "json_scalar"


class ResultCoverage(StrictResultModel):
    status: Literal["pending", "complete", "truncated", "failed", "cancelled"]
    evidence_status: Literal["observed_exact", "unresolved"]
    fetched_rows: int = Field(ge=0)
    total_rows: int | None = Field(default=None, ge=0)
    total_known: bool
    truncation_reason: Literal[
        "row_limit", "result_size", "cell_limit"
    ] | None = None
    limitations: list[str] = Field(default_factory=list, max_length=10)


class ResultDescriptor(StrictResultModel):
    run_id: str
    workspace_id: str | None = None
    workspace_revision: int | None = Field(default=None, ge=1)
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    binding: ScopeBinding
    context_generation: int = Field(ge=1)
    columns: list[ResultColumnDescriptor]
    coverage: ResultCoverage
    elapsed_ms: float = Field(ge=0)
    created_at: datetime
    expires_at: datetime
    stale_reason: str | None = None


class ResultExportCreate(StrictResultModel):
    format: Literal["csv", "json"] = "csv"
    max_rows: int = Field(default=100_000, ge=1, le=100_000)


class ResultExportJob(StrictResultModel):
    id: str
    run_id: str
    status: Literal[
        "queued", "running", "succeeded", "failed", "cancelled"
    ]
    format: Literal["csv", "json"]
    progress: float = Field(default=0, ge=0, le=1)
    row_count: int = Field(default=0, ge=0)
    bytes_written: int = Field(default=0, ge=0)
    message: str = ""
    error_code: str = ""
    created_at: datetime
    completed_at: datetime | None = None
    expires_at: datetime
    download_available: bool = False
