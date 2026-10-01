"""Public, provider-neutral AI Assistant API contracts."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, Field, SecretStr, field_validator


AiProviderKind = Literal[
    "openai",
    "anthropic",
    "gemini",
    "github_models",
    "meta",
    "azure_openai",
    "openai_compatible",
]
AiTaskKind = Literal[
    "create_query",
    "explain_sql",
    "fix_sql",
    "optimize_sql",
    "schema_question",
    "document_object",
    "analyze_output",
]
AiEvidenceKind = Literal[
    "AI-generated",
    "Statically parsed",
    "Database validated",
    "Unresolved",
]
AiEvidenceStatus = Literal[
    "database_verified",
    "catalog_verified",
    "statically_resolved",
    "inferred",
    "unresolved",
]


class AiProviderProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    provider: AiProviderKind
    api_key: Optional[SecretStr] = None
    endpoint: str = Field(default="", max_length=2048)
    deployment: str = Field(default="", max_length=200)
    api_version: str = Field(default="", max_length=100)
    manual_model_ids: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Profile name cannot be blank.")
        return value

    @field_validator("manual_model_ids")
    @classmethod
    def clean_models(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            item = value.strip()
            if item and item not in cleaned:
                cleaned.append(item[:200])
        return cleaned


class AiProviderProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    api_key: Optional[SecretStr] = None
    clear_api_key: bool = False
    endpoint: Optional[str] = Field(default=None, max_length=2048)
    deployment: Optional[str] = Field(default=None, max_length=200)
    api_version: Optional[str] = Field(default=None, max_length=100)
    manual_model_ids: Optional[list[str]] = Field(default=None, max_length=50)


class AiProviderProfile(BaseModel):
    id: str
    name: str
    provider: AiProviderKind
    endpoint: str = ""
    deployment: str = ""
    api_version: str = ""
    credential_source: Literal["environment", "user", "missing"]
    environment_managed: bool = False
    can_override: bool = True
    key_suffix: str = ""
    manual_model_ids: list[str] = Field(default_factory=list)
    tested_manual_model_ids: list[str] = Field(default_factory=list)
    test_status: Literal["untested", "passed", "failed"] = "untested"
    tested_at: Optional[datetime] = None
    test_message: str = ""


class AiProviderTestRequest(BaseModel):
    model_id: Optional[str] = Field(default=None, max_length=200)


class AiProviderTestResult(BaseModel):
    success: bool
    message: str
    profile: AiProviderProfile


class AiModel(BaseModel):
    id: str
    display_name: str
    provider: AiProviderKind
    profile_id: str
    text: bool = True
    streaming: bool = True
    structured_output: bool = False
    reasoning: bool = False
    context_limit: Optional[int] = None
    output_limit: Optional[int] = None
    source: Literal["catalog", "manual"]
    tested: bool = False
    grounded_ready: bool = False


class AiUserPreferences(BaseModel):
    default_profile_id: str = Field(default="", max_length=100)
    default_model_id: str = Field(default="", max_length=200)


class AiContextSelection(BaseModel):
    selected_objects: list[str] = Field(default_factory=list, max_length=30)
    current_sql: str = Field(default="", max_length=200_000)
    current_object_name: str = Field(default="", max_length=300)
    current_object_kind: Optional[Literal["procedure", "view"]] = None
    diagnostics: list[str] = Field(default_factory=list, max_length=50)


class AiContextPreviewRequest(BaseModel):
    prompt: str = Field(default="", max_length=20_000)
    task: AiTaskKind = "schema_question"
    selection: AiContextSelection = Field(default_factory=AiContextSelection)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"


class AiContextPreview(BaseModel):
    database: str
    tables: list[dict[str, Any]] = Field(default_factory=list)
    relationships: list[dict[str, Any]] = Field(default_factory=list)
    objects: list[dict[str, Any]] = Field(default_factory=list)
    current_sql_included: bool = False
    diagnostics_included: int = 0
    output_columns: list[dict[str, Any]] = Field(default_factory=list)
    character_count: int = 0
    truncation: list[str] = Field(default_factory=list)
    privacy_summary: str
    snapshot_id: str = ""
    fresh: bool = False
    refreshed: bool = False
    catalog_object_count: int = 0
    catalog_column_count: int = 0
    catalog_relationship_count: int = 0
    capabilities: dict[str, Any] = Field(default_factory=dict)
    permissions: dict[str, Any] = Field(default_factory=dict)
    resolved_objects: list[dict[str, Any]] = Field(default_factory=list)
    evidence_counts: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class AiConversationCreate(BaseModel):
    title: str = Field(default="New conversation", max_length=160)


class AiConversationPatch(BaseModel):
    title: str = Field(min_length=1, max_length=160)


class AiConversation(BaseModel):
    id: str
    title: str
    server: str
    database: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class AiEvidenceRef(BaseModel):
    id: str
    status: AiEvidenceStatus
    title: str
    detail: str = ""
    snapshot_id: str = ""
    object_id: Optional[str] = None
    column_id: Optional[str] = None
    qualified_name: str = ""
    source: str = "catalog"


class AiClaim(BaseModel):
    text: str
    status: AiEvidenceStatus = "unresolved"
    evidence_ids: list[str] = Field(default_factory=list)


class AiGroundingSummary(BaseModel):
    database: str = ""
    snapshot_id: str = ""
    fresh: bool = False
    refreshed: bool = False
    capabilities: dict[str, Any] = Field(default_factory=dict)
    permissions: dict[str, Any] = Field(default_factory=dict)
    resolved_objects: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[AiEvidenceRef] = Field(default_factory=list)
    claims: list[AiClaim] = Field(default_factory=list)
    tool_calls: int = 0
    character_count: int = 0
    truncation: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AiSqlArtifact(BaseModel):
    kind: Literal["sql"] = "sql"
    candidate_sql: str = ""
    original_sql: str = ""
    diff: str = ""
    diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    validation_status: Literal["not_applicable", "blocked", "valid", "verified"] = "not_applicable"
    output_columns: list[dict[str, Any]] = Field(default_factory=list)


class AiGraphArtifact(BaseModel):
    kind: Literal["graph"] = "graph"
    title: str = "Database relationship map"
    root_id: str
    snapshot_id: str
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)
    partial: bool = False
    warnings: list[str] = Field(default_factory=list)


class AiClarificationArtifact(BaseModel):
    kind: Literal["clarification"] = "clarification"
    question: str
    candidates: list[dict[str, Any]] = Field(default_factory=list)


class AiReadQueryProposal(BaseModel):
    kind: Literal["read_query"] = "read_query"
    proposal_id: str
    approval_token: str
    candidate_sql: str
    snapshot_id: str
    expires_at: datetime
    validation_status: Literal["blocked", "valid", "verified"] = "blocked"
    diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    output_columns: list[dict[str, Any]] = Field(default_factory=list)
    accessed_objects: list[str] = Field(default_factory=list)
    sensitive_result: bool = False
    sharing_allowed: bool = False
    estimated_plan: dict[str, Any] = Field(default_factory=dict)
    limits: dict[str, int] = Field(default_factory=dict)


AiArtifact = Annotated[
    Union[AiSqlArtifact, AiGraphArtifact, AiClarificationArtifact, AiReadQueryProposal],
    Field(discriminator="kind"),
]


class AiMessage(BaseModel):
    id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    artifact: Optional[AiSqlArtifact] = None
    artifacts: list[AiArtifact] = Field(default_factory=list)
    grounding: Optional[AiGroundingSummary] = None
    created_at: datetime


class AiRunRequest(BaseModel):
    conversation_id: Optional[str] = None
    profile_id: str = Field(min_length=1, max_length=100)
    model_id: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=20_000)
    task: AiTaskKind
    selection: AiContextSelection = Field(default_factory=AiContextSelection)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"


class AiStreamEvent(BaseModel):
    type: Literal[
        "started",
        "status",
        "grounding",
        "content_delta",
        "artifact",
        "approval_required",
        "read_result",
        "usage",
        "completed",
        "error",
    ]
    run_id: str
    data: dict[str, Any] = Field(default_factory=dict)


class AiCatalogRefreshRequest(BaseModel):
    force: bool = False


class AiGraphExpandRequest(BaseModel):
    node_id: str = Field(min_length=1, max_length=200)
    cursor: int = Field(default=0, ge=0)
    direction: Literal["both", "inbound", "outbound"] = "both"
    include_dependencies: bool = True


class AiReadRunRequest(BaseModel):
    proposal_id: str = Field(min_length=1, max_length=100)
    approval_token: str = Field(min_length=16, max_length=300)
    conversation_id: str = Field(min_length=1, max_length=100)
    candidate_sql: str = Field(min_length=1, max_length=2_000_000)
    sharing: Literal["local_only", "share_non_sensitive"] = "local_only"


class AiReadRunResult(BaseModel):
    run_id: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    truncation_reason: Optional[str] = None
    elapsed_ms: float = 0
    sharing: Literal["local_only", "share_non_sensitive"] = "local_only"
    shared_with_provider: bool = False


class AiUsageSummary(BaseModel):
    days: int
    requests: int
    successful: int
    failed: int
    input_tokens: int
    output_tokens: int
    average_latency_ms: float
    by_provider_model: list[dict[str, Any]]
    quota: dict[str, Any]
