import type {
  CanvasState,
  CatalogueContext,
  CatalogueProcedurePage,
  CatalogueTableDetails,
  CatalogueTablePage,
  ConnectResult,
  DatabaseListResult,
  DatabaseSwitchResult,
  ConnectionParams,
  ConnectionProfile,
  ConnectionTestResult,
  DataMutationCapabilities,
  DataMutationPreviewResponse,
  DataMutationRequest,
  DataMutationResult,
  DataMutationRowsRequest,
  DataMutationRowsResponse,
  FeaturePreferencesResponse,
  FlowStepPreviewRequest,
  FlowStepPreviewResponse,
  GenerateSqlResponse,
  QueryDocumentEditOperation,
  QueryDocumentEditResponse,
  QueryFormatRequest,
  QueryFormatResponse,
  QueryDocumentResponse,
  QueryDocumentValidateResponse,
  AccuracyPreflightRequest,
  AccuracyPreflightResponse,
  AccuracyConfirmationRequest,
  AccuracyConfirmationResponse,
  AccuracyRun,
  AccuracyRunCreate,
  PerformanceCapabilityReport,
  PerformanceActualPlanPreflightResponse,
  PerformanceActualPlanResponse,
  PerformanceQueryStoreMatchResponse,
  PerformanceComparisonRequest,
  PerformanceComparisonResponse,
  PerformanceEstimatedPlanRequest,
  PerformanceEstimatedPlanResponse,
  PerformanceHistoryDetail,
  PerformanceHistoryPage,
  PerformancePreflightRequest,
  PerformancePreflightResponse,
  QueryHistoryDetailV2,
  QueryHistoryDiffResponse,
  QueryHistoryPageV2,
  QueryHistoryStatus,
  QueryParameterDiscoveryResponse,
  QueryParameterRunRequest,
  QueryParameterValidateRequest,
  QueryParameterValidationResponse,
  ParameterProfileCompatibility,
  ParameterProfileCreate,
  ParameterProfileDetail,
  ParameterProfileSummary,
  ReadConsistency,
  RunQueryResponse,
  SavedQuery,
  SavedQueryRevision,
  SavedQueryRevisionSummary,
  SavedQuerySummary,
  WorkspaceDetail,
  WorkspacePayloadV1,
  WorkspaceRevisionDetail,
  WorkspaceRevisionSummary,
  WorkspaceSummary,
  WorkspaceRebindPreview,
  WorkspaceRebindRequest,
  WorkspaceRebindResult,
  SnippetCreate,
  SnippetDetail,
  SnippetExport,
  SnippetImportResult,
  SnippetSummary,
  SchemaResponse,
  ExplorerArtifact,
  ExplorerContext,
  ExplorerGraph,
  ExplorerJob,
  ExplorerLayout,
  ExplorerObjectDetail,
  ExplorerSearchResponse,
  SpExecuteRequest,
  SpExecuteResponse,
  SpFlowResponse,
  SpSourceResponse,
  SpViewerAnalysis,
  SpViewerAnalyzeRequest,
  ActivityItem,
  AsyncQueryPage,
  AsyncQueryRun,
  ResultDescriptor,
  ResultExportJob,
  BackgroundTask,
  HealthDetails,
  ObservabilityEventInput,
  ObservabilityPreferences,
  PerformanceSummary,
  ProductivitySummary,
  AiContextPreview,
  AiCatalogStatus,
  AiContextSelection,
  AiConversation,
  AiMessage,
  AiModel,
  AiProviderKind,
  AiProviderProfile,
  AiUserPreferences,
  AiReadRunRequest,
  AiRunRequest,
  AiStreamEvent,
  AiTaskKind,
  AiUsageSummary,
  AutomationDefinition,
  AutomationDefinitionCreate,
  AutomationPreflight,
  AutomationRun,
  AutomationRuntimeCapabilities,
  TeamArtifactForkResult,
  TeamAuditEvent,
  TeamComment,
  TeamFolder,
  TeamInvite,
  TeamInviteIssued,
  TeamLibraryCapability,
  TeamLibraryTeam,
  TeamQueryArtifact,
  VisualSqlEditResponse,
  VisualSqlV3Response,
  ProfileOperation,
  ProfilerCapabilityReport,
  ProfilerCursorPage,
  ProfilerFinding,
  ProfilerPlan,
  ProfilerPreflightRequest,
  ProfilerPreflightResult,
  ProfilerRun,
  ProfilerRunComparison,
  ProfilerRoleAssignment,
  ProfilerSettings,
  RegressionPreflight,
  RegressionRun,
  RegressionRunDetail,
  RegressionSuiteCreate,
  RegressionSuiteDetail,
  RegressionSuiteSummary,
} from "./types";

const BASE = (
  typeof window !== "undefined" ? window.vsbDesktop?.apiBaseUrl : undefined
)?.replace(/\/$/, "")
  || process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "")
  || "http://localhost:8000";
export const API_CONTRACT_VERSION = "roadmap-api-v1";

export class ApiError extends Error {
  status: number;
  code?: string;
  correlationId?: string;
  retryable?: boolean;
  remediation?: string;
  details?: Record<string, unknown>;
  constructor(status: number, message: string, options?: { code?: string; correlationId?: string; retryable?: boolean; remediation?: string; details?: Record<string, unknown> }) {
    super(message);
    this.status = status;
    this.code = options?.code;
    this.correlationId = options?.correlationId;
    this.retryable = options?.retryable;
    this.remediation = options?.remediation;
    this.details = options?.details;
  }
}

export interface ApiMetric {
  routeTemplate: string;
  durationMs: number;
  status: number;
  success: boolean;
  correlationId?: string;
  responseSizeBucket: "empty" | "small" | "medium" | "large" | "unknown";
}

let apiMetricSink: ((metric: ApiMetric) => void) | null = null;

export function setApiMetricSink(sink: ((metric: ApiMetric) => void) | null) {
  apiMetricSink = sink;
}

function routeFamily(path: string): string {
  const pathname = path.split("?")[0];
  const families = [
    "/api/ai", "/api/schema-explorer", "/api/data-mutations", "/api/observability",
    "/api/productivity", "/api/performance",
    "/api/query-runs", "/api/queries/saved", "/api/query-parameters",
    "/api/query-accuracy", "/api/query-performance", "/api/query-history",
    "/api/automations", "/api/team-library", "/api/visual-sql/v3",
    "/api/sp-regression", "/api/platform", "/api/query", "/api/results",
    "/api/workspaces", "/api/tasks",
    "/api/features", "/api/health", "/api/sp-viewer", "/api/sp-profiler", "/api/sp", "/api/view",
    "/api/catalogue", "/api/connections", "/api/connect", "/api/disconnect",
    "/api/test-connection", "/api/session", "/api/databases", "/api/schema",
    "/api/generate-sql", "/api/run-query", "/api/diagnostics", "/api/flow",
  ];
  return families.find((family) => pathname.startsWith(family)) ?? "/api/other";
}

function responseSizeBucket(value: string | null): ApiMetric["responseSizeBucket"] {
  if (value === null) return "unknown";
  const size = Number(value);
  if (!Number.isFinite(size)) return "unknown";
  if (size <= 0) return "empty";
  if (size < 10_000) return "small";
  if (size < 250_000) return "medium";
  return "large";
}

function reportApiMetric(path: string, started: number, status: number, correlationId?: string, contentLength: string | null = null) {
  const template = routeFamily(path);
  if (!apiMetricSink || template === "/api/observability") return;
  try {
    apiMetricSink({
      routeTemplate: template,
      durationMs: Math.max(0, performance.now() - started),
      status,
      success: status >= 200 && status < 400,
      correlationId,
      responseSizeBucket: status === 0 ? "unknown" : responseSizeBucket(contentLength),
    });
  } catch {
    // Observability is always best effort.
  }
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal
): Promise<T> {
  const started = typeof performance !== "undefined" ? performance.now() : Date.now();
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      headers: {
        "X-VSB-Contract-Version": API_CONTRACT_VERSION,
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    reportApiMetric(path, started, 0);
    throw new ApiError(0, "Cannot reach the backend server. Is it running?");
  }
  reportApiMetric(
    path,
    started,
    res.status,
    res.headers.get("X-Correlation-ID") ?? undefined,
    res.headers.get("Content-Length")
  );
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const responseData = data as
      | { detail?: { message?: string } | string; message?: string; code?: string; correlation_id?: string; retryable?: boolean; remediation?: string; details?: Record<string, unknown> }
      | null;
    const detail =
      (responseData &&
        ((typeof responseData.detail === "object"
          ? responseData.detail?.message
          : responseData.detail) ||
          responseData.message)) ||
      text ||
      `Request failed with status ${res.status}`;
    throw new ApiError(res.status, typeof detail === "string" ? detail : JSON.stringify(detail), {
      code: responseData?.code,
      correlationId: responseData?.correlation_id,
      retryable: responseData?.retryable,
      remediation: responseData?.remediation,
      details: responseData?.details,
    });
  }
  if (text && data === null) {
    throw new ApiError(
      res.status,
      `Backend returned a non-JSON response: ${text.slice(0, 160)}`
    );
  }
  return data as T;
}

async function requestWithSession<T>(
  method: string,
  path: string,
  sessionId: string,
  body?: unknown,
  signal?: AbortSignal,
  extraHeaders: Record<string, string> = {}
): Promise<T> {
  const started = typeof performance !== "undefined" ? performance.now() : Date.now();
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      headers: {
        "X-Database-Session": sessionId,
        "X-VSB-Contract-Version": API_CONTRACT_VERSION,
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...extraHeaders,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    reportApiMetric(path, started, 0);
    throw new ApiError(0, "Cannot reach the backend server. Is it running?");
  }
  reportApiMetric(path, started, res.status, res.headers.get("X-Correlation-ID") ?? undefined, res.headers.get("Content-Length"));
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try { data = JSON.parse(text); } catch { data = null; }
  }
  if (!res.ok) {
    const payload = data as { detail?: string | { message?: string; code?: string; retryable?: boolean }; message?: string; code?: string; correlation_id?: string; retryable?: boolean; remediation?: string; details?: Record<string, unknown> } | null;
    const detail = typeof payload?.detail === "object" ? payload.detail.message : payload?.detail;
    throw new ApiError(res.status, payload?.message || detail || text || `Request failed with status ${res.status}`, {
      code: payload?.code || (typeof payload?.detail === "object" ? payload.detail.code : undefined),
      correlationId: payload?.correlation_id,
      retryable: payload?.retryable || (typeof payload?.detail === "object" ? payload.detail.retryable : undefined),
      remediation: payload?.remediation,
      details: payload?.details,
    });
  }
  return data as T;
}

export async function streamProfilerEvents(
  sessionId: string,
  runId: string,
  lastEventId: number,
  onEvent: (event: { id: number; type: string; data: Record<string, unknown> }) => void,
  signal: AbortSignal
): Promise<void> {
  const response = await fetch(
    `${BASE}/api/sp-profiler/runs/${encodeURIComponent(runId)}/events`,
    {
      headers: {
        "X-Database-Session": sessionId,
        ...(lastEventId > 0 ? { "Last-Event-ID": String(lastEventId) } : {}),
      },
      cache: "no-store",
      signal,
    }
  );
  if (!response.ok || !response.body) {
    throw new ApiError(response.status, "Profiler progress stream could not be opened.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (!signal.aborted) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const values: Record<string, string[]> = {};
      for (const line of frame.split("\n")) {
        if (!line || line.startsWith(":")) continue;
        const colon = line.indexOf(":");
        const key = colon >= 0 ? line.slice(0, colon) : line;
        const content = colon >= 0 ? line.slice(colon + 1).replace(/^ /, "") : "";
        (values[key] ??= []).push(content);
      }
      if (values.data?.length) {
        let data: Record<string, unknown> = {};
        try {
          data = JSON.parse(values.data.join("\n")) as Record<string, unknown>;
        } catch {
          data = { message: values.data.join("\n") };
        }
        onEvent({
          id: Number(values.id?.[0] || 0),
          type: values.event?.[0] || "message",
          data,
        });
      }
      boundary = buffer.indexOf("\n\n");
    }
    if (done) return;
  }
}

export async function downloadProfilerExport(
  sessionId: string,
  runId: string,
  format: "csv" | "json" | "xlsx" | "pdf"
): Promise<void> {
  const response = await fetch(
    `${BASE}/api/sp-profiler/runs/${encodeURIComponent(runId)}/export?format=${format}`,
    {
      headers: { "X-Database-Session": sessionId },
      cache: "no-store",
    }
  );
  if (!response.ok) {
    const text = await response.text();
    throw new ApiError(response.status, text || "Profiler export failed.");
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `profile-${runId.slice(0, 8)}.${format}`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export async function downloadRegressionExport(
  sessionId: string,
  runId: string,
  format: "json" | "junit" | "html" | "csv"
): Promise<void> {
  const response = await fetch(
    `${BASE}/api/sp-regression/runs/${encodeURIComponent(runId)}/export?format=${format}`,
    {
      headers: { "X-Database-Session": sessionId },
      cache: "no-store",
    }
  );
  if (!response.ok) {
    const text = await response.text();
    throw new ApiError(response.status, text || "Regression export failed.");
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `sp-regression-${runId.slice(0, 8)}.${format === "junit" ? "xml" : format}`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export async function downloadTeamQueryBundle(
  sessionId: string,
  teamId: string,
  artifactId: string,
  revision: number
): Promise<void> {
  const response = await fetch(
    `${BASE}/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts/${encodeURIComponent(artifactId)}/bundle/${revision}`,
    {
      headers: {
        "X-Database-Session": sessionId,
        "X-VSB-Contract-Version": API_CONTRACT_VERSION,
      },
      cache: "no-store",
    }
  );
  if (!response.ok) {
    const text = await response.text();
    throw new ApiError(response.status, text || "Team bundle export failed.");
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `team-query-${artifactId.slice(0, 8)}.vsbq`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export async function downloadResultExport(
  sessionId: string,
  exportId: string,
  runId: string,
  format: "csv" | "json"
): Promise<void> {
  const response = await fetch(
    `${BASE}/api/results/exports/${encodeURIComponent(exportId)}/download`,
    {
      headers: {
        "X-Database-Session": sessionId,
        "X-VSB-Contract-Version": API_CONTRACT_VERSION,
      },
      cache: "no-store",
    }
  );
  if (!response.ok) {
    const text = await response.text();
    throw new ApiError(
      response.status, text || "Full result export download failed."
    );
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `full-result-${runId.slice(0, 8)}.${format}`;
  anchor.click();
  URL.revokeObjectURL(url);
}

async function streamAiEndpoint(
  path: string,
  sessionId: string,
  body: AiRunRequest | AiReadRunRequest,
  onEvent: (event: AiStreamEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const started = typeof performance !== "undefined" ? performance.now() : Date.now();
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Database-Session": sessionId,
      },
      body: JSON.stringify(body),
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    reportApiMetric(path, started, 0);
    throw new ApiError(0, "Cannot reach the backend server. Is it running?");
  }
  reportApiMetric(
    path,
    started,
    response.status,
    response.headers.get("X-Correlation-ID") ?? undefined,
    response.headers.get("Content-Length")
  );
  if (!response.ok) {
    const text = await response.text();
    let payload: { detail?: string | { message?: string }; message?: string } | null = null;
    try { payload = JSON.parse(text); } catch { payload = null; }
    const detail = typeof payload?.detail === "object"
      ? payload.detail.message
      : payload?.detail || payload?.message || text;
    throw new ApiError(response.status, detail || "AI request failed.");
  }
  if (!response.body) throw new ApiError(502, "The AI stream was not available.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    let boundary = buffer.search(/\r?\n\r?\n/);
    while (boundary >= 0) {
      const match = buffer.slice(boundary).match(/^\r?\n\r?\n/);
      const separatorLength = match?.[0].length ?? 2;
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + separatorLength);
      const data = block.split(/\r?\n/)
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trimStart())
        .join("\n");
      if (data) onEvent(JSON.parse(data) as AiStreamEvent);
      boundary = buffer.search(/\r?\n\r?\n/);
    }
    if (done) break;
  }
}

export function streamAiRun(
  sessionId: string,
  body: AiRunRequest,
  onEvent: (event: AiStreamEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  return streamAiEndpoint("/api/ai/runs", sessionId, body, onEvent, signal);
}

export function streamAiReadRun(
  sessionId: string,
  body: AiReadRunRequest,
  onEvent: (event: AiStreamEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  return streamAiEndpoint("/api/ai/read-runs", sessionId, body, onEvent, signal);
}

export function getExplorerWorkspaceId(): string {
  if (typeof window === "undefined") return "server-workspace";
  const key = "vsb-schema-explorer-workspace";
  try {
    const existing = window.localStorage.getItem(key);
    if (existing) return existing;
    const id = `workspace-${crypto.randomUUID()}`;
    window.localStorage.setItem(key, id);
    return id;
  } catch {
    return "browser-storage-unavailable";
  }
}

async function explorerRequest<T>(
  method: string,
  path: string,
  sessionId: string,
  workspaceId: string,
  body?: unknown,
  signal?: AbortSignal
): Promise<T> {
  const started = typeof performance !== "undefined" ? performance.now() : Date.now();
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      headers: {
        "X-Database-Session": sessionId,
        "X-Workspace-ID": workspaceId,
        "X-VSB-Contract-Version": API_CONTRACT_VERSION,
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    reportApiMetric(path, started, 0);
    throw new ApiError(0, "Cannot reach the backend server. Is it running?");
  }
  reportApiMetric(path, started, res.status, res.headers.get("X-Correlation-ID") ?? undefined, res.headers.get("Content-Length"));
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try { data = JSON.parse(text); } catch { data = null; }
  }
  if (!res.ok) {
    const payload = data as { code?: string; message?: string; detail?: string; correlation_id?: string; retryable?: boolean } | null;
    throw new ApiError(res.status, payload?.message || payload?.detail || text || `Request failed with status ${res.status}`, {
      code: payload?.code,
      correlationId: payload?.correlation_id,
      retryable: payload?.retryable,
    });
  }
  return data as T;
}

async function explorerDownload(
  path: string,
  sessionId: string,
  workspaceId: string
): Promise<{ blob: Blob; filename: string }> {
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "X-Database-Session": sessionId, "X-Workspace-ID": workspaceId },
  });
  if (!res.ok) {
    const text = await res.text();
    let message = text;
    try { message = (JSON.parse(text) as { message?: string }).message || text; } catch {}
    throw new ApiError(res.status, message || "Export failed.");
  }
  const disposition = res.headers.get("Content-Disposition") || "";
  const filename = /filename="?([^";]+)"?/i.exec(disposition)?.[1] || "schema-export";
  return { blob: await res.blob(), filename };
}

// ----------------------------------------------------------------- connection

export const api = {
  platformHandshake: (sessionId?: string) =>
    sessionId
      ? requestWithSession<{
          compatible: boolean;
          api_contract_version: string;
          parser_contract_version: string;
          payload_envelope_version: number;
          app_version: string;
          surface: "web" | "desktop";
          binding: Record<string, unknown> | null;
          migrations: Array<{ name: string; checksum: string; app_version: string }>;
          compatibility_rule: string;
        }>("GET", "/api/platform/handshake", sessionId)
      : request<{
          compatible: boolean;
          api_contract_version: string;
          parser_contract_version: string;
          payload_envelope_version: number;
          app_version: string;
          surface: "web" | "desktop";
          binding: null;
          migrations: Array<{ name: string; checksum: string; app_version: string }>;
          compatibility_rule: string;
        }>("GET", "/api/platform/handshake"),

  health: () => request<{ status: string }>("GET", "/api/health"),

  testConnection: (params: ConnectionParams) =>
    request<ConnectionTestResult>("POST", "/api/test-connection", params),

  connect: (payload: {
    profile_id?: string;
    params?: ConnectionParams;
    database?: string;
  }) => request<ConnectResult>("POST", "/api/connect", payload),

  disconnect: (sessionId: string) =>
    requestWithSession<{ success: boolean }>("POST", "/api/disconnect", sessionId),

  resumeSession: (sessionId: string) =>
    requestWithSession<ConnectResult>("GET", "/api/session", sessionId),

  listDatabases: (sessionId: string, signal?: AbortSignal) =>
    requestWithSession<DatabaseListResult>("GET", "/api/databases", sessionId, undefined, signal),

  switchDatabase: (sessionId: string, database: string, signal?: AbortSignal) =>
    requestWithSession<DatabaseSwitchResult>(
      "PUT",
      "/api/session/database",
      sessionId,
      { database },
      signal
    ),

  listProfiles: () => request<ConnectionProfile[]>("GET", "/api/connections"),

  createProfile: (payload: ConnectionParams & { name: string }) =>
    request<ConnectionProfile>("POST", "/api/connections", payload),

  updateProfile: (id: string, payload: Partial<ConnectionParams & { name: string }>) =>
    request<ConnectionProfile>("PUT", `/api/connections/${id}`, payload),

  deleteProfile: (id: string) =>
    request<{ success: boolean }>("DELETE", `/api/connections/${id}`),

  // ------------------------------------------------------------------- features

  featurePreferences: (sessionId: string) =>
    requestWithSession<FeaturePreferencesResponse>(
      "GET", "/api/features/preferences", sessionId
    ),

  updateFeaturePreferences: (sessionId: string, preferences: Record<string, boolean>) =>
    requestWithSession<FeaturePreferencesResponse>(
      "PUT", "/api/features/preferences", sessionId, { preferences }
    ),

  // --------------------------------------------------------------- AI Assistant

  aiProviderProfiles: (sessionId: string, signal?: AbortSignal) =>
    requestWithSession<AiProviderProfile[]>(
      "GET", "/api/ai/provider-profiles", sessionId, undefined, signal
    ),

  createAiProviderProfile: (
    sessionId: string,
    body: {
      name: string;
      provider: AiProviderKind;
      api_key?: string;
      endpoint?: string;
      deployment?: string;
      api_version?: string;
      manual_model_ids?: string[];
    }
  ) => requestWithSession<AiProviderProfile>(
    "POST", "/api/ai/provider-profiles", sessionId, body
  ),

  updateAiProviderProfile: (
    sessionId: string,
    profileId: string,
    body: Record<string, unknown>
  ) => requestWithSession<AiProviderProfile>(
    "PUT",
    `/api/ai/provider-profiles/${encodeURIComponent(profileId)}`,
    sessionId,
    body
  ),

  deleteAiProviderProfile: (sessionId: string, profileId: string) =>
    requestWithSession<void>(
      "DELETE",
      `/api/ai/provider-profiles/${encodeURIComponent(profileId)}`,
      sessionId
    ),

  testAiProviderProfile: (sessionId: string, profileId: string, modelId?: string) =>
    requestWithSession<{ success: boolean; message: string; profile: AiProviderProfile }>(
      "POST",
      `/api/ai/provider-profiles/${encodeURIComponent(profileId)}/test`,
      sessionId,
      { model_id: modelId || null }
    ),

  aiModels: (sessionId: string, profileId: string, refresh = false) =>
    requestWithSession<AiModel[]>(
      "GET",
      `/api/ai/provider-profiles/${encodeURIComponent(profileId)}/models?refresh=${refresh}`,
      sessionId
    ),

  aiPreferences: (sessionId: string) =>
    requestWithSession<AiUserPreferences>(
      "GET", "/api/ai/preferences", sessionId
    ),

  updateAiPreferences: (
    sessionId: string,
    preferences: AiUserPreferences
  ) => requestWithSession<AiUserPreferences>(
    "PUT", "/api/ai/preferences", sessionId, preferences
  ),

  aiContextPreview: (
    sessionId: string,
    body: {
      prompt: string;
      task: AiTaskKind;
      selection: AiContextSelection;
      consistency_mode: ReadConsistency;
    }
  ) => requestWithSession<AiContextPreview>(
    "POST", "/api/ai/context-preview", sessionId, body
  ),

  aiCatalogStatus: (sessionId: string) =>
    requestWithSession<AiCatalogStatus>(
      "GET", "/api/ai/catalog-status", sessionId
    ),

  refreshAiCatalog: (sessionId: string) =>
    requestWithSession<AiCatalogStatus>(
      "POST", "/api/ai/catalog/refresh", sessionId, { force: true }
    ),

  expandAiGraph: (
    sessionId: string,
    body: {
      node_id: string;
      cursor?: number;
      direction?: "both" | "inbound" | "outbound";
      include_dependencies?: boolean;
    }
  ) => requestWithSession<ExplorerGraph>(
    "POST", "/api/ai/graph-expand", sessionId, body
  ),

  aiConversations: (sessionId: string, search = "", signal?: AbortSignal) =>
    requestWithSession<AiConversation[]>(
      "GET",
      `/api/ai/conversations?search=${encodeURIComponent(search)}`,
      sessionId, undefined, signal
    ),

  createAiConversation: (sessionId: string, title = "New conversation") =>
    requestWithSession<AiConversation>(
      "POST", "/api/ai/conversations", sessionId, { title }
    ),

  renameAiConversation: (sessionId: string, conversationId: string, title: string) =>
    requestWithSession<AiConversation>(
      "PATCH",
      `/api/ai/conversations/${encodeURIComponent(conversationId)}`,
      sessionId,
      { title }
    ),

  deleteAiConversation: (sessionId: string, conversationId: string) =>
    requestWithSession<void>(
      "DELETE",
      `/api/ai/conversations/${encodeURIComponent(conversationId)}`,
      sessionId
    ),

  clearAiHistory: (sessionId: string) =>
    requestWithSession<void>("DELETE", "/api/ai/conversations", sessionId),

  aiMessages: (sessionId: string, conversationId: string) =>
    requestWithSession<AiMessage[]>(
      "GET",
      `/api/ai/conversations/${encodeURIComponent(conversationId)}/messages`,
      sessionId
    ),

  cancelAiRun: (sessionId: string, runId: string) =>
    requestWithSession<void>(
      "DELETE", `/api/ai/runs/${encodeURIComponent(runId)}`, sessionId
    ),

  cancelAiReadRun: (sessionId: string, runId: string) =>
    requestWithSession<void>(
      "DELETE", `/api/ai/read-runs/${encodeURIComponent(runId)}`, sessionId
    ),

  aiUsage: (sessionId: string, days = 30, signal?: AbortSignal) =>
    requestWithSession<AiUsageSummary>(
      "GET", `/api/ai/usage?days=${days}`, sessionId, undefined, signal
    ),

  // --------------------------------------------------------------- app center

  observabilityPreferences: (sessionId: string, signal?: AbortSignal) =>
    requestWithSession<ObservabilityPreferences>(
      "GET", "/api/observability/preferences", sessionId, undefined, signal
    ),

  updateObservabilityPreferences: (
    sessionId: string,
    preferences: Pick<
      ObservabilityPreferences,
      "enabled" | "notice_acknowledged" | "idle_threshold_seconds"
    >
  ) =>
    requestWithSession<ObservabilityPreferences>(
      "PUT", "/api/observability/preferences", sessionId, preferences
    ),

  recordObservabilityEvents: (
    sessionId: string,
    events: ObservabilityEventInput[],
    signal?: AbortSignal
  ) =>
    requestWithSession<{ accepted: number }>(
      "POST", "/api/observability/events", sessionId, { events }, signal
    ),

  exportObservabilityData: (sessionId: string) =>
    requestWithSession<Record<string, unknown>>(
      "GET", "/api/observability/my-data", sessionId
    ),

  deleteObservabilityData: (sessionId: string) =>
    requestWithSession<void>("DELETE", "/api/observability/my-data", sessionId),

  productivitySummary: (
    sessionId: string,
    days = 7,
    dateFrom?: string,
    dateTo?: string,
    signal?: AbortSignal
  ) =>
    requestWithSession<ProductivitySummary>(
      "GET",
      `/api/productivity/summary?${new URLSearchParams({
        days: String(days),
        ...(dateFrom ? { from: dateFrom } : {}),
        ...(dateTo ? { to: dateTo } : {}),
      })}`,
      sessionId, undefined, signal
    ),

  productivityBaselines: (sessionId: string) =>
    requestWithSession<{ baselines: Record<string, number> }>(
      "GET", "/api/productivity/baselines", sessionId
    ),

  updateProductivityBaselines: (
    sessionId: string,
    baselines: Record<string, number>
  ) =>
    requestWithSession<{ baselines: Record<string, number> }>(
      "PUT", "/api/productivity/baselines", sessionId, { baselines }
    ),

  activity: (
    sessionId: string,
    days = 7,
    before?: string,
    dateFrom?: string,
    dateTo?: string,
    signal?: AbortSignal
  ) =>
    requestWithSession<{ items: ActivityItem[]; next_cursor: string | null; from: string; to: string }>(
      "GET",
      `/api/activity?${new URLSearchParams({
        days: String(days),
        ...(before ? { before } : {}),
        ...(dateFrom ? { from: dateFrom } : {}),
        ...(dateTo ? { to: dateTo } : {}),
      })}`,
      sessionId, undefined, signal
    ),

  performanceSummary: (
    sessionId: string,
    days = 7,
    dateFrom?: string,
    dateTo?: string
  ) =>
    requestWithSession<PerformanceSummary>(
      "GET",
      `/api/performance/summary?${new URLSearchParams({
        days: String(days),
        ...(dateFrom ? { from: dateFrom } : {}),
        ...(dateTo ? { to: dateTo } : {}),
      })}`,
      sessionId
    ),

  healthDetails: (sessionId?: string) =>
    sessionId
      ? requestWithSession<HealthDetails>("GET", "/api/health/details", sessionId)
      : request<HealthDetails>("GET", "/api/health/details"),

  tasks: (sessionId: string, signal?: AbortSignal) =>
    requestWithSession<{ items: BackgroundTask[] }>("GET", "/api/tasks", sessionId, undefined, signal),

  cancelTask: (sessionId: string, taskId: string) =>
    requestWithSession<BackgroundTask>(
      "DELETE", `/api/tasks/${encodeURIComponent(taskId)}`, sessionId
    ),

  exportDiagnostics: async (sessionId?: string): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/diagnostics/export`, {
      method: "POST",
      headers: sessionId ? { "X-Database-Session": sessionId } : undefined,
    });
    if (!res.ok) throw new ApiError(res.status, "Diagnostic package could not be created.");
    return res.blob();
  },

  // --------------------------------------------------------------------- schema

  getSchema: (sessionId: string, signal?: AbortSignal) =>
    request<SchemaResponse>("GET", `/api/schema?session_id=${encodeURIComponent(sessionId)}`, undefined, signal),

  catalogueContext: (sessionId: string, signal?: AbortSignal) =>
    requestWithSession<CatalogueContext>("GET", "/api/catalogue/context", sessionId, undefined, signal),

  catalogueTables: (
    sessionId: string,
    query = "",
    cursor = 0,
    limit = 100,
    signal?: AbortSignal
  ) => requestWithSession<CatalogueTablePage>(
    "GET",
    `/api/catalogue/tables?q=${encodeURIComponent(query)}&cursor=${cursor}&limit=${limit}`,
    sessionId,
    undefined,
    signal
  ),

  catalogueProcedures: (
    sessionId: string,
    query = "",
    cursor = 0,
    limit = 100,
    signal?: AbortSignal
  ) => requestWithSession<CatalogueProcedurePage>(
    "GET",
    `/api/catalogue/procedures?q=${encodeURIComponent(query)}&cursor=${cursor}&limit=${limit}`,
    sessionId,
    undefined,
    signal
  ),

  catalogueTable: (
    sessionId: string,
    schema: string,
    table: string,
    signal?: AbortSignal
  ) => requestWithSession<CatalogueTableDetails>(
    "GET",
    `/api/catalogue/table?schema_name=${encodeURIComponent(schema)}&table_name=${encodeURIComponent(table)}`,
    sessionId,
    undefined,
    signal
  ),

  // ------------------------------------------------------------- schema explorer

  explorerContext: (sessionId: string, workspaceId: string, database?: string) =>
    explorerRequest<ExplorerContext>("GET", `/api/schema-explorer/context${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  explorerRefresh: (sessionId: string, workspaceId: string, database?: string, force = false) =>
    explorerRequest<ExplorerJob>("POST", "/api/schema-explorer/refresh", sessionId, workspaceId, { database, force }),

  explorerJob: (sessionId: string, workspaceId: string, jobId: string) =>
    explorerRequest<ExplorerJob>("GET", `/api/schema-explorer/jobs/${encodeURIComponent(jobId)}`, sessionId, workspaceId),

  cancelExplorerJob: (sessionId: string, workspaceId: string, jobId: string) =>
    explorerRequest<ExplorerJob>("DELETE", `/api/schema-explorer/jobs/${encodeURIComponent(jobId)}`, sessionId, workspaceId),

  explorerSearch: (sessionId: string, workspaceId: string, params: {
    q?: string; kinds?: string[]; schemas?: string[]; mode?: string; cursor?: string; limit?: number; database?: string;
  }, signal?: AbortSignal) => {
    const query = new URLSearchParams();
    if (params.q) query.set("q", params.q);
    params.kinds?.forEach((value) => query.append("kinds", value));
    params.schemas?.forEach((value) => query.append("schemas", value));
    if (params.mode) query.set("mode", params.mode);
    if (params.cursor) query.set("cursor", params.cursor);
    if (params.limit) query.set("limit", String(params.limit));
    if (params.database) query.set("database", params.database);
    return explorerRequest<ExplorerSearchResponse>("GET", `/api/schema-explorer/search?${query}`, sessionId, workspaceId, undefined, signal);
  },

  explorerObject: (sessionId: string, workspaceId: string, objectId: string, database?: string, signal?: AbortSignal) =>
    explorerRequest<ExplorerObjectDetail>("GET", `/api/schema-explorer/objects/${encodeURIComponent(objectId)}${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId, undefined, signal),

  explorerGraph: (sessionId: string, workspaceId: string, rootId: string, options: {
    depth?: number; direction?: string; includeDependencies?: boolean; database?: string;
  }, signal?: AbortSignal) => {
    const query = new URLSearchParams({ root_id: rootId, depth: String(options.depth ?? 1), direction: options.direction ?? "both", include_dependencies: String(options.includeDependencies ?? false) });
    if (options.database) query.set("database", options.database);
    return explorerRequest<ExplorerGraph>("GET", `/api/schema-explorer/graph?${query}`, sessionId, workspaceId, undefined, signal);
  },

  explorerExpand: (sessionId: string, workspaceId: string, nodeId: string, options: {
    direction?: string; includeDependencies?: boolean; database?: string; cursor?: number;
  }) => {
    const query = new URLSearchParams({ node_id: nodeId, direction: options.direction ?? "both", include_dependencies: String(options.includeDependencies ?? false) });
    if (options.database) query.set("database", options.database);
    if (options.cursor) query.set("cursor", String(options.cursor));
    return explorerRequest<ExplorerGraph>("GET", `/api/schema-explorer/graph/expand?${query}`, sessionId, workspaceId);
  },

  explorerImpact: (sessionId: string, workspaceId: string, objectId: string, database?: string) =>
    explorerRequest<ExplorerGraph>("GET", `/api/schema-explorer/impact/${encodeURIComponent(objectId)}${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  explorerProfile: (sessionId: string, workspaceId: string, columnId: string, includeSamples: boolean, database?: string) =>
    explorerRequest<ExplorerJob>("POST", `/api/schema-explorer/profile${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId, { column_id: columnId, include_samples: includeSamples }),

  explorerValidateRelationship: (sessionId: string, workspaceId: string, relationshipId: string, database?: string) =>
    explorerRequest<ExplorerJob>("POST", `/api/schema-explorer/validate-relationship${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId, { relationship_id: relationshipId }),

  explorerCompare: (sessionId: string, workspaceId: string, body: { kind: "table" | "schema"; left_id: string; right_id: string }, database?: string) =>
    explorerRequest<Record<string, unknown>>("POST", `/api/schema-explorer/compare${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId, body),

  explorerHistory: (sessionId: string, workspaceId: string, database?: string) =>
    explorerRequest<{ items: Array<Record<string, unknown>>; scope: string }>("GET", `/api/schema-explorer/history${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  explorerChanges: (sessionId: string, workspaceId: string, database?: string) =>
    explorerRequest<{ items: Array<Record<string, unknown>>; scope: string }>("GET", `/api/schema-explorer/changes${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  explorerDiagnostics: (sessionId: string, workspaceId: string, database?: string) =>
    explorerRequest<{ items: Array<Record<string, unknown>>; limitations: string[] }>("GET", `/api/schema-explorer/diagnostics${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  explorerSql: (sessionId: string, workspaceId: string, body: { kind: "select" | "join" | "path"; object_ids: string[]; max_rows?: number }, database?: string) =>
    explorerRequest<{ sql: string; warnings: string[]; executable: boolean }>("POST", `/api/schema-explorer/sql${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId, body),

  explorerExport: (sessionId: string, workspaceId: string, format: string, objectIds: string[] = [], database?: string) => {
    const query = new URLSearchParams({ format });
    objectIds.forEach((id) => query.append("object_ids", id));
    if (database) query.set("database", database);
    return explorerDownload(`/api/schema-explorer/exports/metadata?${query}`, sessionId, workspaceId);
  },

  explorerLayouts: (sessionId: string, workspaceId: string, database?: string) =>
    explorerRequest<ExplorerLayout[]>("GET", `/api/schema-explorer/layouts${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  createExplorerLayout: (sessionId: string, workspaceId: string, body: { name: string; database_scope: string; root_id?: string; state: Record<string, unknown> }, database?: string) =>
    explorerRequest<ExplorerLayout>("POST", `/api/schema-explorer/layouts${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId, body),

  updateExplorerLayout: (sessionId: string, workspaceId: string, layoutId: string, body: { name?: string; state?: Record<string, unknown> }, database?: string) =>
    explorerRequest<ExplorerLayout>("PUT", `/api/schema-explorer/layouts/${encodeURIComponent(layoutId)}${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId, body),

  deleteExplorerLayout: (sessionId: string, workspaceId: string, layoutId: string, database?: string) =>
    explorerRequest<void>("DELETE", `/api/schema-explorer/layouts/${encodeURIComponent(layoutId)}${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  shareExplorerLayout: (sessionId: string, workspaceId: string, layoutId: string, database?: string) =>
    explorerRequest<ExplorerLayout>("POST", `/api/schema-explorer/layouts/${encodeURIComponent(layoutId)}/share${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  revokeExplorerLayout: (sessionId: string, workspaceId: string, layoutId: string, database?: string) =>
    explorerRequest<ExplorerLayout>("DELETE", `/api/schema-explorer/layouts/${encodeURIComponent(layoutId)}/share${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  sharedExplorerLayout: (sessionId: string, workspaceId: string, token: string, database?: string) =>
    explorerRequest<ExplorerLayout>("GET", `/api/schema-explorer/shared/${encodeURIComponent(token)}${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  explorerArtifacts: (sessionId: string, workspaceId: string, kind?: string, database?: string) => {
    const query = new URLSearchParams();
    if (kind) query.set("kind", kind);
    if (database) query.set("database", database);
    return explorerRequest<ExplorerArtifact[]>("GET", `/api/schema-explorer/artifacts?${query}`, sessionId, workspaceId);
  },

  upsertExplorerArtifact: (sessionId: string, workspaceId: string, body: { kind: ExplorerArtifact["kind"]; target_id?: string; name?: string; value?: Record<string, unknown> }, database?: string) =>
    explorerRequest<ExplorerArtifact>("POST", `/api/schema-explorer/artifacts${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId, body),

  deleteExplorerArtifact: (sessionId: string, workspaceId: string, artifactId: string, database?: string) =>
    explorerRequest<void>("DELETE", `/api/schema-explorer/artifacts/${encodeURIComponent(artifactId)}${database ? `?database=${encodeURIComponent(database)}` : ""}`, sessionId, workspaceId),

  explorerTelemetry: (sessionId: string, workspaceId: string, events: Array<Record<string, unknown>>) =>
    explorerRequest<void>("POST", "/api/schema-explorer/telemetry", sessionId, workspaceId, { events }),

  // ---------------------------------------------------------------------- query

  generateSql: (canvas: CanvasState, signal?: AbortSignal) =>
    request<GenerateSqlResponse>("POST", "/api/generate-sql", { canvas }, signal),

  parseQueryDocument: (payload: {
    session_id?: string | null;
    sql: string;
    consistency_mode: ReadConsistency;
  }, signal?: AbortSignal) => request<QueryDocumentResponse>("POST", "/api/query/parse", payload, signal),

  editQueryDocument: (payload: {
    session_id?: string | null;
    sql: string;
    base_source_hash: string;
    consistency_mode: ReadConsistency;
    operation: QueryDocumentEditOperation;
  }, signal?: AbortSignal) => request<QueryDocumentEditResponse>("POST", "/api/query/edit", payload, signal),

  formatQueryDocument: (
    payload: QueryFormatRequest,
    signal?: AbortSignal
  ) => request<QueryFormatResponse>(
    "POST", "/api/query/format", payload, signal
  ),

  validateQueryDocument: (payload: {
    session_id?: string | null;
    sql: string;
    consistency_mode: ReadConsistency;
  }, signal?: AbortSignal) => request<QueryDocumentValidateResponse>("POST", "/api/query/validate", payload, signal),

  discoverQueryParameters: (
    sessionId: string,
    payload: { sql: string; consistency_mode: ReadConsistency },
    signal?: AbortSignal
  ) => requestWithSession<QueryParameterDiscoveryResponse>(
    "POST",
    "/api/query-parameters/discover",
    sessionId,
    payload,
    signal
  ),

  validateQueryParameters: (
    sessionId: string,
    payload: QueryParameterValidateRequest,
    signal?: AbortSignal
  ) => requestWithSession<QueryParameterValidationResponse>(
    "POST",
    "/api/query-parameters/validate",
    sessionId,
    payload,
    signal
  ),

  runParameterizedQuery: (
    sessionId: string,
    payload: QueryParameterRunRequest,
    signal?: AbortSignal
  ) => requestWithSession<AsyncQueryRun>(
    "POST",
    "/api/query-parameters/runs",
    sessionId,
    payload,
    signal
  ),

  listParameterProfiles: (
    sessionId: string,
    queryArtifactId: string,
    signal?: AbortSignal
  ) => requestWithSession<ParameterProfileSummary[]>(
    "GET",
    `/api/query-parameters/profiles?query_id=${encodeURIComponent(queryArtifactId)}`,
    sessionId,
    undefined,
    signal
  ),

  getParameterProfile: (
    sessionId: string,
    profileId: string,
    signal?: AbortSignal
  ) => requestWithSession<ParameterProfileDetail>(
    "GET",
    `/api/query-parameters/profiles/${encodeURIComponent(profileId)}`,
    sessionId,
    undefined,
    signal
  ),

  createParameterProfile: (
    sessionId: string,
    payload: ParameterProfileCreate
  ) => requestWithSession<ParameterProfileDetail>(
    "POST",
    "/api/query-parameters/profiles",
    sessionId,
    payload
  ),

  updateParameterProfile: (
    sessionId: string,
    profileId: string,
    payload: Omit<ParameterProfileCreate, "query_artifact_id"> & {
      expected_revision: number;
    }
  ) => requestWithSession<ParameterProfileDetail>(
    "PUT",
    `/api/query-parameters/profiles/${encodeURIComponent(profileId)}`,
    sessionId,
    payload
  ),

  deleteParameterProfile: (
    sessionId: string,
    profileId: string,
    expectedRevision: number
  ) => requestWithSession<void>(
    "DELETE",
    `/api/query-parameters/profiles/${encodeURIComponent(profileId)}?expected_revision=${expectedRevision}`,
    sessionId
  ),

  parameterProfileCompatibility: (
    sessionId: string,
    profileId: string,
    definitions: QueryParameterValidateRequest["definitions"],
    signal?: AbortSignal
  ) => requestWithSession<ParameterProfileCompatibility>(
    "POST",
    `/api/query-parameters/profiles/${encodeURIComponent(profileId)}/compatibility`,
    sessionId,
    { definitions },
    signal
  ),

  duplicateParameterProfile: (
    sessionId: string,
    profileId: string,
    name: string
  ) => requestWithSession<{
    profile: ParameterProfileDetail;
    cleared_sensitive_parameters: string[];
  }>(
    "POST",
    `/api/query-parameters/profiles/${encodeURIComponent(profileId)}/duplicate`,
    sessionId,
    { name }
  ),

  automationCapabilities: (sessionId: string) =>
    requestWithSession<AutomationRuntimeCapabilities>(
      "GET", "/api/automations/runtime-capabilities", sessionId
    ),

  listAutomations: (sessionId: string) =>
    requestWithSession<AutomationDefinition[]>(
      "GET", "/api/automations", sessionId
    ),

  createAutomation: (
    sessionId: string,
    payload: AutomationDefinitionCreate
  ) => requestWithSession<AutomationDefinition>(
    "POST", "/api/automations", sessionId, payload
  ),

  automationPreflight: (
    sessionId: string,
    automationId: string
  ) => requestWithSession<AutomationPreflight>(
    "POST",
    `/api/automations/${encodeURIComponent(automationId)}/preflight`,
    sessionId,
    {}
  ),

  setAutomationState: (
    sessionId: string,
    automationId: string,
    revision: number,
    action: "enable" | "pause"
  ) => requestWithSession<AutomationDefinition>(
    "POST",
    `/api/automations/${encodeURIComponent(automationId)}/${action}`,
    sessionId,
    { expected_revision: revision }
  ),

  runAutomation: (
    sessionId: string,
    automationId: string,
    revision: number,
    idempotencyKey: string
  ) => requestWithSession<AutomationRun>(
    "POST",
    `/api/automations/${encodeURIComponent(automationId)}/run`,
    sessionId,
    {
      expected_revision: revision,
      idempotency_key: idempotencyKey,
    }
  ),

  automationRuns: (
    sessionId: string,
    automationId: string
  ) => requestWithSession<AutomationRun[]>(
    "GET",
    `/api/automations/${encodeURIComponent(automationId)}/runs`,
    sessionId
  ),

  teamLibraryCapability: (sessionId: string) =>
    requestWithSession<TeamLibraryCapability>(
      "GET", "/api/team-library/capability", sessionId
    ),

  listTeams: (sessionId: string, includeDeleted = false) =>
    requestWithSession<TeamLibraryTeam[]>(
      "GET",
      `/api/team-library/teams${includeDeleted ? "?include_deleted=true" : ""}`,
      sessionId
    ),

  createTeam: (
    sessionId: string,
    payload: {
      name: string;
      description: string;
      independent_approval: boolean;
      required_reviewer_count: number;
    }
  ) => requestWithSession<TeamLibraryTeam>(
    "POST", "/api/team-library/teams", sessionId, payload
  ),

  updateTeam: (
    sessionId: string,
    teamId: string,
    payload: {
      expected_membership_version: number;
      name: string;
      description: string;
      independent_approval: boolean;
      required_reviewer_count: number;
    }
  ) => requestWithSession<TeamLibraryTeam>(
    "PUT",
    `/api/team-library/teams/${encodeURIComponent(teamId)}`,
    sessionId,
    payload
  ),

  setTeamDeleted: (
    sessionId: string,
    teamId: string,
    expectedMembershipVersion: number,
    deleted: boolean
  ) => requestWithSession<TeamLibraryTeam>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/${deleted ? "delete" : "restore-deleted"}`,
    sessionId,
    { expected_membership_version: expectedMembershipVersion }
  ),

  listTeamFolders: (sessionId: string, teamId: string) =>
    requestWithSession<TeamFolder[]>(
      "GET",
      `/api/team-library/teams/${encodeURIComponent(teamId)}/folders`,
      sessionId
    ),

  createTeamFolder: (
    sessionId: string,
    teamId: string,
    payload: { name: string; parent_id?: string | null }
  ) => requestWithSession<TeamFolder>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/folders`,
    sessionId,
    payload
  ),

  listTeamArtifacts: (
    sessionId: string,
    teamId: string,
    filters: {
      q?: string;
      status?: string;
      folder_id?: string;
      include_deleted?: boolean;
    } = {}
  ) => {
    const search = new URLSearchParams();
    if (filters.q) search.set("q", filters.q);
    if (filters.status) search.set("status", filters.status);
    if (filters.folder_id) search.set("folder_id", filters.folder_id);
    if (filters.include_deleted) search.set("include_deleted", "true");
    const suffix = search.size ? `?${search.toString()}` : "";
    return requestWithSession<TeamQueryArtifact[]>(
      "GET",
      `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts${suffix}`,
      sessionId
    );
  },

  createTeamArtifact: (
    sessionId: string,
    teamId: string,
    payload: {
      name: string;
      description: string;
      workspace_id: string;
      workspace_revision: number;
      tags: string[];
      folder_id?: string | null;
    }
  ) => requestWithSession<TeamQueryArtifact>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts`,
    sessionId,
    payload
  ),

  submitTeamArtifact: (
    sessionId: string,
    teamId: string,
    artifactId: string,
    revision: number
  ) => requestWithSession<TeamQueryArtifact>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts/${encodeURIComponent(artifactId)}/submit`,
    sessionId,
    { expected_revision: revision }
  ),

  reviewTeamArtifact: (
    sessionId: string,
    teamId: string,
    artifactId: string,
    revision: number,
    decision: "approved" | "changes_requested",
    comment = ""
  ) => requestWithSession<{
    id: string;
    decision: string;
    created_at: string;
  }>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts/${encodeURIComponent(artifactId)}/reviews`,
    sessionId,
    { expected_revision: revision, decision, comment }
  ),

  publishTeamArtifact: (
    sessionId: string,
    teamId: string,
    artifactId: string,
    revision: number
  ) => requestWithSession<TeamQueryArtifact>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts/${encodeURIComponent(artifactId)}/publish`,
    sessionId,
    { expected_revision: revision }
  ),

  forkTeamArtifact: (
    sessionId: string,
    teamId: string,
    artifactId: string
  ) => requestWithSession<TeamArtifactForkResult>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts/${encodeURIComponent(artifactId)}/fork`,
    sessionId,
    {}
  ),

  archiveTeamArtifact: (
    sessionId: string,
    teamId: string,
    artifactId: string,
    revision: number,
    archived: boolean
  ) => requestWithSession<TeamQueryArtifact>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts/${encodeURIComponent(artifactId)}/${archived ? "archive" : "unarchive"}`,
    sessionId,
    { expected_revision: revision }
  ),

  listTeamComments: (
    sessionId: string,
    teamId: string,
    artifactId: string,
    revision?: number
  ) => requestWithSession<TeamComment[]>(
    "GET",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts/${encodeURIComponent(artifactId)}/comments${revision ? `?revision=${revision}` : ""}`,
    sessionId
  ),

  createTeamComment: (
    sessionId: string,
    teamId: string,
    artifactId: string,
    payload: {
      revision: number;
      body: string;
      parent_id?: string | null;
      target_kind?: "artifact" | "sql_span" | "visual_node";
      target_id?: string | null;
      start_offset?: number | null;
      end_offset?: number | null;
    }
  ) => requestWithSession<TeamComment>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/artifacts/${encodeURIComponent(artifactId)}/comments`,
    sessionId,
    payload
  ),

  listTeamInvites: (sessionId: string, teamId: string) =>
    requestWithSession<TeamInvite[]>(
      "GET",
      `/api/team-library/teams/${encodeURIComponent(teamId)}/invites`,
      sessionId
    ),

  createTeamInvite: (
    sessionId: string,
    teamId: string,
    payload: {
      display_name: string;
      role: "maintainer" | "editor" | "reviewer" | "viewer";
      expires_in_hours: number;
    }
  ) => requestWithSession<TeamInviteIssued>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/invites`,
    sessionId,
    payload
  ),

  acceptTeamInvite: (sessionId: string, token: string) =>
    requestWithSession<TeamInvite>(
      "POST",
      "/api/team-library/invites/accept",
      sessionId,
      { token }
    ),

  importTeamBundle: (
    sessionId: string,
    teamId: string,
    payload: {
      bundle_base64: string;
      name?: string | null;
      folder_id?: string | null;
    }
  ) => requestWithSession<TeamQueryArtifact>(
    "POST",
    `/api/team-library/teams/${encodeURIComponent(teamId)}/bundles/import`,
    sessionId,
    payload
  ),

  listTeamAudit: (sessionId: string, teamId: string) =>
    requestWithSession<TeamAuditEvent[]>(
      "GET",
      `/api/team-library/teams/${encodeURIComponent(teamId)}/audit`,
      sessionId
    ),

  parseVisualSqlV3: (
    sessionId: string,
    payload: {
      sql: string;
      consistency_mode: ReadConsistency;
    },
    signal?: AbortSignal
  ) => requestWithSession<VisualSqlV3Response>(
    "POST",
    "/api/visual-sql/v3/parse",
    sessionId,
    payload,
    signal
  ),

  editVisualSqlV3: (
    sessionId: string,
    payload: {
      sql: string;
      consistency_mode: ReadConsistency;
      base_source_hash: string;
      expected_document_version: 3;
      expected_analyzer_version: string;
      node_id: string;
      operation: QueryDocumentEditOperation;
    },
    signal?: AbortSignal
  ) => requestWithSession<VisualSqlEditResponse>(
    "POST",
    "/api/visual-sql/v3/edit",
    sessionId,
    payload,
    signal
  ),

  queryAccuracyPreflight: (
    sessionId: string,
    payload: AccuracyPreflightRequest,
    signal?: AbortSignal
  ) => requestWithSession<AccuracyPreflightResponse>(
    "POST",
    "/api/query-accuracy/preflight",
    sessionId,
    payload,
    signal
  ),

  queryAccuracyConfirm: (
    sessionId: string,
    payload: AccuracyConfirmationRequest,
    signal?: AbortSignal
  ) => requestWithSession<AccuracyConfirmationResponse>(
    "POST",
    "/api/query-accuracy/confirmations",
    sessionId,
    payload,
    signal
  ),

  queryAccuracyCreateRun: (
    sessionId: string,
    payload: AccuracyRunCreate,
    signal?: AbortSignal
  ) => requestWithSession<AccuracyRun>(
    "POST",
    "/api/query-accuracy/runs",
    sessionId,
    payload,
    signal
  ),

  queryAccuracyGetRun: (
    sessionId: string,
    runId: string,
    signal?: AbortSignal
  ) => requestWithSession<AccuracyRun>(
    "GET",
    `/api/query-accuracy/runs/${encodeURIComponent(runId)}`,
    sessionId,
    undefined,
    signal
  ),

  queryAccuracyCancelRun: (
    sessionId: string,
    runId: string
  ) => requestWithSession<AccuracyRun>(
    "DELETE",
    `/api/query-accuracy/runs/${encodeURIComponent(runId)}`,
    sessionId
  ),

  queryPerformanceCapabilities: (sessionId: string) =>
    requestWithSession<PerformanceCapabilityReport>(
      "GET",
      "/api/query-performance/capabilities",
      sessionId
    ),

  queryPerformancePreflight: (
    sessionId: string,
    payload: PerformancePreflightRequest,
    signal?: AbortSignal
  ) => requestWithSession<PerformancePreflightResponse>(
    "POST",
    "/api/query-performance/preflight",
    sessionId,
    payload,
    signal
  ),

  queryPerformanceEstimatedPlan: (
    sessionId: string,
    payload: PerformanceEstimatedPlanRequest,
    signal?: AbortSignal
  ) => requestWithSession<PerformanceEstimatedPlanResponse>(
    "POST",
    "/api/query-performance/estimated-plan",
    sessionId,
    payload,
    signal
  ),

  queryPerformanceActualPlanPreflight: (
    sessionId: string,
    payload: PerformancePreflightRequest & { max_rows: number },
    signal?: AbortSignal
  ) => requestWithSession<PerformanceActualPlanPreflightResponse>(
    "POST",
    "/api/query-performance/actual-plan/preflight",
    sessionId,
    payload,
    signal
  ),

  confirmQueryPerformanceActualPlan: (
    sessionId: string,
    preflightId: string,
    phrase: string
  ) => requestWithSession<{ token: string; expires_at: string }>(
    "POST",
    "/api/query-performance/actual-plan/confirmations",
    sessionId,
    { preflight_id: preflightId, phrase }
  ),

  queryPerformanceActualPlan: (
    sessionId: string,
    payload: PerformancePreflightRequest & {
      max_rows: number;
      preflight_id: string;
      confirmation_token: string;
    },
    signal?: AbortSignal
  ) => requestWithSession<PerformanceActualPlanResponse>(
    "POST",
    "/api/query-performance/actual-plan",
    sessionId,
    payload,
    signal
  ),

  queryPerformanceQueryStoreMatches: (
    sessionId: string,
    payload: PerformancePreflightRequest & { max_candidates: number },
    signal?: AbortSignal
  ) => requestWithSession<PerformanceQueryStoreMatchResponse>(
    "POST",
    "/api/query-performance/query-store/matches",
    sessionId,
    payload,
    signal
  ),

  queryPerformanceHistory: (
    sessionId: string,
    limit = 50,
    cursor?: string | null,
    signal?: AbortSignal
  ) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (cursor) params.set("cursor", cursor);
    return requestWithSession<PerformanceHistoryPage>(
      "GET",
      `/api/query-performance/runs?${params}`,
      sessionId,
      undefined,
      signal
    );
  },

  queryPerformanceHistoryDetail: (
    sessionId: string,
    captureId: string,
    signal?: AbortSignal
  ) => requestWithSession<PerformanceHistoryDetail>(
    "GET",
    `/api/query-performance/runs/${encodeURIComponent(captureId)}`,
    sessionId,
    undefined,
    signal
  ),

  deleteQueryPerformanceHistory: (
    sessionId: string,
    captureId: string
  ) => requestWithSession<{ capture_id: string; deleted: true }>(
    "DELETE",
    `/api/query-performance/runs/${encodeURIComponent(captureId)}`,
    sessionId
  ),

  compareQueryPerformanceHistory: (
    sessionId: string,
    payload: PerformanceComparisonRequest,
    signal?: AbortSignal
  ) => requestWithSession<PerformanceComparisonResponse>(
    "POST",
    "/api/query-performance/comparisons",
    sessionId,
    payload,
    signal
  ),

  queryHistory: (
    sessionId: string,
    options: {
      limit?: number;
      cursor?: string | null;
      status?: QueryHistoryStatus | "";
      query?: string;
    } = {},
    signal?: AbortSignal
  ) => {
    const parameters = new URLSearchParams({
      limit: String(options.limit ?? 50),
    });
    if (options.cursor) parameters.set("cursor", options.cursor);
    if (options.status) parameters.set("status", options.status);
    if (options.query) parameters.set("query", options.query);
    return requestWithSession<QueryHistoryPageV2>(
      "GET", `/api/query-history?${parameters}`, sessionId, undefined, signal
    );
  },

  queryHistoryDetail: (
    sessionId: string,
    entryId: string,
    signal?: AbortSignal
  ) => requestWithSession<QueryHistoryDetailV2>(
    "GET", `/api/query-history/${encodeURIComponent(entryId)}`,
    sessionId, undefined, signal
  ),

  deleteQueryHistory: (sessionId: string, entryId: string) =>
    requestWithSession<{ deleted: number }>(
      "DELETE", `/api/query-history/${encodeURIComponent(entryId)}`, sessionId
    ),

  reopenQueryHistory: (sessionId: string, entryId: string) =>
    requestWithSession<WorkspaceDetail>(
      "POST", `/api/query-history/${encodeURIComponent(entryId)}/reopen`, sessionId
    ),

  diffQueryHistory: (
    sessionId: string,
    leftId: string,
    rightId: string
  ) => requestWithSession<QueryHistoryDiffResponse>(
    "POST", "/api/query-history/diff", sessionId, {
      left_id: leftId,
      right_id: rightId,
    }
  ),

  migrateBrowserQueryHistory: (
    sessionId: string,
    entries: Array<{
      sql: string;
      status: "succeeded" | "failed" | "cancelled";
      row_count?: number | null;
      duration_ms?: number | null;
      created_at?: string | null;
    }>
  ) => requestWithSession<{ imported: number; skipped: number }>(
    "POST", "/api/query-history/migrate-browser", sessionId, { entries }
  ),

  runQuery: (
    sessionId: string,
    sql: string,
    maxRows?: number,
    consistencyMode: ReadConsistency = "client_nolock",
    signal?: AbortSignal
  ) =>
    request<RunQueryResponse>("POST", "/api/run-query", {
      session_id: sessionId,
      sql,
      max_rows: maxRows,
      consistency_mode: consistencyMode,
    }, signal),

  createQueryRun: (
    sessionId: string,
    sql: string,
    maxRows?: number,
    consistencyMode: ReadConsistency = "client_nolock"
  ) =>
    requestWithSession<AsyncQueryRun>(
      "POST", "/api/query-runs", sessionId, {
        sql,
        max_rows: maxRows,
        consistency_mode: consistencyMode,
      },
      undefined,
      { "X-Workspace-ID": getExplorerWorkspaceId() }
    ),

  queryRun: (sessionId: string, runId: string) =>
    requestWithSession<AsyncQueryRun>(
      "GET", `/api/query-runs/${encodeURIComponent(runId)}`, sessionId
    ),

  queryRunPage: (sessionId: string, runId: string, cursor = 0) =>
    requestWithSession<AsyncQueryPage>(
      "GET",
      `/api/query-runs/${encodeURIComponent(runId)}/pages?cursor=${cursor}`,
      sessionId
    ),

  cancelQueryRun: (sessionId: string, runId: string) =>
    requestWithSession<AsyncQueryRun>(
      "DELETE", `/api/query-runs/${encodeURIComponent(runId)}`, sessionId
    ),

  resultDescriptor: (sessionId: string, runId: string) =>
    requestWithSession<ResultDescriptor>(
      "GET",
      `/api/results/${encodeURIComponent(runId)}/descriptor`,
      sessionId
    ),

  createResultExport: (
    sessionId: string,
    runId: string,
    format: "csv" | "json"
  ) => requestWithSession<ResultExportJob>(
    "POST",
    `/api/results/${encodeURIComponent(runId)}/exports`,
    sessionId,
    { format, max_rows: 100_000 }
  ),

  resultExport: (sessionId: string, exportId: string) =>
    requestWithSession<ResultExportJob>(
      "GET",
      `/api/results/exports/${encodeURIComponent(exportId)}`,
      sessionId
    ),

  cancelResultExport: (sessionId: string, exportId: string) =>
    requestWithSession<ResultExportJob>(
      "DELETE",
      `/api/results/exports/${encodeURIComponent(exportId)}`,
      sessionId
    ),

  mutationCapabilities: (sessionId: string, schema: string, table: string) =>
    requestWithSession<DataMutationCapabilities>(
      "GET",
      `/api/data-mutations/capabilities?schema=${encodeURIComponent(schema)}&table=${encodeURIComponent(table)}`,
      sessionId
    ),

  mutationRows: (sessionId: string, body: DataMutationRowsRequest) =>
    requestWithSession<DataMutationRowsResponse>(
      "POST", "/api/data-mutations/rows", sessionId, body
    ),

  previewMutation: (sessionId: string, body: DataMutationRequest) =>
    requestWithSession<DataMutationPreviewResponse>(
      "POST", "/api/data-mutations/preview", sessionId, body
    ),

  executeMutation: (
    sessionId: string,
    confirmationToken: string,
    mutation: DataMutationRequest
  ) =>
    requestWithSession<DataMutationResult>(
      "POST",
      "/api/data-mutations/execute",
      sessionId,
      { confirmation_token: confirmationToken, mutation }
    ),

  listSavedQueries: (sessionId: string, workspaceId: string) =>
    explorerRequest<SavedQuerySummary[]>("GET", "/api/queries/saved", sessionId, workspaceId),

  getSavedQuery: (sessionId: string, workspaceId: string, id: string) =>
    explorerRequest<SavedQuery>("GET", `/api/queries/saved/${encodeURIComponent(id)}`, sessionId, workspaceId),

  createSavedQuery: (
    sessionId: string,
    workspaceId: string,
    body: { name: string; sql: string; consistency_mode: ReadConsistency; layout: Record<string, unknown> }
  ) => explorerRequest<SavedQuery>("POST", "/api/queries/saved", sessionId, workspaceId, body),

  updateSavedQuery: (
    sessionId: string,
    workspaceId: string,
    id: string,
    body: { name: string; sql: string; consistency_mode: ReadConsistency; layout: Record<string, unknown>; expected_revision: number }
  ) => explorerRequest<SavedQuery>("PUT", `/api/queries/saved/${encodeURIComponent(id)}`, sessionId, workspaceId, body),

  deleteSavedQuery: (sessionId: string, workspaceId: string, id: string) =>
    explorerRequest<void>("DELETE", `/api/queries/saved/${encodeURIComponent(id)}`, sessionId, workspaceId),

  savedQueryRevisions: (sessionId: string, workspaceId: string, id: string) =>
    explorerRequest<SavedQueryRevisionSummary[]>("GET", `/api/queries/saved/${encodeURIComponent(id)}/revisions`, sessionId, workspaceId),

  getSavedQueryRevision: (sessionId: string, workspaceId: string, id: string, revision: number) =>
    explorerRequest<SavedQueryRevision>("GET", `/api/queries/saved/${encodeURIComponent(id)}/revisions/${revision}`, sessionId, workspaceId),

  // ---------------------------------------------------------- Daily Workspace V3

  listWorkspaces: (sessionId: string, signal?: AbortSignal) =>
    requestWithSession<WorkspaceSummary[]>(
      "GET", "/api/workspaces", sessionId, undefined, signal
    ),

  getWorkspace: (sessionId: string, workspaceId: string, signal?: AbortSignal) =>
    requestWithSession<WorkspaceDetail>(
      "GET",
      `/api/workspaces/${encodeURIComponent(workspaceId)}`,
      sessionId,
      undefined,
      signal
    ),

  createWorkspace: (
    sessionId: string,
    idempotencyKey: string,
    body: {
      name: string;
      pinned?: boolean;
      display_order?: number;
      context_generation: number;
      source_hash: string;
      payload: WorkspacePayloadV1;
    }
  ) => requestWithSession<WorkspaceDetail>(
    "POST",
    "/api/workspaces",
    sessionId,
    body,
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  updateWorkspace: (
    sessionId: string,
    workspaceId: string,
    idempotencyKey: string,
    body: {
      expected_revision: number;
      context_generation: number;
      source_hash: string;
      name: string;
      pinned: boolean;
      display_order: number;
      payload: WorkspacePayloadV1;
    }
  ) => requestWithSession<WorkspaceDetail>(
    "PUT",
    `/api/workspaces/${encodeURIComponent(workspaceId)}`,
    sessionId,
    body,
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  checkpointWorkspace: (
    sessionId: string,
    workspaceId: string,
    idempotencyKey: string,
    body: {
      expected_revision: number;
      context_generation: number;
      source_hash: string;
      payload: WorkspacePayloadV1;
    }
  ) => requestWithSession<WorkspaceDetail>(
    "POST",
    `/api/workspaces/${encodeURIComponent(workspaceId)}/checkpoint`,
    sessionId,
    body,
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  workspaceRevisions: (sessionId: string, workspaceId: string) =>
    requestWithSession<WorkspaceRevisionSummary[]>(
      "GET",
      `/api/workspaces/${encodeURIComponent(workspaceId)}/revisions`,
      sessionId
    ),

  getWorkspaceRevision: (
    sessionId: string,
    workspaceId: string,
    revision: number
  ) => requestWithSession<WorkspaceRevisionDetail>(
    "GET",
    `/api/workspaces/${encodeURIComponent(workspaceId)}/revisions/${revision}`,
    sessionId
  ),

  restoreWorkspace: (
    sessionId: string,
    workspaceId: string,
    idempotencyKey: string,
    body: {
      expected_revision: number;
      context_generation: number;
      revision: number;
    }
  ) => requestWithSession<WorkspaceDetail>(
    "POST",
    `/api/workspaces/${encodeURIComponent(workspaceId)}/restore`,
    sessionId,
    body,
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  deleteWorkspace: (
    sessionId: string,
    workspaceId: string,
    expectedRevision: number,
    idempotencyKey: string
  ) => requestWithSession<void>(
    "DELETE",
    `/api/workspaces/${encodeURIComponent(workspaceId)}?expected_revision=${expectedRevision}`,
    sessionId,
    undefined,
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  previewWorkspaceRebind: (
    sessionId: string,
    workspaceId: string,
    body: WorkspaceRebindRequest,
    signal?: AbortSignal
  ) => requestWithSession<WorkspaceRebindPreview>(
    "POST",
    `/api/workspaces/${encodeURIComponent(workspaceId)}/rebind/preview`,
    sessionId,
    body,
    signal
  ),

  rebindWorkspace: (
    sessionId: string,
    workspaceId: string,
    idempotencyKey: string,
    body: WorkspaceRebindRequest,
    signal?: AbortSignal
  ) => requestWithSession<WorkspaceRebindResult>(
    "POST",
    `/api/workspaces/${encodeURIComponent(workspaceId)}/rebind`,
    sessionId,
    body,
    signal,
    { "Idempotency-Key": idempotencyKey }
  ),

  listSnippets: (
    sessionId: string,
    query = "",
    signal?: AbortSignal
  ) => requestWithSession<SnippetSummary[]>(
    "GET",
    `/api/workspaces/snippets${query ? `?query=${encodeURIComponent(query)}` : ""}`,
    sessionId,
    undefined,
    signal
  ),

  getSnippet: (
    sessionId: string,
    snippetId: string,
    signal?: AbortSignal
  ) => requestWithSession<SnippetDetail>(
    "GET",
    `/api/workspaces/snippets/${encodeURIComponent(snippetId)}`,
    sessionId,
    undefined,
    signal
  ),

  createSnippet: (
    sessionId: string,
    idempotencyKey: string,
    body: SnippetCreate
  ) => requestWithSession<SnippetDetail>(
    "POST",
    "/api/workspaces/snippets",
    sessionId,
    body,
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  updateSnippet: (
    sessionId: string,
    snippetId: string,
    idempotencyKey: string,
    body: SnippetCreate & { expected_revision: number }
  ) => requestWithSession<SnippetDetail>(
    "PUT",
    `/api/workspaces/snippets/${encodeURIComponent(snippetId)}`,
    sessionId,
    body,
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  deleteSnippet: (
    sessionId: string,
    snippetId: string,
    expectedRevision: number,
    idempotencyKey: string
  ) => requestWithSession<void>(
    "DELETE",
    `/api/workspaces/snippets/${encodeURIComponent(snippetId)}?expected_revision=${expectedRevision}`,
    sessionId,
    undefined,
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  exportSnippets: (sessionId: string) =>
    requestWithSession<SnippetExport>(
      "GET", "/api/workspaces/snippets/export", sessionId
    ),

  importSnippets: (
    sessionId: string,
    idempotencyKey: string,
    snippets: SnippetCreate[],
    conflictMode: "skip" | "rename" = "rename"
  ) => requestWithSession<SnippetImportResult>(
    "POST",
    "/api/workspaces/snippets/import",
    sessionId,
    {
      format_version: 1,
      conflict_mode: conflictMode,
      snippets,
    },
    undefined,
    { "Idempotency-Key": idempotencyKey }
  ),

  // ------------------------------------------------------ SP Profiler

  profilerCapabilities: (sessionId: string) =>
    requestWithSession<ProfilerCapabilityReport>(
      "GET", "/api/sp-profiler/capabilities", sessionId
    ),

  profilerPreflight: (sessionId: string, body: ProfilerPreflightRequest) =>
    requestWithSession<ProfilerPreflightResult>(
      "POST", "/api/sp-profiler/preflight", sessionId, body
    ),

  profilerConfirm: (
    sessionId: string,
    body: { preflight_id: string; phrase: string }
  ) => requestWithSession<{ token: string; expires_at: string }>(
    "POST", "/api/sp-profiler/confirmations", sessionId, body
  ),

  createProfilerRun: (
    sessionId: string,
    body: ProfilerPreflightRequest & {
      preflight_id: string;
      confirmation_token?: string;
    }
  ) => requestWithSession<ProfilerRun>(
    "POST", "/api/sp-profiler/runs", sessionId, body
  ),

  profilerRun: (sessionId: string, runId: string) =>
    requestWithSession<ProfilerRun>(
      "GET", `/api/sp-profiler/runs/${encodeURIComponent(runId)}`, sessionId
    ),

  profilerHistory: (
    sessionId: string,
    query: { cursor?: string; limit?: number; search?: string; status?: string } = {}
  ) => {
    const params = new URLSearchParams();
    if (query.cursor) params.set("cursor", query.cursor);
    if (query.limit) params.set("limit", String(query.limit));
    if (query.search) params.set("search", query.search);
    if (query.status) params.set("status", query.status);
    return requestWithSession<ProfilerCursorPage<ProfilerRun>>(
      "GET", `/api/sp-profiler/runs?${params}`, sessionId
    );
  },

  profilerOperations: (
    sessionId: string,
    runId: string,
    query: { cursor?: string; limit?: number; search?: string; kind?: string; sort?: string } = {}
  ) => {
    const params = new URLSearchParams();
    if (query.cursor) params.set("cursor", query.cursor);
    if (query.limit) params.set("limit", String(query.limit));
    if (query.search) params.set("search", query.search);
    if (query.kind) params.set("kind", query.kind);
    if (query.sort) params.set("sort", query.sort);
    return requestWithSession<ProfilerCursorPage<ProfileOperation>>(
      "GET",
      `/api/sp-profiler/runs/${encodeURIComponent(runId)}/operations?${params}`,
      sessionId
    );
  },

  profilerPlans: (
    sessionId: string, runId: string, cursor?: string, limit = 500
  ) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (cursor) params.set("cursor", cursor);
    return requestWithSession<ProfilerCursorPage<ProfilerPlan>>(
      "GET",
      `/api/sp-profiler/runs/${encodeURIComponent(runId)}/plans?${params}`,
      sessionId
    );
  },

  profilerFindings: (
    sessionId: string, runId: string, cursor?: string, limit = 500
  ) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (cursor) params.set("cursor", cursor);
    return requestWithSession<ProfilerCursorPage<ProfilerFinding>>(
      "GET",
      `/api/sp-profiler/runs/${encodeURIComponent(runId)}/findings?${params}`,
      sessionId
    );
  },

  profilerSource: (sessionId: string, runId: string, cursor?: string) =>
    requestWithSession<{
      text: string;
      start_offset: number;
      total_characters: number;
      next_cursor?: string | null;
    }>(
      "GET",
      `/api/sp-profiler/runs/${encodeURIComponent(runId)}/source${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
      sessionId
    ),

  cancelProfilerRun: (sessionId: string, runId: string) =>
    requestWithSession<ProfilerRun>(
      "POST", `/api/sp-profiler/runs/${encodeURIComponent(runId)}/cancel`, sessionId
    ),

  updateProfilerRun: (
    sessionId: string,
    runId: string,
    body: { notes?: string; labels?: string[] }
  ) => requestWithSession<ProfilerRun>(
    "PATCH", `/api/sp-profiler/runs/${encodeURIComponent(runId)}`, sessionId, body
  ),

  compareProfilerRuns: (
    sessionId: string,
    leftRunId: string,
    rightRunId: string
  ) => requestWithSession<ProfilerRunComparison>(
    "POST", "/api/sp-profiler/comparisons", sessionId,
    { left_run_id: leftRunId, right_run_id: rightRunId }
  ),

  profilerSettings: (sessionId: string) =>
    requestWithSession<ProfilerSettings>(
      "GET", "/api/sp-profiler/settings", sessionId
    ),

  updateProfilerSettings: (sessionId: string, body: ProfilerSettings) =>
    requestWithSession<ProfilerSettings>(
      "PUT", "/api/sp-profiler/settings", sessionId, body
    ),

  profilerRoles: (sessionId: string) =>
    requestWithSession<ProfilerRoleAssignment[]>(
      "GET", "/api/sp-profiler/roles", sessionId
    ),

  assignProfilerRole: (
    sessionId: string,
    body: Omit<ProfilerRoleAssignment, "updated_at">
  ) => requestWithSession<ProfilerRoleAssignment>(
    "PUT",
    `/api/sp-profiler/roles/${encodeURIComponent(body.principal_key)}`,
    sessionId,
    body
  ),

  // ------------------------------------------------------ SP Regression

  regressionCapabilities: (sessionId: string) =>
    requestWithSession<Record<string, unknown>>(
      "GET", "/api/sp-regression/capabilities", sessionId
    ),

  regressionSuites: (sessionId: string) =>
    requestWithSession<RegressionSuiteSummary[]>(
      "GET", "/api/sp-regression/suites", sessionId
    ),

  regressionSuite: (sessionId: string, suiteId: string) =>
    requestWithSession<RegressionSuiteDetail>(
      "GET", `/api/sp-regression/suites/${encodeURIComponent(suiteId)}`, sessionId
    ),

  createRegressionSuite: (sessionId: string, body: RegressionSuiteCreate) =>
    requestWithSession<RegressionSuiteDetail>(
      "POST", "/api/sp-regression/suites", sessionId, body
    ),

  updateRegressionSuite: (
    sessionId: string,
    suiteId: string,
    body: RegressionSuiteCreate & { expected_revision: number }
  ) => requestWithSession<RegressionSuiteDetail>(
    "PUT", `/api/sp-regression/suites/${encodeURIComponent(suiteId)}`, sessionId, body
  ),

  duplicateRegressionSuite: (
    sessionId: string, suiteId: string, name: string
  ) => requestWithSession<RegressionSuiteDetail>(
    "POST",
    `/api/sp-regression/suites/${encodeURIComponent(suiteId)}/duplicate`,
    sessionId,
    { name }
  ),

  setRegressionSuiteStatus: (
    sessionId: string,
    suiteId: string,
    expectedRevision: number,
    status: "draft" | "enabled" | "archived"
  ) => requestWithSession<RegressionSuiteDetail>(
    "POST",
    `/api/sp-regression/suites/${encodeURIComponent(suiteId)}/status`,
    sessionId,
    { expected_revision: expectedRevision, status }
  ),

  deleteRegressionSuite: (
    sessionId: string, suiteId: string, expectedRevision: number
  ) => requestWithSession<void>(
    "DELETE",
    `/api/sp-regression/suites/${encodeURIComponent(suiteId)}?expected_revision=${expectedRevision}`,
    sessionId
  ),

  regressionPreflight: (sessionId: string, suiteId: string) =>
    requestWithSession<RegressionPreflight>(
      "POST",
      `/api/sp-regression/suites/${encodeURIComponent(suiteId)}/preflight`,
      sessionId
    ),

  confirmRegression: (
    sessionId: string, preflightId: string, phrase: string
  ) => requestWithSession<{ token: string; expires_at: string }>(
    "POST", "/api/sp-regression/confirmations", sessionId,
    { preflight_id: preflightId, phrase }
  ),

  createRegressionRun: (
    sessionId: string, preflightId: string, confirmationToken: string
  ) => requestWithSession<RegressionRun>(
    "POST", "/api/sp-regression/runs", sessionId,
    { preflight_id: preflightId, confirmation_token: confirmationToken }
  ),

  regressionRuns: (sessionId: string, suiteId?: string) =>
    requestWithSession<RegressionRun[]>(
      "GET",
      `/api/sp-regression/runs${suiteId ? `?suite_id=${encodeURIComponent(suiteId)}` : ""}`,
      sessionId
    ),

  regressionRun: (sessionId: string, runId: string) =>
    requestWithSession<RegressionRunDetail>(
      "GET", `/api/sp-regression/runs/${encodeURIComponent(runId)}`, sessionId
    ),

  cancelRegressionRun: (sessionId: string, runId: string) =>
    requestWithSession<RegressionRun>(
      "POST", `/api/sp-regression/runs/${encodeURIComponent(runId)}/cancel`, sessionId
    ),

  createRegressionBaseline: (
    sessionId: string, suiteId: string, runId: string, caseId?: string
  ) => requestWithSession<Record<string, unknown>>(
    "POST",
    `/api/sp-regression/suites/${encodeURIComponent(suiteId)}/baselines`,
    sessionId,
    { run_id: runId, case_id: caseId }
  ),

  // ------------------------------------------------------------------------- sp

  getSpSource: (
    sessionId: string,
    name: string,
    signal?: AbortSignal,
    feature: "sp_diagram" | "sp_viewer" | "sp_builder" | "insights" = "sp_diagram"
  ) =>
    request<SpSourceResponse>(
      "GET",
      `/api/sp/${encodeURIComponent(name)}?session_id=${encodeURIComponent(sessionId)}&feature=${feature}`,
      undefined,
      signal
    ),

  getViewSource: (
    sessionId: string,
    name: string,
    signal?: AbortSignal,
    feature: "sp_diagram" | "sp_viewer" | "sp_builder" | "insights" = "sp_diagram"
  ) =>
    request<SpSourceResponse>(
      "GET",
      `/api/view/${encodeURIComponent(name)}?session_id=${encodeURIComponent(sessionId)}&feature=${feature}`,
      undefined,
      signal
    ),

  parseSp: (
    payload: { session_id?: string; name?: string; source?: string },
    signal?: AbortSignal
  ) =>
    request<SpFlowResponse>("POST", "/api/parse-sp", payload, signal),

  parseView: (
    payload: { session_id?: string; name?: string; source?: string },
    signal?: AbortSignal
  ) =>
    request<SpFlowResponse>("POST", "/api/parse-view", payload, signal),

  previewFlowStep: (payload: FlowStepPreviewRequest) =>
    request<FlowStepPreviewResponse>("POST", "/api/flow-step-preview", payload),

  executeSp: (payload: SpExecuteRequest, signal?: AbortSignal) =>
    request<SpExecuteResponse>("POST", "/api/sp/execute", payload, signal),

  analyzeSpViewer: (payload: SpViewerAnalyzeRequest, signal?: AbortSignal) =>
    request<SpViewerAnalysis>("POST", "/api/sp-viewer/analyze", payload, signal),
};
