"use client";

import * as React from "react";
import {
  Activity,
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  GitCompare,
  Loader2,
  Search,
  Trash2,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  PerformanceCapabilityReport,
  PerformanceActualPlanPreflightResponse,
  PerformanceActualPlanResponse,
  PerformanceComparisonMetricName,
  PerformanceComparisonResponse,
  PerformanceEstimatedPlanResponse,
  PerformanceHistorySummary,
  PerformanceQueryStoreMatchResponse,
} from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";

function metric(value: { available: boolean; value?: number | null; unit: string }) {
  return value.available && value.value !== null && value.value !== undefined
    ? `${value.value.toLocaleString()} ${value.unit.replace("_", " ")}`
    : "unavailable";
}

export default function QueryPerformancePanel() {
  const sql = useCanvasStore((state) => state.sql);
  const sqlDirty = useCanvasStore((state) => state.sqlDirty);
  const document = useCanvasStore((state) => state.document);
  const consistencyMode = useCanvasStore((state) => state.consistencyMode);
  const sessionId = useConnectionStore((state) => state.sessionId);
  const activeId = useWorkspaceIndexStore((state) => state.activeId);
  const workspace = useWorkspaceIndexStore((state) => (
    state.workspaces.find((item) => item.id === state.activeId)
  ));
  const [expanded, setExpanded] = React.useState(false);
  const [loading, setLoading] = React.useState(false);
  const [capabilities, setCapabilities] = React.useState<PerformanceCapabilityReport | null>(null);
  const [capture, setCapture] = React.useState<PerformanceEstimatedPlanResponse | null>(null);
  const [actualPreflight, setActualPreflight] = React.useState<PerformanceActualPlanPreflightResponse | null>(null);
  const [actualPhrase, setActualPhrase] = React.useState("");
  const [actualCapture, setActualCapture] = React.useState<PerformanceActualPlanResponse | null>(null);
  const [queryStoreMatch, setQueryStoreMatch] = React.useState<PerformanceQueryStoreMatchResponse | null>(null);
  const [selectedQueryStoreCandidate, setSelectedQueryStoreCandidate] = React.useState("");
  const [history, setHistory] = React.useState<PerformanceHistorySummary[]>([]);
  const [left, setLeft] = React.useState("");
  const [right, setRight] = React.useState("");
  const [comparisonMetric, setComparisonMetric] = React.useState<PerformanceComparisonMetricName>("statement_estimated_subtree_cost");
  const [comparison, setComparison] = React.useState<PerformanceComparisonResponse | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const refresh = React.useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    setError(null);
    try {
      const [nextCapabilities, nextHistory] = await Promise.all([
        api.queryPerformanceCapabilities(sessionId),
        api.queryPerformanceHistory(sessionId, 50),
      ]);
      setCapabilities(nextCapabilities);
      setHistory(nextHistory.items);
      setLeft((value) => value || nextHistory.items[1]?.capture_id || "");
      setRight((value) => value || nextHistory.items[0]?.capture_id || "");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Performance Lab could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  React.useEffect(() => {
    if (expanded) void refresh();
  }, [expanded, refresh]);

  const request = React.useMemo(() => ({
    sql,
    source_hash: document?.source_hash ?? "",
    consistency_mode: consistencyMode,
    workspace_id: activeId,
    query_revision: workspace?.revision,
  }), [activeId, consistencyMode, document?.source_hash, sql, workspace?.revision]);

  const captureEstimated = async () => {
    if (!sessionId || !sql || sqlDirty || !document?.source_hash) {
      setError("Apply and database-validate the current SQL before requesting an estimated plan.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const response = await api.queryPerformanceEstimatedPlan(sessionId, request);
      setCapture(response);
      await refresh();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Estimated plan capture failed.");
    } finally {
      setLoading(false);
    }
  };

  const prepareActual = async () => {
    if (!sessionId || !sql || sqlDirty || !document?.source_hash) {
      setError("Apply and database-validate the current SQL before preparing an actual plan.");
      return;
    }
    setLoading(true);
    setError(null);
    setActualCapture(null);
    try {
      setActualPreflight(
        await api.queryPerformanceActualPlanPreflight(
          sessionId,
          { ...request, max_rows: 10_000 }
        )
      );
      setActualPhrase("");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Actual-plan preflight failed.");
    } finally {
      setLoading(false);
    }
  };

  const captureActual = async () => {
    if (!sessionId || !actualPreflight) return;
    setLoading(true);
    setError(null);
    try {
      const confirmation = await api.confirmQueryPerformanceActualPlan(
        sessionId,
        actualPreflight.preflight_id,
        actualPhrase
      );
      const response = await api.queryPerformanceActualPlan(
        sessionId,
        {
          ...request,
          max_rows: actualPreflight.max_rows,
          preflight_id: actualPreflight.preflight_id,
          confirmation_token: confirmation.token,
        }
      );
      setActualCapture(response);
      setActualPreflight(null);
      setActualPhrase("");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Actual plan capture failed.");
    } finally {
      setLoading(false);
    }
  };

  const matchQueryStore = async () => {
    if (!sessionId || !sql || sqlDirty || !document?.source_hash) {
      setError("Apply and database-validate the current SQL before matching Query Store.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const response = await api.queryPerformanceQueryStoreMatches(
        sessionId,
        { ...request, max_candidates: 20 }
      );
      setQueryStoreMatch(response);
      setSelectedQueryStoreCandidate(
        response.auto_linked
          ? response.candidates[0]?.candidate_id ?? ""
          : ""
      );
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Query Store matching failed.");
    } finally {
      setLoading(false);
    }
  };

  const loadHistory = async (captureId: string) => {
    if (!sessionId) return;
    setLoading(true);
    setError(null);
    try {
      const detail = await api.queryPerformanceHistoryDetail(sessionId, captureId);
      setCapture(detail.capture);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The retained capture could not be opened.");
    } finally {
      setLoading(false);
    }
  };

  const compare = async () => {
    if (!sessionId || !left || !right || left === right) {
      setError("Choose two different compatible captures.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setComparison(await api.compareQueryPerformanceHistory(sessionId, {
        left_capture_id: left,
        right_capture_id: right,
        selected_metric: comparisonMetric,
      }));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The captures could not be compared.");
    } finally {
      setLoading(false);
    }
  };

  const remove = async (captureId: string) => {
    if (!sessionId || !window.confirm("Delete this encrypted performance capture?")) return;
    try {
      await api.deleteQueryPerformanceHistory(sessionId, captureId);
      if (capture?.capture_id === captureId) setCapture(null);
      await refresh();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The capture could not be deleted.");
    }
  };

  const estimatedCapability = capabilities?.capabilities.estimated_plan;
  const actualCapability = capabilities?.capabilities.actual_plan;
  const queryStoreCapability = capabilities?.capabilities.query_store;
  return (
    <section className="shrink-0 border-b border-border bg-card/30" aria-label="Query Performance Lab">
      <button type="button" className="flex w-full items-center gap-2 px-2 py-1 text-left text-[11px] font-medium" onClick={() => setExpanded((value) => !value)} aria-expanded={expanded}>
        {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        <Activity className="h-3 w-3" />Query Performance Lab
        {capture && <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">{capture.status} estimated plan</Badge>}
        <span className="ml-auto text-muted-foreground">Evidence-labelled; ordinary Run is unchanged</span>
      </button>
      {expanded && (
        <div className="max-h-80 overflow-auto border-t border-border p-2 text-[11px]">
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" className="h-6 gap-1 text-[11px]" onClick={() => void captureEstimated()} disabled={loading || !estimatedCapability?.available || sqlDirty || !sql}>
              {loading ? <Loader2 className="h-3 w-3 animate-spin" /> : <Activity className="h-3 w-3" />}
              Capture estimated plan
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="h-6 gap-1 text-[11px]"
              onClick={() => void prepareActual()}
              disabled={loading || !actualCapability?.available || sqlDirty || !sql}
              title={actualCapability?.reason || "Executes the read-only query only after exact confirmation."}
            >
              <Activity className="h-3 w-3" />
              Prepare actual capture
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="h-6 gap-1 text-[11px]"
              onClick={() => void matchQueryStore()}
              disabled={loading || !queryStoreCapability?.available || sqlDirty || !sql}
              title={queryStoreCapability?.reason || "Finds exact-text historical aggregate candidates without returning stored query text."}
            >
              <Search className="h-3 w-3" />
              Match Query Store
            </Button>
            {estimatedCapability && (
              <Badge variant="outline" className={estimatedCapability.available ? "border-emerald-700 text-emerald-300" : "border-amber-700 text-amber-300"}>
                SHOWPLAN: {estimatedCapability.status}
              </Badge>
            )}
            {actualCapability && (
              <Badge variant="outline" className={actualCapability.available ? "border-emerald-700 text-emerald-300" : "border-amber-700 text-amber-300"}>
                actual: {actualCapability.status}
              </Badge>
            )}
            {queryStoreCapability && (
              <Badge variant="outline" className={queryStoreCapability.available ? "border-emerald-700 text-emerald-300" : "border-amber-700 text-amber-300"}>
                Query Store: {queryStoreCapability.status}
              </Badge>
            )}
            {capabilities && (
              <>
                <span>{capabilities.edition} · compatibility {capabilities.compatibility_level ?? "unknown"}</span>
                <span>timeout {capabilities.limits.estimated_timeout_seconds}s</span>
                <span>plan cap {(capabilities.limits.max_plan_bytes / 1_048_576).toFixed(1)} MB</span>
              </>
            )}
          </div>
          {error && <p className="mt-2 flex items-center gap-1 text-red-300"><AlertTriangle className="h-3 w-3" />{error}</p>}

          {actualPreflight && (
            <div className="mt-2 rounded border border-amber-700 bg-amber-950/20 p-2">
              <p className="font-medium text-amber-200">Actual-plan execution confirmation</p>
              <p>
                {actualPreflight.environment} · {actualPreflight.binding.database_name} ·
                timeout {actualPreflight.timeout_seconds}s · row ceiling {actualPreflight.max_rows.toLocaleString()} ·
                plan ceiling {(actualPreflight.max_plan_bytes / 1_048_576).toFixed(1)} MB
              </p>
              <p className="mt-1 font-mono text-[10px]">
                source {actualPreflight.source_hash} · revision {actualPreflight.query_revision ?? "unbound"}
              </p>
              {actualPreflight.accessed_objects.length > 0 && (
                <p>Objects: {actualPreflight.accessed_objects.join(", ")}</p>
              )}
              {actualPreflight.warnings.map((warning) => (
                <p key={warning} className="text-amber-200">{warning}</p>
              ))}
              <label className="mt-2 block">
                Type <code>{actualPreflight.confirmation_phrase}</code>
                <Input
                  aria-label="Actual-plan confirmation phrase"
                  value={actualPhrase}
                  onChange={(event) => setActualPhrase(event.target.value)}
                  autoComplete="off"
                  className="mt-1 h-7 font-mono text-[11px]"
                />
              </label>
              <div className="mt-2 flex gap-2">
                <Button
                  size="sm"
                  className="h-6 text-[11px]"
                  disabled={loading || actualPhrase !== actualPreflight.confirmation_phrase}
                  onClick={() => void captureActual()}
                >
                  Confirm and execute actual capture
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-6 text-[11px]"
                  onClick={() => {
                    setActualPreflight(null);
                    setActualPhrase("");
                  }}
                >
                  Discard
                </Button>
              </div>
            </div>
          )}

          {actualCapture && (
            <div className="mt-2 rounded border border-border p-2">
              <div className="flex flex-wrap gap-2">
                <Badge variant="outline">observed actual plan</Badge>
                <span>{actualCapture.result_rows_observed.toLocaleString()} rows drained</span>
                <span>0 values retained</span>
                <span>{actualCapture.client_elapsed_ms.toFixed(1)} ms client elapsed</span>
                <span>{actualCapture.plan.total_operator_count} operators</span>
                <span>STATISTICS XML reset {actualCapture.statistics_xml_reset_succeeded ? "confirmed" : "unconfirmed; connection discarded"}</span>
              </div>
              <table className="mt-1 w-full border-collapse" aria-label="Actual plan operators">
                <thead><tr className="text-left"><th>Node</th><th>Operator</th><th>Estimated rows</th><th>Actual rows</th><th>Executions</th><th>Elapsed</th><th>Reads</th></tr></thead>
                <tbody>
                  {actualCapture.plan.operators.slice(0, 1000).map((operator) => (
                    <tr key={operator.id} className="border-t border-border/60">
                      <td className="py-1 font-mono">{operator.node_id}</td>
                      <td>{operator.physical_op || operator.logical_op || "Unknown operator"}</td>
                      <td>{metric(operator.estimated_rows)}</td>
                      <td>{metric(operator.actual_rows)}</td>
                      <td>{metric(operator.actual_executions)}</td>
                      <td>{metric(operator.elapsed_ms)}</td>
                      <td>{metric(operator.logical_reads)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-1 text-amber-300">
                This is one approved observation, not a prediction or root-cause claim. It is not retained in history.
              </p>
            </div>
          )}

          {queryStoreMatch && (
            <div className="mt-2 rounded border border-border p-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline">Query Store · {queryStoreMatch.status}</Badge>
                <span>{queryStoreMatch.history_days}-day aggregate window</span>
                <span>{queryStoreMatch.candidates.length} candidate(s)</span>
                <span>stored query text not returned</span>
              </div>
              {queryStoreMatch.status === "no_match" && (
                <p className="mt-1 text-muted-foreground">
                  No exact stored-text candidate was found. Query Store normalization, SET context, whitespace, or retention may differ.
                </p>
              )}
              {queryStoreMatch.candidates.map((candidate) => (
                <label
                  key={candidate.candidate_id}
                  className="mt-1 flex cursor-pointer gap-2 rounded border border-border p-2"
                >
                  <input
                    type="radio"
                    name="query-store-candidate"
                    checked={selectedQueryStoreCandidate === candidate.candidate_id}
                    onChange={() => setSelectedQueryStoreCandidate(candidate.candidate_id)}
                  />
                  <span>
                    <strong>Query Store ID {candidate.query_id}</strong> · {candidate.plan_count} plan(s) · {candidate.execution_count.toLocaleString()} executions ·
                    average duration {candidate.avg_duration_ms === null || candidate.avg_duration_ms === undefined ? "unavailable" : `${candidate.avg_duration_ms.toFixed(2)} ms`} ·
                    CPU {candidate.avg_cpu_ms === null || candidate.avg_cpu_ms === undefined ? "unavailable" : `${candidate.avg_cpu_ms.toFixed(2)} ms`}
                    {candidate.waits.length > 0 && (
                      <span className="block text-muted-foreground">
                        Wait aggregates: {candidate.waits.map((wait) => `${wait.category} ${wait.total_wait_ms.toFixed(1)} ms`).join(", ")}
                      </span>
                    )}
                  </span>
                </label>
              ))}
              {queryStoreMatch.status === "ambiguous" && !selectedQueryStoreCandidate && (
                <p className="mt-1 text-amber-300">
                  Multiple database-local identities match exactly. Nothing is linked until you select one.
                </p>
              )}
              <p className="mt-1 text-muted-foreground">
                Query Store metrics are historical aggregates and do not describe the current run.
              </p>
            </div>
          )}

          {capture && (
            <div className="mt-2 rounded border border-border">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-2 py-1">
                <Badge variant="outline">estimated · non-executing</Badge>
                <span>0 result rows</span>
                <span>{capture.plan.total_operator_count} operators</span>
                <span>{(capture.plan.size_bytes / 1024).toFixed(1)} KB</span>
                <span>connection {capture.connection_disposition}</span>
                <span>SHOWPLAN reset {capture.showplan_reset_succeeded ? "confirmed" : "failed"}</span>
                {capture.plan.statement && (
                  <>
                    <span>rows {metric(capture.plan.statement.estimated_rows)}</span>
                    <span>subtree cost {metric(capture.plan.statement.estimated_subtree_cost)}</span>
                  </>
                )}
              </div>
              {capture.plan.diagnostics.map((item) => (
                <p key={`${item.code}-${item.message}`} className="px-2 py-1 text-amber-300">{item.code}: {item.message}</p>
              ))}
              <table className="w-full border-collapse" aria-label="Estimated plan operators">
                <thead><tr className="text-left"><th className="px-2 py-1">Node</th><th>Operator</th><th>Object</th><th>Estimated rows</th><th>Cost</th><th>Evidence</th></tr></thead>
                <tbody>
                  {capture.plan.operators.slice(0, 1000).map((operator) => (
                    <tr
                      key={operator.id}
                      className="cursor-pointer border-t border-border/60 hover:bg-accent/40"
                      onClick={() => {
                        const span = capture.plan.statement?.source_span;
                        if (span) window.dispatchEvent(new CustomEvent(
                          "vsb:navigate-sql-span",
                          { detail: { start: span.start_offset, length: span.length } }
                        ));
                      }}
                    >
                      <td className="px-2 py-1 font-mono">{operator.node_id}</td>
                      <td>{operator.physical_op || operator.logical_op || "Unknown operator"}</td>
                      <td className="font-mono">{[operator.object?.schema, operator.object?.table, operator.object?.index].filter(Boolean).join(".") || "—"}</td>
                      <td>{metric(operator.estimated_rows)}</td>
                      <td>{metric(operator.estimated_subtree_cost)}</td>
                      <td>
                        estimated
                        {operator.parallel ? " · parallel" : ""}
                        {operator.warnings.length ? ` · ${operator.warnings.join(", ")}` : ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {capture.plan.operators.length > 1000 && <p className="border-t border-border p-2 text-muted-foreground">Showing the first 1,000 of {capture.plan.operators.length.toLocaleString()} normalized operators. The encrypted capture retains the bounded complete model.</p>}
              {capture.plan.missing_index_observations.map((observation, index) => (
                <div key={`${observation.object_name}-${index}`} className="border-t border-border p-2 text-amber-300">
                  Optimizer missing-index observation for {observation.object_name || "an unresolved object"}; impact {metric(observation.estimated_impact)}. {observation.limitation}
                </div>
              ))}
            </div>
          )}

          {history.length > 0 && (
            <div className="mt-2 grid gap-2 lg:grid-cols-[1fr_1fr]">
              <div className="rounded border border-border">
                <p className="border-b border-border px-2 py-1 font-medium">Encrypted estimated-plan history</p>
                {history.map((item) => (
                  <div key={item.capture_id} className="flex items-center gap-2 border-b border-border/60 px-2 py-1 last:border-0">
                    <button type="button" className="min-w-0 flex-1 text-left hover:underline" onClick={() => void loadHistory(item.capture_id)}>
                      <span className="block">{new Date(item.created_at).toLocaleString()} · {item.operator_count} operators · {item.status}</span>
                      <span className="block truncate font-mono text-[10px] text-muted-foreground">{item.source_hash.slice(0, 12)} · {item.plan_fingerprint.slice(0, 12)}</span>
                    </button>
                    <Button variant="ghost" size="sm" className="h-6 w-6 p-0" aria-label="Delete capture" onClick={() => void remove(item.capture_id)}><Trash2 className="h-3 w-3" /></Button>
                  </div>
                ))}
              </div>
              <div className="rounded border border-border p-2">
                <p className="mb-1 flex items-center gap-1 font-medium"><GitCompare className="h-3 w-3" />Compare retained estimates</p>
                <Select aria-label="Baseline capture" className="mb-1 h-6 w-full rounded border border-border bg-background" value={left} onChange={(event) => setLeft(event.target.value)}>
                  <option value="">Choose baseline</option>
                  {history.map((item) => <option key={item.capture_id} value={item.capture_id}>{new Date(item.created_at).toLocaleString()} · {item.source_hash.slice(0, 8)}</option>)}
                </Select>
                <Select aria-label="Comparison capture" className="mb-1 h-6 w-full rounded border border-border bg-background" value={right} onChange={(event) => setRight(event.target.value)}>
                  <option value="">Choose comparison</option>
                  {history.map((item) => <option key={item.capture_id} value={item.capture_id}>{new Date(item.created_at).toLocaleString()} · {item.source_hash.slice(0, 8)}</option>)}
                </Select>
                <Select aria-label="Comparison metric" className="mb-1 h-6 w-full rounded border border-border bg-background" value={comparisonMetric} onChange={(event) => setComparisonMetric(event.target.value as PerformanceComparisonMetricName)}>
                  <option value="statement_estimated_subtree_cost">Statement estimated subtree cost</option>
                  <option value="statement_estimated_rows">Statement estimated rows</option>
                  <option value="serial_desired_memory_kb">Serial desired memory</option>
                  <option value="degree_of_parallelism">Degree of parallelism</option>
                  <option value="operator_count">Operator count</option>
                </Select>
                <Button variant="outline" size="sm" className="h-6 text-[11px]" onClick={() => void compare()} disabled={loading || !left || !right || left === right}>Compare</Button>
                {comparison && (
                  <div className="mt-2 rounded bg-card p-2">
                    <p>{comparison.selected_metric}: {comparison.selected_metric_delta.status}</p>
                    <p>left {comparison.selected_metric_delta.left ?? "unavailable"} · right {comparison.selected_metric_delta.right ?? "unavailable"} · delta {comparison.selected_metric_delta.percent === null || comparison.selected_metric_delta.percent === undefined ? "unavailable" : `${comparison.selected_metric_delta.percent.toFixed(2)}%`}</p>
                    <p>structure {comparison.structure_status} · {comparison.total_operator_changes} operator changes</p>
                    <p className="text-amber-300">Assessment is not verified. Estimated cost alone is not observed performance, and no global score is produced.</p>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
