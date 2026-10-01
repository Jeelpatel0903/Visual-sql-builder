"""Strongly typed API contracts for the Database Schema Explorer."""
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


ObjectKind = Literal[
    "table", "view", "procedure", "function", "trigger", "column",
    "constraint", "index", "relationship", "schema",
]


class ExplorerCapabilities(BaseModel):
    provider: str = "sqlserver"
    engine_version: str = ""
    metadata_read: bool = True
    view_definition: bool = False
    performance_metadata: bool = False
    sensitivity_classification: bool = False
    profiling: bool = False
    sample_values: bool = False
    partitions: bool = True
    dependencies: bool = True
    missing_index_hints: bool = False
    usage_statistics: bool = False
    cross_database: bool = True
    unsupported: list[str] = Field(default_factory=list)


class PermissionInfo(BaseModel):
    metadata_read: bool = True
    profiling: bool = False
    sample_values: bool = False
    performance: bool = False
    export: bool = True
    annotate: bool = True
    share: bool = True


class CacheInfo(BaseModel):
    snapshot_id: Optional[str] = None
    created_at: Optional[str] = None
    age_seconds: Optional[int] = None
    fresh: bool = False
    stale: bool = False
    item_count: int = 0


class ExplorerContextResponse(BaseModel):
    provider: str
    server: str
    database: str
    databases: list[str]
    indexed_databases: list[str] = Field(default_factory=list)
    schemas: list[str]
    capabilities: ExplorerCapabilities
    permissions: PermissionInfo
    cache: CacheInfo
    warnings: list[str] = Field(default_factory=list)
    limits: dict[str, int] = Field(default_factory=dict)


class RefreshRequest(BaseModel):
    database: Optional[str] = None
    force: bool = False


class JobResponse(BaseModel):
    id: str
    kind: Literal["refresh", "profile"]
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    progress: int = 0
    message: str = ""
    created_at: str
    updated_at: str
    result: Optional[dict[str, Any]] = None
    error: Optional[dict[str, Any]] = None


class SearchResult(BaseModel):
    id: str
    kind: str
    name: str
    qualified_name: str
    database: str
    schema_name: str = Field(alias="schema")
    parent_id: Optional[str] = None
    parent_name: Optional[str] = None
    data_type: Optional[str] = None
    description: Optional[str] = None
    score: float = 1.0
    highlights: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class SearchResponse(BaseModel):
    items: list[SearchResult]
    total: int
    next_cursor: Optional[str] = None
    partial: bool = False
    warnings: list[str] = Field(default_factory=list)
    cache: CacheInfo
    permissions: PermissionInfo


class ColumnMetadata(BaseModel):
    id: str
    object_id: str
    name: str
    ordinal: int
    data_type: str
    max_length: Optional[int] = None
    precision: Optional[int] = None
    scale: Optional[int] = None
    nullable: bool
    default: Optional[str] = None
    identity: bool = False
    computed: bool = False
    computed_definition: Optional[str] = None
    primary_key: bool = False
    foreign_key: bool = False
    unique: bool = False
    sensitive: bool = False
    sensitivity_label: Optional[str] = None
    description: Optional[str] = None
    constraint_names: list[str] = Field(default_factory=list)
    index_names: list[str] = Field(default_factory=list)


class ConstraintMetadata(BaseModel):
    id: str
    name: str
    kind: str
    columns: list[str] = Field(default_factory=list)
    definition: Optional[str] = None
    trusted: Optional[bool] = None
    disabled: Optional[bool] = None


class IndexMetadata(BaseModel):
    id: str
    name: str
    type: str
    unique: bool = False
    primary_key: bool = False
    columns: list[str] = Field(default_factory=list)
    included_columns: list[str] = Field(default_factory=list)
    filter_definition: Optional[str] = None
    disabled: bool = False
    usage: Optional[dict[str, Any]] = None


class RelationshipMetadata(BaseModel):
    id: str
    name: str
    source_id: str
    target_id: str
    source_name: str
    target_name: str
    column_mappings: list[dict[str, str]]
    cardinality: str
    delete_action: str = "NO_ACTION"
    update_action: str = "NO_ACTION"
    derived: bool = False
    evidence: Literal["catalog", "derived", "heuristic"] = "catalog"


class DependencyMetadata(BaseModel):
    id: str
    source_id: str
    target_id: Optional[str] = None
    source_name: str
    target_name: str
    kind: str
    ambiguous: bool = False


class ObjectDetailResponse(BaseModel):
    id: str
    native_id: int
    kind: str
    database: str
    schema_name: str = Field(alias="schema")
    name: str
    qualified_name: str
    description: Optional[str] = None
    created_at: Optional[str] = None
    modified_at: Optional[str] = None
    row_count: Optional[int] = None
    data_size_bytes: Optional[int] = None
    index_size_bytes: Optional[int] = None
    partition_count: Optional[int] = None
    columns: list[ColumnMetadata] = Field(default_factory=list)
    constraints: list[ConstraintMetadata] = Field(default_factory=list)
    indexes: list[IndexMetadata] = Field(default_factory=list)
    relationships: list[RelationshipMetadata] = Field(default_factory=list)
    dependencies: list[DependencyMetadata] = Field(default_factory=list)
    triggers: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
    capabilities: ExplorerCapabilities
    permissions: PermissionInfo
    snapshot_id: str

    model_config = {"populate_by_name": True}


class GraphNode(BaseModel):
    id: str
    kind: str
    database: str
    schema_name: str = Field(alias="schema")
    name: str
    qualified_name: str
    columns: list[ColumnMetadata] = Field(default_factory=list)
    column_count: int = 0
    row_count: Optional[int] = None
    warning_count: int = 0
    depth: int = 0
    cluster_count: Optional[int] = None

    model_config = {"populate_by_name": True}


class GraphEdge(BaseModel):
    id: str
    kind: str
    source: str
    target: str
    label: str
    column_mappings: list[dict[str, str]] = Field(default_factory=list)
    cardinality: str = "dependency"
    depth: int = 0
    derived: bool = False
    evidence: str = "catalog"
    delete_action: Optional[str] = None
    update_action: Optional[str] = None


class GraphResponse(BaseModel):
    root_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    snapshot_id: str
    depth: int
    partial: bool = False
    next_cursor: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)
    cache: CacheInfo
    permissions: PermissionInfo


class ProfileRequest(BaseModel):
    column_id: str
    include_samples: bool = False


class RelationshipValidationRequest(BaseModel):
    relationship_id: str


class CompareRequest(BaseModel):
    kind: Literal["table", "schema"] = "table"
    left_id: str
    right_id: str


class SqlRequest(BaseModel):
    kind: Literal["select", "join", "path"]
    object_ids: list[str] = Field(min_length=1, max_length=20)
    max_rows: int = Field(default=1000, ge=1, le=10000)


class SqlResponse(BaseModel):
    sql: str
    warnings: list[str] = Field(default_factory=list)
    executable: bool = False


class LayoutCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    database_scope: str
    root_id: Optional[str] = None
    state: dict[str, Any]


class LayoutUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    state: Optional[dict[str, Any]] = None


class LayoutOut(BaseModel):
    id: str
    name: str
    database_scope: str
    root_id: Optional[str] = None
    state: dict[str, Any]
    version: int
    created_at: str
    updated_at: str
    share_token: Optional[str] = None


class ArtifactUpsert(BaseModel):
    kind: Literal["favourite", "saved_search", "note", "tag", "recent_search"]
    target_id: Optional[str] = None
    name: Optional[str] = Field(default=None, max_length=200)
    value: dict[str, Any] = Field(default_factory=dict)


class ExplorerTelemetryEvent(BaseModel):
    """Legacy Explorer transport mapped into the centralized allow-listed store."""

    name: Literal["object_graph_loaded"]
    duration_ms: float = Field(ge=0, le=600_000)
    object_kind: ObjectKind
    node_count: int = Field(default=0, ge=0, le=10_000)
    edge_count: int = Field(default=0, ge=0, le=50_000)
    memory_bytes: Optional[float] = Field(default=None, ge=0, le=10**15)
    recorded_at: Optional[str] = Field(default=None, max_length=64)


class TelemetryBatch(BaseModel):
    events: list[ExplorerTelemetryEvent] = Field(max_length=100)
