// Shared API types mirroring backend/models/schemas.py

// ------------------------------------------------------------------- features

export type FeatureKey =
  | "query_builder"
  | "sp_diagram"
  | "sp_viewer"
  | "sp_builder"
  | "schema_explorer"
  | "insights"
  | "ai_assistant"
  | "sp_profiler"
  | "daily_workspace_v3"
  | "result_workbench"
  | "query_parameters"
  | "query_accuracy_gate"
  | "query_performance_lab"
  | "query_history_v2"
  | "query_automation"
  | "global_navigation"
  | "team_query_library"
  | "complex_visual_sql"
  | "sp_regression_testing";

export interface FeatureDefinition {
  key: FeatureKey;
  label: string;
  tab: string;
  enabled: boolean;
  default_enabled: boolean;
  available: boolean;
  unavailable_reason?: string | null;
}

export interface UserIdentity {
  key: string;
  display_name: string;
  database_user: string;
  server: string;
}

export interface FeaturePreferencesResponse {
  user: UserIdentity;
  features: FeatureDefinition[];
}

// --------------------------------------------------------------- AI Assistant

export type AiProviderKind =
  | "openai"
  | "anthropic"
  | "gemini"
  | "github_models"
  | "meta"
  | "azure_openai"
  | "openai_compatible";

export type AiTaskKind =
  | "create_query"
  | "explain_sql"
  | "fix_sql"
  | "optimize_sql"
  | "schema_question"
  | "document_object"
  | "analyze_output";

export interface AiProviderProfile {
  id: string;
  name: string;
  provider: AiProviderKind;
  endpoint: string;
  deployment: string;
  api_version: string;
  credential_source: "environment" | "user" | "missing";
  environment_managed: boolean;
  can_override: boolean;
  key_suffix: string;
  manual_model_ids: string[];
  tested_manual_model_ids: string[];
  test_status: "untested" | "passed" | "failed";
  tested_at?: string | null;
  test_message: string;
}

export interface AiModel {
  id: string;
  display_name: string;
  provider: AiProviderKind;
  profile_id: string;
  text: boolean;
  streaming: boolean;
  structured_output: boolean;
  reasoning: boolean;
  context_limit?: number | null;
  output_limit?: number | null;
  source: "catalog" | "manual";
  tested: boolean;
  grounded_ready?: boolean;
}

export interface AiUserPreferences {
  default_profile_id: string;
  default_model_id: string;
}

export interface AiConversation {
  id: string;
  title: string;
  server: string;
  database: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface AiSqlArtifact {
  kind?: "sql";
  candidate_sql: string;
  original_sql: string;
  diff: string;
  diagnostics: Array<{
    code: string;
    severity: string;
    blocking: boolean;
    message: string;
    remediation?: string;
  }>;
  assumptions: string[];
  evidence: Array<{
    label: "AI-generated" | "Statically parsed" | "Database validated" | "Unresolved";
    detail: string;
  }>;
  validation_status: "not_applicable" | "blocked" | "valid" | "verified";
  output_columns: Array<{
    ordinal: number;
    name?: string | null;
    data_type?: string | null;
    is_nullable?: boolean | null;
    source_schema?: string | null;
    source_table?: string | null;
    source_column?: string | null;
  }>;
}

export type AiEvidenceStatus =
  | "database_verified"
  | "catalog_verified"
  | "statically_resolved"
  | "inferred"
  | "unresolved";

export interface AiEvidenceRef {
  id: string;
  status: AiEvidenceStatus;
  title: string;
  detail: string;
  snapshot_id: string;
  object_id?: string | null;
  column_id?: string | null;
  qualified_name: string;
  source: string;
}

export interface AiClaim {
  text: string;
  status: AiEvidenceStatus;
  evidence_ids: string[];
}

export interface AiGroundingSummary {
  database: string;
  snapshot_id: string;
  fresh: boolean;
  refreshed: boolean;
  capabilities: Record<string, unknown>;
  permissions: Record<string, unknown>;
  resolved_objects: Array<{
    id: string;
    kind: string;
    qualified_name: string;
    column_count?: number;
    definition_included?: boolean;
  }>;
  evidence: AiEvidenceRef[];
  claims: AiClaim[];
  tool_calls: number;
  character_count: number;
  truncation: string[];
  warnings: string[];
}

export interface AiGraphArtifact {
  kind: "graph";
  title: string;
  root_id: string;
  snapshot_id: string;
  nodes: ExplorerGraphNode[];
  edges: ExplorerGraphEdge[];
  partial: boolean;
  warnings: string[];
}

export interface AiClarificationArtifact {
  kind: "clarification";
  question: string;
  candidates: Array<{
    id: string;
    kind: string;
    name: string;
    qualified_name: string;
    object_id: string;
  }>;
}

export interface AiReadQueryProposal {
  kind: "read_query";
  proposal_id: string;
  approval_token: string;
  candidate_sql: string;
  snapshot_id: string;
  expires_at: string;
  validation_status: "blocked" | "valid" | "verified";
  diagnostics: AiSqlArtifact["diagnostics"];
  output_columns: AiSqlArtifact["output_columns"];
  accessed_objects: string[];
  sensitive_result: boolean;
  sharing_allowed: boolean;
  estimated_plan: {
    available?: boolean;
    estimated_subtree_cost?: number | null;
    maximum_estimated_rows?: number | null;
    scan_operators?: number;
    warning?: string;
  };
  limits: {
    timeout_seconds: number;
    max_rows: number;
    max_result_bytes: number;
    provider_share_rows: number;
    provider_share_bytes: number;
  };
}

export type AiArtifact =
  | AiSqlArtifact
  | AiGraphArtifact
  | AiClarificationArtifact
  | AiReadQueryProposal;

export interface AiMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  artifact?: AiSqlArtifact | null;
  artifacts?: AiArtifact[];
  grounding?: AiGroundingSummary | null;
  created_at: string;
}

export interface AiContextSelection {
  selected_objects: string[];
  current_sql: string;
  current_object_name: string;
  current_object_kind?: "procedure" | "view" | null;
  diagnostics: string[];
}

export interface AiContextPreview {
  database: string;
  tables: TableInfo[];
  relationships: Array<Record<string, unknown>>;
  objects: Array<{ kind: string; name: string }>;
  current_sql_included: boolean;
  diagnostics_included: number;
  output_columns: AiSqlArtifact["output_columns"];
  character_count: number;
  truncation: string[];
  privacy_summary: string;
  snapshot_id: string;
  fresh: boolean;
  refreshed: boolean;
  catalog_object_count: number;
  catalog_column_count: number;
  catalog_relationship_count: number;
  capabilities: Record<string, unknown>;
  permissions: Record<string, unknown>;
  resolved_objects: AiGroundingSummary["resolved_objects"];
  evidence_counts: Record<string, number>;
  warnings: string[];
}

export interface AiRunRequest {
  conversation_id?: string | null;
  profile_id: string;
  model_id: string;
  prompt: string;
  task: AiTaskKind;
  selection: AiContextSelection;
  consistency_mode: ReadConsistency;
}

export interface AiStreamEvent {
  type:
    | "started"
    | "status"
    | "grounding"
    | "content_delta"
    | "artifact"
    | "approval_required"
    | "read_result"
    | "usage"
    | "completed"
    | "error";
  run_id: string;
  data: Record<string, unknown>;
}

export interface AiCatalogStatus {
  provider: string;
  server: string;
  database: string;
  snapshot_id: string;
  fresh: boolean;
  refreshed: boolean;
  object_count: number;
  column_count: number;
  relationship_count: number;
  capabilities: Record<string, unknown>;
  permissions: Record<string, unknown>;
  warnings: string[];
}

export interface AiReadRunRequest {
  proposal_id: string;
  approval_token: string;
  conversation_id: string;
  candidate_sql: string;
  sharing: "local_only" | "share_non_sensitive";
}

export interface AiReadRunResult {
  run_id: string;
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  truncation_reason?: string | null;
  elapsed_ms: number;
  sharing: "local_only" | "share_non_sensitive";
  shared_with_provider: boolean;
}

export interface AiUsageSummary {
  days: number;
  requests: number;
  successful: number;
  failed: number;
  input_tokens: number;
  output_tokens: number;
  average_latency_ms: number;
  by_provider_model: Array<{
    provider: string;
    model_id: string;
    requests: number;
    input_tokens: number;
    output_tokens: number;
    average_latency_ms: number;
    failures: number;
  }>;
  quota: {
    minute_used: number;
    minute_limit: number;
    daily_used: number;
    daily_limit: number;
  };
}

// ----------------------------------------------------------------- connection

export type AuthType = "sql" | "windows";
export type ConnectionEnvironment =
  | "development"
  | "test"
  | "staging"
  | "production"
  | "unclassified";

export interface ConnectionParams {
  server: string;
  database?: string;
  auth_type: AuthType;
  username?: string;
  password?: string;
  driver?: string;
  trust_server_certificate?: boolean;
  environment?: ConnectionEnvironment;
}

export interface ConnectionTestResult {
  success: boolean;
  message: string;
  server_version?: string | null;
  databases: string[];
}

export interface ConnectionProfile {
  id: string;
  name: string;
  server: string;
  database: string;
  auth_type: string;
  username: string;
  driver: string;
  trust_server_certificate: boolean;
  environment: ConnectionEnvironment;
  created_at: string;
  updated_at: string;
}

export interface ConnectResult {
  success: boolean;
  message: string;
  session_id?: string | null;
  database?: string | null;
  server?: string | null;
  databases: string[];
  user?: UserIdentity | null;
  features?: FeatureDefinition[];
  environment?: ConnectionEnvironment | null;
  context_generation?: number;
}

export interface DatabaseListResult {
  success: boolean;
  database: string;
  databases: string[];
  context_generation?: number;
}

export interface DatabaseSwitchResult extends DatabaseListResult {
  message: string;
}

// ------------------------------------------------------ stored procedure profiler

export type MetricProvenance =
  | "measured"
  | "sampled"
  | "calculated"
  | "estimated"
  | "unavailable";
export type ProfilerCaptureTier = "auto" | "basic" | "plan" | "observed" | "full";
export type ResolvedProfilerCaptureTier = Exclude<ProfilerCaptureTier, "auto">;
export type ProfilerExecutionMode = "rollback" | "commit";
export type ProfilerRunStatus =
  | "queued"
  | "preparing"
  | "running"
  | "cancelling"
  | "completed"
  | "failed"
  | "cancelled"
  | "timed_out"
  | "interrupted";

export interface MetricValue {
  value: number | null;
  unit: string;
  provenance: MetricProvenance;
  scope: string;
  precision?: number | null;
  unavailable_reason?: string | null;
}

export interface ProfilerSource {
  kind: "catalog" | "draft";
  object_name?: string | null;
  sql?: string | null;
  filename?: string | null;
  definition_hash?: string | null;
}

export interface ProfilerParameter {
  name: string;
  value: unknown;
}

export interface SourceSpan {
  start_line: number;
  start_column: number;
  end_line: number;
  end_column: number;
  start_offset: number;
  length: number;
}

export interface ProfilerParameterDefinition {
  name: string;
  data_type: string;
  has_default: boolean;
  default?: string | null;
  is_output: boolean;
  is_readonly: boolean;
  required: boolean;
  max_length?: number | null;
  precision?: number | null;
  scale?: number | null;
  table_columns: Array<{
    name: string;
    data_type: string;
    nullable: boolean;
    max_length?: number | null;
    precision?: number | null;
    scale?: number | null;
  }>;
}

export interface ProfilerStatementDefinition {
  id: string;
  parent_id?: string | null;
  kind: string;
  label: string;
  text: string;
  span: SourceSpan;
  destructive: boolean;
  transaction_control: boolean;
  external_effect: boolean;
  dynamic: boolean;
  references: string[];
}

export interface ProfilerCapabilityItem {
  available: boolean;
  reason: string;
  permission?: string | null;
}

export interface ProfilerCapabilityReport {
  engine: string;
  edition: string;
  product_version: string;
  engine_edition: number;
  platform: "sqlserver" | "azure_sql_database" | "azure_managed_instance";
  highest_tier: ResolvedProfilerCaptureTier;
  actual_plans: ProfilerCapabilityItem;
  live_profiles: ProfilerCapabilityItem;
  extended_events: ProfilerCapabilityItem;
  execute_draft: ProfilerCapabilityItem;
  limitations: string[];
}

export interface ProfilerPreflightDiagnostic {
  code: string;
  severity: "info" | "warning" | "error";
  message: string;
  remediation: string;
  statement_id?: string | null;
  span?: SourceSpan | null;
}

export interface ProfilerPreflightRequest {
  source: ProfilerSource;
  parameters: ProfilerParameter[];
  execution_mode: ProfilerExecutionMode;
  requested_tier: ProfilerCaptureTier;
}

export interface ProfilerPreflightResult {
  preflight_id: string;
  expires_at: string;
  request_hash: string;
  object_name: string;
  source_kind: "catalog" | "draft";
  definition_hash: string;
  database: string;
  server: string;
  environment: ConnectionEnvironment;
  safe_to_run: boolean;
  rollback_available: boolean;
  confirmation_required: boolean;
  confirmation_phrase?: string | null;
  resolved_tier: ResolvedProfilerCaptureTier;
  capabilities: ProfilerCapabilityReport;
  parameters: ProfilerParameterDefinition[];
  statements: ProfilerStatementDefinition[];
  offset_map: Array<{
    original_start: number;
    original_length: number;
    rewritten_start: number;
    rewritten_length: number;
  }>;
  diagnostics: ProfilerPreflightDiagnostic[];
}

export interface ProfilerRun {
  id: string;
  status: ProfilerRunStatus;
  object_name: string;
  source_kind: string;
  definition_hash: string;
  server: string;
  database: string;
  environment: ConnectionEnvironment;
  execution_mode: ProfilerExecutionMode;
  requested_tier: ProfilerCaptureTier;
  capture_tier: ResolvedProfilerCaptureTier;
  partial: boolean;
  progress: number;
  phase: string;
  message: string;
  error_code: string;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
  total_elapsed: MetricValue;
  cpu_time: MetricValue;
  wait_time: MetricValue;
  logical_reads: MetricValue;
  physical_reads: MetricValue;
  writes: MetricValue;
  memory: MetricValue;
  rows_returned: MetricValue;
  rows_affected: MetricValue;
  statement_count: number;
  warning_count: number;
  error_count: number;
  most_expensive_operation?: string | null;
  server_execution_ms: number;
  client_drain_ms: number;
  transaction_outcome: string;
  unattributed_ms: number;
  overhead: Record<string, unknown>;
  capabilities: Record<string, unknown>;
  notes: string;
  labels: string[];
}

export interface ProfileOperation {
  id: string;
  run_id: string;
  sequence: number;
  parent_id?: string | null;
  statement_id?: string | null;
  kind: string;
  label: string;
  sql_text: string;
  span?: SourceSpan | null;
  start_offset_ms: number;
  duration_ms: number;
  exclusive_ms: number;
  percent_total: number;
  execution_count: number;
  status: string;
  metrics: Record<string, MetricValue>;
  warning?: string | null;
  error?: string | null;
  plan_id?: string | null;
}

export interface PlanOperator {
  id: string;
  plan_id: string;
  parent_id?: string | null;
  node_id: number;
  physical_op: string;
  logical_op: string;
  object_name?: string | null;
  estimated_rows?: number | null;
  actual_rows?: number | null;
  actual_executions?: number | null;
  estimated_cost?: number | null;
  elapsed_ms?: number | null;
  cpu_ms?: number | null;
  logical_reads?: number | null;
  physical_reads?: number | null;
  writes?: number | null;
  warning?: string | null;
}

export interface ProfilerPlan {
  id: string;
  run_id: string;
  statement_id?: string | null;
  estimated: boolean;
  oversized: boolean;
  size_bytes: number;
  statement_text: string;
  missing_indexes: Array<Record<string, unknown>>;
  operators: PlanOperator[];
}

export interface ProfilerFinding {
  id: string;
  run_id: string;
  code: string;
  severity: "info" | "warning" | "high" | "critical";
  title: string;
  explanation: string;
  recommendation: string;
  risk: string;
  statement_id?: string | null;
  operation_id?: string | null;
  evidence: Record<string, unknown>;
}

export interface ProfilerCursorPage<T> {
  items: T[];
  next_cursor?: string | null;
  total: number;
}

export interface ProfilerMetricDelta {
  left?: number | null;
  right?: number | null;
  absolute?: number | null;
  percent?: number | null;
  unit: string;
  direction: "improved" | "regressed" | "unchanged" | "unknown";
}

export interface ProfilerRunComparison {
  left_run_id: string;
  right_run_id: string;
  summary: Record<string, ProfilerMetricDelta>;
  operations: Array<Record<string, unknown>>;
  introduced_findings: ProfilerFinding[];
  resolved_findings: ProfilerFinding[];
  plan_operator_changes: Array<Record<string, unknown>>;
  environment_changes: Record<string, unknown>;
  parameter_values_equal?: boolean | null;
}

export interface ProfilerSettings {
  enabled: boolean;
  preferred_tier: ProfilerCaptureTier;
  max_execution_seconds: number;
  retention_days: number;
  max_history_runs: number;
  max_captured_statements: number;
  max_plan_bytes: number;
  sample_interval_ms: number;
  collect_actual_plans: boolean;
  collect_waits: boolean;
  collect_row_counts: boolean;
  automatic_bottlenecks: boolean;
  mask_parameter_values: boolean;
  mask_sql_text: boolean;
  rollback_first: boolean;
  slow_statement_ms: number;
  cpu_threshold_ms: number;
  io_threshold_reads: number;
  memory_threshold_mb: number;
}

export interface ProfilerRoleAssignment {
  principal_key: string;
  display_name: string;
  role: "profiler_user" | "profiler_operator" | "profiler_admin";
  updated_at: string;
}

export type RegressionAssertionKind =
  | "result_set_count"
  | "row_count"
  | "shape"
  | "no_messages"
  | "value_null"
  | "value_not_null"
  | "value_equals"
  | "value_range"
  | "unique"
  | "digest";

export interface RegressionAssertion {
  id?: string | null;
  kind: RegressionAssertionKind;
  result_set: number;
  column_ordinal?: number | null;
  expected?: unknown;
  minimum?: unknown;
  maximum?: unknown;
  columns: Array<Record<string, unknown>>;
  ordered: boolean;
  required: boolean;
}

export interface RegressionCase {
  id?: string | null;
  name: string;
  parameters: ProfilerParameter[];
  tags: string[];
  timeout_seconds: number;
  requested_tier: ProfilerCaptureTier;
  assertions: RegressionAssertion[];
}

export interface RegressionThresholds {
  minimum_observed_coverage?: number | null;
  elapsed_percent?: number | null;
  cpu_percent?: number | null;
  logical_reads_percent?: number | null;
  require_metrics: boolean;
  fail_on_plan_change: boolean;
}

export interface RegressionSuiteCreate {
  name: string;
  description: string;
  source: ProfilerSource;
  cases: RegressionCase[];
  fail_fast: boolean;
  thresholds: RegressionThresholds;
}

export interface RegressionSuiteSummary {
  id: string;
  name: string;
  description: string;
  revision: number;
  status: "draft" | "validated" | "enabled" | "needs_review" | "archived";
  source_kind: "catalog" | "draft";
  object_name: string;
  definition_hash: string;
  case_count: number;
  created_at: string;
  updated_at: string;
}

export interface RegressionSuiteDetail extends RegressionSuiteSummary {
  source: ProfilerSource;
  cases: RegressionCase[];
  fail_fast: boolean;
  thresholds: RegressionThresholds;
}

export interface RegressionPreflight {
  preflight_id: string;
  suite_id: string;
  suite_revision: number;
  definition_hash: string;
  environment: string;
  safe_to_run: boolean;
  expires_at: string;
  confirmation_phrase: string;
  estimated_seconds: number;
  concurrency: "sequential";
  cases: Array<{
    case_id: string;
    case_name: string;
    safe_to_run: boolean;
    preflight_id?: string | null;
    resolved_tier: string;
    estimated_seconds: number;
    diagnostics: Array<Record<string, unknown>>;
  }>;
  diagnostics: Array<Record<string, unknown>>;
  rollback_notice: string;
}

export type RegressionRunStatus =
  | "queued"
  | "running"
  | "passed"
  | "failed"
  | "partial"
  | "cancelled"
  | "interrupted";

export interface RegressionRun {
  id: string;
  suite_id: string;
  suite_revision: number;
  status: RegressionRunStatus;
  progress: number;
  current_case?: number | null;
  case_count: number;
  passed_cases: number;
  failed_cases: number;
  partial_cases: number;
  assertion_failures: number;
  observed_coverage?: number | null;
  rollback_verified: boolean;
  message: string;
  error_code: string;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
}

export interface RegressionRunDetail extends RegressionRun {
  snapshot: Record<string, unknown>;
  cases: Array<Record<string, unknown>>;
  coverage: Array<{
    statement_id: string;
    state: "observed" | "not_observed" | "ambiguous" | "dynamic" | "unavailable";
    case_ids: string[];
  }>;
  comparison: Record<string, unknown>;
}

// --------------------------------------------------------------------- schema

export interface ColumnInfo {
  name: string;
  data_type: string;
  is_nullable: boolean;
  max_length?: number | null;
  is_primary_key: boolean;
  is_identity: boolean;
  is_unique?: boolean;
  numeric_precision?: number | null;
  numeric_scale?: number | null;
}

export interface ForeignKeyInfo {
  name: string;
  from_schema: string;
  from_table: string;
  from_column: string;
  to_schema: string;
  to_table: string;
  to_column: string;
}

export interface RelationshipInfo {
  id: string;
  name: string;
  from_schema: string;
  from_table: string;
  to_schema: string;
  to_table: string;
  column_mappings: Array<{ ordinal: number; from_column: string; to_column: string }>;
  source_nullable: boolean;
  source_unique: boolean;
  target_unique: boolean;
  trusted: boolean;
  cardinality: "many_to_one" | "one_to_one";
  evidence: "database_foreign_key";
}

export interface TableInfo {
  schema: string;
  name: string;
  type: "table" | "view";
  columns: ColumnInfo[];
}

export interface StoredProcedureInfo {
  schema: string;
  name: string;
  created?: string | null;
  modified?: string | null;
}

export interface SchemaResponse {
  database: string;
  tables: TableInfo[];
  foreign_keys: ForeignKeyInfo[];
  relationships?: RelationshipInfo[];
  procedures: StoredProcedureInfo[];
}

export interface CatalogueContext {
  database: string;
  object_count: number;
  column_count: number;
  procedure_count: number;
  large_database: boolean;
  catalogue_version: string;
  page_size: number;
}

export interface CatalogueTablePage {
  database: string;
  items: TableInfo[];
  loaded_count: number;
  total_count: number;
  next_cursor: number | null;
  query: string;
}

export interface CatalogueProcedurePage {
  items: StoredProcedureInfo[];
  loaded_count: number;
  total_count: number;
  next_cursor: number | null;
  query: string;
}

export interface CatalogueTableDetails {
  table: TableInfo;
  foreign_keys: ForeignKeyInfo[];
  relationships: RelationshipInfo[];
}

// ---------------------------------------------------------------- query build

export type Aggregate =
  | "COUNT"
  | "COUNT_BIG"
  | "SUM"
  | "AVG"
  | "MIN"
  | "MAX"
  | "STDEV"
  | "STDEVP"
  | "VAR"
  | "VARP";

export interface SelectedColumn {
  node_id: string;
  column: string;
  alias?: string | null;
  aggregate?: Aggregate | null;
  /** Scalar T-SQL function applied to the column, e.g. UPPER, ROUND. */
  func?: string | null;
  /** Extra args after the column expr, e.g. "2" for ROUND(col, 2). */
  func_args?: string | null;
  /** Lossless V2 expression and source anchor for imported projections. */
  expression?: string | null;
  projection_id?: string | null;
  source_locked?: boolean;
}

export type FilterOperator =
  | "="
  | "!="
  | "<"
  | "<="
  | ">"
  | ">="
  | "LIKE"
  | "NOT LIKE"
  | "IN"
  | "NOT IN"
  | "IS NULL"
  | "IS NOT NULL"
  | "BETWEEN";

export interface FilterCondition {
  node_id: string;
  column: string;
  operator: FilterOperator;
  value?: unknown;
  value2?: unknown;
  conjunction: "AND" | "OR";
}

export interface OrderByItem {
  node_id: string;
  column: string;
  direction: "ASC" | "DESC";
}

export interface GroupByItem {
  node_id: string;
  column: string;
}

export type CanvasNodeType = "table" | "cte" | "temp_table" | "subquery";

export interface CanvasNode {
  id: string;
  type: CanvasNodeType;
  schema: string;
  table: string;
  alias?: string | null;
  body_sql?: string | null;
}

export type JoinType = "INNER" | "LEFT" | "RIGHT" | "FULL";

export interface JoinPredicate {
  source_column: string;
  target_column: string;
  operator: "=";
}

// ------------------------------------------------------------ data mutations

export interface DataMutationTarget {
  schema: string;
  table: string;
}

export interface DataMutationFilter {
  column: string;
  operator: FilterOperator;
  value?: unknown;
  value2?: unknown;
  conjunction: "AND" | "OR";
}

export interface DataMutationAssignment {
  column: string;
  value?: unknown;
  is_null: boolean;
}

export interface DataMutationColumn {
  name: string;
  data_type: string;
  is_nullable: boolean;
  max_length?: number | null;
  numeric_precision?: number | null;
  numeric_scale?: number | null;
  is_identity: boolean;
  is_computed: boolean;
  is_generated: boolean;
  is_rowversion: boolean;
  editable: boolean;
}

export interface DataMutationCapabilities {
  target: DataMutationTarget;
  columns: DataMutationColumn[];
  key_candidates: string[][];
  selected_key: string[];
  permissions: { select: boolean; update: boolean; delete: boolean };
}

export interface DataMutationRowsRequest {
  target: DataMutationTarget;
  filters: DataMutationFilter[];
  offset: number;
  limit: number;
}

export interface DataMutationRowsResponse {
  columns: string[];
  rows: Array<Record<string, unknown>>;
  key_columns: string[];
  offset: number;
  has_more: boolean;
}

export interface DataMutationRequest {
  operation: "update" | "delete";
  target: DataMutationTarget;
  mode: "selected_rows" | "filter";
  selected_keys: Array<Record<string, unknown>>;
  filters: DataMutationFilter[];
  assignments: DataMutationAssignment[];
}

export interface DataMutationPreviewResponse {
  confirmation_token: string;
  sql: string;
  parameters: Array<{ name: string; value: unknown; data_type: string }>;
  matched_count: number;
  expires_at: string;
}

export interface DataMutationResult {
  success: boolean;
  message: string;
  affected_count: number;
  audit_id: string;
}

export interface CanvasJoin {
  id: string;
  source_node: string;
  target_node: string;
  join_type: JoinType;
  source_column: string;
  target_column: string;
  predicates?: JoinPredicate[];
  condition?: string;
  source_locked?: boolean;
}

export interface CanvasState {
  nodes: CanvasNode[];
  joins: CanvasJoin[];
  columns: SelectedColumn[];
  filters: FilterCondition[];
  group_by: GroupByItem[];
  order_by: OrderByItem[];
  distinct: boolean;
  top?: number | null;
}

export interface GenerateSqlResponse {
  sql: string;
  warnings: string[];
}

export interface RunQueryResponse {
  run_id?: string;
  success: boolean;
  message: string;
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  truncation_reason?: "row_limit" | "result_size" | "cell_limit" | null;
  elapsed_ms: number;
}

// ---------------------------------------------------------- query document v2

export type ReadConsistency = "client_nolock" | "exact";

export interface QueryDocumentSpan {
  start_line: number;
  start_column: number;
  end_line: number;
  end_column: number;
  start_offset: number;
  length: number;
}

export interface QueryDocumentDiagnostic {
  code: string;
  severity: "info" | "warning" | "error";
  blocking: boolean;
  message: string;
  remediation: string;
  span?: QueryDocumentSpan | null;
}

export interface QueryDocumentNode {
  id: string;
  type: string;
  schema: string;
  table: string;
  alias?: string | null;
  is_joined: boolean;
  nolock_eligible: boolean;
  has_nolock: boolean;
  table_hints: string[];
  span: QueryDocumentSpan;
  database?: string | null;
}

export interface QueryDocumentProjection {
  id: string;
  ordinal: number;
  expression: string;
  output_name: string;
  alias?: string | null;
  is_wildcard: boolean;
  source_node_id?: string | null;
  source_column?: string | null;
  span: QueryDocumentSpan;
}

export interface QueryDocumentJoin {
  id: string;
  join_type: string;
  source_node: string;
  target_node: string;
  condition: string;
  source_column?: string | null;
  target_column?: string | null;
  predicates?: JoinPredicate[];
  target_has_nolock: boolean;
  span: QueryDocumentSpan;
}

export interface QueryDocumentClause {
  kind: string;
  text: string;
  span: QueryDocumentSpan;
}

export interface QueryParameterOccurrence {
  ordinal: number;
  span: QueryDocumentSpan;
  context: string;
  allowed_context: boolean;
}

export interface QueryParameterReference {
  name: string;
  canonical_name: string;
  occurrences: QueryParameterOccurrence[];
  contexts: string[];
  external: boolean;
  allowed_context: boolean;
}

export interface QueryPerformanceSignal {
  code: string;
  severity: "info" | "warning" | "error";
  explanation: string;
  recommendation: string;
  span: QueryDocumentSpan;
  limitations: string[];
}

export interface QueryDocumentV2 {
  source_hash: string;
  statement_type: string;
  read_only: boolean;
  lossless: boolean;
  supports_visual_projection_edits: boolean;
  nodes: QueryDocumentNode[];
  projections: QueryDocumentProjection[];
  joins: QueryDocumentJoin[];
  clauses: QueryDocumentClause[];
  parameters: QueryParameterReference[];
  performance_signals?: QueryPerformanceSignal[];
}

export interface QueryDocumentResponse {
  analyzer_version: string;
  success: boolean;
  source_hash: string;
  document?: QueryDocumentV2 | null;
  diagnostics: QueryDocumentDiagnostic[];
}

export interface QueryDocumentEditOperation {
  type:
    | "add_projection" | "add_projections" | "remove_projection"
    | "remove_projections" | "apply_nolock" | "add_projection_scope"
    | "replace_predicate" | "replace_scalar_expression"
    | "replace_derived_query" | "rename_alias" | "replace_cte_query"
    | "replace_set_expression" | "rename_parameter";
  expression?: string | null;
  expressions?: string[] | null;
  alias?: string | null;
  projection_id?: string | null;
  projection_ids?: string[] | null;
}

export interface QueryDocumentEditResponse extends QueryDocumentResponse {
  source: string;
  changed_ranges: Array<{
    start_offset: number;
    old_length: number;
    new_length: number;
  }>;
}

export interface QueryFormatRequest {
  session_id?: string | null;
  sql: string;
  consistency_mode: ReadConsistency;
  selection_start?: number | null;
  selection_length?: number | null;
  keyword_case?: "preserve" | "upper" | "lower";
  indent_size?: number;
  new_line_before_clauses?: boolean;
  new_line_after_select_comma?: boolean;
}

export interface QueryFormatResponse extends QueryDocumentResponse {
  source: string;
  changed_ranges: Array<{
    start_offset: number;
    old_length: number;
    new_length: number;
  }>;
  token_equivalent: boolean;
  equivalence_status:
    | "unchanged"
    | "token_equivalent"
    | "parse_failed"
    | "tokenization_failed"
    | "reparse_failed"
    | "token_mismatch"
    | "blocked";
}

export interface QueryOutputMetadata {
  ordinal: number;
  name?: string | null;
  data_type?: string | null;
  is_nullable?: boolean | null;
  source_schema?: string | null;
  source_table?: string | null;
  source_column?: string | null;
}

export interface QueryDocumentValidateResponse extends QueryDocumentResponse {
  status: "verified" | "valid" | "blocked";
  server_validated: boolean;
  server_major_version?: number | null;
  compatibility_level?: number | null;
  output_columns: QueryOutputMetadata[];
}

export interface QueryParameterDiscoveryResponse {
  analyzer_version: string;
  success: boolean;
  source_hash: string;
  evidence_status: "statically_proven" | "unresolved";
  parameters: QueryParameterReference[];
  diagnostics: QueryDocumentDiagnostic[];
}

export type QueryParameterSqlName =
  | "varchar" | "nvarchar" | "char" | "nchar"
  | "tinyint" | "smallint" | "int" | "bigint"
  | "decimal" | "numeric" | "money" | "smallmoney"
  | "real" | "float" | "bit"
  | "date" | "time" | "smalldatetime" | "datetime" | "datetime2"
  | "datetimeoffset" | "uniqueidentifier" | "binary" | "varbinary";

export interface QueryParameterType {
  sql_name: QueryParameterSqlName;
  length?: number | null;
  precision?: number | null;
  scale?: number | null;
}

export interface QueryParameterDefinition {
  id: string;
  name: string;
  type: QueryParameterType;
  nullable: boolean;
  required: boolean;
  sensitive: boolean;
  description: string;
  is_list: boolean;
  definition_revision: number;
}

export interface QueryParameterValue {
  state: "unset" | "null" | "value";
  value?: unknown;
}

export interface QueryParameterValidateRequest {
  sql: string;
  definitions: QueryParameterDefinition[];
  values: Record<string, QueryParameterValue>;
  consistency_mode: ReadConsistency;
}

export interface QueryParameterValidationResponse {
  success: boolean;
  source_hash: string;
  definition_fingerprint: string;
  evidence_status: "statically_proven" | "database_verified" | "unresolved";
  marker_count: number;
  output_columns: QueryOutputMetadata[];
  diagnostics: QueryDocumentDiagnostic[];
}

export interface QueryParameterRunRequest extends QueryParameterValidateRequest {
  max_rows?: number | null;
  parameter_profile_id?: string | null;
  parameter_profile_revision?: number | null;
}

export interface ParameterProfileSummary {
  id: string;
  name: string;
  query_artifact_id: string;
  query_revision?: number | null;
  definition_fingerprint: string;
  revision: number;
  value_count: number;
  missing_required_count: number;
  sensitive_value_count: number;
  created_at: string;
  updated_at: string;
  last_used_at?: string | null;
}

export interface ParameterProfileDetail extends ParameterProfileSummary {
  definitions: QueryParameterDefinition[];
  values: Record<string, QueryParameterValue>;
}

export interface ParameterProfileCreate {
  name: string;
  query_artifact_id: string;
  query_revision?: number | null;
  definition_fingerprint: string;
  definitions: QueryParameterDefinition[];
  values: Record<string, QueryParameterValue>;
}

export interface ParameterProfileCompatibility {
  profile_id: string;
  profile_revision: number;
  status: "compatible" | "needs_review" | "incompatible";
  current_definition_fingerprint: string;
  profile_definition_fingerprint: string;
  changed_parameters: string[];
  message: string;
}

// ------------------------------------------------------ Query Accuracy Gate

export type AccuracyCheckCode =
  | "join_cardinality"
  | "grain_key_coverage"
  | "outer_join_filter"
  | "distinct_masking"
  | "aggregate_multiplication";

export interface AccuracyIntent {
  expected_grain_ordinals: number[];
  measure_ordinals: number[];
  checks: AccuracyCheckCode[];
  observation_mode: "static" | "exact";
}

export interface AccuracyPreflightRequest {
  sql: string;
  source_hash: string;
  consistency_mode: ReadConsistency;
  workspace_id?: string | null;
  query_revision?: number | null;
  intent: AccuracyIntent;
}

export interface AccuracyEvidenceCoverage {
  mode: "static";
  checked_items: number;
  total_items: number;
  population_known: false;
}

export interface AccuracyEvidenceRef {
  id: string;
  status:
    | "database_verified"
    | "catalog_verified"
    | "statically_proven"
    | "unresolved";
  source: "scriptdom" | "result_description" | "catalog_snapshot";
  scope: WorkspaceBinding;
  source_hash: string;
  captured_at: string;
  coverage: AccuracyEvidenceCoverage;
  limitations: string[];
}

export interface AccuracyCheck {
  code: AccuracyCheckCode;
  status:
    | "passed_supported"
    | "warning"
    | "unresolved"
    | "not_requested"
    | "not_supported";
  evidence_ids: string[];
  limitations: string[];
}

export interface AccuracyJoinClassification {
  join_id: string;
  source_node_id: string;
  target_node_id: string;
  classification:
    | "one_to_one"
    | "many_to_one"
    | "one_to_many"
    | "many_to_many"
    | "cross"
    | "ambiguous"
    | "unresolved";
  evidence_id: string;
  relationship_id?: string | null;
  trusted?: boolean | null;
  limitations: string[];
}

export interface AccuracyFinding {
  id: string;
  code: string;
  severity: "info" | "warning" | "error";
  blocking: false;
  evidence_status:
    | "database_verified"
    | "catalog_verified"
    | "statically_proven"
    | "unresolved";
  evidence_ids: string[];
  scope: WorkspaceBinding;
  source_span?: QueryDocumentSpan | null;
  explanation: string;
  remediation: string;
  limitations: string[];
}

export interface AccuracyPreflightResponse {
  preflight_id: string;
  gate_state: "passed_supported_checks" | "warning" | "partial";
  source_hash: string;
  consistency_mode: ReadConsistency;
  workspace_id?: string | null;
  query_revision?: number | null;
  binding: WorkspaceBinding;
  context_generation: number;
  analyzer_version: string;
  evidence: AccuracyEvidenceRef[];
  checks: AccuracyCheck[];
  joins: AccuracyJoinClassification[];
  findings: AccuracyFinding[];
  coverage: {
    mode: "static";
    requested_checks: number;
    passed_supported_checks: number;
    warning_checks: number;
    unresolved_checks: number;
    classified_joins: number;
    total_joins: number;
    population_known: false;
  };
  runtime_observation: {
    supported: boolean;
    modes: Array<"static" | "exact">;
    required_permissions: string[];
    estimated_probe_count: number;
    timeout_seconds: number;
    reason: string;
    confirmation_required: boolean;
    confirmation_phrase?: string | null;
  };
  limitations: string[];
  created_at: string;
  expires_at: string;
}

export interface AccuracyConfirmationRequest {
  preflight_id: string;
  phrase: string;
}

export interface AccuracyConfirmationResponse {
  token: string;
  expires_at: string;
}

export interface AccuracyRunCreate extends AccuracyPreflightRequest {
  preflight_id: string;
  confirmation_token: string;
}

export interface AccuracyMetric {
  code:
    | "total_rows"
    | "distinct_grain_groups"
    | "duplicate_grain_groups"
    | "duplicate_excess_rows"
    | "null_grain_rows"
    | "maximum_multiplicity";
  value: number;
  unit: "rows" | "groups" | "count";
  evidence_status: "observed_exact";
  limitations: string[];
}

export interface AccuracyRun {
  id: string;
  preflight_id: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled" | "stale";
  gate_state: "running" | "passed_supported_checks" | "warning" | "partial" | "stale";
  source_hash: string;
  workspace_id?: string | null;
  query_revision?: number | null;
  binding: WorkspaceBinding;
  context_generation: number;
  grain_ordinals: number[];
  metrics: AccuracyMetric[];
  coverage?: {
    mode: "observed_exact";
    tested_rows: number;
    population_known: true;
    completed_without_timeout: true;
    consistency_mode: "exact";
    captured_at: string;
  } | null;
  no_row_values_returned: true;
  message: string;
  error_code: string;
  created_at: string;
  completed_at?: string | null;
  expires_at: string;
}

// --------------------------------------------------- Query Performance Lab

export interface PerformanceCapabilityItem {
  status:
    | "available"
    | "partial"
    | "unavailable"
    | "disabled_by_policy"
    | "not_implemented";
  available: boolean;
  implemented: boolean;
  permission_required?: string | null;
  permission_granted?: boolean | null;
  reason: string;
  limitations: string[];
}

export interface PerformanceCapabilityReport {
  scope: WorkspaceBinding;
  context_generation: number;
  engine: "sqlserver";
  edition: string;
  product_version: string;
  engine_edition: number;
  server_major_version?: number | null;
  compatibility_level?: number | null;
  platform: "sqlserver" | "azure_sql_database" | "azure_managed_instance";
  parser_version?: string | null;
  capabilities: {
    parser: PerformanceCapabilityItem;
    static_analysis: PerformanceCapabilityItem;
    estimated_plan: PerformanceCapabilityItem;
    actual_plan: PerformanceCapabilityItem;
    query_store: PerformanceCapabilityItem;
    wait_statistics: PerformanceCapabilityItem;
    index_metadata: PerformanceCapabilityItem;
    statistics_metadata: PerformanceCapabilityItem;
  };
  query_store_state: {
    actual_state: string;
    desired_state: string;
    capture_mode: string;
    wait_stats_capture_mode: string;
    readonly_reason?: number | null;
    interval_length_minutes?: number | null;
    limitations: string[];
  };
  policy: {
    deployment_enabled: true;
    principal_enabled: true;
    environment: ConnectionEnvironment;
    estimated_plan_environment_allowed: boolean;
    actual_plan_operator_enabled: boolean;
    actual_plan_confirmation_required: true;
    ordinary_run_unchanged: true;
  };
  limits: {
    max_plan_bytes: number;
    max_operators: number;
    estimated_timeout_seconds: number;
    actual_timeout_seconds: number;
    query_store_history_days: number;
    max_query_store_intervals: number;
    history_retention_days: number;
    history_max_runs: number;
    max_static_signals: 100;
  };
  limitations: string[];
  captured_at: string;
}

export interface PerformancePreflightRequest {
  sql: string;
  source_hash: string;
  consistency_mode: ReadConsistency;
  workspace_id?: string | null;
  query_revision?: number | null;
}

export interface PerformanceCheck {
  code:
    | "leading_wildcard_literal"
    | "cross_join"
    | "implicit_conversion"
    | "index_coverage";
  status:
    | "passed_supported"
    | "warning"
    | "not_supported"
    | "unresolved";
  evidence_ids: string[];
  limitations: string[];
}

export interface PerformanceFinding {
  id: string;
  code: string;
  severity: "info" | "warning";
  blocking: false;
  provenance: "static";
  evidence_ids: string[];
  scope: WorkspaceBinding;
  source_span?: QueryDocumentSpan | null;
  explanation: string;
  recommendation: string;
  risk: string;
  limitations: string[];
}

export interface PerformancePreflightResponse {
  preflight_id: string;
  status: "ready_static" | "warning" | "partial";
  source_hash: string;
  consistency_mode: ReadConsistency;
  workspace_id?: string | null;
  query_revision?: number | null;
  binding: WorkspaceBinding;
  context_generation: number;
  analyzer_version: string;
  capabilities: PerformanceCapabilityReport;
  evidence: Array<{
    id: string;
    status:
      | "statically_proven"
      | "database_verified"
      | "catalog_verified"
      | "unresolved";
    source: "scriptdom" | "result_description" | "capability_snapshot";
    scope: WorkspaceBinding;
    source_hash: string;
    captured_at: string;
    limitations: string[];
  }>;
  checks: PerformanceCheck[];
  findings: PerformanceFinding[];
  coverage: {
    mode: "static";
    supported_checks: number;
    warning_checks: number;
    unsupported_checks: number;
    checked_join_edges: number;
    parser_signals: number;
    runtime_observed: false;
  };
  limitations: string[];
  created_at: string;
  expires_at: string;
}

export type PerformanceEstimatedPlanRequest = PerformancePreflightRequest;

export interface PerformanceEstimatedMetric {
  name: string;
  value?: number | null;
  unit: "rows" | "cost_units" | "kb" | "count" | "percent";
  provenance: "estimated_plan";
  scope: "statement" | "operator" | "plan";
  available: boolean;
  limitation: string;
}

export interface PerformancePlanObject {
  server?: string | null;
  database?: string | null;
  schema?: string | null;
  table?: string | null;
  index?: string | null;
  alias?: string | null;
}

export interface PerformanceEstimatedOperator {
  id: string;
  parent_id?: string | null;
  node_id: number;
  physical_op: string;
  logical_op: string;
  object?: PerformancePlanObject | null;
  estimated_rows: PerformanceEstimatedMetric;
  estimated_subtree_cost: PerformanceEstimatedMetric;
  estimated_io_cost: PerformanceEstimatedMetric;
  estimated_cpu_cost: PerformanceEstimatedMetric;
  estimate_rebinds: PerformanceEstimatedMetric;
  estimate_rewinds: PerformanceEstimatedMetric;
  parallel?: boolean | null;
  predicate_present: boolean;
  predicate_columns: string[];
  warnings: string[];
  limitations: string[];
}

export interface PerformanceEstimatedPlan {
  id: string;
  status: "complete" | "partial" | "oversized" | "invalid";
  complete: boolean;
  fingerprint: string;
  size_bytes: number;
  namespace: string;
  statement?: {
    statement_type: string;
    statement_id?: number | null;
    estimated_rows: PerformanceEstimatedMetric;
    estimated_subtree_cost: PerformanceEstimatedMetric;
    optimization_level?: string | null;
    early_abort_reason?: string | null;
    source_span: QueryDocumentSpan;
    source_mapping: "whole_validated_statement";
  } | null;
  memory_grant?: {
    serial_required_kb: PerformanceEstimatedMetric;
    serial_desired_kb: PerformanceEstimatedMetric;
    requested_kb: PerformanceEstimatedMetric;
    granted_kb: PerformanceEstimatedMetric;
    max_used_kb: PerformanceEstimatedMetric;
    degree_of_parallelism: PerformanceEstimatedMetric;
  } | null;
  operators: PerformanceEstimatedOperator[];
  total_operator_count: number;
  operator_truncated: boolean;
  missing_index_observations: Array<{
    object_name?: string | null;
    estimated_impact: PerformanceEstimatedMetric;
    equality_columns: string[];
    inequality_columns: string[];
    include_columns: string[];
    limitation: "Optimizer observation only; this is not an unconditional index recommendation.";
  }>;
  unsupported_attributes: Array<{
    element: string;
    attribute: string;
  }>;
  diagnostics: Array<{
    code: string;
    severity: "info" | "warning" | "error";
    message: string;
  }>;
  raw_xml_returned: false;
  statement_text_returned: false;
}

export interface PerformanceEstimatedPlanResponse {
  capture_id: string;
  preflight_id: string;
  status: "complete" | "partial";
  mode: "estimated_plan";
  non_executing: true;
  result_rows_returned: 0;
  source_hash: string;
  consistency_mode: ReadConsistency;
  workspace_id?: string | null;
  query_revision?: number | null;
  binding: WorkspaceBinding;
  context_generation: number;
  analyzer_version: string;
  capabilities: PerformanceCapabilityReport;
  plan: PerformanceEstimatedPlan;
  showplan_reset_succeeded: boolean;
  connection_disposition: "closed";
  history_saved: true;
  limitations: string[];
  captured_at: string;
  expires_at: string;
}

export interface PerformanceActualPlanPreflightResponse {
  preflight_id: string;
  source_hash: string;
  workspace_id?: string | null;
  query_revision?: number | null;
  binding: WorkspaceBinding;
  context_generation: number;
  environment: ConnectionEnvironment;
  accessed_objects: string[];
  timeout_seconds: number;
  max_rows: number;
  max_plan_bytes: number;
  confirmation_phrase: string;
  warnings: string[];
  expires_at: string;
}

export interface PerformanceActualMetric {
  name: string;
  value?: number | null;
  unit: "rows" | "count" | "ms" | "reads" | "writes";
  provenance: "actual_plan";
  scope: "operator" | "plan";
  available: boolean;
  limitation: string;
}

export interface PerformanceActualOperator
  extends PerformanceEstimatedOperator {
  actual_rows: PerformanceActualMetric;
  actual_executions: PerformanceActualMetric;
  elapsed_ms: PerformanceActualMetric;
  cpu_ms: PerformanceActualMetric;
  logical_reads: PerformanceActualMetric;
  physical_reads: PerformanceActualMetric;
  writes: PerformanceActualMetric;
}

export interface PerformanceActualPlan
  extends Omit<PerformanceEstimatedPlan, "operators"> {
  operators: PerformanceActualOperator[];
}

export interface PerformanceActualPlanResponse {
  capture_id: string;
  preflight_id: string;
  status: "complete" | "partial";
  mode: "actual_plan";
  query_executed: true;
  result_rows_retained: 0;
  result_rows_observed: number;
  result_truncated: boolean;
  source_hash: string;
  consistency_mode: ReadConsistency;
  workspace_id?: string | null;
  query_revision?: number | null;
  binding: WorkspaceBinding;
  context_generation: number;
  analyzer_version: string;
  capabilities: PerformanceCapabilityReport;
  plan: PerformanceActualPlan;
  client_elapsed_ms: number;
  statistics_xml_reset_succeeded: boolean;
  connection_disposition: "closed";
  history_saved: false;
  limitations: string[];
  captured_at: string;
  expires_at: string;
}

export interface PerformanceQueryStoreCandidate {
  candidate_id: string;
  query_id: number;
  plan_count: number;
  execution_count: number;
  avg_duration_ms?: number | null;
  avg_cpu_ms?: number | null;
  avg_logical_io_reads?: number | null;
  interval_count: number;
  first_observed_at?: string | null;
  last_observed_at?: string | null;
  waits: Array<{
    category: string;
    total_wait_ms: number;
    provenance: "query_store_aggregate";
  }>;
  provenance: "query_store_aggregate";
  limitations: string[];
}

export interface PerformanceQueryStoreMatchResponse {
  status: "no_match" | "unique" | "ambiguous" | "partial";
  auto_linked: boolean;
  source_hash: string;
  binding: WorkspaceBinding;
  context_generation: number;
  match_evidence: "exact_query_store_text_current_database";
  candidates: PerformanceQueryStoreCandidate[];
  candidate_truncated: boolean;
  history_days: number;
  max_intervals: number;
  query_text_returned: false;
  limitations: string[];
  captured_at: string;
}

export interface PerformanceHistorySummary {
  capture_id: string;
  status: "complete" | "partial";
  evidence_tier: "estimated_plan";
  source_hash: string;
  consistency_mode: ReadConsistency;
  workspace_id?: string | null;
  query_revision?: number | null;
  environment: ConnectionEnvironment;
  plan_fingerprint: string;
  complete: boolean;
  partial: boolean;
  operator_count: number;
  warning_count: number;
  created_at: string;
  expires_at: string;
}

export interface PerformanceHistoryPage {
  items: PerformanceHistorySummary[];
  next_cursor?: string | null;
  retention_days: number;
  max_runs: number;
}

export interface PerformanceHistoryDetail {
  summary: PerformanceHistorySummary;
  capture: PerformanceEstimatedPlanResponse;
  preflight_status: "ready_static" | "warning" | "partial";
  checks: PerformanceCheck[];
  findings: PerformanceFinding[];
  coverage: PerformancePreflightResponse["coverage"];
  limitations: string[];
}

export type PerformanceComparisonMetricName =
  | "statement_estimated_subtree_cost"
  | "statement_estimated_rows"
  | "serial_desired_memory_kb"
  | "degree_of_parallelism"
  | "operator_count";

export interface PerformanceComparisonRequest {
  left_capture_id: string;
  right_capture_id: string;
  selected_metric: PerformanceComparisonMetricName;
}

export interface PerformanceMetricDelta {
  metric: string;
  unit: "rows" | "cost_units" | "kb" | "count" | "percent";
  provenance: "estimated_plan";
  left?: number | null;
  right?: number | null;
  absolute?: number | null;
  percent?: number | null;
  status: "available" | "missing" | "baseline_zero" | "incompatible";
  direction: "lower" | "higher" | "unchanged" | "unavailable";
  limitation: string;
}

export interface PerformanceComparisonResponse {
  left_capture_id: string;
  right_capture_id: string;
  compatible: true;
  source_relation: "exact_source" | "workspace_revision_lineage";
  evidence_tier: "estimated_plan";
  selected_metric: PerformanceComparisonMetricName;
  selected_metric_delta: PerformanceMetricDelta;
  assessment: "not_verified";
  no_global_score: true;
  structure_status: "same_fingerprint" | "changed";
  metrics: Record<PerformanceComparisonMetricName, PerformanceMetricDelta>;
  operators: Array<{
    key: string;
    status: "matched" | "introduced" | "resolved";
    physical_op: string;
    logical_op: string;
    object?: PerformancePlanObject | null;
    metrics: {
      estimated_rows: PerformanceMetricDelta;
      estimated_subtree_cost: PerformanceMetricDelta;
      estimated_io_cost: PerformanceMetricDelta;
      estimated_cpu_cost: PerformanceMetricDelta;
    };
    parallel_changed: boolean;
    left_parallel?: boolean | null;
    right_parallel?: boolean | null;
    introduced_warnings: string[];
    resolved_warnings: string[];
  }>;
  total_operator_changes: number;
  operator_comparison_truncated: boolean;
  introduced_warnings: string[];
  resolved_warnings: string[];
  context_differences: Array<{
    field:
      | "environment"
      | "catalog_stamp"
      | "consistency_mode"
      | "source_hash"
      | "workspace_id"
      | "query_revision"
      | "plan_fingerprint";
    left?: string | number | null;
    right?: string | number | null;
  }>;
  limitations: string[];
  created_at: string;
}

// ---------------------------------------------------- Semantic Query History

export type QueryHistoryStatus =
  | "running" | "succeeded" | "cancelled" | "timed_out" | "failed"
  | "validation_failed" | "blocked" | "imported";

export interface QueryHistorySummaryV2 {
  id: string;
  status: QueryHistoryStatus;
  source_hash: string;
  shape_hash: string;
  binding: WorkspaceBinding;
  consistency_mode: ReadConsistency;
  workspace_id?: string | null;
  workspace_revision?: number | null;
  parameter_profile_id?: string | null;
  parameter_profile_revision?: number | null;
  row_count?: number | null;
  truncated: boolean;
  truncation_reason?: string | null;
  duration_ms?: number | null;
  duration_bucket: string;
  row_bucket: string;
  error_code: string;
  exact_source_available: boolean;
  created_at: string;
  finished_at?: string | null;
}

export interface QueryHistoryDetailV2 extends QueryHistorySummaryV2 {
  sql?: string | null;
}

export interface QueryHistoryPageV2 {
  items: QueryHistorySummaryV2[];
  next_cursor?: string | null;
  retention_days: number;
  max_entries: number;
}

export interface QueryHistoryDiffResponse {
  left_id: string;
  right_id: string;
  left_source_hash: string;
  right_source_hash: string;
  analyzer_version: string;
  text_hunks: Array<{
    kind: "equal" | "insert" | "delete" | "replace";
    left_start: number;
    left_length: number;
    right_start: number;
    right_length: number;
  }>;
  semantic_changes: Array<{
    kind: "added" | "removed" | "modified" | "moved" | "unresolved";
    category: string;
    before?: string | null;
    after?: string | null;
    evidence_status: "statically_proven" | "unresolved";
  }>;
  supported_nodes: number;
  unresolved_nodes: number;
  summary: string;
  equivalence_status:
    | "exact_source" | "format_or_alias_only" | "structural_changes"
    | "no_supported_semantic_change_detected" | "unresolved";
}

// --------------------------------------------------------- Query Automation

export interface AutomationSchedule {
  kind: "manual" | "one_time" | "interval";
  timezone: string;
  run_at?: string | null;
  interval_minutes?: number | null;
  misfire_policy: "skip" | "run_once" | "pause_for_review";
  concurrency_policy: "forbid_overlap" | "queue_one" | "skip";
}

export interface AutomationLimits {
  max_rows: number;
  max_bytes: number;
  timeout_seconds: number;
  retention_days: number;
}

export interface AutomationDefinitionCreate {
  name: string;
  query_artifact_id: string;
  query_revision: number;
  parameter_profile_id?: string | null;
  parameter_profile_revision?: number | null;
  connection_profile_id: string;
  expected_environment: ConnectionEnvironment;
  output_format: "csv" | "json" | "markdown" | "xlsx";
  filename_template: string;
  schedule: AutomationSchedule;
  limits: AutomationLimits;
}

export interface AutomationDefinition extends AutomationDefinitionCreate {
  id: string;
  revision: number;
  status:
    | "draft" | "enabled" | "paused" | "disabled_by_policy"
    | "needs_rebind" | "needs_profile_review" | "retired";
  next_run_at?: string | null;
  last_preflight_status: "not_run" | "ready" | "blocked";
  created_at: string;
  updated_at: string;
}

export interface AutomationPreflight {
  automation_id: string;
  automation_revision: number;
  status: "ready" | "blocked";
  source_hash?: string | null;
  binding_database?: string | null;
  environment: string;
  parameter_profile_complete: boolean;
  output_format: AutomationDefinition["output_format"];
  schedule_summary: string;
  blockers: string[];
  limitations: string[];
}

export interface AutomationRun {
  id: string;
  automation_id: string;
  automation_revision: number;
  status:
    | "reserved" | "connecting" | "validating" | "executing"
    | "exporting" | "finalizing" | "succeeded" | "partial"
    | "failed" | "cancelled";
  scheduled_for: string;
  query_artifact_id: string;
  query_revision: number;
  parameter_profile_id?: string | null;
  parameter_profile_revision?: number | null;
  output_format: AutomationDefinition["output_format"];
  output_filename?: string | null;
  output_bytes?: number | null;
  row_count?: number | null;
  error_code: string;
  message: string;
  created_at: string;
  updated_at: string;
  finished_at?: string | null;
}

export interface AutomationRuntimeCapabilities {
  run_now_available: boolean;
  scheduling_available: boolean;
  closed_app_scheduling_available: boolean;
  production_enabled: boolean;
  runtime_mode: "web_always_on" | "desktop_open_only";
  output_root_managed: boolean;
  supported_formats: AutomationDefinition["output_format"][];
  limitations: string[];
}

// ------------------------------------------------------- Team Query Library

export type TeamRole =
  | "owner" | "maintainer" | "editor" | "reviewer" | "viewer";

export interface TeamLibraryCapability {
  deployment_enabled: boolean;
  identity_available: boolean;
  identity_mode: "none" | "unique_sql_principal";
  actor_key?: string | null;
  actor_display_name?: string | null;
  actions_available: boolean;
  reason?: string | null;
  limitations: string[];
}

export interface TeamLibraryTeam {
  id: string;
  name: string;
  description: string;
  independent_approval: boolean;
  required_reviewer_count: number;
  membership_version: number;
  actor_role: TeamRole;
  archived: boolean;
  deleted_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface TeamQueryArtifact {
  id: string;
  team_id: string;
  name: string;
  description: string;
  tags: string[];
  status:
    | "draft" | "in_review" | "changes_requested" | "approved"
    | "published" | "archived";
  revision: number;
  approved_revision?: number | null;
  published_revision?: number | null;
  owner_actor_key: string;
  folder_id?: string | null;
  source_artifact_id?: string | null;
  source_revision?: number | null;
  deleted_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface TeamFolder {
  id: string;
  team_id: string;
  parent_id?: string | null;
  name: string;
  depth: number;
  created_at: string;
  updated_at: string;
}

export interface TeamMember {
  actor_key: string;
  display_name: string;
  role: TeamRole;
  joined_at: string;
}

export interface TeamComment {
  id: string;
  artifact_id: string;
  revision: number;
  body: string;
  parent_id?: string | null;
  target_kind: "artifact" | "sql_span" | "visual_node";
  target_id?: string | null;
  start_offset?: number | null;
  end_offset?: number | null;
  author_actor_key: string;
  resolved: boolean;
  created_at: string;
  updated_at: string;
}

export interface TeamInvite {
  id: string;
  team_id: string;
  display_name: string;
  role: Exclude<TeamRole, "owner">;
  invited_by: string;
  expires_at: string;
  revoked_at?: string | null;
  accepted_at?: string | null;
  created_at: string;
}

export interface TeamInviteIssued extends TeamInvite {
  token: string;
}

export interface TeamAuditEvent {
  id: string;
  team_id: string;
  actor_key: string;
  action: string;
  target_kind: string;
  target_id?: string | null;
  created_at: string;
}

export interface TeamArtifactForkResult {
  workspace_id: string;
  workspace_revision: number;
  source_artifact_id: string;
  source_revision: number;
  requires_apply_and_validation: boolean;
}

// ---------------------------------------------------- Complex Visual SQL V3

export interface VisualSqlCapability {
  view: "supported" | "partial" | "summary" | "hidden";
  edit: "supported" | "preview_only" | "source_locked";
  operations: string[];
  reason_code: string;
  message: string;
  evidence_status: "statically_proven" | "unresolved";
}

export interface QueryExpressionNodeV3 {
  id: string;
  parent_id?: string | null;
  kind: string;
  label: string;
  scope_id: string;
  recursive: boolean;
  correlation_resolved: boolean;
  span: QueryDocumentSpan;
  capability: VisualSqlCapability;
}

export interface QueryDocumentV3 {
  source_hash: string;
  document_version: 3;
  root_id?: string | null;
  read_only: boolean;
  lossless: boolean;
  nodes: QueryExpressionNodeV3[];
  v2_fallback?: QueryDocumentV2 | null;
}

export interface VisualSqlV3Response {
  analyzer_version: string;
  success: boolean;
  source_hash: string;
  document?: QueryDocumentV3 | null;
  diagnostics: QueryDocumentDiagnostic[];
}

export interface VisualSqlEditResponse {
  analyzer_version: string;
  success: boolean;
  source: string;
  source_hash: string;
  document?: QueryDocumentV3 | null;
  diagnostics: QueryDocumentDiagnostic[];
  changed_ranges: Array<{
    start_offset: number;
    old_length: number;
    new_length: number;
  }>;
  intended_ast_delta_proven: boolean;
  equivalence_status: string;
}

export interface SavedQuery {
  id: string;
  name: string;
  database: string;
  sql: string;
  source_hash: string;
  consistency_mode: ReadConsistency;
  layout: Record<string, unknown>;
  revision: number;
  created_at: string;
  updated_at: string;
}

export type SavedQuerySummary = Omit<SavedQuery, "sql" | "layout">;

export interface SavedQueryRevision {
  query_id: string;
  revision: number;
  sql: string;
  source_hash: string;
  consistency_mode: ReadConsistency;
  created_at: string;
}

export type SavedQueryRevisionSummary = Omit<SavedQueryRevision, "sql">;

// ---------------------------------------------------------- Daily Workspace V3

export type WorkspaceState =
  | "empty"
  | "loading"
  | "clean"
  | "dirty"
  | "saving"
  | "conflict"
  | "unavailable"
  | "recoverable";

export type WorkspaceRevisionReason =
  | "autosave"
  | "explicit_save"
  | "recovery"
  | "import"
  | "restore";

export interface WorkspaceBinding {
  installation_id: string;
  principal_key: string;
  server_key: string;
  database_key: string;
  server_name: string;
  database_name: string;
  permission_fingerprint?: string | null;
  catalog_stamp?: string | null;
  environment: ConnectionEnvironment;
}

export interface WorkspacePayloadV1 {
  payload_version: 1;
  sql: string;
  consistency_mode: ReadConsistency;
  document: {
    analyzer_version: string;
    source_hash: string;
  };
  canvas: {
    version: number;
    state: Record<string, unknown>;
    positions: Record<string, unknown>;
  };
  editor: {
    anchor: number;
    head: number;
    folds: Array<Record<string, number>>;
  };
  active_parameter_profile_id?: string | null;
  parameter_definitions?: QueryParameterDefinition[];
  ui: {
    panel_sizes: Record<string, number>;
    mobile_view: string;
  };
}

export interface WorkspaceSummary {
  id: string;
  name: string;
  revision: number;
  source_hash: string;
  state: WorkspaceState;
  pinned: boolean;
  display_order: number;
  context_generation: number;
  binding: WorkspaceBinding;
  created_at: string;
  updated_at: string;
  last_opened_at: string;
}

export interface WorkspaceDetail extends WorkspaceSummary {
  payload: WorkspacePayloadV1;
}

export interface WorkspaceRevisionSummary {
  workspace_id: string;
  revision: number;
  source_hash: string;
  reason: WorkspaceRevisionReason;
  created_at: string;
}

export interface WorkspaceRevisionDetail extends WorkspaceRevisionSummary {
  payload: WorkspacePayloadV1;
}

export interface WorkspaceRebindRequest {
  expected_revision: number;
  context_generation: number;
  name?: string | null;
}

export interface WorkspaceRebindPreview {
  source_workspace_id: string;
  source_revision: number;
  source_hash: string;
  source_binding: WorkspaceBinding;
  target_binding: WorkspaceBinding;
  target_context_generation: number;
  status: "ready" | "blocked" | "empty" | "same_binding";
  validation?: QueryDocumentValidateResponse | null;
  limitations: string[];
}

export interface WorkspaceRebindResult {
  workspace: WorkspaceDetail;
  preview: WorkspaceRebindPreview;
}

export interface SnippetPlaceholder {
  name: string;
  order: number;
  default: string;
  choices: string[];
}

export interface SnippetPayload {
  payload_version: 1;
  source: string;
  placeholders: SnippetPlaceholder[];
  selected_text_placeholder?: string | null;
  final_cursor_marker: string;
}

export interface SnippetCreate {
  name: string;
  description: string;
  payload: SnippetPayload;
}

export interface SnippetSummary {
  id: string;
  name: string;
  description: string;
  revision: number;
  created_at: string;
  updated_at: string;
}

export interface SnippetDetail extends SnippetSummary {
  payload: SnippetPayload;
}

export interface SnippetExport {
  format_version: 1;
  exported_at: string;
  snippets: SnippetCreate[];
}

export interface SnippetImportResult {
  created: SnippetSummary[];
  skipped_names: string[];
}

// ------------------------------------------------------------------ sp parser

export interface SpSourceResponse {
  schema: string;
  name: string;
  definition: string;
}

export interface SpParam {
  name: string;
  data_type: string;
  default?: string | null;
  is_output: boolean;
}

export interface SpFlowNode {
  id: string;
  type: string;
  label: string;
  detail: string;
  tables: string[];
}

export interface SpFlowEdge {
  id: string;
  source: string;
  target: string;
  label?: string | null;
}

export interface SpFlowResponse {
  name: string;
  params: SpParam[];
  nodes: SpFlowNode[];
  edges: SpFlowEdge[];
}

// ----------------------------------------------------------- schema explorer

export interface ExplorerCapabilities {
  provider: string;
  engine_version: string;
  metadata_read: boolean;
  view_definition: boolean;
  performance_metadata: boolean;
  sensitivity_classification: boolean;
  profiling: boolean;
  sample_values: boolean;
  partitions: boolean;
  dependencies: boolean;
  missing_index_hints: boolean;
  usage_statistics: boolean;
  cross_database: boolean;
  unsupported: string[];
}

export interface ExplorerPermissions {
  metadata_read: boolean;
  select?: boolean;
  profiling: boolean;
  sample_values: boolean;
  performance: boolean;
  export: boolean;
  annotate: boolean;
  share: boolean;
}

export interface ExplorerCacheInfo {
  snapshot_id?: string | null;
  created_at?: string | null;
  age_seconds?: number | null;
  fresh: boolean;
  stale: boolean;
  item_count: number;
}

export interface ExplorerContext {
  provider: string;
  server: string;
  database: string;
  databases: string[];
  indexed_databases: string[];
  schemas: string[];
  capabilities: ExplorerCapabilities;
  permissions: ExplorerPermissions;
  cache: ExplorerCacheInfo;
  warnings: string[];
  limits: Record<string, number>;
}

export interface ExplorerJob {
  id: string;
  kind: "refresh" | "profile";
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  progress: number;
  message: string;
  created_at: string;
  updated_at: string;
  result?: Record<string, unknown> | null;
  error?: { code: string; message: string; retryable: boolean } | null;
}

export interface ExplorerSearchResult {
  id: string;
  kind: string;
  name: string;
  qualified_name: string;
  database: string;
  schema: string;
  parent_id?: string | null;
  parent_name?: string | null;
  data_type?: string | null;
  description?: string | null;
  score: number;
  highlights: string[];
  flags: string[];
}

export interface ExplorerSearchResponse {
  items: ExplorerSearchResult[];
  total: number;
  next_cursor?: string | null;
  partial: boolean;
  warnings: string[];
  cache: ExplorerCacheInfo;
  permissions: ExplorerPermissions;
}

export interface ExplorerColumn {
  id: string;
  object_id: string;
  name: string;
  ordinal: number;
  data_type: string;
  max_length?: number | null;
  precision?: number | null;
  scale?: number | null;
  nullable: boolean;
  default?: string | null;
  identity: boolean;
  computed: boolean;
  computed_definition?: string | null;
  primary_key: boolean;
  foreign_key: boolean;
  unique: boolean;
  sensitive: boolean;
  sensitivity_label?: string | null;
  description?: string | null;
  constraint_names: string[];
  index_names: string[];
}

export interface ExplorerConstraint {
  id: string;
  name: string;
  kind: string;
  columns: string[];
  definition?: string | null;
  trusted?: boolean | null;
  disabled?: boolean | null;
}

export interface ExplorerIndex {
  id: string;
  name: string;
  type: string;
  unique: boolean;
  primary_key: boolean;
  columns: string[];
  included_columns: string[];
  filter_definition?: string | null;
  disabled: boolean;
  usage?: Record<string, unknown> | null;
}

export interface ExplorerRelationship {
  id: string;
  name: string;
  source_id: string;
  target_id: string;
  source_name: string;
  target_name: string;
  column_mappings: Array<{
    source_column: string;
    target_column: string;
    source_column_id?: string;
    target_column_id?: string;
  }>;
  cardinality: string;
  delete_action: string;
  update_action: string;
  derived: boolean;
  evidence: string;
}

export interface ExplorerDependency {
  id: string;
  source_id: string;
  target_id?: string | null;
  source_name: string;
  target_name: string;
  kind: string;
  ambiguous: boolean;
}

export interface ExplorerWarning {
  code: string;
  severity: string;
  message: string;
  evidence?: string;
  [key: string]: unknown;
}

export interface ExplorerObjectDetail {
  id: string;
  native_id: number;
  kind: string;
  database: string;
  schema: string;
  name: string;
  qualified_name: string;
  description?: string | null;
  created_at?: string | null;
  modified_at?: string | null;
  row_count?: number | null;
  data_size_bytes?: number | null;
  index_size_bytes?: number | null;
  partition_count?: number | null;
  columns: ExplorerColumn[];
  constraints: ExplorerConstraint[];
  indexes: ExplorerIndex[];
  relationships: ExplorerRelationship[];
  dependencies: ExplorerDependency[];
  triggers: Array<Record<string, unknown>>;
  warnings: ExplorerWarning[];
  raw_metadata: Record<string, unknown>;
  capabilities: ExplorerCapabilities;
  permissions: ExplorerPermissions;
  snapshot_id: string;
}

export interface ExplorerGraphNode {
  id: string;
  kind: string;
  database: string;
  schema: string;
  name: string;
  qualified_name: string;
  columns: ExplorerColumn[];
  column_count: number;
  row_count?: number | null;
  warning_count: number;
  depth: number;
  cluster_count?: number | null;
}

export interface ExplorerGraphEdge {
  id: string;
  kind: string;
  source: string;
  target: string;
  label: string;
  column_mappings: ExplorerRelationship["column_mappings"];
  cardinality: string;
  depth: number;
  derived: boolean;
  evidence: string;
  delete_action?: string | null;
  update_action?: string | null;
}

export interface ExplorerGraph {
  root_id: string;
  nodes: ExplorerGraphNode[];
  edges: ExplorerGraphEdge[];
  snapshot_id: string;
  depth: number;
  partial: boolean;
  next_cursor?: string | null;
  warnings: string[];
  cache: ExplorerCacheInfo;
  permissions: ExplorerPermissions;
}

export interface ExplorerLayout {
  id: string;
  name: string;
  database_scope: string;
  root_id?: string | null;
  state: Record<string, unknown>;
  version: number;
  created_at: string;
  updated_at: string;
  share_token?: string | null;
}

export interface ExplorerArtifact {
  id: string;
  database_scope: string;
  kind: "favourite" | "saved_search" | "note" | "tag" | "recent_search";
  target_id?: string | null;
  name?: string | null;
  value: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

// -------------------------------------------------------------- SP Viewer v2

export type SpViewerEvidence =
  | "database_verified"
  | "statically_resolved"
  | "unresolved";
export type SpViewerStatus = "verified" | "partial" | "failed";
export type SpViewerColumnKind =
  | "direct"
  | "derived"
  | "aggregate"
  | "constant"
  | "variable"
  | "unknown";

export interface SourceSpan {
  start_line: number;
  start_column: number;
  end_line: number;
  end_column: number;
  start_offset: number;
  length: number;
}

export interface SpViewerDiagnostic {
  code: string;
  severity: "info" | "warning" | "error";
  scope: string;
  message: string;
  remediation: string;
  span?: SourceSpan | null;
}

export interface SpViewerSourceColumn {
  database?: string | null;
  schema?: string | null;
  table: string;
  alias?: string | null;
  column: string;
  raw: string;
  evidence: SpViewerEvidence;
}

export interface SpViewerOutputColumn {
  id: string;
  ordinal: number;
  output_name: string;
  data_type?: string | null;
  is_nullable?: boolean | null;
  expression: string;
  kind: SpViewerColumnKind;
  evidence: SpViewerEvidence;
  source_columns: SpViewerSourceColumn[];
  source_tables: string[];
  formula_summary: string;
  unresolved_tokens: string[];
  via_intermediates?: string[];
  span?: SourceSpan | null;
}

export interface SpViewerTableRef {
  id: string;
  database?: string | null;
  schema?: string | null;
  table: string;
  alias: string;
  kind: "table" | "view" | "cte" | "derived" | "temp" | "table_var" | "function" | "unknown";
  evidence: SpViewerEvidence;
  source_scope_id?: string | null;
  span?: SourceSpan | null;
}

export interface SpViewerJoin {
  id: string;
  scope_id: string;
  join_type: string;
  left_source: string;
  right_source: string;
  right_alias?: string | null;
  condition: string;
  predicate_columns: SpViewerSourceColumn[];
  evidence: SpViewerEvidence;
  owner_procedure?: string;
  statement_kind?: string;
  path?: string;
  unresolved_tokens?: string[];
  span?: SourceSpan | null;
}

export interface SpViewerResultSet {
  id: string;
  ordinal: number;
  title: string;
  path: string;
  statement: string;
  output_columns: SpViewerOutputColumn[];
  table_refs: SpViewerTableRef[];
  joins: SpViewerJoin[];
  filters: string[];
  group_by: string[];
  having: string[];
  order_by: string[];
  evidence: SpViewerEvidence;
  diagnostics: SpViewerDiagnostic[];
  span?: SourceSpan | null;
}

export interface SpViewerCoverage {
  result_sets: number;
  output_columns: number;
  joins: number;
  verified_result_sets: number;
  resolved_result_sets: number;
  unresolved_result_sets: number;
  verified_columns: number;
  resolved_columns: number;
  unresolved_columns: number;
  verified_joins: number;
  resolved_joins: number;
  unresolved_joins: number;
}

export interface SpViewerAnalysis {
  analyzer_version: string;
  analyzed_at: string;
  elapsed_ms: number;
  status: SpViewerStatus;
  safety: string;
  object: {
    database: string;
    schema: string;
    name: string;
    kind: "procedure" | "view";
    object_id: number;
    modified_at?: string | null;
    definition_hash: string;
    source_mode: "live" | "draft";
    server_major_version?: number | null;
  };
  result_sets: SpViewerResultSet[];
  joins?: SpViewerJoin[];
  diagnostics: SpViewerDiagnostic[];
  coverage: SpViewerCoverage;
  cache: { hit: boolean; key: string; ttl_seconds: number };
}

export interface SpViewerAnalyzeRequest {
  session_id: string;
  object_kind: "procedure" | "view";
  object_name: string;
  source_mode?: "live" | "draft";
  source?: string;
  force_refresh?: boolean;
}

export type DiagramObjectKind = "procedure" | "view";

export interface FlowStepPreviewRequest {
  session_id: string;
  object_kind: DiagramObjectKind;
  object_name: string;
  node_type: string;
  label: string;
  detail: string;
  tables: string[];
  limit?: number;
}

export interface FlowStepPreviewResponse {
  success: boolean;
  previewable: boolean;
  message: string;
  columns: string[];
  rows: unknown[][];
  row_count: number;
  elapsed_ms: number;
  sql: string;
  warnings: string[];
}

// ----------------------------------------------------------- productivity UX

export interface QueryTemplate {
  id: string;
  name: string;
  canvas: CanvasState;
  sql: string;
  created_at: string;
  updated_at: string;
}

export interface QueryHistoryItem {
  id: string;
  sql: string;
  database?: string | null;
  row_count: number;
  elapsed_ms: number;
  warnings: string[];
  ran_at: string;
}

export interface ParameterPreset {
  id: string;
  object_name: string;
  name: string;
  values: Record<string, string | string[] | null>;
  created_at: string;
}

// ------------------------------------------------------------- sp execute

export interface SpExecuteRequest {
  session_id: string;
  name: string;
  params: Record<string, string | string[] | number | boolean | null>;
}

export interface SpExecuteResponse {
  truncated?: boolean;
  success: boolean;
  message: string;
  columns: string[];
  rows: unknown[][];
  rowcount: number;
  messages: string[];
}

// ---------------------------------------------------------- app center / runtime

export type HealthStatus =
  | "healthy"
  | "degraded"
  | "recovering"
  | "unavailable"
  | "unknown";

export interface ObservabilityPreferences {
  enabled: boolean;
  notice_version: number;
  notice_acknowledged: boolean;
  idle_threshold_seconds: number;
  raw_retention_days: number;
  aggregate_retention_days: number;
  local_only: boolean;
  user?: UserIdentity;
}

export type ActivityEventType =
  | "app_session_started"
  | "app_session_heartbeat"
  | "app_session_ended"
  | "feature_opened"
  | "query_validated"
  | "query_completed"
  | "query_cancelled"
  | "saved_query_reused"
  | "sp_diagram_completed"
  | "sp_viewer_completed"
  | "schema_impact_completed"
  | "tables_bulk_added"
  | "mutation_previewed"
  | "mutation_completed"
  | "mutation_denied"
  | "schema_export_completed"
  | "background_task_completed"
  | "runtime_component_restarted";

export interface ActivityEventInput {
  kind: "activity";
  event_type: ActivityEventType;
  client_session_id: string;
  workspace:
    | "app"
    | "connection"
    | "query_builder"
    | "sp_diagram"
    | "sp_viewer"
    | "sp_profiler"
    | "sp_builder"
    | "schema_explorer"
    | "insights"
    | "ai_assistant"
    | "feature_settings";
  outcome?: "observed" | "success" | "failure" | "cancelled" | "denied";
  object_name?: string;
  correlation_id?: string;
  workflow_key?: string;
  duration_ms?: number;
  count?: number;
  active_seconds?: number;
  idle_seconds?: number;
  recovered?: boolean;
  surface?: "web" | "desktop";
  app_version?: string;
  occurred_at?: string;
  detail?: Record<string, string | number | boolean | null>;
}

export type PerformanceMetric =
  | "api_latency_ms"
  | "api_server_ms"
  | "query_duration_ms"
  | "first_paint_ms"
  | "startup_window_ms"
  | "startup_interactive_ms"
  | "workspace_load_ms"
  | "canvas_layout_ms"
  | "long_task_ms"
  | "heap_bytes"
  | "working_set_bytes"
  | "cpu_percent"
  | "component_health";

export interface PerformanceEventInput {
  kind: "performance";
  metric: PerformanceMetric;
  client_session_id: string;
  component:
    | "frontend"
    | "backend"
    | "parser"
    | "sqlite"
    | "sql_server"
    | "desktop_host";
  value: number;
  unit: "ms" | "bytes" | "percent" | "ratio" | "count";
  outcome?: "observed" | "success" | "failure" | "cancelled" | "denied";
  route_template?: string;
  response_size_bucket?: "empty" | "small" | "medium" | "large" | "unknown";
  correlation_id?: string;
  occurred_at?: string;
}

export type ObservabilityEventInput =
  | ActivityEventInput
  | PerformanceEventInput;

export interface ActivityItem {
  id: string;
  event_type: ActivityEventType;
  workspace: string;
  outcome: string;
  server_name: string;
  database_name: string;
  object_name: string;
  correlation_id: string;
  duration_ms: number | null;
  count_value: number;
  estimated_saved_seconds: number;
  detail: Record<string, string | number | boolean | null>;
  occurred_at: string;
}

export interface ProductivityDaily {
  day: string;
  active_seconds: number;
  idle_seconds: number;
  session_count: number;
  workflow_count: number;
  success_count: number;
  failure_count: number;
  cancelled_count: number;
  estimated_saved_seconds: number;
}

export interface ProductivitySummary {
  from: string;
  to: string;
  totals: {
    active_seconds: number;
    idle_seconds: number;
    workflows: number;
    successes: number;
    failures: number;
    cancelled: number;
    estimated_saved_seconds: number;
    sessions: number;
    crashes: number;
    crash_free_rate: number | null;
  };
  daily: ProductivityDaily[];
  features: Array<{ workspace: string; count: number }>;
  baselines: Record<string, number>;
  default_baselines?: Record<string, number>;
  baseline_version?: number;
}

export interface PerformanceSummary {
  from: string;
  to: string;
  metrics: Array<{
    metric: PerformanceMetric;
    component: string;
    unit: string;
    samples: number;
    average: number;
    minimum: number;
    maximum: number;
  }>;
}

export interface HealthComponent {
  key: string;
  label: string;
  status: HealthStatus;
  message: string;
  latency_ms?: number;
}

export interface HealthDetails {
  status: HealthStatus;
  checked_at: string;
  surface: "web" | "desktop";
  app_version: string;
  compatibility?: {
    api_contract_version: string;
    parser_contract_version: string;
    release_set_required: boolean;
  };
  components: HealthComponent[];
  system: Record<string, string | number>;
  reliability: {
    score: number | null;
    period_days: number;
    crash_free_rate?: number | null;
    healthy_component_rate?: number;
    responsive_sample_rate?: number | null;
    recovery_success_rate?: number | null;
    incidents?: RuntimeIncident[];
  };
  reliability_comparison?: {
    score: number | null;
    period_days: number;
    crash_free_rate?: number | null;
    healthy_component_rate?: number | null;
    responsive_sample_rate?: number | null;
    recovery_success_rate?: number | null;
  };
}

export interface RuntimeIncident {
  component: string;
  incident_type: string;
  outcome: string;
  reason: string;
  app_version: string;
  recovery_attempted: boolean;
  recovery_succeeded: boolean;
  duration_ms: number | null;
  correlation_id: string;
  occurred_at: string;
}

export type BackgroundTaskStatus =
  | "queued"
  | "running"
  | "cancelling"
  | "completed"
  | "failed"
  | "cancelled"
  | "interrupted";

export interface BackgroundTask {
  id: string;
  database_name: string;
  kind: string;
  status: BackgroundTaskStatus;
  progress: number;
  stage: string;
  retryable: boolean;
  cancel_requested: boolean;
  correlation_id: string;
  error_code: string;
  elapsed_seconds: number;
  estimated_remaining_seconds: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string;
}

export interface AsyncQueryRun {
  id: string;
  status: "queued" | "running" | "cancelling" | "completed" | "failed" | "cancelled";
  columns: string[];
  row_count: number;
  page_count: number;
  truncated: boolean;
  truncation_reason: "row_limit" | "result_size" | "cell_limit" | null;
  elapsed_ms: number;
  error_code: string;
  message: string;
  created_at: string;
  updated_at: string;
  expires_at: string;
}

export interface AsyncQueryPage {
  run_id: string;
  cursor: number;
  next_cursor: number | null;
  columns: string[];
  rows: unknown[][];
}

export interface ResultColumnDescriptor {
  id: string;
  ordinal: number;
  name: string | null;
  sql_type: string | null;
  nullable: boolean | null;
  metadata_status: "database_verified" | "runtime_observed" | "unresolved";
  sensitivity: "unavailable";
  value_encoding: "json_scalar" | "hex_string";
}

export interface ResultCoverage {
  status: "pending" | "complete" | "truncated" | "failed" | "cancelled";
  evidence_status: "observed_exact" | "unresolved";
  fetched_rows: number;
  total_rows: number | null;
  total_known: boolean;
  truncation_reason: "row_limit" | "result_size" | "cell_limit" | null;
  limitations: string[];
}

export interface ResultDescriptor {
  run_id: string;
  workspace_id: string | null;
  workspace_revision: number | null;
  source_hash: string;
  binding: WorkspaceBinding;
  context_generation: number;
  columns: ResultColumnDescriptor[];
  coverage: ResultCoverage;
  elapsed_ms: number;
  created_at: string;
  expires_at: string;
  stale_reason: string | null;
}

export interface ResultExportJob {
  id: string;
  run_id: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  format: "csv" | "json";
  progress: number;
  row_count: number;
  bytes_written: number;
  message: string;
  error_code: string;
  created_at: string;
  completed_at: string | null;
  expires_at: string;
  download_available: boolean;
}
