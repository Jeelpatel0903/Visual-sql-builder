import { api } from "@/lib/api";
import { addQueryHistory } from "@/lib/feature-storage";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { enqueue, observabilitySessionId, recordActivity } from "@/lib/observability";
import { beginCriticalOperation } from "@/lib/operation-guard";
import { useParameterStore } from "@/stores/parameter-store";

async function wait(ms: number, signal?: AbortSignal) {
  if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
  await new Promise<void>((resolve, reject) => {
    const timeout = window.setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      window.clearTimeout(timeout);
      reject(new DOMException("Aborted", "AbortError"));
    }, { once: true });
  });
}

/**
 * Run the currently applied canvas SQL through the same validation/execution
 * path used by the Run button. A changed draft is intentionally never run.
 */
export async function executeCurrentCanvasQuery(
  sessionId: string,
  signal?: AbortSignal
): Promise<boolean> {
  const initial = useCanvasStore.getState();
  const source = initial.sql;
  if (!source) throw new Error("There is no applied query to run.");
  if (initial.sqlDirty) throw new Error("Apply the current SQL before running it.");

  const preflight = await api.validateQueryDocument({
    session_id: sessionId,
    sql: source,
    consistency_mode: initial.consistencyMode,
  }, signal);
  const afterValidation = useCanvasStore.getState();
  if (signal?.aborted || afterValidation.sql !== source || afterValidation.sqlDirty) {
    return false;
  }
  afterValidation.setValidation(preflight);
  afterValidation.setDocumentDiagnostics(preflight.diagnostics);
  if (preflight.status !== "verified") {
    throw new Error(
      preflight.diagnostics.find((item) => item.blocking)?.message ||
      "Database validation did not verify this query."
    );
  }
  recordActivity("query_validated", {
    workspace: "query_builder",
    outcome: "success",
    workflow_key: preflight.source_hash,
  });

  const finishCriticalOperation = beginCriticalOperation("query");
  try {
    const run = await api.createQueryRun(
      sessionId,
      source,
      window.vsbDesktop?.isSafeMode ? 100 : undefined,
      afterValidation.consistencyMode
    );
  let status = run;
  const cancel = () => { void api.cancelQueryRun(sessionId, run.id).catch(() => undefined); };
  signal?.addEventListener("abort", cancel, { once: true });
  try {
    while (["queued", "running", "cancelling"].includes(status.status)) {
      await wait(250, signal);
      status = await api.queryRun(sessionId, run.id);
    }
  } finally {
    signal?.removeEventListener("abort", cancel);
  }
  if (status.status === "cancelled") {
    recordActivity("query_cancelled", {
      workspace: "query_builder",
      outcome: "cancelled",
      workflow_key: preflight.source_hash,
    });
    throw new DOMException("Query was cancelled.", "AbortError");
  }
  if (status.status !== "completed") {
    throw new Error(status.message || "The query did not complete.");
  }
  const rows: unknown[][] = [];
  // A successful SELECT can legitimately return zero rows. In that case the
  // run has its result metadata but no materialized data pages to download.
  let cursor: number | null = status.page_count > 0 ? 0 : null;
  let columns = status.columns;
  while (cursor !== null) {
    const page = await api.queryRunPage(sessionId, run.id, cursor);
    columns = page.columns;
    rows.push(...page.rows);
    cursor = page.next_cursor;
  }
  const response = {
    run_id: run.id,
    success: true,
    message: status.message,
    columns,
    rows,
    row_count: status.row_count,
    truncated: status.truncated,
    truncation_reason: status.truncation_reason,
    elapsed_ms: status.elapsed_ms,
  };
  const current = useCanvasStore.getState();
  if (signal?.aborted || current.sql !== source || current.sqlDirty) return false;
  current.setResults(response);
  recordActivity(current.activeSavedQuery ? "saved_query_reused" : "query_completed", {
    workspace: "query_builder",
    outcome: "success",
    workflow_key: preflight.source_hash,
    duration_ms: status.elapsed_ms,
    detail: {
      row_count: status.row_count,
      truncated: status.truncated,
      warning_count: current.warnings.length,
    },
  });
  enqueue({
    kind: "performance",
    metric: "query_duration_ms",
    client_session_id: observabilitySessionId(),
    component: "sql_server",
    value: status.elapsed_ms,
    unit: "ms",
    outcome: "success",
  });
  try {
    addQueryHistory({
      sql: source,
      database: useConnectionStore.getState().database,
      row_count: response.row_count,
      elapsed_ms: response.elapsed_ms,
      warnings: current.warnings,
    });
  } catch {
    // Browser-local history is optional and cannot invalidate a successful run.
  }
    return true;
  } finally {
    finishCriticalOperation();
  }
}

/**
 * Execute external named parameters through the parser-owned marker map. The
 * submitted values remain request-local and are never copied into SQL, history,
 * telemetry, source hashes, or the workspace payload.
 */
export async function executeParameterizedCanvasQuery(
  sessionId: string,
  signal?: AbortSignal
): Promise<boolean> {
  const initial = useCanvasStore.getState();
  const source = initial.sql;
  if (!source) throw new Error("There is no applied query to run.");
  if (initial.sqlDirty) throw new Error("Apply the current SQL before running it.");
  const parameterState = useParameterStore.getState();
  if (parameterState.definitions.length === 0) {
    throw new Error("Define every external parameter before running this query.");
  }
  if (
    parameterState.selectedProfileId
    && parameterState.selectedProfileRevision === null
  ) {
    throw new Error(
      "The selected parameter profile has not been revalidated for this database context."
    );
  }

  const finishCriticalOperation = beginCriticalOperation("query");
  try {
    const run = await api.runParameterizedQuery(sessionId, {
      sql: source,
      consistency_mode: initial.consistencyMode,
      definitions: parameterState.definitions,
      values: (
        parameterState.selectedProfileId
        && !parameterState.selectedProfileDirty
      )
        ? {}
        : parameterState.values,
      parameter_profile_id: parameterState.selectedProfileDirty
        ? null
        : parameterState.selectedProfileId,
      parameter_profile_revision: parameterState.selectedProfileDirty
        ? null
        : parameterState.selectedProfileRevision,
    }, signal);
    let status = run;
    const cancel = () => {
      void api.cancelQueryRun(sessionId, run.id).catch(() => undefined);
    };
    signal?.addEventListener("abort", cancel, { once: true });
    try {
      while (["queued", "running", "cancelling"].includes(status.status)) {
        await wait(250, signal);
        status = await api.queryRun(sessionId, run.id);
      }
    } finally {
      signal?.removeEventListener("abort", cancel);
    }
    if (status.status === "cancelled") {
      throw new DOMException("Query was cancelled.", "AbortError");
    }
    if (status.status !== "completed") {
      throw new Error(status.message || "The parameterized query did not complete.");
    }
    const rows: unknown[][] = [];
    let cursor: number | null = status.page_count > 0 ? 0 : null;
    let columns = status.columns;
    while (cursor !== null) {
      const page = await api.queryRunPage(sessionId, run.id, cursor);
      columns = page.columns;
      rows.push(...page.rows);
      cursor = page.next_cursor;
    }
    const current = useCanvasStore.getState();
    if (signal?.aborted || current.sql !== source || current.sqlDirty) return false;
    current.setResults({
      run_id: run.id,
      success: true,
      message: status.message,
      columns,
      rows,
      row_count: status.row_count,
      truncated: status.truncated,
      truncation_reason: status.truncation_reason,
      elapsed_ms: status.elapsed_ms,
    });
    useParameterStore.getState().setValidationMessage(
      `Database verified and bound ${parameterState.definitions.length} logical parameter(s).`
    );
    recordActivity("query_completed", {
      workspace: "query_builder",
      outcome: "success",
      workflow_key: "parameterized-query",
      duration_ms: status.elapsed_ms,
      detail: {
        row_count: status.row_count,
        truncated: status.truncated,
        parameter_count: parameterState.definitions.length,
      },
    });
    try {
      addQueryHistory({
        sql: source,
        database: useConnectionStore.getState().database,
        row_count: status.row_count,
        elapsed_ms: status.elapsed_ms,
        warnings: current.warnings,
      });
    } catch {
      // Browser-local source history never contains parameter values.
    }
    return true;
  } finally {
    finishCriticalOperation();
  }
}
