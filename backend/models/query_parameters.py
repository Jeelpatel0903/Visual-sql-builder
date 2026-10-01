"""Strict contracts for AST-owned typed query parameters."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.schemas import (
    QueryDocumentDiagnostic,
    QueryOutputMetadata,
    QueryParameterReference,
)


class StrictParameterModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QueryParameterDiscoverRequest(StrictParameterModel):
    sql: str = Field(min_length=1, max_length=2_000_000)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"


class QueryParameterDiscoveryResponse(StrictParameterModel):
    analyzer_version: str
    success: bool
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_status: Literal["statically_proven", "unresolved"]
    parameters: list[QueryParameterReference] = Field(
        default_factory=list, max_length=256
    )
    diagnostics: list[QueryDocumentDiagnostic] = Field(
        default_factory=list, max_length=1_024
    )


SUPPORTED_PARAMETER_TYPES = Literal[
    "varchar", "nvarchar", "char", "nchar",
    "tinyint", "smallint", "int", "bigint",
    "decimal", "numeric", "money", "smallmoney",
    "real", "float", "bit",
    "date", "time", "smalldatetime", "datetime", "datetime2",
    "datetimeoffset", "uniqueidentifier", "binary", "varbinary",
]


class QueryParameterType(StrictParameterModel):
    sql_name: SUPPORTED_PARAMETER_TYPES
    length: int | None = Field(default=None, ge=1, le=8_000)
    precision: int | None = Field(default=None, ge=1, le=38)
    scale: int | None = Field(default=None, ge=0, le=38)

    @model_validator(mode="after")
    def valid_shape(self) -> "QueryParameterType":
        sized = {"varchar", "nvarchar", "char", "nchar", "binary", "varbinary"}
        exact = {"decimal", "numeric"}
        if self.sql_name in sized and self.length is None:
            raise ValueError(f"{self.sql_name} requires a bounded length")
        if self.sql_name not in sized and self.length is not None:
            raise ValueError(f"{self.sql_name} does not accept length")
        if self.sql_name in exact:
            if self.precision is None or self.scale is None:
                raise ValueError(f"{self.sql_name} requires precision and scale")
            if self.scale > self.precision:
                raise ValueError("scale cannot exceed precision")
        elif self.precision is not None or self.scale is not None:
            raise ValueError(f"{self.sql_name} does not accept precision or scale")
        return self


class QueryParameterDefinition(StrictParameterModel):
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    type: QueryParameterType
    nullable: bool = False
    required: bool = True
    sensitive: bool = False
    description: str = Field(default="", max_length=1_000)
    is_list: bool = False
    definition_revision: int = Field(default=1, ge=1)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        normalized = value.strip()
        raw = normalized[1:] if normalized.startswith("@") else normalized
        if (
            not raw
            or not (raw[0] == "_" or raw[0].isalpha())
            or any(not (character == "_" or character.isalnum()) for character in raw)
        ):
            raise ValueError("parameter names must be Unicode letters, digits, or underscore")
        return f"@{raw}"

    @property
    def canonical_name(self) -> str:
        return self.name.removeprefix("@").casefold()


class QueryParameterValue(StrictParameterModel):
    state: Literal["unset", "null", "value"]
    value: Any = None

    @model_validator(mode="after")
    def valid_state(self) -> "QueryParameterValue":
        if self.state != "value" and self.value is not None:
            raise ValueError("only value state can carry a value")
        return self


class QueryParameterValidateRequest(StrictParameterModel):
    sql: str = Field(min_length=1, max_length=2_000_000)
    definitions: list[QueryParameterDefinition] = Field(max_length=256)
    values: dict[str, QueryParameterValue] = Field(default_factory=dict, max_length=256)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"


class QueryParameterValidationResponse(StrictParameterModel):
    success: bool
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    definition_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_status: Literal[
        "statically_proven", "database_verified", "unresolved"
    ]
    marker_count: int = Field(ge=0, le=1_000)
    output_columns: list[QueryOutputMetadata] = Field(default_factory=list)
    diagnostics: list[QueryDocumentDiagnostic] = Field(
        default_factory=list, max_length=1_024
    )


class QueryParameterRunRequest(QueryParameterValidateRequest):
    max_rows: int | None = Field(default=None, ge=1, le=100_000)
    parameter_profile_id: str | None = Field(
        default=None, min_length=1, max_length=128
    )
    parameter_profile_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def valid_profile_reference(self) -> "QueryParameterRunRequest":
        if (self.parameter_profile_id is None) != (
            self.parameter_profile_revision is None
        ):
            raise ValueError(
                "parameter_profile_id and parameter_profile_revision must be supplied together"
            )
        if self.parameter_profile_id is not None and self.values:
            raise ValueError(
                "submit either transient values or a saved parameter profile, not both"
            )
        return self


class ParameterProfileCreate(StrictParameterModel):
    name: str = Field(min_length=1, max_length=120)
    query_artifact_id: str = Field(min_length=1, max_length=128)
    query_revision: int | None = Field(default=None, ge=1)
    definition_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    definitions: list[QueryParameterDefinition] = Field(max_length=256)
    values: dict[str, QueryParameterValue] = Field(
        default_factory=dict, max_length=256
    )

    @field_validator("name")
    @classmethod
    def normalized_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("profile name cannot be blank")
        return normalized


class ParameterProfileUpdate(StrictParameterModel):
    expected_revision: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=120)
    query_revision: int | None = Field(default=None, ge=1)
    definition_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    definitions: list[QueryParameterDefinition] = Field(max_length=256)
    values: dict[str, QueryParameterValue] = Field(
        default_factory=dict, max_length=256
    )

    @field_validator("name")
    @classmethod
    def normalized_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("profile name cannot be blank")
        return normalized


class ParameterProfileSummary(StrictParameterModel):
    id: str
    name: str
    query_artifact_id: str
    query_revision: int | None = None
    definition_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    revision: int = Field(ge=1)
    value_count: int = Field(ge=0, le=256)
    missing_required_count: int = Field(ge=0, le=256)
    sensitive_value_count: int = Field(ge=0, le=256)
    created_at: str
    updated_at: str
    last_used_at: str | None = None


class ParameterProfileDetail(ParameterProfileSummary):
    definitions: list[QueryParameterDefinition] = Field(max_length=256)
    values: dict[str, QueryParameterValue] = Field(
        default_factory=dict, max_length=256
    )


class ParameterProfileCompatibilityRequest(StrictParameterModel):
    definitions: list[QueryParameterDefinition] = Field(max_length=256)


class ParameterProfileCompatibilityResponse(StrictParameterModel):
    profile_id: str
    profile_revision: int = Field(ge=1)
    status: Literal["compatible", "needs_review", "incompatible"]
    current_definition_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    profile_definition_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    changed_parameters: list[str] = Field(default_factory=list, max_length=256)
    message: str


class ParameterProfileDuplicateRequest(StrictParameterModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def normalized_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("profile name cannot be blank")
        return normalized


class ParameterProfileDuplicateResponse(StrictParameterModel):
    profile: ParameterProfileDetail
    cleared_sensitive_parameters: list[str] = Field(
        default_factory=list, max_length=256
    )


class ParserParameterBindingDefinition(StrictParameterModel):
    name: str
    kind: Literal["scalar", "list"] = "scalar"
    list_length: int = Field(default=1, ge=0, le=1_000)


class ParserOrderedBinding(StrictParameterModel):
    position: int = Field(ge=0)
    canonical_name: str
    list_index: int | None = Field(default=None, ge=0)


class ParserParameterBindResponse(StrictParameterModel):
    analyzer_version: str
    success: bool
    source_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    executable_source: str
    ordered_bindings: list[ParserOrderedBinding] = Field(
        default_factory=list, max_length=1_000
    )
    changed_ranges: list[dict[str, int]] = Field(default_factory=list)
    diagnostics: list[QueryDocumentDiagnostic] = Field(default_factory=list)
    semantic_equivalence: bool
    equivalence_status: str
