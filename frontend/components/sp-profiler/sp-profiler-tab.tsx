"use client";

import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Clock3,
  Code2,
  Database,
  Download,
  FileCode2,
  GitCompare,
  History,
  Loader2,
  Play,
  RefreshCw,
  Save,
  Search,
  ShieldAlert,
  Square,
  TableProperties,
  Upload,
} from "lucide-react";
import { api, downloadProfilerExport, streamProfilerEvents } from "@/lib/api";
import type {
  MetricValue,
  ProfileOperation,
  ProfilerCaptureTier,
  ProfilerExecutionMode,
  ProfilerFinding,
  ProfilerParameter,
  ProfilerParameterDefinition,
  ProfilerPlan,
  ProfilerPreflightRequest,
  ProfilerPreflightResult,
  ProfilerRun,
  ProfilerRunComparison,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useSpStore } from "@/stores/sp-store";
import { useFeatureStore } from "@/stores/feature-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import ProfilerTimeline from "./profiler-timeline";
import ProfilerSourceView from "./profiler-source";
import ProfilerPlanTree from "./profiler-plan";
import { consumeProfilerHandoff } from "@/lib/sp-profiler-handoff";
import SpParameterEditor, {
  type ParameterEditorItem,
  type ParameterEditorValue,
} from "@/components/sp/sp-parameter-editor";
import SpRegressionPanel from "./sp-regression-panel";

const TERMINAL = new Set([
  "completed",
  "failed",
  "cancelled",
  "timed_out",
  "interrupted",
]);
type ResultView = "overview" | "timeline" | "source" | "statements" | "plan" | "findings" | "history";
type SetupView = "source" | "run" | "timeline";

function formatMetric(metric: MetricValue) {
  if (metric.provenance === "unavailable" || metric.value == null) return "Unavailable";
  if (metric.unit === "bytes") {
    if (metric.value >= 1024 ** 3) return `${(metric.value / 1024 ** 3).toFixed(2)} GiB`;
    if (metric.value >= 1024 ** 2) return `${(metric.value / 1024 ** 2).toFixed(1)} MiB`;
    if (metric.value >= 1024) return `${(metric.value / 1024).toFixed(1)} KiB`;
  }
  return `${metric.value.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${metric.unit}`;
}

function MetricCard({
  label,
  metric,
  detail,
}: {
  label: string;
  metric: MetricValue;
  detail?: string;
}) {
  return (
    <div className="rounded-lg border bg-card p-3">
      <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="mt-1 text-lg font-semibold">{formatMetric(metric)}</p>
      <div className="mt-1 flex items-center gap-1">
        <Badge variant="outline" className="px-1.5 py-0 text-[9px]">{metric.provenance}</Badge>
        <span className="truncate text-[9px] text-muted-foreground" title={metric.unavailable_reason ?? detail}>
          {metric.unavailable_reason || detail || metric.scope}
        </span>
      </div>
    </div>
  );
}

function SimpleMetricCard({
  label,
  metric,
  hint,
}: {
  label: string;
  metric: MetricValue;
  hint: string;
}) {
  return (
    <div className="rounded-xl border bg-card p-4">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold">{formatMetric(metric)}</p>
      <p className="mt-1 text-[11px] text-muted-foreground">{hint}</p>
    </div>
  );
}

function ProfilerOverview({
  run,
  operations,
  findings,
  onOpenFinding,
  onOpenTimeline,
}: {
  run: ProfilerRun;
  operations: ProfileOperation[];
  findings: ProfilerFinding[];
  onOpenFinding: () => void;
  onOpenTimeline: () => void;
}) {
  const slowest = [...operations]
    .sort((left, right) => right.exclusive_ms - left.exclusive_ms)
    .slice(0, 10);
  const seriousFindings = findings.filter((finding) =>
    ["critical", "high", "medium"].includes(finding.severity)
  );
  const totalMs = Math.max(
    Number(run.total_elapsed.value ?? 0),
    run.server_execution_ms + run.client_drain_ms + run.unattributed_ms,
    0.01
  );
  const timeParts = [
    { label: "SQL Server execution", value: run.server_execution_ms, color: "bg-primary" },
    { label: "Result processing", value: run.client_drain_ms, color: "bg-sky-500" },
    { label: "Other / unattributed", value: run.unattributed_ms, color: "bg-muted-foreground" },
  ];

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-sm font-semibold">Complete run summary</h3>
        <p className="mt-1 text-[11px] text-muted-foreground">
          The profiler collected these automatically; no capture configuration was required.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <SimpleMetricCard
          label="Total time"
          metric={run.total_elapsed}
          hint="How long the complete procedure took"
        />
        <SimpleMetricCard
          label="CPU time"
          metric={run.cpu_time}
          hint="Time spent actively working on the CPU"
        />
        <SimpleMetricCard
          label="Wait time"
          metric={run.wait_time}
          hint="Time waiting for locks, I/O, memory, or workers"
        />
        <SimpleMetricCard
          label="Database reads"
          metric={run.logical_reads}
          hint="Higher reads can indicate expensive work"
        />
        <SimpleMetricCard
          label="Rows returned"
          metric={run.rows_returned}
          hint="Values are never stored by the profiler"
        />
      </div>

      <section className="rounded-xl border bg-card p-4">
        <h3 className="text-sm font-semibold">Time breakdown</h3>
        <div className="mt-3 space-y-3">
          {timeParts.map((part) => (
            <div key={part.label}>
              <div className="mb-1 flex items-center justify-between text-xs">
                <span>{part.label}</span>
                <strong>{part.value.toFixed(2)} ms</strong>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-muted">
                <div
                  className={`h-full rounded-full ${part.color}`}
                  style={{ width: `${Math.min(100, Math.max(0, part.value / totalMs * 100))}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className={`rounded-xl border p-4 ${
        seriousFindings.length
          ? "border-amber-500/40 bg-amber-500/5"
          : "border-emerald-500/40 bg-emerald-500/5"
      }`}>
        <div className="flex items-start gap-3">
          {seriousFindings.length
            ? <AlertTriangle className="mt-0.5 h-5 w-5 text-amber-500" />
            : <CheckCircle2 className="mt-0.5 h-5 w-5 text-emerald-500" />}
          <div className="min-w-0 flex-1">
            <h3 className="font-semibold">
              {seriousFindings.length
                ? `${seriousFindings.length} area${seriousFindings.length === 1 ? "" : "s"} worth checking`
                : "No important bottleneck was detected"}
            </h3>
            <p className="mt-1 text-xs text-muted-foreground">
              {seriousFindings[0]?.explanation
                ?? "The captured evidence did not cross the configured warning thresholds."}
            </p>
          </div>
          {findings.length > 0 && (
            <Button size="sm" variant="outline" onClick={onOpenFinding}>
              See slow areas
            </Button>
          )}
        </div>
      </section>

      <section className="overflow-hidden rounded-xl border bg-card">
        <div className="flex items-center border-b px-4 py-3">
          <div>
            <h3 className="text-sm font-semibold">Where time was spent</h3>
            <p className="text-[11px] text-muted-foreground">Top statements by their own execution time</p>
          </div>
          <Button className="ml-auto" size="sm" variant="ghost" onClick={onOpenTimeline}>
            Open timeline
          </Button>
        </div>
        {slowest.length === 0 ? (
          <p className="p-6 text-center text-sm text-muted-foreground">
            No statement-level timing was available for this capture.
          </p>
        ) : (
          <div className="divide-y">
            {slowest.map((operation, index) => (
              <div key={operation.id} className="grid grid-cols-[28px_minmax(0,1fr)_105px] items-center gap-3 px-4 py-3 text-xs">
                <span className="text-muted-foreground">{index + 1}</span>
                <span className="min-w-0">
                  <strong className="block truncate">{operation.label}</strong>
                  <span className="block truncate text-[10px] text-muted-foreground">{operation.kind}</span>
                </span>
                <span className="text-right">
                  <strong className="block">{operation.exclusive_ms.toFixed(2)} ms</strong>
                  <span className="text-[10px] text-muted-foreground">{operation.percent_total.toFixed(1)}% of total</span>
                </span>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function parseParameter(
  definition: ProfilerParameterDefinition,
  raw: ParameterEditorValue
): unknown {
  const type = definition.data_type.toLocaleLowerCase();
  if (definition.table_columns.length) {
    if (Array.isArray(raw)) {
      if (definition.table_columns.length !== 1) {
        throw new Error(`${definition.name} requires JSON rows for its multi-column table type.`);
      }
      const column = definition.table_columns[0].name;
      return raw
        .map((value) => value.trim())
        .filter(Boolean)
        .map((value) => ({ [column]: value }));
    }
    const parsed = JSON.parse(String(raw || "[]")) as unknown;
    if (!Array.isArray(parsed)) throw new Error(`${definition.name} must be a JSON array.`);
    return parsed;
  }
  if (raw == null) return null;
  if (Array.isArray(raw)) {
    throw new Error(`${definition.name} does not accept a list value.`);
  }
  if (raw.trim().toLocaleLowerCase() === "null") return null;
  if (type.includes("bit")) {
    if (["1", "true", "yes"].includes(raw.trim().toLocaleLowerCase())) return true;
    if (["0", "false", "no"].includes(raw.trim().toLocaleLowerCase())) return false;
    throw new Error(`${definition.name} must be true, false, 1, or 0.`);
  }
  if (/(?:^|\W)(?:tinyint|smallint|int|bigint|decimal|numeric|float|real|money|smallmoney)(?:\W|$)/.test(type)) {
    const value = Number(raw);
    if (!Number.isFinite(value)) throw new Error(`${definition.name} must be numeric.`);
    return value;
  }
  return raw;
}

function StatementTable({
  operations,
  selectedId,
  onSelect,
}: {
  operations: ProfileOperation[];
  selectedId: string | null;
  onSelect: (operation: ProfileOperation) => void;
}) {
  const parentRef = React.useRef<HTMLDivElement | null>(null);
  const [search, setSearch] = React.useState("");
  const [sort, setSort] = React.useState<"sequence" | "duration" | "count">("duration");
  const filtered = React.useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    const values = operations.filter((operation) =>
      !query || `${operation.label} ${operation.kind} ${operation.sql_text}`.toLocaleLowerCase().includes(query)
    );
    return values.sort((left, right) =>
      sort === "sequence"
        ? left.sequence - right.sequence
        : sort === "count"
          ? right.execution_count - left.execution_count
          : right.duration_ms - left.duration_ms
    );
  }, [operations, search, sort]);
  const virtual = useVirtualizer({
    count: filtered.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 43,
    overscan: 12,
  });
  return (
    <section className="overflow-hidden rounded-lg border bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b p-3">
        <div className="relative min-w-52 flex-1">
          <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
          <Input
            aria-label="Filter statements"
            className="h-8 pl-8 text-xs"
            placeholder="Filter statements"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <Select
          aria-label="Sort statements"
          className="h-8 w-44 text-xs"
          value={sort}
          onChange={(event) => setSort(event.target.value as typeof sort)}
        >
          <option value="duration">Longest duration</option>
          <option value="count">Most occurrences</option>
          <option value="sequence">Execution order</option>
        </Select>
        <Badge variant="secondary">{filtered.length.toLocaleString()} loaded</Badge>
      </div>
      <div className="grid grid-cols-[64px_minmax(220px,1fr)_110px_110px_90px] border-b bg-muted/50 px-3 py-2 text-[10px] font-semibold uppercase text-muted-foreground">
        <span>Seq</span><span>Statement</span><span>Duration</span><span>Exclusive</span><span>Count</span>
      </div>
      <div ref={parentRef} className="h-[440px] overflow-auto">
        <div className="relative w-full" style={{ height: virtual.getTotalSize() }}>
          {virtual.getVirtualItems().map((row) => {
            const operation = filtered[row.index];
            return (
              <button
                type="button"
                key={operation.id}
                onClick={() => onSelect(operation)}
                className={`absolute left-0 grid w-full grid-cols-[64px_minmax(220px,1fr)_110px_110px_90px] items-center border-b px-3 text-left text-xs hover:bg-accent/50 ${
                  selectedId === operation.id ? "bg-primary/10" : ""
                }`}
                style={{ height: row.size, transform: `translateY(${row.start}px)` }}
              >
                <span className="font-mono text-[10px]">{operation.sequence}</span>
                <span className="min-w-0 pr-3">
                  <span className="block truncate font-medium">{operation.label}</span>
                  <span className="block truncate text-[9px] text-muted-foreground">
                    {operation.kind} · {operation.status}
                  </span>
                </span>
                <span>{operation.duration_ms.toFixed(2)} ms</span>
                <span>{operation.exclusive_ms.toFixed(2)} ms</span>
                <span>{operation.execution_count.toLocaleString()}</span>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}

function FindingsPanel({
  findings,
}: {
  findings: ProfilerFinding[];
}) {
  if (!findings.length) {
    return (
      <div className="flex h-72 flex-col items-center justify-center gap-2 rounded-lg border bg-card text-center">
        <CheckCircle2 className="h-6 w-6 text-emerald-500" />
        <p className="text-sm font-medium">No important slow area was found.</p>
        <p className="max-w-lg text-xs text-muted-foreground">
          The captured evidence stayed within the configured warning limits.
        </p>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      {findings.map((finding) => (
        <article
          key={finding.id}
          className="block w-full rounded-lg border bg-card p-4"
        >
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={finding.severity === "critical" || finding.severity === "high" ? "destructive" : "outline"}>
              {finding.severity}
            </Badge>
            <strong className="text-sm">{finding.title}</strong>
          </div>
          <p className="mt-2 text-xs">{finding.explanation}</p>
          <p className="mt-2 text-xs text-muted-foreground"><strong>What to try:</strong> {finding.recommendation}</p>
          <details className="mt-2 text-[10px]" onClick={(event) => event.stopPropagation()}>
            <summary className="cursor-pointer text-muted-foreground">Technical evidence and risk</summary>
            <p className="mt-2 text-amber-500"><strong>Risk:</strong> {finding.risk}</p>
            <pre className="mt-2 max-h-24 overflow-auto whitespace-pre-wrap rounded bg-muted/50 p-2">
              {JSON.stringify(finding.evidence, null, 2)}
            </pre>
          </details>
        </article>
      ))}
    </div>
  );
}

export function ProfilerWorkspace() {
  const { sessionId, database, server, environment } = useConnectionStore();
  // Select the nullable schema object itself. Returning `[]` directly from a
  // Zustand selector creates a different snapshot on every read while the
  // catalogue is loading, which React correctly rejects as an update loop.
  const schema = useSchemaStore((state) => state.schema);
  const procedures = schema?.procedures ?? [];
  const selectedSp = useSpStore((state) => state.selectedSp);
  const selectedKind = useSpStore((state) => state.selectedKind);
  const diagramSource = useSpStore((state) => state.source);
  const editedSource = useSpStore((state) => state.editedSource);

  const initialDeepLink = React.useMemo(() => {
    if (typeof window === "undefined") return null;
    return new URLSearchParams(window.location.search).get("object");
  }, []);
  const [sourceKind, setSourceKind] = React.useState<"catalog" | "draft">(
    editedSource ? "draft" : "catalog"
  );
  const [catalogObject, setCatalogObject] = React.useState(
    initialDeepLink || (selectedKind === "procedure" ? selectedSp ?? "" : "")
  );
  const [draftSource, setDraftSource] = React.useState(
    editedSource || diagramSource || ""
  );
  const [filename, setFilename] = React.useState("");
  const [executionMode, setExecutionMode] = React.useState<ProfilerExecutionMode>("rollback");
  const [tier, setTier] = React.useState<ProfilerCaptureTier>("auto");
  const [setupView, setSetupView] = React.useState<SetupView>("source");
  const [preflight, setPreflight] = React.useState<ProfilerPreflightResult | null>(null);
  const [rawParameters, setRawParameters] = React.useState<Record<string, ParameterEditorValue>>({});
  const [confirmation, setConfirmation] = React.useState("");
  const [busy, setBusy] = React.useState<"preflight" | "run" | "cancel" | "load" | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [run, setRun] = React.useState<ProfilerRun | null>(null);
  const [operations, setOperations] = React.useState<ProfileOperation[]>([]);
  const [plans, setPlans] = React.useState<ProfilerPlan[]>([]);
  const [findings, setFindings] = React.useState<ProfilerFinding[]>([]);
  const [source, setSource] = React.useState("");
  const [history, setHistory] = React.useState<ProfilerRun[]>([]);
  const [historyCursor, setHistoryCursor] = React.useState<string | null>(null);
  const [operationCursor, setOperationCursor] = React.useState<string | null>(null);
  const [planCursor, setPlanCursor] = React.useState<string | null>(null);
  const [findingCursor, setFindingCursor] = React.useState<string | null>(null);
  const [selectedOperation, setSelectedOperation] = React.useState<ProfileOperation | null>(null);
  const [view, setView] = React.useState<ResultView>("overview");
  const [comparisonRun, setComparisonRun] = React.useState("");
  const [comparison, setComparison] = React.useState<ProfilerRunComparison | null>(null);
  const [notes, setNotes] = React.useState("");
  const [labels, setLabels] = React.useState("");
  const lastEventId = React.useRef(0);

  const loadHistory = React.useCallback(async () => {
    if (!sessionId) return;
    try {
      const page = await api.profilerHistory(sessionId, { limit: 100 });
      setHistory(page.items);
      setHistoryCursor(page.next_cursor ?? null);
    } catch {
      // A history failure does not hide an active run.
    }
  }, [sessionId]);

  const loadRunDetails = React.useCallback(async (runId: string) => {
    if (!sessionId) return;
    setBusy("load");
    try {
      const [runValue, operationPage, planPage, findingPage] = await Promise.all([
        api.profilerRun(sessionId, runId),
        api.profilerOperations(sessionId, runId, { limit: 500, sort: "sequence" }),
        api.profilerPlans(sessionId, runId),
        api.profilerFindings(sessionId, runId),
      ]);
      let cursor: string | undefined;
      let text = "";
      do {
        const page = await api.profilerSource(sessionId, runId, cursor);
        text += page.text;
        cursor = page.next_cursor ?? undefined;
      } while (cursor && text.length <= 2_000_000);
      setRun(runValue);
      setOperations(operationPage.items);
      setOperationCursor(operationPage.next_cursor ?? null);
      setPlans(planPage.items);
      setPlanCursor(planPage.next_cursor ?? null);
      setFindings(findingPage.items);
      setFindingCursor(findingPage.next_cursor ?? null);
      setSource(text);
      setNotes(runValue.notes);
      setLabels(runValue.labels.join(", "));
      setSelectedOperation(operationPage.items.find((item) => item.status === "completed") ?? null);
      setView("overview");
      setSetupView("timeline");
    } catch (value) {
      setError(value instanceof Error ? value.message : "Profiler run could not be loaded.");
    } finally {
      setBusy(null);
    }
  }, [sessionId]);

  const loadMore = React.useCallback(async (
    kind: "operations" | "plans" | "findings" | "history"
  ) => {
    if (!sessionId || (kind !== "history" && !run)) return;
    setBusy("load");
    try {
      if (kind === "operations" && operationCursor && run) {
        const page = await api.profilerOperations(sessionId, run.id, {
          cursor: operationCursor,
          limit: 500,
          sort: "sequence",
        });
        setOperations((current) => [...current, ...page.items]);
        setOperationCursor(page.next_cursor ?? null);
      } else if (kind === "plans" && planCursor && run) {
        const page = await api.profilerPlans(sessionId, run.id, planCursor);
        setPlans((current) => [...current, ...page.items]);
        setPlanCursor(page.next_cursor ?? null);
      } else if (kind === "findings" && findingCursor && run) {
        const page = await api.profilerFindings(sessionId, run.id, findingCursor);
        setFindings((current) => [...current, ...page.items]);
        setFindingCursor(page.next_cursor ?? null);
      } else if (kind === "history" && historyCursor) {
        const page = await api.profilerHistory(sessionId, {
          cursor: historyCursor,
          limit: 100,
        });
        setHistory((current) => [...current, ...page.items]);
        setHistoryCursor(page.next_cursor ?? null);
      }
    } catch (value) {
      setError(value instanceof Error ? value.message : "The next profiler page could not be loaded.");
    } finally {
      setBusy(null);
    }
  }, [
    findingCursor,
    historyCursor,
    operationCursor,
    planCursor,
    run,
    sessionId,
  ]);

  React.useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const followRunId = run?.id;
  const followRunStatus = run?.status;
  React.useEffect(() => {
    if (!sessionId || !followRunId || !followRunStatus || TERMINAL.has(followRunStatus)) return;
    const controller = new AbortController();
    let stopped = false;
    const follow = async () => {
      while (!stopped && !controller.signal.aborted) {
        try {
          await streamProfilerEvents(
            sessionId,
            followRunId,
            lastEventId.current,
            (event) => {
              lastEventId.current = Math.max(lastEventId.current, event.id);
              setRun((current) => current?.id === followRunId
                ? {
                    ...current,
                    status: (event.data.status as ProfilerRun["status"]) ?? current.status,
                    phase: String(event.data.phase ?? current.phase),
                    message: String(event.data.message ?? current.message),
                    progress: typeof event.data.progress === "number"
                      ? event.data.progress
                      : current.progress,
                    partial: Boolean(event.data.partial ?? current.partial),
                  }
                : current
              );
            },
            controller.signal
          );
          if (!controller.signal.aborted) {
            const latest = await api.profilerRun(sessionId, followRunId);
            setRun(latest);
            if (TERMINAL.has(latest.status)) {
              await loadRunDetails(followRunId);
              await loadHistory();
              return;
            }
          }
        } catch {
          if (controller.signal.aborted) return;
          await new Promise((resolve) => window.setTimeout(resolve, 1000));
        }
      }
    };
    void follow();
    return () => {
      stopped = true;
      controller.abort();
    };
  }, [followRunId, followRunStatus, loadHistory, loadRunDetails, sessionId]);

  function parametersForRequest(
    definitions = preflight?.parameters ?? []
  ): ProfilerParameter[] {
    return definitions.flatMap((definition) => {
      if (!(definition.name in rawParameters)) return [];
      return [{
        name: definition.name,
        value: parseParameter(definition, rawParameters[definition.name]),
      }];
    });
  }

  function requestBody(
    definitions = preflight?.parameters ?? []
  ): ProfilerPreflightRequest {
    return {
      source: sourceKind === "catalog"
        ? { kind: "catalog", object_name: catalogObject }
        : { kind: "draft", object_name: catalogObject || undefined, sql: draftSource, filename: filename || undefined },
      parameters: parametersForRequest(definitions),
      execution_mode: executionMode,
      requested_tier: tier,
    };
  }

  function applyPreflightResult(result: ProfilerPreflightResult) {
    setPreflight(result);
    const handoff = consumeProfilerHandoff(result.object_name);
    if (handoff) {
      setRawParameters((current) => ({
        ...Object.fromEntries(Object.entries(handoff.parameters).map(([name, value]) => [
          name,
          value === null
            ? "NULL"
            : Array.isArray(value)
              ? value.map((item) => String(item))
              : typeof value === "object"
                ? JSON.stringify(value, null, 2)
                : String(value),
        ])),
        ...current,
      }));
    }
    setConfirmation("");
    setSetupView("run");
  }

  async function startApprovedRun(
    approved: ProfilerPreflightResult,
    confirmationToken?: string
  ) {
    if (!sessionId) return;
    const created = await api.createProfilerRun(sessionId, {
      ...requestBody(approved.parameters),
      preflight_id: approved.preflight_id,
      confirmation_token: confirmationToken,
    });
    lastEventId.current = 0;
    setRun(created);
    setOperations([]);
    setPlans([]);
    setFindings([]);
    setSource("");
    setSelectedOperation(null);
    setView("overview");
    setSetupView("timeline");
    await loadHistory();
  }

  async function handlePreflight() {
    if (!sessionId) return;
    setBusy("preflight");
    setError(null);
    setComparison(null);
    try {
      applyPreflightResult(
        await api.profilerPreflight(sessionId, requestBody())
      );
    } catch (value) {
      setError(value instanceof Error ? value.message : "Preflight failed.");
    } finally {
      setBusy(null);
    }
  }

  async function handleCatalogSelection(objectName: string) {
    setCatalogObject(objectName);
    setPreflight(null);
    setRawParameters({});
    setConfirmation("");
    setExecutionMode("rollback");
    setTier("auto");
    setError(null);
    if (!objectName || !sessionId || environment === "unclassified") return;

    setBusy("preflight");
    try {
      applyPreflightResult(await api.profilerPreflight(sessionId, {
        source: { kind: "catalog", object_name: objectName },
        parameters: [],
        execution_mode: "rollback",
        requested_tier: "auto",
      }));
    } catch (value) {
      setError(value instanceof Error ? value.message : "Procedure parameters could not be loaded.");
    } finally {
      setBusy(null);
    }
  }

  async function handleProfileSafely() {
    if (!sessionId) return;
    setBusy("preflight");
    setError(null);
    setComparison(null);
    try {
      const result = await api.profilerPreflight(sessionId, requestBody());
      applyPreflightResult(result);
      if (!result.safe_to_run || result.confirmation_required) return;
      setBusy("run");
      await startApprovedRun(result);
    } catch (value) {
      setError(value instanceof Error ? value.message : "Safe profiling could not be started.");
    } finally {
      setBusy(null);
    }
  }

  async function handleRun() {
    if (!sessionId || !preflight?.safe_to_run) return;
    setBusy("run");
    setError(null);
    try {
      let confirmationToken: string | undefined;
      if (preflight.confirmation_required) {
        const approval = await api.profilerConfirm(sessionId, {
          preflight_id: preflight.preflight_id,
          phrase: confirmation,
        });
        confirmationToken = approval.token;
      }
      await startApprovedRun(preflight, confirmationToken);
    } catch (value) {
      setError(value instanceof Error ? value.message : "Profiler run could not be started.");
    } finally {
      setBusy(null);
    }
  }

  async function handleCancel() {
    if (!sessionId || !run) return;
    setBusy("cancel");
    try {
      setRun(await api.cancelProfilerRun(sessionId, run.id));
    } catch (value) {
      setError(value instanceof Error ? value.message : "Cancellation failed.");
    } finally {
      setBusy(null);
    }
  }

  async function handleCompare() {
    if (!sessionId || !run || !comparisonRun) return;
    setError(null);
    try {
      setComparison(await api.compareProfilerRuns(sessionId, comparisonRun, run.id));
      setView("history");
    } catch (value) {
      setError(value instanceof Error ? value.message : "Runs could not be compared.");
    }
  }

  async function handleSaveNotes() {
    if (!sessionId || !run) return;
    try {
      const saved = await api.updateProfilerRun(sessionId, run.id, {
        notes,
        labels: labels.split(",").map((item) => item.trim()).filter(Boolean),
      });
      setRun(saved);
      await loadHistory();
    } catch (value) {
      setError(value instanceof Error ? value.message : "Notes could not be saved.");
    }
  }

  const editorParameters = React.useMemo<ParameterEditorItem[]>(
    () => (preflight?.parameters ?? []).map((parameter) => {
      const columns = parameter.table_columns;
      return {
        name: parameter.name,
        dataType: parameter.is_readonly
          && !parameter.data_type.toLocaleLowerCase().includes("readonly")
          ? `${parameter.data_type} READONLY`
          : parameter.data_type,
        defaultValue: parameter.has_default ? parameter.default : undefined,
        isOutput: parameter.is_output,
        required: parameter.required,
        editor: columns.length === 1
          ? "list"
          : columns.length > 1
            ? "json"
            : "auto",
        jsonPlaceholder: columns.length > 1
          ? JSON.stringify([
              Object.fromEntries(columns.map((column) => [column.name, "value"])),
            ])
          : undefined,
        detail: columns.length
          ? `TVP columns: ${columns.map((column) => `${column.name} ${column.data_type}`).join(", ")}`
          : "Bound as an ODBC parameter; history retains only a masked fingerprint.",
      };
    }),
    [preflight?.parameters]
  );

  const selectedPlan = React.useMemo(() => {
    if (!plans.length) return null;
    return plans.find((plan) => plan.id === selectedOperation?.plan_id)
      || plans.find((plan) => plan.statement_id === selectedOperation?.statement_id)
      || plans[0];
  }, [plans, selectedOperation]);
  const active = Boolean(run && !TERMINAL.has(run.status));
  const pageKind: "operations" | "plans" | "findings" | "history" =
    view === "plan"
      ? "plans"
      : view === "findings"
        ? "findings"
        : view === "history"
          ? "history"
          : "operations";
  const nextPageCursor =
    pageKind === "plans"
      ? planCursor
      : pageKind === "findings"
        ? findingCursor
        : pageKind === "history"
          ? historyCursor
          : operationCursor;
  const loadedPageItems =
    pageKind === "plans"
      ? plans.length
      : pageKind === "findings"
        ? findings.length
        : pageKind === "history"
          ? history.length
          : operations.length;
  const environmentClass = environment === "production"
    ? "border-red-500/50 bg-red-500/10 text-red-500"
    : environment === "unclassified"
      ? "border-amber-500/50 bg-amber-500/10 text-amber-500"
      : "border-sky-500/40 bg-sky-500/10 text-sky-500";

  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      <div className={`flex shrink-0 flex-wrap items-center gap-2 border-b px-4 py-2 text-xs ${environmentClass}`}>
        {environment === "production" ? <ShieldAlert className="h-4 w-4" /> : <Database className="h-4 w-4" />}
        <strong>{environment.toLocaleUpperCase()}</strong>
        <span>{server} / {database}</span>
        {environment === "unclassified" && (
          <span className="ml-auto">Classify the connection in Connection before profiling.</span>
        )}
        {environment === "production" && (
          <span className="ml-auto">Rollback-first policy and explicit committed-run confirmation apply.</span>
        )}
      </div>

      <div className="grid min-h-0 flex-1 lg:grid-cols-[390px_minmax(0,1fr)]">
        <aside className="flex min-h-0 flex-col border-r bg-card/40">
          <div className="shrink-0 border-b p-3">
            <h1 className="flex items-center gap-2 text-base font-semibold">
              <Activity className="h-4 w-4 text-primary" />
              Stored Procedure Profiler
            </h1>
            <p className="mt-1 text-[11px] text-muted-foreground">
              Choose a procedure, enter its values, and run a safe profile.
            </p>
          </div>

          <div className="shrink-0 border-b bg-background/60 px-3 py-2">
            <div className="flex items-center gap-2 text-[11px]">
              <span className={`flex h-6 w-6 items-center justify-center rounded-full ${
                setupView === "source" ? "bg-primary text-primary-foreground" : "bg-emerald-500 text-white"
              }`}>1</span>
              <span className={setupView === "source" ? "font-semibold" : "text-muted-foreground"}>Choose</span>
              <span className="h-px flex-1 bg-border" />
              <span className={`flex h-6 w-6 items-center justify-center rounded-full ${
                setupView === "run"
                  ? "bg-primary text-primary-foreground"
                  : setupView === "timeline"
                    ? "bg-emerald-500 text-white"
                    : "bg-muted text-muted-foreground"
              }`}>2</span>
              <span className={setupView === "run" ? "font-semibold" : "text-muted-foreground"}>Values</span>
              <span className="h-px flex-1 bg-border" />
              <span className={`flex h-6 w-6 items-center justify-center rounded-full ${
                setupView === "timeline" ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"
              }`}>3</span>
              <span className={setupView === "timeline" ? "font-semibold" : "text-muted-foreground"}>Results</span>
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-auto p-3">
            <div className="space-y-4">
            {setupView === "source" && (
            <div className="space-y-3">
            <div>
              <h2 className="text-sm font-semibold">Which procedure should be profiled?</h2>
              <p className="mt-1 text-[11px] text-muted-foreground">
                Select an existing procedure. Pasted SQL is available when you need to test a draft.
              </p>
            </div>
            <div className="space-y-2">
              <Label>Procedure source</Label>
              <div className="grid grid-cols-2 gap-1 rounded-lg bg-muted p-1">
                {(["catalog", "draft"] as const).map((kind) => (
                  <button
                    type="button"
                    key={kind}
                    onClick={() => {
                      setSourceKind(kind);
                      setPreflight(null);
                      setRawParameters({});
                      setConfirmation("");
                    }}
                    className={`rounded px-2 py-1.5 text-xs font-medium ${
                      sourceKind === kind ? "bg-background shadow" : "text-muted-foreground"
                    }`}
                  >
                        {kind === "catalog" ? "Existing procedure" : "Test a draft"}
                  </button>
                ))}
              </div>
              {sourceKind === "catalog" ? (
                <Select
                  aria-label="Catalog stored procedure"
                      searchPlaceholder="Search procedures"
                      value={catalogObject}
                      onChange={(event) => void handleCatalogSelection(event.target.value)}
                >
                  <option value="">Select a procedure</option>
                  {procedures.map((procedure) => {
                    const name = `${procedure.schema}.${procedure.name}`;
                    return <option key={name} value={name}>{name}</option>;
                  })}
                </Select>
              ) : (
                <>
                  <label className="flex cursor-pointer items-center justify-center gap-2 rounded-md border border-dashed p-2 text-xs hover:bg-accent/40">
                    <Upload className="h-3.5 w-3.5" />
                    Import .sql (max 2,000,000 characters)
                    <input
                      type="file"
                      accept=".sql,text/plain"
                      className="sr-only"
                      onChange={async (event) => {
                        const file = event.target.files?.[0];
                        if (!file) return;
                        if (!file.name.toLocaleLowerCase().endsWith(".sql")) {
                          setError("Profiler uploads must use the .sql extension.");
                          return;
                        }
                        const text = await file.text();
                        if (text.length > 2_000_000) {
                          setError("The decoded SQL file exceeds 2,000,000 characters.");
                          return;
                        }
                        setDraftSource(text);
                        setFilename(file.name);
                        setPreflight(null);
                        setRawParameters({});
                        setConfirmation("");
                        setError(null);
                      }}
                    />
                  </label>
                  <Textarea
                    aria-label="Draft procedure definition"
                    className="min-h-44 font-mono text-[11px]"
                    maxLength={2_000_000}
                    placeholder="CREATE OR ALTER PROCEDURE dbo.Example ..."
                    value={draftSource}
                    onChange={(event) => {
                      setDraftSource(event.target.value);
                      setPreflight(null);
                      setRawParameters({});
                      setConfirmation("");
                    }}
                  />
                  {filename && <p className="truncate text-[10px] text-muted-foreground">{filename}</p>}
                  <p className="rounded border border-amber-500/30 bg-amber-500/5 p-2 text-[10px] text-amber-500">
                    Drafts use a connection-local temporary procedure. Module signing, ownership chaining,
                    EXECUTE AS, native/CLR modules, plan-cache identity, and dynamic self-reference may differ.
                  </p>
                </>
              )}
            </div>

            {sourceKind === "draft" ? (
              <Button
                className="w-full"
                disabled={
                  !sessionId
                  || environment === "unclassified"
                  || busy != null
                  || !draftSource.trim()
                }
                onClick={() => void handlePreflight()}
              >
                {busy === "preflight" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                Load draft parameters
              </Button>
            ) : (
              catalogObject && busy !== "preflight" ? (
                <Button
                  className="w-full"
                  variant="outline"
                  disabled={!sessionId || environment === "unclassified"}
                  onClick={() => void handleCatalogSelection(catalogObject)}
                >
                  <Play className="h-4 w-4" /> Load procedure
                </Button>
              ) : (
                <p className="rounded-md border border-dashed p-3 text-center text-[11px] text-muted-foreground">
                  {busy === "preflight"
                    ? "Loading parameters automatically..."
                    : "Select a procedure above. Its parameters load automatically."}
                </p>
              )
            )}
            </div>
            )}

            {setupView === "run" && (
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1">
                  <h2 className="text-sm font-semibold">Enter the values for this run</h2>
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    The profiler will validate everything again before it executes.
                  </p>
                </div>
                <Button size="sm" variant="ghost" onClick={() => setSetupView("source")}>
                  Change procedure
                </Button>
              </div>
            )}

            {setupView === "run" && !preflight && (
              <div className="rounded-lg border border-dashed p-5 text-center">
                <Play className="mx-auto h-6 w-6 text-muted-foreground" />
                <p className="mt-2 text-xs font-medium">Parameters are loaded safely</p>
                <p className="mt-1 text-[10px] text-muted-foreground">
                  Select a source and continue once to read its exact parameter definitions.
                </p>
                <Button
                  className="mt-3"
                  size="sm"
                  variant="outline"
                  disabled={
                    !sessionId
                    || environment === "unclassified"
                    || busy != null
                    || (sourceKind === "catalog" ? !catalogObject : !draftSource.trim())
                  }
                  onClick={() => void handlePreflight()}
                >
                  {busy === "preflight" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldAlert className="h-3.5 w-3.5" />}
                  Load parameters
                </Button>
              </div>
            )}

            {setupView === "run" && preflight && (
              <SpParameterEditor
                parameters={editorParameters}
                objectName={preflight.object_name || catalogObject || filename || "profiler-draft"}
                values={rawParameters}
                onValuesChange={(values) => {
                  setRawParameters(values);
                  setConfirmation("");
                }}
              />
            )}

            {setupView === "run" && preflight && (
            <>
            <Button
              className="h-11 w-full text-sm"
              disabled={busy != null}
              onClick={() => void handleProfileSafely()}
            >
              {busy === "preflight" || busy === "run"
                ? <Loader2 className="h-4 w-4 animate-spin" />
                : <BarChart3 className="h-4 w-4" />}
              Run and show profile
            </Button>
            <p className="-mt-2 text-center text-[10px] text-muted-foreground">
              Runs with rollback by default. No result-row values are saved.
            </p>

            {preflight && (
              <div className="space-y-2">
                {!preflight.safe_to_run && (
                <div className="flex items-center gap-2 rounded-md border p-2">
                  {preflight.safe_to_run
                    ? <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                    : <AlertCircle className="h-4 w-4 text-red-500" />}
                  <div>
                    <p className="text-xs font-medium">This procedure needs attention</p>
                    <p className="text-[10px] text-muted-foreground">
                      Fix the issue below before running the profile.
                    </p>
                  </div>
                </div>
                )}
                {preflight.diagnostics.filter((diagnostic) => diagnostic.severity === "error").map((diagnostic, index) => (
                  <div
                    key={`${diagnostic.code}-${index}`}
                    className={`rounded-md border p-2 text-[10px] ${
                      diagnostic.severity === "error"
                        ? "border-red-500/40 bg-red-500/5"
                        : diagnostic.severity === "warning"
                          ? "border-amber-500/40 bg-amber-500/5"
                          : ""
                    }`}
                  >
                    <strong>{diagnostic.code}</strong>
                    <p>{diagnostic.message}</p>
                    {diagnostic.remediation && <p className="mt-1 text-muted-foreground">{diagnostic.remediation}</p>}
                  </div>
                ))}
                {preflight.confirmation_required && (
                  <div className="space-y-2 rounded-md border border-red-500/40 bg-red-500/5 p-2">
                    <Label htmlFor="profile-confirm">Exact confirmation phrase</Label>
                    <Input
                      id="profile-confirm"
                      autoComplete="off"
                      className="font-mono text-xs"
                      placeholder={preflight.confirmation_phrase ?? ""}
                      value={confirmation}
                      onChange={(event) => setConfirmation(event.target.value)}
                    />
                    <Button
                      className="w-full"
                      disabled={
                        !preflight.safe_to_run
                        || busy != null
                        || confirmation !== preflight.confirmation_phrase
                      }
                      onClick={() => void handleRun()}
                    >
                      {busy === "run" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                      Authorize once & profile
                    </Button>
                  </div>
                )}
              </div>
            )}
            </>
            )}

            {setupView === "timeline" && (
              <div className="space-y-3">
                <div className="rounded-xl border bg-card p-4 text-center">
                  {active
                    ? <Loader2 className="mx-auto h-7 w-7 animate-spin text-primary" />
                    : run?.status === "completed"
                      ? <CheckCircle2 className="mx-auto h-7 w-7 text-emerald-500" />
                      : <Clock3 className="mx-auto h-7 w-7 text-muted-foreground" />}
                  <p className="mt-2 text-sm font-semibold">
                    {active ? "Profiling in progress" : run?.status === "completed" ? "Profile complete" : "Run finished"}
                  </p>
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    {run?.message ?? "Results will appear in the main panel."}
                  </p>
                </div>
                <Button
                  className="w-full"
                  variant="outline"
                  onClick={() => {
                    setRun(null);
                    setPreflight(null);
                    setRawParameters({});
                    setSetupView("source");
                    setView("overview");
                  }}
                >
                  Profile another procedure
                </Button>
                {history.length > 0 && (
                  <Button className="w-full" variant="ghost" onClick={() => setView("history")}>
                    <History className="h-4 w-4" /> View recent runs
                  </Button>
                )}
              </div>
            )}

            {error && (
              <div role="alert" className="rounded-md border border-red-500/40 bg-red-500/10 p-3 text-xs text-red-500">
                {error}
              </div>
            )}
          </div>
          </div>
        </aside>

        <main className="min-h-0 overflow-auto">
          {!run ? (
            <div className="flex min-h-full items-center justify-center p-8">
              <div className="max-w-xl text-center">
                <BarChart3 className="mx-auto h-10 w-10 text-primary/70" />
                <h2 className="mt-4 text-lg font-semibold">Find what makes a procedure slow</h2>
                <p className="mt-2 text-sm text-muted-foreground">
                  Choose a procedure on the left, enter its values, and click one button.
                  The profiler uses safe rollback defaults and explains the result in plain language.
                </p>
                {history.length > 0 && (
                  <Button variant="outline" className="mt-4" onClick={() => {
                    setView("history");
                    void loadRunDetails(history[0].id);
                  }}>
                    <History className="h-4 w-4" /> Open latest run
                  </Button>
                )}
              </div>
            </div>
          ) : (
            <div className="space-y-4 p-3 sm:p-5">
              <div className="flex flex-wrap items-start gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-lg font-semibold">{run.object_name}</h2>
                    <Badge variant={run.status === "completed" ? "success" : run.status === "failed" ? "destructive" : "outline"}>
                      {run.status.replace("_", " ")}
                    </Badge>
                    {run.partial && <Badge variant="destructive">partial data</Badge>}
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {run.message} · {new Date(run.created_at).toLocaleString()}
                  </p>
                </div>
                <div className="ml-auto flex flex-wrap gap-1">
                  {active && (
                    <Button
                      size="sm"
                      variant="destructive"
                      disabled={busy === "cancel"}
                      onClick={() => void handleCancel()}
                    >
                      {busy === "cancel" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Square className="h-3.5 w-3.5" />}
                      Cancel
                    </Button>
                  )}
                  <Button size="icon" variant="outline" onClick={() => void loadRunDetails(run.id)} aria-label="Refresh profiler run">
                    <RefreshCw className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>

              {active && (
                <div className="rounded-lg border bg-card p-4">
                  <div className="mb-2 flex items-center justify-between text-xs">
                    <span className="font-medium">{run.phase}</span>
                    <span>{Math.round(run.progress * 100)}%</span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-muted">
                    <div className="h-full bg-primary transition-all" style={{ width: `${run.progress * 100}%` }} />
                  </div>
                  <p className="mt-2 text-[11px] text-muted-foreground">
                    Refreshing this page does not cancel the persistent backend run.
                  </p>
                </div>
              )}

              {run.status !== "completed" && TERMINAL.has(run.status) && (
                <div className="rounded-lg border border-red-500/40 bg-red-500/5 p-4">
                  <div className="flex items-center gap-2">
                    <AlertTriangle className="h-4 w-4 text-red-500" />
                    <strong className="text-sm">{run.status.replace("_", " ")}</strong>
                    {run.error_code && <code className="ml-auto text-[10px]">{run.error_code}</code>}
                  </div>
                  <p className="mt-2 text-xs text-muted-foreground">{run.message}</p>
                  {run.partial && <p className="mt-1 text-xs">Collected evidence is retained as partial history.</p>}
                </div>
              )}

              <details className="rounded-lg border bg-card px-3 py-2 text-xs">
                <summary className="cursor-pointer font-medium">Advanced run details and exports</summary>
                <div className="mt-3 flex flex-wrap gap-2">
                  {(["csv", "json", "xlsx", "pdf"] as const).map((format) => (
                    <Button
                      key={format}
                      size="sm"
                      variant="outline"
                      onClick={() => sessionId && void downloadProfilerExport(sessionId, run.id, format).catch((value) => {
                        setError(value instanceof Error ? value.message : "Export failed.");
                      })}
                    >
                      <Download className="h-3.5 w-3.5" /> Export {format.toUpperCase()}
                    </Button>
                  ))}
                </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
                <MetricCard
                  label="Execution wall"
                  metric={run.total_elapsed}
                  detail={`ODBC calls ${run.server_execution_ms.toFixed(2)} ms · drain ${run.client_drain_ms.toFixed(2)} ms · ${run.transaction_outcome.replaceAll("_", " ")}`}
                />
                <MetricCard label="CPU time" metric={run.cpu_time} />
                <MetricCard label="Wait time" metric={run.wait_time} />
                <MetricCard label="Logical reads" metric={run.logical_reads} />
                <MetricCard label="Rows returned" metric={run.rows_returned} />
              </div>

              {(run.partial || Object.values(run.capabilities).length > 0) && (
                <details className="rounded-lg border bg-card px-3 py-2 text-xs">
                  <summary className="cursor-pointer font-medium">Capture limits and overhead</summary>
                  <div className="mt-2 grid gap-3 lg:grid-cols-2">
                    <pre className="max-h-52 overflow-auto whitespace-pre-wrap rounded bg-muted/50 p-2 text-[10px]">
                      {JSON.stringify(run.capabilities, null, 2)}
                    </pre>
                    <pre className="max-h-52 overflow-auto whitespace-pre-wrap rounded bg-muted/50 p-2 text-[10px]">
                      {JSON.stringify(run.overhead, null, 2)}
                    </pre>
                  </div>
                  <p className="mt-2 text-[10px] text-muted-foreground">
                    Capture overhead components are recorded; exact perturbation is not claimed without a paired safe benchmark.
                  </p>
                </details>
              )}
              </details>

              <nav aria-label="Profiler result views" className="flex max-w-full gap-1 overflow-x-auto rounded-lg border bg-card p-1">
                {([
                  ["overview", "Overview", BarChart3],
                  ["findings", `Slow areas ${findings.length}`, AlertTriangle],
                  ["timeline", "Timeline", Clock3],
                  ["history", "Recent runs", History],
                ] as const).map(([id, label, Icon]) => (
                  <button
                    type="button"
                    key={id}
                    aria-current={view === id ? "page" : undefined}
                    onClick={() => setView(id)}
                    className={`flex shrink-0 items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium ${
                      view === id ? "bg-primary text-primary-foreground" : "hover:bg-accent"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />{label}
                  </button>
                ))}
              </nav>

              <details className="rounded-lg border bg-card px-3 py-2 text-xs">
                <summary className="cursor-pointer font-medium">Technical views</summary>
                <div className="mt-2 flex flex-wrap gap-2">
                  {([
                    ["source", "SQL source", Code2],
                    ["statements", "All statements", TableProperties],
                    ["plan", "Execution plan", FileCode2],
                  ] as const).map(([id, label, Icon]) => (
                    <Button
                      key={id}
                      size="sm"
                      variant={view === id ? "default" : "outline"}
                      onClick={() => setView(id)}
                    >
                      <Icon className="h-3.5 w-3.5" /> {label}
                    </Button>
                  ))}
                </div>
              </details>

              {view !== "overview" && nextPageCursor && (
                <div className="flex items-center justify-end gap-2 rounded-lg border bg-card px-3 py-2 text-[11px] text-muted-foreground">
                  <span>{loadedPageItems.toLocaleString()} {pageKind} loaded from encrypted history</span>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy === "load"}
                    onClick={() => void loadMore(pageKind)}
                  >
                    Load next page
                  </Button>
                </div>
              )}

              {busy === "load" ? (
                <div className="flex h-72 items-center justify-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" /> Loading encrypted profiler history…
                </div>
              ) : view === "overview" ? (
                <ProfilerOverview
                  run={run}
                  operations={operations}
                  findings={findings}
                  onOpenFinding={() => setView("findings")}
                  onOpenTimeline={() => setView("timeline")}
                />
              ) : view === "timeline" ? (
                <ProfilerTimeline
                  operations={operations}
                  selectedId={selectedOperation?.id ?? null}
                  onSelect={setSelectedOperation}
                />
              ) : view === "source" ? (
                <ProfilerSourceView
                  source={source}
                  operations={operations}
                  selected={selectedOperation}
                  onSelect={setSelectedOperation}
                />
              ) : view === "statements" ? (
                <StatementTable
                  operations={operations}
                  selectedId={selectedOperation?.id ?? null}
                  onSelect={(operation) => {
                    setSelectedOperation(operation);
                    if (operation.plan_id) setView("plan");
                  }}
                />
              ) : view === "plan" ? (
                <ProfilerPlanTree plan={selectedPlan} />
              ) : view === "findings" ? (
                <FindingsPanel findings={findings} />
              ) : (
                <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
                  <section className="overflow-hidden rounded-lg border bg-card">
                    <div className="flex items-center gap-2 border-b p-3">
                      <History className="h-4 w-4 text-primary" />
                      <h3 className="text-sm font-semibold">Masked run history</h3>
                      <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void loadHistory()}>
                        <RefreshCw className="h-3.5 w-3.5" /> Refresh
                      </Button>
                    </div>
                    <div className="max-h-[520px] overflow-auto">
                      {history.length === 0 ? (
                        <p className="p-8 text-center text-sm text-muted-foreground">No retained runs yet.</p>
                      ) : history.map((item) => (
                        <button
                          type="button"
                          key={item.id}
                          onClick={() => void loadRunDetails(item.id)}
                          className={`grid w-full grid-cols-[minmax(0,1fr)_110px_95px] items-center gap-3 border-b p-3 text-left text-xs hover:bg-accent/40 ${
                            item.id === run.id ? "bg-primary/10" : ""
                          }`}
                        >
                          <span className="min-w-0">
                            <strong className="block truncate">{item.object_name}</strong>
                            <span className="text-[10px] text-muted-foreground">{new Date(item.created_at).toLocaleString()} · {item.environment}</span>
                          </span>
                          <span>{formatMetric(item.total_elapsed)}</span>
                          <Badge variant={item.status === "completed" ? "success" : "outline"} className="justify-center">{item.status}</Badge>
                        </button>
                      ))}
                    </div>
                  </section>
                  <details className="h-fit rounded-lg border bg-card p-3">
                    <summary className="cursor-pointer text-sm font-semibold">Compare, notes and labels</summary>
                  <div className="mt-3 space-y-4">
                    <section className="rounded-lg border bg-card p-3">
                      <h3 className="flex items-center gap-2 text-sm font-semibold"><GitCompare className="h-4 w-4" /> Compare to current</h3>
                      <Select
                        aria-label="Baseline profiler run"
                        className="mt-3"
                        value={comparisonRun}
                        onChange={(event) => setComparisonRun(event.target.value)}
                      >
                        <option value="">Select baseline run</option>
                        {history.filter((item) => item.id !== run.id).map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.object_name} · {new Date(item.created_at).toLocaleString()}
                          </option>
                        ))}
                      </Select>
                      <Button className="mt-2 w-full" variant="outline" disabled={!comparisonRun} onClick={() => void handleCompare()}>
                        Compare aligned operations
                      </Button>
                      {comparison && (
                        <div className="mt-3 space-y-2">
                          {Object.entries(comparison.summary).map(([name, delta]) => (
                            <div key={name} className="flex items-center justify-between rounded border p-2 text-[10px]">
                              <span>{name.replaceAll("_", " ")}</span>
                              <span className={delta.direction === "improved" ? "text-emerald-500" : delta.direction === "regressed" ? "text-red-500" : ""}>
                                {delta.percent == null ? "unavailable" : `${delta.percent > 0 ? "+" : ""}${delta.percent.toFixed(1)}%`}
                              </span>
                            </div>
                          ))}
                          <p className="text-[10px] text-muted-foreground">
                            Masked parameters equal: {comparison.parameter_values_equal == null ? "unknown" : comparison.parameter_values_equal ? "yes" : "no"}
                          </p>
                          <p className="text-[10px]">
                            {comparison.introduced_findings.length} introduced · {comparison.resolved_findings.length} resolved findings
                          </p>
                          <p className="text-[10px]">
                            {comparison.plan_operator_changes.length} aligned plan-operator changes
                          </p>
                        </div>
                      )}
                    </section>
                    <section className="rounded-lg border bg-card p-3">
                      <h3 className="text-sm font-semibold">Notes and labels</h3>
                      <Textarea className="mt-2 min-h-24 text-xs" value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="Review notes" />
                      <Input className="mt-2 h-8 text-xs" value={labels} onChange={(event) => setLabels(event.target.value)} placeholder="labels, comma, separated" />
                      <Button className="mt-2 w-full" size="sm" onClick={() => void handleSaveNotes()}>
                        <Save className="h-3.5 w-3.5" /> Save metadata
                      </Button>
                    </section>
                  </div>
                  </details>
                </div>
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

export default function SpProfilerTab() {
  const regressionEnabled = useFeatureStore((state) =>
    state.features.some(
      (feature) =>
        feature.key === "sp_regression_testing"
        && feature.enabled
        && feature.available
    )
  );
  const [surface, setSurface] = React.useState<"profiler" | "regression">("profiler");

  if (!regressionEnabled) return <ProfilerWorkspace />;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <nav className="flex shrink-0 gap-1 border-b bg-card px-3 py-2" aria-label="Procedure diagnostics surface">
        <Button
          size="sm"
          variant={surface === "profiler" ? "default" : "ghost"}
          onClick={() => setSurface("profiler")}
        >
          Profiler
        </Button>
        <Button
          size="sm"
          variant={surface === "regression" ? "default" : "ghost"}
          onClick={() => setSurface("regression")}
        >
          Regression suites
        </Button>
      </nav>
      <div className="min-h-0 flex-1">
        {surface === "profiler" ? <ProfilerWorkspace /> : <SpRegressionPanel />}
      </div>
    </div>
  );
}
