"use client";

import * as React from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Loader2,
  ScanSearch,
  Square,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  AccuracyCheckCode,
  AccuracyPreflightRequest,
  AccuracyPreflightResponse,
  AccuracyRun,
} from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";

const CHECKS: Array<{ code: AccuracyCheckCode; label: string }> = [
  { code: "join_cardinality", label: "Join cardinality" },
  { code: "grain_key_coverage", label: "Grain key coverage" },
  { code: "outer_join_filter", label: "Outer-join filter loss" },
  { code: "distinct_masking", label: "DISTINCT masking" },
  { code: "aggregate_multiplication", label: "Aggregate multiplication" },
];

const TERMINAL_RUNS = new Set<AccuracyRun["status"]>([
  "succeeded",
  "failed",
  "cancelled",
  "stale",
]);

export default function QueryAccuracyPanel() {
  const sql = useCanvasStore((state) => state.sql);
  const sqlDirty = useCanvasStore((state) => state.sqlDirty);
  const document = useCanvasStore((state) => state.document);
  const validation = useCanvasStore((state) => state.validation);
  const consistencyMode = useCanvasStore((state) => state.consistencyMode);
  const sessionId = useConnectionStore((state) => state.sessionId);
  const activeId = useWorkspaceIndexStore((state) => state.activeId);
  const workspace = useWorkspaceIndexStore((state) => (
    state.workspaces.find((item) => item.id === state.activeId)
  ));
  const [expanded, setExpanded] = React.useState(false);
  const [mode, setMode] = React.useState<"static" | "exact">("static");
  const [checks, setChecks] = React.useState<AccuracyCheckCode[]>([
    "join_cardinality",
    "grain_key_coverage",
    "outer_join_filter",
    "distinct_masking",
    "aggregate_multiplication",
  ]);
  const [grain, setGrain] = React.useState<number[]>([]);
  const [measures, setMeasures] = React.useState<number[]>([]);
  const [report, setReport] = React.useState<AccuracyPreflightResponse | null>(null);
  const [exactRequest, setExactRequest] = React.useState<AccuracyPreflightRequest | null>(null);
  const [confirmation, setConfirmation] = React.useState("");
  const [run, setRun] = React.useState<AccuracyRun | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const outputs = validation?.output_columns.length
    ? validation.output_columns
    : document?.projections.map((projection, index) => ({
      ordinal: index + 1,
      name: projection.output_name || projection.expression,
    })) ?? [];
  const activeRunId = run?.id;
  const activeRunStatus = run?.status;

  React.useEffect(() => {
    setReport(null);
    setExactRequest(null);
    setConfirmation("");
    setRun(null);
  }, [document?.source_hash]);

  React.useEffect(() => {
    if (
      !sessionId
      || !activeRunId
      || !activeRunStatus
      || TERMINAL_RUNS.has(activeRunStatus)
    ) return;
    const controller = new AbortController();
    let timer: number | undefined;
    const poll = async () => {
      try {
        const next = await api.queryAccuracyGetRun(
          sessionId,
          activeRunId,
          controller.signal
        );
        setRun(next);
        if (!TERMINAL_RUNS.has(next.status)) {
          timer = window.setTimeout(() => void poll(), 750);
        }
      } catch (caught) {
        if (controller.signal.aborted) return;
        setError(caught instanceof ApiError
          ? caught.message
          : "The exact observation status could not be refreshed.");
      }
    };
    timer = window.setTimeout(() => void poll(), 350);
    return () => {
      controller.abort();
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [activeRunId, activeRunStatus, sessionId]);

  const toggle = (
    setter: React.Dispatch<React.SetStateAction<number[]>>,
    ordinal: number
  ) => setter((current) => current.includes(ordinal)
    ? current.filter((item) => item !== ordinal)
    : [...current, ordinal].sort((left, right) => left - right));

  const buildRequest = (): AccuracyPreflightRequest | null => {
    if (!sessionId || !sql || sqlDirty || !document?.source_hash) {
      setError("Apply and database-validate the current SQL before running accuracy checks.");
      return null;
    }
    if (mode === "exact" && grain.length === 0) {
      setError("Choose at least one expected-grain output for an exact observation.");
      return null;
    }
    if (mode === "exact" && consistencyMode !== "exact") {
      setError("Exact observation requires exact read consistency; NOLOCK mode is not eligible.");
      return null;
    }
    return {
      sql,
      source_hash: document.source_hash,
      consistency_mode: consistencyMode,
      workspace_id: activeId,
      query_revision: workspace?.revision,
      intent: {
        expected_grain_ordinals: grain,
        measure_ordinals: measures,
        checks,
        observation_mode: mode,
      },
    };
  };

  const analyze = async () => {
    const request = buildRequest();
    if (!sessionId || !request) return;
    setLoading(true);
    setError(null);
    setReport(null);
    setRun(null);
    setConfirmation("");
    try {
      const next = await api.queryAccuracyPreflight(sessionId, request);
      setReport(next);
      setExactRequest(mode === "exact" ? request : null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Accuracy preflight failed.");
    } finally {
      setLoading(false);
    }
  };

  const startExactRun = async () => {
    if (!sessionId || !report || !exactRequest) return;
    setLoading(true);
    setError(null);
    try {
      const confirmed = await api.queryAccuracyConfirm(sessionId, {
        preflight_id: report.preflight_id,
        phrase: confirmation,
      });
      const started = await api.queryAccuracyCreateRun(sessionId, {
        ...exactRequest,
        preflight_id: report.preflight_id,
        confirmation_token: confirmed.token,
      });
      setRun(started);
      setConfirmation("");
    } catch (caught) {
      setError(caught instanceof ApiError
        ? caught.message
        : "The exact observation could not be started.");
    } finally {
      setLoading(false);
    }
  };

  const cancelExactRun = async () => {
    if (!sessionId || !run || TERMINAL_RUNS.has(run.status)) return;
    setLoading(true);
    setError(null);
    try {
      setRun(await api.queryAccuracyCancelRun(sessionId, run.id));
    } catch (caught) {
      setError(caught instanceof ApiError
        ? caught.message
        : "The exact observation could not be cancelled.");
    } finally {
      setLoading(false);
    }
  };

  const displayedGate = run?.gate_state ?? report?.gate_state;

  return (
    <section className="shrink-0 border-b border-border bg-card/30" aria-label="Query Accuracy Gate">
      <button type="button" className="flex w-full items-center gap-2 px-2 py-1 text-left text-[11px] font-medium" onClick={() => setExpanded((value) => !value)} aria-expanded={expanded}>
        {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        <ScanSearch className="h-3 w-3" />Query Accuracy Gate
        {displayedGate && <Badge variant="outline" className={displayedGate === "passed_supported_checks" ? "border-emerald-700 text-emerald-300" : "border-amber-700 text-amber-300"}>{displayedGate.replaceAll("_", " ")}</Badge>}
        <span className="ml-auto text-muted-foreground">Evidence is scoped; it does not prove business correctness</span>
      </button>
      {expanded && (
        <div className="max-h-96 overflow-auto border-t border-border p-2 text-[11px]">
          <div className="grid gap-2 lg:grid-cols-[1fr_1.5fr]">
            <div>
              <div className="mb-2 flex items-end gap-2">
                <label className="min-w-44">
                  <span className="mb-1 block font-medium">Evidence mode</span>
                  <Select aria-label="Accuracy evidence mode" className="h-7 text-[11px]" value={mode} onChange={(event) => {
                    setMode(event.target.value as "static" | "exact");
                    setReport(null);
                    setRun(null);
                    setConfirmation("");
                  }}>
                    <option value="static">Static/catalog preflight</option>
                    <option value="exact">Exact covered-grain observation</option>
                  </Select>
                </label>
              </div>
              <p className="mb-1 font-medium">Checks</p>
              <div className="flex flex-wrap gap-2">
                {CHECKS.map((item) => (
                  <label key={item.code} className="flex items-center gap-1">
                    <input type="checkbox" checked={checks.includes(item.code)} onChange={() => setChecks((current) => current.includes(item.code) ? current.filter((code) => code !== item.code) : [...current, item.code])} />
                    {item.label}
                  </label>
                ))}
              </div>
              <Button size="sm" className="mt-2 h-6 gap-1 text-[11px]" onClick={() => void analyze()} disabled={loading || checks.length === 0 || sqlDirty || !sql}>
                {loading ? <Loader2 className="h-3 w-3 animate-spin" /> : <ScanSearch className="h-3 w-3" />}
                {mode === "exact" ? "Preflight exact observation" : "Run static preflight"}
              </Button>
              {error && <p role="alert" className="mt-1 flex items-center gap-1 text-red-300"><AlertTriangle className="h-3 w-3 shrink-0" />{error}</p>}
            </div>
            <div>
              <p className="mb-1 font-medium">Optional declared output intent</p>
              {outputs.length === 0 ? (
                <p className="text-muted-foreground">Validate the query to choose expected grain and measures by stable output ordinal.</p>
              ) : (
                <div className="max-h-28 overflow-auto rounded border border-border">
                  {outputs.map((output) => (
                    <div key={output.ordinal} className="grid grid-cols-[minmax(0,1fr)_auto_auto] gap-3 border-b border-border/60 px-2 py-1 last:border-0">
                      <span className="truncate">{output.ordinal}: {output.name || "(unnamed output)"}</span>
                      <label><input type="checkbox" checked={grain.includes(output.ordinal)} onChange={() => toggle(setGrain, output.ordinal)} /> expected grain</label>
                      <label><input type="checkbox" checked={measures.includes(output.ordinal)} onChange={() => toggle(setMeasures, output.ordinal)} /> measure</label>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {report && (
            <div className="mt-2 rounded border border-border">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-2 py-1">
                <Badge variant="secondary">static/catalog evidence</Badge>
                <span>{report.coverage.passed_supported_checks} supported checks passed</span>
                <span>{report.coverage.warning_checks} warnings</span>
                <span>{report.coverage.unresolved_checks} unresolved</span>
                <span>{report.coverage.classified_joins} of {report.coverage.total_joins} joins classified</span>
                <span>population not observed by preflight</span>
              </div>
              <div className="grid gap-2 p-2 lg:grid-cols-2">
                <div>
                  <p className="font-medium">Check coverage</p>
                  {report.checks.map((check) => (
                    <div key={check.code} className="mt-1 rounded bg-card p-1.5">
                      <span className="font-medium">{check.code.replaceAll("_", " ")}</span>: {check.status.replaceAll("_", " ")}
                      {check.limitations.map((limitation) => <p key={limitation} className="text-muted-foreground">{limitation}</p>)}
                    </div>
                  ))}
                </div>
                <div>
                  <p className="font-medium">Join classifications</p>
                  {report.joins.length === 0 && <p className="text-muted-foreground">No supported join edge was classified.</p>}
                  {report.joins.map((join) => (
                    <div key={join.join_id} className="mt-1 rounded bg-card p-1.5">
                      {join.source_node_id} → {join.target_node_id}: <strong>{join.classification.replaceAll("_", " ")}</strong>
                      <span> · {join.trusted === true ? "trusted metadata" : join.trusted === false ? "untrusted metadata" : "trust unresolved"}</span>
                    </div>
                  ))}
                </div>
              </div>
              {report.findings.map((finding) => (
                <button
                  type="button"
                  key={finding.id}
                  className="block w-full border-t border-border px-2 py-1.5 text-left hover:bg-accent/30"
                  onClick={() => {
                    const span = finding.source_span;
                    if (span) window.dispatchEvent(new CustomEvent(
                      "vsb:navigate-sql-span",
                      { detail: { start: span.start_offset, length: span.length } }
                    ));
                  }}
                >
                  <span className={finding.severity === "error" ? "text-red-300" : "text-amber-300"}>{finding.code} · {finding.evidence_status.replaceAll("_", " ")}</span>
                  <p>{finding.explanation}</p>
                  {finding.remediation && <p className="text-muted-foreground">{finding.remediation}</p>}
                  {finding.limitations.map((limitation) => <p key={limitation} className="text-muted-foreground">{limitation}</p>)}
                </button>
              ))}

              {mode === "exact" && !run && (
                <div className="border-t border-border bg-amber-950/20 p-2">
                  <p className="font-medium text-amber-200">Exact observation executes one provider-owned aggregate query.</p>
                  <p className="text-amber-100">
                    It can scan the full covered SELECT population, may consume database resources,
                    times out after {report.runtime_observation.timeout_seconds} seconds, and returns only six aggregate counts—never row keys or values.
                  </p>
                  {!report.runtime_observation.supported ? (
                    <p className="mt-1 text-amber-200">{report.runtime_observation.reason}</p>
                  ) : (
                    <div className="mt-2 flex flex-wrap items-end gap-2">
                      <label className="min-w-72 flex-1">
                        <span className="mb-1 block">Type the exact confirmation phrase:</span>
                        <code className="mb-1 block select-all break-all text-amber-100">{report.runtime_observation.confirmation_phrase}</code>
                        <Input
                          aria-label="Exact observation confirmation phrase"
                          className="h-7 text-[11px]"
                          value={confirmation}
                          onChange={(event) => setConfirmation(event.target.value)}
                          autoComplete="off"
                        />
                      </label>
                      <Button
                        size="sm"
                        className="h-7"
                        disabled={loading || confirmation !== report.runtime_observation.confirmation_phrase}
                        onClick={() => void startExactRun()}
                      >
                        {loading && <Loader2 className="mr-1 h-3 w-3 animate-spin" />}
                        Confirm and observe
                      </Button>
                    </div>
                  )}
                </div>
              )}

              {run && (
                <div className="border-t border-border p-2" aria-live="polite">
                  <div className="flex items-center gap-2">
                    <Badge variant="outline">{run.status}</Badge>
                    <span>{run.message}</span>
                    {!TERMINAL_RUNS.has(run.status) && (
                      <Button size="sm" variant="outline" className="ml-auto h-6 gap-1" disabled={loading} onClick={() => void cancelExactRun()}>
                        <Square className="h-3 w-3" />Cancel
                      </Button>
                    )}
                  </div>
                  {run.metrics.length > 0 && (
                    <div className="mt-2 grid gap-1 sm:grid-cols-2 lg:grid-cols-3">
                      {run.metrics.map((item) => (
                        <div key={item.code} className="rounded bg-card p-1.5">
                          <span className="block text-muted-foreground">{item.code.replaceAll("_", " ")}</span>
                          <strong>{item.value.toLocaleString()} {item.unit}</strong>
                        </div>
                      ))}
                    </div>
                  )}
                  {run.coverage && (
                    <p className="mt-2 text-muted-foreground">
                      Observed exactly {run.coverage.tested_rows.toLocaleString()} covered rows at {new Date(run.coverage.captured_at).toLocaleString()}.
                      No row values were returned.
                    </p>
                  )}
                  {run.error_code && <p className="mt-1 text-red-300">{run.error_code}</p>}
                </div>
              )}

              <div className="border-t border-border bg-amber-950/20 p-2 text-amber-200">
                “Passed supported checks” means only the listed structural checks passed with the stated evidence and scope. It is not an accuracy percentage and does not establish that the business answer is correct. {report.runtime_observation.reason}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
