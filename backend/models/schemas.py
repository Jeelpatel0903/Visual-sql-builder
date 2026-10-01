"""Pydantic request/response models for all API routes."""
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ------------------------------------------------------------------- features


class FeatureDefinition(BaseModel):
    key: Literal[
        "query_builder",
        "sp_diagram",
        "sp_viewer",
        "sp_builder",
        "schema_explorer",
        "insights",
        "ai_assistant",
        "sp_profiler",
        "daily_workspace_v3",
        "result_workbench",
        "query_parameters",
        "query_accuracy_gate",
        "query_performance_lab",
        "query_history_v2",
        "query_automation",
        "global_navigation",
        "team_query_library",
        "complex_visual_sql",
        "sp_regression_testing",
    ]
    label: str
    tab: str
    enabled: bool
    default_enabled: bool
    available: bool = True
    unavailable_reason: Optional[str] = None


class UserIdentity(BaseModel):
    key: str
    display_name: str
    database_user: str = ""
    server: str = ""


class FeaturePreferencesResponse(BaseModel):
    user: UserIdentity
    features: list[FeatureDefinition] = Field(default_factory=list)


class FeaturePreferencesUpdate(BaseModel):
    preferences: dict[str, bool] = Field(default_factory=dict, max_length=32)


# ---------------------------------------------------------------- connections


class ConnectionParams(BaseModel):
    server: str
    database: str = ""
    auth_type: Literal["sql", "windows"] = "sql"
    username: str = ""
    password: str = ""
    driver: str = ""
    trust_server_certificate: bool = True
    environment: Literal[
        "development", "test", "staging", "production", "unclassified"
    ] = "unclassified"


class ConnectionTestResult(BaseModel):
    success: bool
    message: str
    server_version: Optional[str] = None
    databases: list[str] = Field(default_factory=list)


class ConnectionProfileCreate(ConnectionParams):
    name: str


class ConnectionProfileUpdate(BaseModel):
    name: Optional[str] = None
    server: Optional[str] = None
    database: Optional[str] = None
    auth_type: Optional[Literal["sql", "windows"]] = None
    username: Optional[str] = None
    password: Optional[str] = None
    driver: Optional[str] = None
    trust_server_certificate: Optional[bool] = None
    environment: Optional[
        Literal["development", "test", "staging", "production", "unclassified"]
    ] = None


class ConnectionProfileOut(BaseModel):
    id: str
    name: str
    server: str
    database: str
    auth_type: str
    username: str
    driver: str
    trust_server_certificate: bool
    environment: str = "unclassified"
    created_at: str
    updated_at: str


class ConnectRequest(BaseModel):
    """Connect with inline params or a saved profile id."""
    profile_id: Optional[str] = None
    params: Optional[ConnectionParams] = None
    database: Optional[str] = None  # override database


class ConnectResult(BaseModel):
    success: bool
    message: str
    session_id: Optional[str] = None
    database: Optional[str] = None
    server: Optional[str] = None
    environment: str = "unclassified"
    context_generation: int = 1
    databases: list[str] = Field(default_factory=list)
    user: Optional[UserIdentity] = None
    features: list[FeatureDefinition] = Field(default_factory=list)


class DatabaseSwitchRequest(BaseModel):
    database: str = Field(min_length=1, max_length=128)

    @field_validator("database")
    @classmethod
    def normalize_database(cls, value: str) -> str:
        database = value.strip()
        if not database:
            raise ValueError("Select a database.")
        return database


class DatabaseListResult(BaseModel):
    success: bool = True
    database: str
    databases: list[str] = Field(default_factory=list)
    context_generation: int = 1


class DatabaseSwitchResult(DatabaseListResult):
    message: str = "Database switched"


# --------------------------------------------------------------------- schema


class ColumnInfo(BaseModel):
    name: str
    data_type: str
    is_nullable: bool
    max_length: Optional[int] = None
    is_primary_key: bool = False
    is_identity: bool = False
    is_unique: bool = False
    numeric_precision: Optional[int] = None
    numeric_scale: Optional[int] = None


class ForeignKeyInfo(BaseModel):
    name: str
    from_schema: str
    from_table: str
    from_column: str
    to_schema: str
    to_table: str
    to_column: str


class RelationshipColumnMapping(BaseModel):
    ordinal: int
    from_column: str
    to_column: str


class RelationshipInfo(BaseModel):
    id: str
    name: str
    from_schema: str
    from_table: str
    to_schema: str
    to_table: str
    column_mappings: list[RelationshipColumnMapping] = Field(default_factory=list)
    source_nullable: bool = False
    source_unique: bool = False
    target_unique: bool = True
    trusted: bool = True
    cardinality: Literal["many_to_one", "one_to_one"] = "many_to_one"
    evidence: Literal["database_foreign_key"] = "database_foreign_key"


class TableInfo(BaseModel):
    schema_name: str = Field(alias="schema")
    name: str
    type: Literal["table", "view"] = "table"
    columns: list[ColumnInfo] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class StoredProcedureInfo(BaseModel):
    schema_name: str = Field(alias="schema")
    name: str
    created: Optional[str] = None
    modified: Optional[str] = None

    model_config = {"populate_by_name": True}


class SchemaResponse(BaseModel):
    database: str
    tables: list[TableInfo]
    foreign_keys: list[ForeignKeyInfo]
    relationships: list[RelationshipInfo] = Field(default_factory=list)
    procedures: list[StoredProcedureInfo]


class CatalogueContextResponse(BaseModel):
    database: str
    object_count: int
    column_count: int
    procedure_count: int
    large_database: bool
    catalogue_version: str
    page_size: int


class CatalogueTablePage(BaseModel):
    database: str
    items: list[TableInfo]
    loaded_count: int
    total_count: int
    next_cursor: Optional[int] = None
    query: str = ""


class CatalogueProcedurePage(BaseModel):
    items: list[StoredProcedureInfo]
    loaded_count: int
    total_count: int
    next_cursor: Optional[int] = None
    query: str = ""


class CatalogueTableDetails(BaseModel):
    table: TableInfo
    foreign_keys: list[ForeignKeyInfo] = Field(default_factory=list)
    relationships: list[RelationshipInfo] = Field(default_factory=list)


# ---------------------------------------------------------------- query build


class SelectedColumn(BaseModel):
    node_id: str
    column: str
    alias: Optional[str] = None
    aggregate: Optional[
        Literal[
            "COUNT", "COUNT_BIG", "SUM", "AVG", "MIN", "MAX",
            "STDEV", "STDEVP", "VAR", "VARP",
        ]
    ] = None
    # Scalar T-SQL function applied to the column (validated against a
    # whitelist in query_builder_service). Applied inside the aggregate
    # if both are set: AGG(FUNC(col)).
    func: Optional[str] = None
    # Extra arguments appended after the column expression, e.g. for
    # ROUND(col, 2) func="ROUND", func_args="2". Sanitized before use.
    func_args: Optional[str] = None


class FilterCondition(BaseModel):
    node_id: str
    column: str
    operator: Literal[
        "=", "!=", "<", "<=", ">", ">=",
        "LIKE", "NOT LIKE", "IN", "NOT IN",
        "IS NULL", "IS NOT NULL", "BETWEEN",
    ] = "="
    value: Any = None
    value2: Any = None  # for BETWEEN
    conjunction: Literal["AND", "OR"] = "AND"


class OrderByItem(BaseModel):
    node_id: str
    column: str
    direction: Literal["ASC", "DESC"] = "ASC"


class GroupByItem(BaseModel):
    node_id: str
    column: str


class CanvasNode(BaseModel):
    id: str
    type: Literal["table", "cte", "temp_table", "subquery"] = "table"
    schema_name: str = Field(default="dbo", alias="schema")
    table: str = ""
    alias: Optional[str] = None
    # CTE / subquery / temp table bodies are nested canvas states or raw SQL
    body_sql: Optional[str] = None
    body: Optional["CanvasState"] = None

    model_config = {"populate_by_name": True}


class JoinPredicate(BaseModel):
    source_column: str
    target_column: str
    operator: Literal["="] = "="


class CanvasJoin(BaseModel):
    id: str
    source_node: str
    target_node: str
    join_type: Literal["INNER", "LEFT", "RIGHT", "FULL"] = "INNER"
    source_column: str
    target_column: str
    predicates: list[JoinPredicate] = Field(default_factory=list)


class CanvasState(BaseModel):
    nodes: list[CanvasNode] = Field(default_factory=list)
    joins: list[CanvasJoin] = Field(default_factory=list)
    columns: list[SelectedColumn] = Field(default_factory=list)
    filters: list[FilterCondition] = Field(default_factory=list)
    group_by: list[GroupByItem] = Field(default_factory=list)
    order_by: list[OrderByItem] = Field(default_factory=list)
    distinct: bool = False
    top: Optional[int] = Field(default=None, ge=1, le=1_000_000)


CanvasNode.model_rebuild()


class GenerateSqlRequest(BaseModel):
    canvas: CanvasState


class GenerateSqlResponse(BaseModel):
    sql: str
    warnings: list[str] = Field(default_factory=list)


class RunQueryRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=256)
    sql: str = Field(min_length=1, max_length=2_000_000)
    max_rows: Optional[int] = Field(default=None, ge=1, le=100_000)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"


class RunQueryResponse(BaseModel):
    success: bool = True
    message: str = ""
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    truncation_reason: Optional[Literal["row_limit", "result_size", "cell_limit"]] = None
    elapsed_ms: float = 0


# ------------------------------------------------------------ data mutations


MutationOperator = Literal[
    "=", "!=", "<", "<=", ">", ">=",
    "LIKE", "NOT LIKE", "IN", "NOT IN",
    "IS NULL", "IS NOT NULL", "BETWEEN",
]


class DataMutationTarget(BaseModel):
    schema_name: str = Field(alias="schema", min_length=1, max_length=128)
    table: str = Field(min_length=1, max_length=128)

    model_config = {"populate_by_name": True}


class DataMutationFilter(BaseModel):
    column: str = Field(min_length=1, max_length=128)
    operator: MutationOperator = "="
    value: Any = None
    value2: Any = None
    conjunction: Literal["AND", "OR"] = "AND"


class DataMutationAssignment(BaseModel):
    column: str = Field(min_length=1, max_length=128)
    value: Any = None
    is_null: bool = False


class DataMutationColumn(BaseModel):
    name: str
    data_type: str
    is_nullable: bool = False
    max_length: Optional[int] = None
    numeric_precision: Optional[int] = None
    numeric_scale: Optional[int] = None
    is_identity: bool = False
    is_computed: bool = False
    is_generated: bool = False
    is_rowversion: bool = False
    editable: bool = True


class DataMutationPermissions(BaseModel):
    select: bool = False
    update: bool = False
    delete: bool = False


class DataMutationCapabilities(BaseModel):
    target: DataMutationTarget
    columns: list[DataMutationColumn] = Field(default_factory=list)
    key_candidates: list[list[str]] = Field(default_factory=list)
    selected_key: list[str] = Field(default_factory=list)
    permissions: DataMutationPermissions


class DataMutationRowsRequest(BaseModel):
    target: DataMutationTarget
    filters: list[DataMutationFilter] = Field(default_factory=list, max_length=50)
    offset: int = Field(default=0, ge=0, le=1_000_000)
    limit: int = Field(default=100, ge=1, le=200)


class DataMutationRowsResponse(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    key_columns: list[str] = Field(default_factory=list)
    offset: int = 0
    has_more: bool = False


class DataMutationRequest(BaseModel):
    operation: Literal["update", "delete"]
    target: DataMutationTarget
    mode: Literal["selected_rows", "filter"]
    selected_keys: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    filters: list[DataMutationFilter] = Field(default_factory=list, max_length=50)
    assignments: list[DataMutationAssignment] = Field(default_factory=list, max_length=256)


class DataMutationPreviewResponse(BaseModel):
    confirmation_token: str
    sql: str
    parameters: list[dict[str, Any]] = Field(default_factory=list)
    matched_count: int
    expires_at: str


class DataMutationExecuteRequest(BaseModel):
    confirmation_token: str = Field(min_length=16, max_length=256)
    mutation: DataMutationRequest


class DataMutationResult(BaseModel):
    success: bool = True
    message: str
    affected_count: int
    audit_id: str


# ------------------------------------------------------------------ sp parser


class SpSourceResponse(BaseModel):
    schema_name: str = Field(alias="schema")
    name: str
    definition: str

    model_config = {"populate_by_name": True}


class ParseSpRequest(BaseModel):
    """Parse SP either by name (fetch via session) or raw source."""
    session_id: Optional[str] = None
    name: Optional[str] = None
    source: Optional[str] = None


class SpExecuteRequest(BaseModel):
    """Execute a stored procedure with user-supplied parameter values."""
    session_id: str
    name: str  # fully-qualified, e.g. "dbo.MyProc"
    params: dict[str, Any] = Field(default_factory=dict)


class SpExecuteResponse(BaseModel):
    truncated: bool = False
    success: bool
    message: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    rowcount: int = 0
    messages: list[str] = Field(default_factory=list)


class SpParam(BaseModel):
    name: str
    data_type: str
    default: Optional[str] = None
    is_output: bool = False


class SpFlowNode(BaseModel):
    id: str
    # start | params | decision | loop | try | catch | temp_table | cte |
    # source | join | filter | aggregate | sort | output | select | insert |
    # update | delete | merge | exec | message | transaction | end
    type: str
    label: str  # friendly non-technical label
    detail: str = ""  # technical snippet
    tables: list[str] = Field(default_factory=list)


class SpFlowEdge(BaseModel):
    id: str
    source: str
    target: str
    label: Optional[str] = None


class SpFlowResponse(BaseModel):
    name: str
    params: list[SpParam] = Field(default_factory=list)
    nodes: list[SpFlowNode] = Field(default_factory=list)
    edges: list[SpFlowEdge] = Field(default_factory=list)


class FlowStepPreviewRequest(BaseModel):
    session_id: str
    object_kind: Literal["procedure", "view"] = "procedure"
    object_name: str
    node_type: str
    label: str = ""
    detail: str = ""
    tables: list[str] = Field(default_factory=list)
    limit: int = Field(default=20, ge=1, le=100)


class FlowStepPreviewResponse(BaseModel):
    success: bool
    previewable: bool
    message: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    elapsed_ms: float = 0


# ---------------------------------------------------------- query document v2


class QueryDocumentParseRequest(BaseModel):
    session_id: Optional[str] = None
    sql: str = Field(min_length=1, max_length=2_000_000)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"


class QueryDocumentEditOperation(BaseModel):
    type: Literal[
        "add_projection",
        "add_projections",
        "remove_projection",
        "remove_projections",
        "apply_nolock",
        "add_projection_scope",
        "replace_predicate",
        "replace_scalar_expression",
        "replace_derived_query",
        "rename_alias",
        "replace_cte_query",
        "replace_set_expression",
        "rename_parameter",
    ]
    expression: Optional[str] = Field(default=None, max_length=100_000)
    expressions: list[str] = Field(default_factory=list, max_length=4_096)
    alias: Optional[str] = Field(default=None, max_length=128)
    projection_id: Optional[str] = Field(default=None, max_length=256)
    projection_ids: list[str] = Field(default_factory=list, max_length=4_096)


class QueryDocumentEditRequest(QueryDocumentParseRequest):
    base_source_hash: str = Field(min_length=64, max_length=64)
    operation: QueryDocumentEditOperation


class QueryDocumentSpan(BaseModel):
    start_line: int
    start_column: int
    end_line: int
    end_column: int
    start_offset: int
    length: int


class QueryDocumentDiagnostic(BaseModel):
    code: str
    severity: Literal["info", "warning", "error"]
    blocking: bool
    message: str
    remediation: str = ""
    span: Optional[QueryDocumentSpan] = None


class QueryDocumentNode(BaseModel):
    id: str
    type: str
    schema_name: str = Field(alias="schema")
    table: str
    alias: Optional[str] = None
    is_joined: bool
    nolock_eligible: bool
    has_nolock: bool
    table_hints: list[str] = Field(default_factory=list)
    span: QueryDocumentSpan
    database: Optional[str] = None

    model_config = {"populate_by_name": True}


class QueryDocumentProjection(BaseModel):
    id: str
    ordinal: int
    expression: str
    output_name: str
    alias: Optional[str] = None
    is_wildcard: bool
    source_node_id: Optional[str] = None
    source_column: Optional[str] = None
    span: QueryDocumentSpan


class QueryDocumentJoin(BaseModel):
    id: str
    join_type: str
    source_node: str
    target_node: str
    condition: str
    source_column: Optional[str] = None
    target_column: Optional[str] = None
    predicates: list[dict[str, str]] = Field(default_factory=list)
    target_has_nolock: bool
    span: QueryDocumentSpan


class QueryDocumentClause(BaseModel):
    kind: str
    text: str
    span: QueryDocumentSpan


class QueryParameterOccurrence(BaseModel):
    ordinal: int = Field(ge=0, le=999)
    span: QueryDocumentSpan
    context: str = Field(min_length=1, max_length=64)
    allowed_context: bool


class QueryParameterReference(BaseModel):
    name: str = Field(min_length=2, max_length=129)
    canonical_name: str = Field(min_length=1, max_length=128)
    occurrences: list[QueryParameterOccurrence] = Field(
        default_factory=list, max_length=1_000
    )
    contexts: list[str] = Field(default_factory=list, max_length=1_000)
    external: bool
    allowed_context: bool


class QueryPerformanceSignal(BaseModel):
    code: str
    severity: Literal["info", "warning", "error"]
    explanation: str
    recommendation: str
    span: QueryDocumentSpan
    limitations: list[str] = Field(default_factory=list, max_length=20)


class QueryDocumentV2(BaseModel):
    source_hash: str
    statement_type: str
    read_only: bool
    lossless: bool
    supports_visual_projection_edits: bool
    nodes: list[QueryDocumentNode] = Field(default_factory=list)
    projections: list[QueryDocumentProjection] = Field(default_factory=list)
    joins: list[QueryDocumentJoin] = Field(default_factory=list)
    clauses: list[QueryDocumentClause] = Field(default_factory=list)
    parameters: list[QueryParameterReference] = Field(
        default_factory=list, max_length=256
    )
    performance_signals: list[QueryPerformanceSignal] = Field(
        default_factory=list, max_length=100
    )


class QueryDocumentResponse(BaseModel):
    analyzer_version: str
    success: bool
    source_hash: str
    document: Optional[QueryDocumentV2] = None
    diagnostics: list[QueryDocumentDiagnostic] = Field(default_factory=list)


class QueryChangedRange(BaseModel):
    start_offset: int
    old_length: int
    new_length: int


class QueryDocumentEditResponse(QueryDocumentResponse):
    source: str
    changed_ranges: list[QueryChangedRange] = Field(default_factory=list)


class QueryFormatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: Optional[str] = None
    sql: str = Field(min_length=1, max_length=2_000_000)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"
    selection_start: Optional[int] = Field(default=None, ge=0, le=2_000_000)
    selection_length: Optional[int] = Field(default=None, ge=0, le=2_000_000)
    keyword_case: Literal["preserve", "upper", "lower"] = "preserve"
    indent_size: int = Field(default=4, ge=1, le=8)
    new_line_before_clauses: bool = True
    new_line_after_select_comma: bool = True


class QueryFormatResponse(QueryDocumentResponse):
    source: str
    changed_ranges: list[QueryChangedRange] = Field(default_factory=list)
    token_equivalent: bool
    equivalence_status: Literal[
        "unchanged",
        "token_equivalent",
        "parse_failed",
        "tokenization_failed",
        "reparse_failed",
        "token_mismatch",
        "blocked",
    ]


class QueryOutputMetadata(BaseModel):
    ordinal: int
    name: Optional[str] = None
    data_type: Optional[str] = None
    is_nullable: Optional[bool] = None
    source_schema: Optional[str] = None
    source_table: Optional[str] = None
    source_column: Optional[str] = None


class QueryDocumentValidateResponse(QueryDocumentResponse):
    status: Literal["verified", "valid", "blocked"]
    server_validated: bool = False
    server_major_version: Optional[int] = None
    compatibility_level: Optional[int] = None
    output_columns: list[QueryOutputMetadata] = Field(default_factory=list)


class SavedQueryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    sql: str = Field(min_length=1, max_length=2_000_000)
    consistency_mode: Literal["client_nolock", "exact"] = "client_nolock"
    layout: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Saved query name cannot be blank.")
        return value


class SavedQueryUpdate(SavedQueryCreate):
    expected_revision: int = Field(ge=1)


class SavedQueryOut(BaseModel):
    id: str
    name: str
    database: str
    sql: str
    source_hash: str
    consistency_mode: Literal["client_nolock", "exact"]
    layout: dict[str, Any] = Field(default_factory=dict)
    revision: int
    created_at: str
    updated_at: str


class SavedQuerySummaryOut(BaseModel):
    id: str
    name: str
    database: str
    source_hash: str
    consistency_mode: Literal["client_nolock", "exact"]
    revision: int
    created_at: str
    updated_at: str


class SavedQueryRevisionOut(BaseModel):
    query_id: str
    revision: int
    sql: str
    source_hash: str
    consistency_mode: Literal["client_nolock", "exact"]
    created_at: str


class SavedQueryRevisionSummaryOut(BaseModel):
    query_id: str
    revision: int
    source_hash: str
    consistency_mode: Literal["client_nolock", "exact"]
    created_at: str


# -------------------------------------------------------------- SP Viewer v2


class SpViewerAnalyzeRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=256)
    object_kind: Literal["procedure", "view"] = "procedure"
    object_name: str = Field(min_length=1, max_length=512)
    source_mode: Literal["live", "draft"] = "live"
    source: Optional[str] = Field(default=None, max_length=2_000_000)
    force_refresh: bool = False


class SourceSpan(BaseModel):
    start_line: int = 1
    start_column: int = 1
    end_line: int = 1
    end_column: int = 1
    start_offset: int = 0
    length: int = 0


class SpViewerDiagnostic(BaseModel):
    code: str
    severity: Literal["info", "warning", "error"] = "warning"
    scope: str = "object"
    message: str
    remediation: str = ""
    span: Optional[SourceSpan] = None


class SpViewerSourceColumn(BaseModel):
    database: Optional[str] = None
    schema_name: Optional[str] = Field(default=None, alias="schema")
    table: str
    alias: Optional[str] = None
    column: str
    raw: str
    evidence: Literal["database_verified", "statically_resolved", "unresolved"]

    model_config = {"populate_by_name": True}


class SpViewerOutputColumn(BaseModel):
    id: str
    ordinal: int
    output_name: str
    data_type: Optional[str] = None
    is_nullable: Optional[bool] = None
    expression: str
    kind: Literal[
        "direct", "derived", "aggregate", "constant", "variable", "unknown"
    ]
    evidence: Literal["database_verified", "statically_resolved", "unresolved"]
    source_columns: list[SpViewerSourceColumn] = Field(default_factory=list)
    source_tables: list[str] = Field(default_factory=list)
    formula_summary: str = ""
    unresolved_tokens: list[str] = Field(default_factory=list)
    via_intermediates: list[str] = Field(default_factory=list)
    span: Optional[SourceSpan] = None


class SpViewerTableRef(BaseModel):
    id: str
    database: Optional[str] = None
    schema_name: Optional[str] = Field(default=None, alias="schema")
    table: str
    alias: str
    kind: Literal[
        "table", "view", "cte", "derived", "temp", "table_var", "function", "unknown"
    ] = "unknown"
    evidence: Literal["database_verified", "statically_resolved", "unresolved"]
    source_scope_id: Optional[str] = None
    span: Optional[SourceSpan] = None

    model_config = {"populate_by_name": True}


class SpViewerJoin(BaseModel):
    id: str
    scope_id: str
    join_type: str
    left_source: str
    right_source: str
    right_alias: Optional[str] = None
    condition: str = ""
    predicate_columns: list[SpViewerSourceColumn] = Field(default_factory=list)
    evidence: Literal["database_verified", "statically_resolved", "unresolved"]
    owner_procedure: str = ""
    statement_kind: str = "select"
    path: str = "Always"
    unresolved_tokens: list[str] = Field(default_factory=list)
    span: Optional[SourceSpan] = None


class SpViewerResultSet(BaseModel):
    id: str
    ordinal: int
    title: str
    path: str = "Always"
    statement: str
    output_columns: list[SpViewerOutputColumn] = Field(default_factory=list)
    table_refs: list[SpViewerTableRef] = Field(default_factory=list)
    joins: list[SpViewerJoin] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)
    having: list[str] = Field(default_factory=list)
    order_by: list[str] = Field(default_factory=list)
    evidence: Literal["database_verified", "statically_resolved", "unresolved"]
    diagnostics: list[SpViewerDiagnostic] = Field(default_factory=list)
    span: Optional[SourceSpan] = None


class SpViewerCoverage(BaseModel):
    result_sets: int = 0
    output_columns: int = 0
    joins: int = 0
    verified_result_sets: int = 0
    resolved_result_sets: int = 0
    unresolved_result_sets: int = 0
    verified_columns: int = 0
    resolved_columns: int = 0
    unresolved_columns: int = 0
    verified_joins: int = 0
    resolved_joins: int = 0
    unresolved_joins: int = 0


class SpViewerObjectInfo(BaseModel):
    database: str
    schema_name: str = Field(alias="schema")
    name: str
    kind: Literal["procedure", "view"]
    object_id: int
    modified_at: Optional[str] = None
    definition_hash: str
    source_mode: Literal["live", "draft"]
    server_major_version: Optional[int] = None

    model_config = {"populate_by_name": True}


class SpViewerCacheInfo(BaseModel):
    hit: bool = False
    key: str = ""
    ttl_seconds: int = 0


class SpViewerAnalysisResponse(BaseModel):
    analyzer_version: str
    analyzed_at: str
    elapsed_ms: float
    status: Literal["verified", "partial", "failed"]
    safety: str = "Static analysis only; the selected procedure was not executed."
    object: SpViewerObjectInfo
    result_sets: list[SpViewerResultSet] = Field(default_factory=list)
    joins: list[SpViewerJoin] = Field(default_factory=list)
    diagnostics: list[SpViewerDiagnostic] = Field(default_factory=list)
    coverage: SpViewerCoverage = Field(default_factory=SpViewerCoverage)
    cache: SpViewerCacheInfo = Field(default_factory=SpViewerCacheInfo)
