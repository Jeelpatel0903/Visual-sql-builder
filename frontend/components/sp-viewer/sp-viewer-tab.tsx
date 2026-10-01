"use client";

import * as React from "react";
import type { ImperativePanelHandle } from "react-resizable-panels";
import {
  AlertCircle,
  AlertTriangle,
  BarChart3,
  Calculator,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clipboard,
  Columns3,
  Copy,
  Database,
  Download,
  ExternalLink,
  FileCode2,
  Filter,
  GitBranch,
  Info,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  Search,
  ShieldCheck,
  Table2,
  Workflow,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable";
import { ScrollArea } from "@/components/ui/scroll-area";
import SpSidebar from "@/components/sp/sp-sidebar";
import { ApiError, api } from "@/lib/api";
import { downloadSpViewerHtml } from "@/lib/sp-viewer-export";
import type {
  SourceSpan,
  SpViewerAnalysis,
  SpViewerColumnKind,
  SpViewerDiagnostic,
  SpViewerEvidence,
  SpViewerJoin,
  SpViewerOutputColumn,
  SpViewerResultSet,
  SpViewerTableRef,
} from "@/lib/types";
import { cn } from "@/lib/utils";
import { useConnectionStore } from "@/stores/connection-store";
import { useFeatureStore } from "@/stores/feature-store";
import { recordActivity } from "@/lib/observability";
import { useSpStore } from "@/stores/sp-store";
import { useUiStore } from "@/stores/ui-store";

type DashboardFilter = "output" | "tables" | "calculated" | "aggregates" | "joins" | "diagnostics";
type ColumnSort = "ordinal" | "name" | "kind" | "source" | "evidence";
type SourceFocus = { label: string; span: SourceSpan };

const FILTER_LABELS: Record<DashboardFilter, string> = {
  output: "Output Columns",
  tables: "Sources",
  calculated: "Calculated",
  aggregates: "Aggregates",
  joins: "Joins",
  diagnostics: "Diagnostics",
};

const EVIDENCE_LABELS: Record<SpViewerEvidence, string> = {
  database_verified: "Database verified",
  statically_resolved: "Statically resolved",
  unresolved: "Unresolved",
};

function countFor(result: SpViewerResultSet, filter: DashboardFilter) {
  if (filter === "output") return result.output_columns.length;
  if (filter === "tables") return result.table_refs.length;
  if (filter === "calculated") return result.output_columns.filter((column) => column.kind === "derived").length;
  if (filter === "aggregates") return result.output_columns.filter((column) => column.kind === "aggregate").length;
  if (filter === "joins") return result.joins.length;
  return result.diagnostics.length;
}

function bestResultForFilter(analysis: SpViewerAnalysis, filter: DashboardFilter, currentId: string | null) {
  const current = analysis.result_sets.find((result) => result.id === currentId);
  if (current && countFor(current, filter) > 0) return current.id;
  return analysis.result_sets.find((result) => countFor(result, filter) > 0)?.id ?? currentId;
}

function sourceLabel(column: SpViewerOutputColumn) {
  return column.source_columns
    .map((source) => [source.database, source.schema, source.table, source.column].filter(Boolean).join("."))
    .join(" ");
}

function shortDate(value?: string | null) {
  if (!value) return "Unknown time";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

async function sha256Hex(value: string) {
  const digest = await globalThis.crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(value)
  );
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0")
  ).join("");
}

function analysisErrorTitle(status: number | null) {
  if (status === 401) return "Database session expired";
  if (status === 403) return "Metadata permission is required";
  if (status === 404) return "Database object was not found";
  if (status === 422) return "This source cannot be analyzed";
  if (status === 503) return "T-SQL analyzer is unavailable";
  return "Analysis could not be completed";
}

export default function SpViewerTab() {
  const profilerEnabled = useFeatureStore((state) => state.isTabEnabled("sp-profiler"));
  const sessionId = useConnectionStore((state) => state.sessionId);
  const database = useConnectionStore((state) => state.database);
  const {
    selectedSp,
    selectedKind,
    source,
    editedSource,
    setSource,
  } = useSpStore();

  const sidebarRef = React.useRef<ImperativePanelHandle>(null);
  const requestRef = React.useRef(0);
  const abortRef = React.useRef<AbortController | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState(false);
  const [analysis, setAnalysis] = React.useState<SpViewerAnalysis | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [errorStatus, setErrorStatus] = React.useState<number | null>(null);
  const [sourceMode, setSourceMode] = React.useState<"live" | "draft">("live");
  const [selectedResultId, setSelectedResultId] = React.useState<string | null>(null);
  const [activeFilter, setActiveFilter] = React.useState<DashboardFilter | null>(null);
  const [columnQuery, setColumnQuery] = React.useState("");
  const [kindFilter, setKindFilter] = React.useState<SpViewerColumnKind | "all">("all");
  const [evidenceFilter, setEvidenceFilter] = React.useState<SpViewerEvidence | "all">("all");
  const [columnSort, setColumnSort] = React.useState<ColumnSort>("ordinal");
  const [sortAscending, setSortAscending] = React.useState(true);
  const [sourceFocus, setSourceFocus] = React.useState<SourceFocus | null>(null);

  const hasDraft = Boolean(editedSource && editedSource !== source);
  const displayedSource = sourceMode === "draft" ? editedSource ?? "" : source ?? "";

  const loadSelectedObject = React.useCallback(
    async (forceRefresh = false, retryConflict = true) => {
      if (!sessionId || !selectedSp) {
        setLoading(false);
        setAnalysis(null);
        return;
      }
      if (sourceMode === "draft" && !editedSource) {
        setError("Draft mode needs edited source from the SP Diagram tab.");
        return;
      }
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const requestId = ++requestRef.current;
      const isCurrent = () => {
        const connection = useConnectionStore.getState();
        const object = useSpStore.getState();
        return requestRef.current === requestId && !controller.signal.aborted
          && connection.sessionId === sessionId && connection.database === database
          && object.selectedSp === selectedSp && object.selectedKind === selectedKind;
      };
      const started = performance.now();
      setLoading(true);
      setError(null);
      setErrorStatus(null);
      try {
        const sourceResponse = await (
          selectedKind === "view"
            ? api.getViewSource(sessionId, selectedSp, controller.signal, "sp_viewer")
            : api.getSpSource(sessionId, selectedSp, controller.signal, "sp_viewer")
        );
        if (!isCurrent()) return;
        const nextAnalysis = await api.analyzeSpViewer(
          {
            session_id: sessionId,
            object_kind: selectedKind,
            object_name: selectedSp,
            source_mode: sourceMode,
            source: sourceMode === "draft" ? editedSource ?? undefined : undefined,
            force_refresh: forceRefresh,
          },
          controller.signal
        );
        if (!isCurrent()) return;
        const definitionHash = sourceMode === "live" ? await sha256Hex(sourceResponse.definition) : null;
        if (!isCurrent()) return;
        if (sourceMode === "live" && definitionHash !== nextAnalysis.object.definition_hash) {
          if (retryConflict) {
            await loadSelectedObject(true, false);
            return;
          }
          throw new ApiError(
            409,
            "The live definition changed while source was loading. Refresh and try again."
          );
        }
        setSource(sourceResponse.definition);
        setAnalysis(nextAnalysis);
        recordActivity("sp_viewer_completed", {
          workspace: "sp_viewer",
          outcome: "success",
          object_name: selectedSp,
          workflow_key: `${selectedKind}:${selectedSp}:${sourceMode}`.slice(0, 128),
          duration_ms: performance.now() - started,
        });
        setSelectedResultId((current) =>
          nextAnalysis.result_sets.some((result) => result.id === current)
            ? current
            : nextAnalysis.result_sets[0]?.id ?? null
        );
      } catch (caught) {
        if (!isCurrent()) return;
        if (caught instanceof DOMException && caught.name === "AbortError") return;
        if (caught instanceof ApiError && caught.status === 409 && retryConflict) {
          await loadSelectedObject(true, false);
          return;
        }
        if (isCurrent()) {
          setAnalysis(null);
          setErrorStatus(caught instanceof ApiError ? caught.status : null);
          setError(caught instanceof Error ? caught.message : "SP Viewer analysis failed.");
        }
      } finally {
        if (isCurrent()) setLoading(false);
      }
    }, [editedSource, selectedKind, selectedSp, sessionId, database, setSource, sourceMode]
  );

  React.useEffect(() => {
    setSourceMode("live");
    setAnalysis(null);
    setErrorStatus(null);
    setSelectedResultId(null);
    setActiveFilter(null);
    setColumnQuery("");
    setKindFilter("all");
    setEvidenceFilter("all");
    setColumnSort("ordinal");
    setSortAscending(true);
  }, [selectedSp, selectedKind, sessionId, database]);

  React.useEffect(() => {
    if (sourceMode === "draft" && !hasDraft) return;
    void loadSelectedObject(false);
    return () => {
      requestRef.current += 1;
      abortRef.current?.abort();
    };
  }, [hasDraft, loadSelectedObject, sourceMode]);

  React.useEffect(() => () => abortRef.current?.abort(), []);

  const selectedResult =
    selectedResultId === "__all__" ? null :
    analysis?.result_sets.find((result) => result.id === selectedResultId) ??
    analysis?.result_sets[0] ??
    null;

  const toggleSidebar = React.useCallback(() => {
    const panel = sidebarRef.current;
    if (!panel) return;
    if (panel.isCollapsed()) panel.expand();
    else panel.collapse();
  }, []);

  const toggleMetric = React.useCallback(
    (filter: DashboardFilter) => {
      if (activeFilter === filter) {
        setActiveFilter(null);
        return;
      }
      if (analysis) setSelectedResultId(bestResultForFilter(analysis, filter, selectedResultId));
      setActiveFilter(filter);
    },
    [activeFilter, analysis, selectedResultId]
  );

  const changeSort = React.useCallback((sort: ColumnSort) => {
    setColumnSort((current) => {
      if (current === sort) setSortAscending((ascending) => !ascending);
      else setSortAscending(true);
      return sort;
    });
  }, []);

  return (
    <div className="h-full min-h-0">
      <ResizablePanelGroup direction="horizontal" autoSaveId="vsb-sp-viewer-h-v2">
        <ResizablePanel
          ref={sidebarRef}
          defaultSize={20}
          minSize={12}
          collapsible
          collapsedSize={0}
          onCollapse={() => setSidebarCollapsed(true)}
          onExpand={() => setSidebarCollapsed(false)}
        >
          <SpSidebar />
        </ResizablePanel>
        <ResizableHandle withHandle />

        <ResizablePanel defaultSize={80} minSize={35}>
          <div className="flex h-full min-w-0 flex-col bg-background text-foreground">
            <header className="flex min-h-11 shrink-0 items-center gap-2 border-b px-3 py-1.5">
              <FileCode2 className="h-4 w-4 shrink-0 text-emerald-400" />
              <span className="min-w-0 truncate text-sm font-semibold">{selectedSp ?? "SP Viewer"}</span>
              {selectedSp && (
                <Badge variant="outline" className="shrink-0 text-xs">
                  {selectedKind === "view" ? "VIEW" : "SP"}
                </Badge>
              )}
              {analysis && <StatusBadge status={analysis.status} />}
              <div className="ml-auto flex shrink-0 items-center gap-1">
                {profilerEnabled && selectedSp && selectedKind === "procedure" && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 gap-1.5 px-2 text-xs"
                    onClick={() => {
                      const url = new URL(window.location.href);
                      url.searchParams.set("tab", "sp-profiler");
                      url.searchParams.set("object", selectedSp);
                      window.history.replaceState({}, "", url);
                      useUiStore.getState().setTab("sp-profiler");
                    }}
                  >
                    <BarChart3 className="h-3.5 w-3.5" /> Profile
                  </Button>
                )}
                {hasDraft && (
                  <div className="mr-1 flex rounded-md border p-0.5" aria-label="Analysis source mode">
                    {(["live", "draft"] as const).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        className={cn(
                          "rounded px-2 py-1 text-[11px] capitalize text-muted-foreground",
                          sourceMode === mode && "bg-primary text-primary-foreground"
                        )}
                        onClick={() => setSourceMode(mode)}
                        aria-pressed={sourceMode === mode}
                      >
                        {mode}
                      </button>
                    ))}
                  </div>
                )}
                <Button size="sm" variant="ghost" className="h-7 gap-1 px-2" onClick={toggleSidebar}>
                  {sidebarCollapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
                  <span className="hidden sm:inline">List</span>
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 gap-1 px-2"
                  onClick={() => void loadSelectedObject(true)}
                  disabled={!sessionId || !selectedSp || loading}
                  title="Refresh live definition and bypass analysis cache"
                >
                  <RefreshCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} />
                  <span className="hidden sm:inline">Refresh</span>
                </Button>
                {loading && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-7 px-2"
                    onClick={() => abortRef.current?.abort()}
                  >
                    Cancel
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="outline"
                  className="h-7 gap-1 px-2"
                  disabled={!analysis}
                  onClick={() => analysis && downloadSpViewerHtml(analysis)}
                >
                  <Download className="h-3.5 w-3.5" />
                  HTML
                </Button>
              </div>
            </header>

            <main className="min-h-0 flex-1">
              {!sessionId && <CenterState icon={Database} title="Connect to a database first" description="SP Viewer uses the active SQL Server session for read-only metadata verification." />}
              {sessionId && !selectedSp && <CenterState icon={Workflow} title="Select a stored procedure or view" description="Choose an object from the list to start verified static analysis." />}
              {sessionId && selectedSp && loading && !analysis && <LoadingState objectName={selectedSp} />}
              {sessionId && selectedSp && !loading && error && (
                <CenterState icon={AlertCircle} title={analysisErrorTitle(errorStatus)} description={error} tone="error">
                  <Button size="sm" onClick={() => void loadSelectedObject(true)}>Retry analysis</Button>
                </CenterState>
              )}
              {sessionId && selectedSp && analysis && (
                <ScrollArea className="h-full">
                  <div className="space-y-4 p-4">
                    <ObjectSummary
                      analysis={analysis}
                      loading={loading}
                      activeFilter={activeFilter}
                      onFilter={toggleMetric}
                    />
                    <SafetyBanner analysis={analysis} />
                    {analysis.diagnostics.length > 0 && (
                      <DiagnosticsPanel
                        diagnostics={analysis.diagnostics}
                        compact
                        onSource={setSourceFocus}
                      />
                    )}
                    {analysis.result_sets.length > 1 && (
                      <ResultSelector
                        results={analysis.result_sets}
                        selectedId={selectedResultId}
                        activeFilter={activeFilter}
                        onSelect={setSelectedResultId}
                      />
                    )}
                    {activeFilter === "joins" ? <GlobalJoinPanel joins={analysis.joins ?? analysis.result_sets.flatMap(result => result.joins)} onSource={setSourceFocus} /> : selectedResultId === "__all__" && analysis.result_sets.length > 0 ? (
                      <div className="space-y-3">
                        {analysis.result_sets.map((result) => <ResultPathCard key={result.id} result={result}>
                          <ResultDashboard {...{
                            result, diagnostics: analysis.diagnostics, activeFilter, columnQuery, kindFilter,
                            evidenceFilter, columnSort, sortAscending
                          }} onQuery={setColumnQuery} onKind={setKindFilter} onEvidence={setEvidenceFilter}
                            onSort={changeSort} onSource={setSourceFocus} source={displayedSource}
                            onClearMetric={() => setActiveFilter(null)} />
                        </ResultPathCard>)}
                      </div>
                    ) : selectedResult ? (
                      <ResultDashboard
                        result={selectedResult}
                        diagnostics={analysis.diagnostics}
                        activeFilter={activeFilter}
                        columnQuery={columnQuery}
                        kindFilter={kindFilter}
                        evidenceFilter={evidenceFilter}
                        columnSort={columnSort}
                        sortAscending={sortAscending}
                        onQuery={setColumnQuery}
                        onKind={setKindFilter}
                        onEvidence={setEvidenceFilter}
                        onSort={changeSort}
                        onSource={setSourceFocus}
                        source={displayedSource}
                        onClearMetric={() => setActiveFilter(null)}
                      />
                    ) : (
                      <CenterState icon={Columns3} title="No returning result set detected" description="The source is available, but no statically returning SELECT or OUTPUT result was proven." />
                    )}
                  </div>
                </ScrollArea>
              )}
            </main>
          </div>
        </ResizablePanel>
      </ResizablePanelGroup>
      <SourceDialog source={displayedSource} focus={sourceFocus} onClose={() => setSourceFocus(null)} />
    </div>
  );
}

function ObjectSummary({
  analysis,
  loading,
  activeFilter,
  onFilter,
}: {
  analysis: SpViewerAnalysis;
  loading: boolean;
  activeFilter: DashboardFilter | null;
  onFilter: (filter: DashboardFilter) => void;
}) {
  const calculated = analysis.result_sets.flatMap((result) => result.output_columns).filter((column) => column.kind === "derived").length;
  const aggregates = analysis.result_sets.flatMap((result) => result.output_columns).filter((column) => column.kind === "aggregate").length;
  const sources = new Set(
    analysis.result_sets.flatMap((result) =>
      result.table_refs.map((ref) => [ref.database, ref.schema, ref.table].filter(Boolean).join("."))
    )
  ).size;
  const metrics: Array<{ id: DashboardFilter; label: string; value: number; icon: React.ElementType; tone: string }> = [
    { id: "output", label: "Output", value: analysis.coverage.output_columns, icon: Columns3, tone: "text-sky-400" },
    { id: "tables", label: "Sources", value: sources, icon: Database, tone: "text-emerald-400" },
    { id: "calculated", label: "Calculated", value: calculated, icon: Calculator, tone: "text-amber-400" },
    { id: "aggregates", label: "Aggregates", value: aggregates, icon: Workflow, tone: "text-violet-400" },
    { id: "joins", label: "Joins", value: analysis.coverage.joins, icon: GitBranch, tone: "text-cyan-400" },
    { id: "diagnostics", label: "Diagnostics", value: analysis.diagnostics.length, icon: AlertTriangle, tone: "text-rose-400" },
  ];
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-start gap-2 rounded-md border bg-card p-3">
        <Database className="mt-0.5 h-4 w-4 text-emerald-400" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="truncate text-base font-semibold">{analysis.object.schema}.{analysis.object.name}</h1>
            <Badge variant="outline" className="text-xs">{analysis.object.database}</Badge>
            <Badge variant="outline" className="text-xs capitalize">{analysis.object.source_mode} definition</Badge>
            {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            Analyzed {shortDate(analysis.analyzed_at)} · modified {shortDate(analysis.object.modified_at)} · {analysis.elapsed_ms.toFixed(0)} ms{analysis.cache.hit ? " · cache hit" : ""}
          </p>
        </div>
        <CopyButton value={analysis.object.definition_hash} label={`Hash ${analysis.object.definition_hash.slice(0, 12)}`} />
        <Badge variant="outline" className="max-w-72 truncate text-[10px]" title={analysis.analyzer_version}>{analysis.analyzer_version}</Badge>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        {metrics.map((metric) => (
          <button
            key={metric.id}
            type="button"
            onClick={() => onFilter(metric.id)}
            aria-pressed={activeFilter === metric.id}
            className={cn(
              "rounded-md border bg-card p-3 text-left transition-colors hover:border-primary/50 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring",
              activeFilter === metric.id && "border-primary bg-primary/10"
            )}
          >
            <div className="flex items-center justify-between"><span className="text-[11px] font-semibold uppercase text-muted-foreground">{metric.label}</span><metric.icon className={cn("h-4 w-4", metric.tone)} /></div>
            <p className="mt-1 text-2xl font-semibold">{metric.value}</p>
          </button>
        ))}
      </div>
    </section>
  );
}

function SafetyBanner({ analysis }: { analysis: SpViewerAnalysis }) {
  const unresolved = analysis.coverage.unresolved_columns + analysis.coverage.unresolved_joins + analysis.coverage.unresolved_result_sets;
  const unresolvedDiagnostics = analysis.diagnostics.filter(
    (diagnostic) => diagnostic.severity !== "info"
  ).length;
  const unresolvedSummary = `${analysis.coverage.unresolved_result_sets} result path(s), ${analysis.coverage.unresolved_columns} column(s), and ${analysis.coverage.unresolved_joins} join(s) unresolved; ${unresolvedDiagnostics} diagnostic(s) require review`;
  const reasonCodes = Array.from(
    new Set(
      analysis.diagnostics
        .filter((diagnostic) => diagnostic.severity !== "info")
        .map((diagnostic) => diagnostic.code)
    )
  ).slice(0, 3);
  return (
    <section className={cn(
      "flex flex-wrap items-center gap-3 rounded-md border p-3 text-sm",
      analysis.status === "verified" && "border-emerald-500/40 bg-emerald-500/10",
      analysis.status === "partial" && "border-amber-500/40 bg-amber-500/10",
      analysis.status === "failed" && "border-red-500/40 bg-red-500/10"
    )}>
      {analysis.status === "verified" ? <ShieldCheck className="h-5 w-5 text-emerald-400" /> : <AlertTriangle className={cn("h-5 w-5", analysis.status === "failed" ? "text-red-400" : "text-amber-400")} />}
      <div className="min-w-0 flex-1">
        <p className="font-semibold">{analysis.safety}</p>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {analysis.status === "verified"
            ? "Every displayed result fact passed its applicable evidence checks."
            : `${unresolvedSummary} (${unresolved} total); verified and resolved rows remain available.`}
        </p>
        {reasonCodes.length > 0 && (
          <p className="mt-1 truncate font-mono text-[10px] text-muted-foreground" title={reasonCodes.join(", ")}>
            Reasons: {reasonCodes.join(", ")}
          </p>
        )}
      </div>
      <StatusBadge status={analysis.status} />
    </section>
  );
}

function ResultSelector({ results, selectedId, activeFilter, onSelect }: { results: SpViewerResultSet[]; selectedId: string | null; activeFilter: DashboardFilter | null; onSelect: (id: string) => void }) {
  return (
    <section className="rounded-md border bg-card p-2">
      <div className="mb-2 flex items-center gap-2 px-1"><Workflow className="h-4 w-4 text-violet-400" /><h2 className="text-xs font-semibold uppercase text-muted-foreground">Possible result paths</h2></div>
      <div className="flex gap-2 overflow-x-auto pb-1">
        <button type="button" onClick={() => onSelect("__all__")} aria-pressed={selectedId === "__all__"}
          className={cn("w-56 shrink-0 rounded-md border bg-background/70 p-3 text-left hover:border-primary/50", selectedId === "__all__" && "border-primary bg-primary/10")}>
          <p className="text-sm font-semibold">All paths</p>
          <p className="mt-1 text-xs text-muted-foreground">Review all {results.length} possible results</p>
        </button>
        {results.map((result) => {
          const count = activeFilter ? countFor(result, activeFilter) : result.output_columns.length;
          return (
            <button
              key={result.id}
              type="button"
              onClick={() => onSelect(result.id)}
              className={cn(
                "w-72 shrink-0 rounded-md border bg-background/70 p-3 text-left hover:border-primary/50 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring",
                selectedId === result.id && "border-primary bg-primary/10",
                activeFilter && count === 0 && "opacity-50"
              )}
            >
              <div className="flex items-start gap-2"><span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold">{result.ordinal}</span><div className="min-w-0 flex-1"><p className="truncate text-sm font-semibold">{result.title}</p><p className="mt-1 truncate text-xs text-muted-foreground" title={result.path}>{result.path}</p></div><EvidenceBadge evidence={result.evidence} compact /></div>
              <p className="mt-2 text-xs text-muted-foreground">{count} {activeFilter ? FILTER_LABELS[activeFilter].toLowerCase() : "columns"} · {result.joins.length} joins</p>
            </button>
          );
        })}
      </div>
    </section>
  );
}

function ResultPathCard({ result, children }: { result: SpViewerResultSet; children: React.ReactNode }) {
  const [expanded, setExpanded] = React.useState(true);
  return <section className="rounded-md border bg-card"><button type="button" onClick={() => setExpanded(value => !value)}
    className="flex w-full items-center gap-2 p-3 text-left" aria-expanded={expanded}>
    {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
    <span className="min-w-0 flex-1"><span className="block truncate text-sm font-semibold">{result.title}</span><span className="block truncate text-xs text-muted-foreground">{result.path}</span></span>
    <Badge variant="outline">{result.output_columns.length} columns</Badge><Badge variant="outline">{result.joins.length} joins</Badge><EvidenceBadge evidence={result.evidence} compact />
  </button>{expanded && <div className="space-y-4 border-t p-3">{children}</div>}</section>;
}

function ResultDashboard(props: {
  result: SpViewerResultSet;
  diagnostics: SpViewerDiagnostic[];
  activeFilter: DashboardFilter | null;
  columnQuery: string;
  kindFilter: SpViewerColumnKind | "all";
  evidenceFilter: SpViewerEvidence | "all";
  columnSort: ColumnSort;
  sortAscending: boolean;
  onQuery: (value: string) => void;
  onKind: (value: SpViewerColumnKind | "all") => void;
  onEvidence: (value: SpViewerEvidence | "all") => void;
  onSort: (value: ColumnSort) => void;
  onSource: (focus: SourceFocus) => void;
  source: string;
  onClearMetric: () => void;
}) {
  const { result, activeFilter } = props;
  return (
    <div className="space-y-4">
      {activeFilter && (
        <div className="flex items-center gap-2 rounded-md border bg-card px-3 py-2 text-xs"><span className="text-muted-foreground">Showing</span><Badge variant="outline">{FILTER_LABELS[activeFilter]}</Badge><span className="text-muted-foreground">in {result.title}</span><Badge variant="secondary">{countFor(result, activeFilter)} found</Badge><span className="flex-1" /><Button size="icon" variant="ghost" className="h-7 w-7" onClick={props.onClearMetric} title="Clear metric filter"><X className="h-3.5 w-3.5" /></Button></div>
      )}
      {(!activeFilter || ["output", "calculated", "aggregates"].includes(activeFilter)) && (
        <OutputTable
          {...props}
          columns={
            activeFilter === "calculated"
              ? result.output_columns.filter((column) => column.kind === "derived")
              : activeFilter === "aggregates"
                ? result.output_columns.filter((column) => column.kind === "aggregate")
                : result.output_columns
          }
        />
      )}
      {(!activeFilter || activeFilter === "tables") && <SourcePanel refs={result.table_refs} onSource={props.onSource} />}
      {(!activeFilter || activeFilter === "joins") && <LogicPanel result={result} onSource={props.onSource} />}
      {activeFilter === "diagnostics" && <DiagnosticsPanel diagnostics={props.diagnostics} onSource={props.onSource} />}
    </div>
  );
}

function OutputTable({
  columns,
  columnQuery,
  kindFilter,
  evidenceFilter,
  columnSort,
  sortAscending,
  onQuery,
  onKind,
  onEvidence,
  onSort,
  onSource,
}: {
  columns: SpViewerOutputColumn[];
  columnQuery: string;
  kindFilter: SpViewerColumnKind | "all";
  evidenceFilter: SpViewerEvidence | "all";
  columnSort: ColumnSort;
  sortAscending: boolean;
  onQuery: (value: string) => void;
  onKind: (value: SpViewerColumnKind | "all") => void;
  onEvidence: (value: SpViewerEvidence | "all") => void;
  onSort: (value: ColumnSort) => void;
  onSource: (focus: SourceFocus) => void;
}) {
  const searchRef = React.useRef<HTMLInputElement>(null);
  const [page, setPage] = React.useState(0);
  const deferredColumnQuery = React.useDeferredValue(columnQuery);
  React.useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const editing = target?.tagName === "INPUT" || target?.tagName === "TEXTAREA" || target?.isContentEditable;
      if (event.key === "/" && !editing) {
        event.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, []);

  const query = deferredColumnQuery.trim().toLowerCase();
  const visible = React.useMemo(() => {
    const filtered = columns.filter((column) => {
      const text = [column.output_name, column.data_type, column.expression, column.formula_summary, sourceLabel(column)].filter(Boolean).join(" ").toLowerCase();
      return (!query || text.includes(query)) && (kindFilter === "all" || column.kind === kindFilter) && (evidenceFilter === "all" || column.evidence === evidenceFilter);
    });
    const factor = sortAscending ? 1 : -1;
    return [...filtered].sort((left, right) => {
      if (columnSort === "ordinal") return (left.ordinal - right.ordinal) * factor;
      const leftValue = columnSort === "name" ? left.output_name : columnSort === "kind" ? left.kind : columnSort === "source" ? sourceLabel(left) : left.evidence;
      const rightValue = columnSort === "name" ? right.output_name : columnSort === "kind" ? right.kind : columnSort === "source" ? sourceLabel(right) : right.evidence;
      return leftValue.localeCompare(rightValue) * factor;
    });
  }, [columnSort, columns, evidenceFilter, kindFilter, query, sortAscending]);
  React.useEffect(() => {
    setPage(0);
  }, [columnSort, columns, evidenceFilter, kindFilter, query, sortAscending]);
  const pageSize = 100;
  const pageCount = Math.max(1, Math.ceil(visible.length / pageSize));
  const pageIndex = Math.min(page, pageCount - 1);
  const pageStart = pageIndex * pageSize;
  const pageColumns = visible.slice(pageStart, pageStart + pageSize);

  const clear = () => {
    onQuery("");
    onKind("all");
    onEvidence("all");
    searchRef.current?.focus();
  };
  return (
    <section className="overflow-hidden rounded-md border bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b p-3">
        <div className="flex items-center gap-2"><Columns3 className="h-4 w-4 text-sky-400" /><h2 className="text-sm font-semibold">Output Columns</h2><Badge variant="outline" className="text-xs">{visible.length} of {columns.length}</Badge></div>
        <div className="relative min-w-64 flex-1 sm:ml-3">
          <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input ref={searchRef} value={columnQuery} onChange={(event) => onQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") clear(); }} placeholder="Search output, source, type, expression…" className="h-8 pl-8 pr-8 text-xs" aria-label="Search output columns" />
          {columnQuery && <button type="button" onClick={() => onQuery("")} className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground" aria-label="Clear search"><X className="h-3.5 w-3.5" /></button>}
        </div>
        <Select value={kindFilter} onChange={(event) => onKind(event.target.value as SpViewerColumnKind | "all")} className="h-8 text-xs" aria-label="Filter column kind"><option value="all">All kinds</option>{(["direct", "derived", "aggregate", "constant", "variable", "unknown"] as const).map((kind) => <option key={kind} value={kind}>{kind}</option>)}</Select>
        <Select value={evidenceFilter} onChange={(event) => onEvidence(event.target.value as SpViewerEvidence | "all")} className="h-8 text-xs" aria-label="Filter evidence"><option value="all">All evidence</option><option value="database_verified">Database verified</option><option value="statically_resolved">Statically resolved</option><option value="unresolved">Unresolved</option></Select>
        {(columnQuery || kindFilter !== "all" || evidenceFilter !== "all") && <Button size="sm" variant="ghost" className="h-8" onClick={clear}>Clear</Button>}
      </div>
      {columns.length === 0 ? (
        <EmptyRows text="No output columns exist in this result path." />
      ) : visible.length === 0 ? (
        <EmptyRows text="No columns match the current search and filters." action={<Button size="sm" variant="outline" onClick={clear}>Clear filters</Button>} />
      ) : (
        <>
          <div className="max-h-[42rem] overflow-auto">
            <table className="min-w-[1050px] w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 z-10 bg-muted/95 text-muted-foreground backdrop-blur">
              <tr><SortableHead label="#" sort="ordinal" active={columnSort} ascending={sortAscending} onSort={onSort} className="w-14" /><SortableHead label="Output" sort="name" active={columnSort} ascending={sortAscending} onSort={onSort} className="w-56" /><SortableHead label="Kind" sort="kind" active={columnSort} ascending={sortAscending} onSort={onSort} className="w-32" /><SortableHead label="Source" sort="source" active={columnSort} ascending={sortAscending} onSort={onSort} className="min-w-72" /><th className="min-w-80 px-3 py-2 font-semibold">Expression</th><th className="w-36 px-3 py-2 font-semibold">Data type</th><SortableHead label="Evidence" sort="evidence" active={columnSort} ascending={sortAscending} onSort={onSort} className="w-44" /></tr>
            </thead>
            <tbody>
              {pageColumns.map((column) => (
                <tr key={column.id} className="border-t align-top hover:bg-muted/30">
                  <td className="px-3 py-3 text-muted-foreground">{column.ordinal}</td>
                  <td className="px-3 py-3"><div className="flex items-start gap-1"><div className="min-w-0 flex-1"><p className="break-words font-semibold">{column.output_name}</p><p className="mt-1 text-[11px] text-muted-foreground">{column.formula_summary}</p></div><CopyButton value={column.output_name} iconOnly /></div>{column.span && <SourceLink span={column.span} label={column.output_name} onSource={onSource} />}</td>
                  <td className="px-3 py-3"><KindBadge kind={column.kind} /></td>
                  <td className="px-3 py-3"><SourceColumns column={column} /></td>
                  <td className="px-3 py-3"><div className="flex items-start gap-1"><code className="sp-viewer-code block max-h-36 min-w-0 flex-1 overflow-auto whitespace-pre-wrap rounded p-2 font-mono text-[11px] leading-5">{column.expression}</code><CopyButton value={column.expression} iconOnly /></div></td>
                  <td className="px-3 py-3"><span className="font-mono text-[11px]">{column.data_type ?? "Unknown"}</span><p className="mt-1 text-[10px] text-muted-foreground">{column.is_nullable == null ? "Nullability unknown" : column.is_nullable ? "Nullable" : "Not nullable"}</p></td>
                  <td className="px-3 py-3"><EvidenceBadge evidence={column.evidence} />{column.unresolved_tokens.length > 0 && <p className="mt-1 break-words text-[10px] text-red-400">{column.unresolved_tokens.join(", ")}</p>}</td>
                </tr>
              ))}
            </tbody>
            </table>
          </div>
          {pageCount > 1 && (
            <div className="flex items-center justify-end gap-2 border-t px-3 py-2 text-xs">
            <span className="mr-auto text-muted-foreground">
              {pageStart + 1}-{Math.min(pageStart + pageSize, visible.length)} of {visible.length}
            </span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-7"
              disabled={pageIndex === 0}
              onClick={() => setPage((current) => Math.max(0, current - 1))}
            >
              Previous
            </Button>
            <span className="min-w-20 text-center text-muted-foreground">
              Page {pageIndex + 1} of {pageCount}
            </span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-7"
              disabled={pageIndex >= pageCount - 1}
              onClick={() => setPage((current) => Math.min(pageCount - 1, current + 1))}
            >
              Next
            </Button>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function SourcePanel({ refs, onSource }: { refs: SpViewerTableRef[]; onSource: (focus: SourceFocus) => void }) {
  return (
    <section className="rounded-md border bg-card">
      <div className="flex items-center gap-2 border-b px-4 py-3"><Table2 className="h-4 w-4 text-emerald-400" /><h2 className="text-sm font-semibold">Source Objects</h2><Badge variant="outline" className="text-xs">{refs.length}</Badge></div>
      {refs.length === 0 ? <EmptyRows text="No source objects were proven." /> : <div className="grid gap-3 p-4 md:grid-cols-2 xl:grid-cols-3">{refs.map((ref) => <div key={ref.id} className="rounded-md border bg-background/70 p-3"><div className="flex items-start gap-2"><Database className="mt-0.5 h-4 w-4 text-emerald-400" /><div className="min-w-0 flex-1"><p className="truncate font-mono text-xs font-semibold" title={[ref.database, ref.schema, ref.table].filter(Boolean).join(".")}>{[ref.database, ref.schema, ref.table].filter(Boolean).join(".")}</p><p className="mt-1 text-[11px] text-muted-foreground">Alias {ref.alias} · {ref.kind}</p></div><EvidenceBadge evidence={ref.evidence} compact /></div>{ref.span && <SourceLink span={ref.span} label={ref.table} onSource={onSource} />}</div>)}</div>}
    </section>
  );
}

function LogicPanel({ result, onSource }: { result: SpViewerResultSet; onSource: (focus: SourceFocus) => void }) {
  return (
    <section className="rounded-md border bg-card">
      <div className="flex items-center gap-2 border-b px-4 py-3"><GitBranch className="h-4 w-4 text-cyan-400" /><h2 className="text-sm font-semibold">Join and Result Logic</h2></div>
      {result.joins.length === 0 && result.filters.length === 0 && result.group_by.length === 0 && result.having.length === 0 && result.order_by.length === 0 ? <EmptyRows text="No join, filter, grouping, or ordering logic was detected." /> : <div className="space-y-4 p-4">
        {result.joins.length > 0 && <LogicSection title="Joins" icon={GitBranch}>{result.joins.map((join) => <JoinCard key={join.id} join={join} onSource={onSource} />)}</LogicSection>}
        {result.filters.length > 0 && <CodeList title="Where" icon={Filter} values={result.filters} />}
        {result.group_by.length > 0 && <ChipList title="Group by" icon={Workflow} values={result.group_by} />}
        {result.having.length > 0 && <CodeList title="Having" icon={Filter} values={result.having} />}
        {result.order_by.length > 0 && <ChipList title="Order by" icon={Columns3} values={result.order_by} />}
      </div>}
    </section>
  );
}

function JoinCard({ join, onSource }: { join: SpViewerJoin; onSource: (focus: SourceFocus) => void }) {
  const [expanded, setExpanded] = React.useState(true);
  return <div className="rounded-md border bg-background/70 p-3"><div className="flex items-start gap-2"><button type="button" onClick={() => setExpanded((value) => !value)} className="mt-0.5 text-muted-foreground" aria-label={expanded ? "Collapse join" : "Expand join"}>{expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}</button><div className="min-w-0 flex-1"><p className="break-words text-xs font-semibold">{join.join_type} {join.right_source}{join.right_alias ? ` AS ${join.right_alias}` : ""}</p><p className="mt-1 truncate text-[11px] text-muted-foreground" title={join.left_source}>From {join.left_source}</p></div><EvidenceBadge evidence={join.evidence} compact /><CopyButton value={join.condition || `${join.join_type} ${join.right_source}`} iconOnly /></div>{expanded && <>{join.condition && <code className="sp-viewer-code mt-3 block max-h-52 overflow-auto whitespace-pre-wrap rounded p-3 font-mono text-xs leading-5">{join.condition}</code>}{join.predicate_columns.length > 0 && <div className="mt-2 flex flex-wrap gap-1">{join.predicate_columns.map((column, index) => <Badge key={`${column.raw}-${index}`} variant="outline" className="font-mono text-[10px]">{[column.schema, column.table, column.column].filter(Boolean).join(".")}</Badge>)}</div>}{join.span && <SourceLink span={join.span} label={`${join.join_type} ${join.right_source}`} onSource={onSource} />}</>}</div>;
}

function GlobalJoinPanel({ joins, onSource }: { joins: SpViewerJoin[]; onSource: (focus: SourceFocus) => void }) {
  const [type, setType] = React.useState("all");
  const [owner, setOwner] = React.useState("all");
  const [path, setPath] = React.useState("all");
  const [evidence, setEvidence] = React.useState("all");
  const types = Array.from(new Set(joins.map(join => join.join_type))).sort();
  const owners = Array.from(new Set(joins.map(join => join.owner_procedure || "Selected procedure"))).sort();
  const paths = Array.from(new Set(joins.map(join => join.path || "Always"))).sort();
  const visible = joins.filter(join => (type === "all" || join.join_type === type) && (owner === "all" || (join.owner_procedure || "Selected procedure") === owner) && (path === "all" || (join.path || "Always") === path) && (evidence === "all" || join.evidence === evidence));
  return <section className="rounded-md border bg-card"><div className="flex flex-wrap items-center gap-2 border-b p-3"><GitBranch className="h-4 w-4 text-cyan-400" /><h2 className="text-sm font-semibold">All joins in this procedure</h2><Badge variant="outline">{visible.length} of {joins.length}</Badge><span className="flex-1" />
    <Select aria-label="Filter join type" value={type} onChange={event => setType(event.target.value)} className="h-8 text-xs"><option value="all">All join types</option>{types.map(value => <option key={value}>{value}</option>)}</Select>
    <Select aria-label="Filter join procedure" value={owner} onChange={event => setOwner(event.target.value)} className="h-8 text-xs"><option value="all">All procedures</option>{owners.map(value => <option key={value}>{value}</option>)}</Select>
    <Select aria-label="Filter join path" value={path} onChange={event => setPath(event.target.value)} className="h-8 text-xs"><option value="all">All paths</option>{paths.map(value => <option key={value}>{value}</option>)}</Select>
    <Select aria-label="Filter join evidence" value={evidence} onChange={event => setEvidence(event.target.value)} className="h-8 text-xs"><option value="all">All reliability levels</option><option value="database_verified">Database verified</option><option value="statically_resolved">Statically resolved</option><option value="unresolved">Needs review</option></Select>
  </div>{visible.length === 0 ? <EmptyRows text="No joins match these filters." /> : <div className="space-y-2 p-4">{visible.map((join, index) => <div key={`${join.id}-${index}`}><p className="mb-1 text-[10px] text-muted-foreground">{join.owner_procedure || "Selected procedure"} · {join.statement_kind || "select"} · {join.path || "Always"}</p><JoinCard join={join} onSource={onSource} /></div>)}</div>}</section>;
}

function DiagnosticsPanel({ diagnostics, compact, onSource }: { diagnostics: SpViewerDiagnostic[]; compact?: boolean; onSource: (focus: SourceFocus) => void }) {
  const [expanded, setExpanded] = React.useState(true);
  const [filter, setFilter] = React.useState<"all" | "attention" | "error" | "warning" | "info">("all");
  React.useEffect(() => { setExpanded(true); setFilter("all"); }, [diagnostics]);
  const shown = diagnostics.filter(item => filter === "all" || (filter === "attention" ? item.severity !== "info" : item.severity === filter));
  return <section className={cn("rounded-md border bg-card", compact && "border-amber-500/30")}>
    <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3"><button type="button" onClick={() => setExpanded(value => !value)}
      aria-label={expanded ? "Collapse diagnostics" : "Expand diagnostics"} aria-expanded={expanded} className="flex items-center gap-2">
      {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}<AlertTriangle className="h-4 w-4 text-amber-400" /><h2 className="text-sm font-semibold">What needs review?</h2>
    </button><Badge variant="outline" className="text-xs">{diagnostics.length}</Badge><span className="flex-1" />
      {expanded && <Select value={filter} onChange={event => setFilter(event.target.value as typeof filter)} className="h-8 text-xs" aria-label="Filter diagnostics">
        <option value="all">All messages</option><option value="attention">Needs attention</option><option value="error">Errors</option><option value="warning">Warnings</option><option value="info">Information</option>
      </Select>}
    </div>{expanded && (diagnostics.length === 0 ? <EmptyRows text="No review items were found." /> : shown.length === 0 ? <EmptyRows text="No messages match this filter." /> : <div className="divide-y">{shown.map((diagnostic, index) => <div key={`${diagnostic.code}-${index}`} className="p-3"><div className="flex items-start gap-2"><DiagnosticIcon severity={diagnostic.severity} /><div className="min-w-0 flex-1"><p className="text-xs">{diagnostic.message}</p>{diagnostic.remediation && <p className="mt-1 text-[11px] text-muted-foreground"><span className="font-medium">What to do:</span> {diagnostic.remediation}</p>}<div className="mt-2 flex flex-wrap items-center gap-2"><code className="text-[10px] text-muted-foreground">{diagnostic.code}</code><Badge variant="outline" className="text-[10px]">{diagnostic.scope}</Badge></div>{diagnostic.span && <SourceLink span={diagnostic.span} label={diagnostic.code} onSource={onSource} />}</div></div></div>)}</div>)}
  </section>;
}

function SourceDialog({ source, focus, onClose }: { source: string; focus: SourceFocus | null; onClose: () => void }) {
  const lines = source.split(/\r?\n/);
  const start = focus ? Math.max(1, focus.span.start_line - 4) : 1;
  const end = focus ? Math.min(lines.length, Math.max(focus.span.end_line + 4, focus.span.start_line + 8)) : 1;
  return <Dialog open={Boolean(focus)} onOpenChange={(open) => { if (!open) onClose(); }}><DialogContent><DialogHeader><DialogTitle className="truncate">Source · {focus?.label}</DialogTitle><p className="text-xs text-muted-foreground">Lines {focus?.span.start_line}–{focus?.span.end_line}</p></DialogHeader><div className="max-h-[60vh] overflow-auto rounded-md border bg-slate-950 p-3 font-mono text-xs text-slate-200">{focus && lines.slice(start - 1, end).map((line, index) => { const number = start + index; const highlighted = number >= focus.span.start_line && number <= focus.span.end_line; return <div key={number} className={cn("flex min-w-max", highlighted && "bg-amber-500/20 text-amber-100")}><span className="mr-4 w-10 select-none text-right text-slate-500">{number}</span><pre className="whitespace-pre">{line || " "}</pre></div>; })}</div><DialogFooter><CopyButton value={focus ? source.slice(focus.span.start_offset, focus.span.start_offset + focus.span.length) : ""} label="Copy selection" /><Button variant="outline" onClick={onClose}>Close</Button></DialogFooter></DialogContent></Dialog>;
}

function LogicSection({ title, icon: Icon, children }: { title: string; icon: React.ElementType; children: React.ReactNode }) { return <div><div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase text-muted-foreground"><Icon className="h-3.5 w-3.5" />{title}</div><div className="space-y-2">{children}</div></div>; }
function CodeList({ title, icon, values }: { title: string; icon: React.ElementType; values: string[] }) { return <LogicSection title={title} icon={icon}>{values.map((value, index) => <div key={`${value}-${index}`} className="flex items-start gap-1"><code className="sp-viewer-code block min-w-0 flex-1 whitespace-pre-wrap rounded p-3 font-mono text-xs leading-5">{value}</code><CopyButton value={value} iconOnly /></div>)}</LogicSection>; }
function ChipList({ title, icon, values }: { title: string; icon: React.ElementType; values: string[] }) { return <LogicSection title={title} icon={icon}><div className="flex flex-wrap gap-1">{values.map((value) => <Badge key={value} variant="outline" className="font-mono text-[10px]">{value}</Badge>)}</div></LogicSection>; }

function SourceColumns({ column }: { column: SpViewerOutputColumn }) {
  if (column.source_columns.length === 0) return <Badge variant={column.evidence === "unresolved" ? "destructive" : "secondary"} className="text-[10px]">{column.evidence === "unresolved" ? "No proven source" : "Calculated value"}</Badge>;
  return <div><div className="flex flex-wrap gap-1">{column.source_columns.map((source, index) => { const label = [source.database, source.schema, source.table, source.column].filter(Boolean).join("."); return <span key={`${label}-${index}`} className="inline-flex max-w-full items-center gap-1 rounded-md border px-2 py-1 font-mono text-[10px]" title={label}><span className="truncate">{label}</span><CopyButton value={label} iconOnly /></span>; })}</div>{column.via_intermediates && column.via_intermediates.length > 0 && <p className="mt-1 text-[10px] text-muted-foreground">Via {column.via_intermediates.join(", ")} · original source shown above</p>}</div>;
}

function SourceLink({ span, label, onSource }: { span: SourceSpan; label: string; onSource: (focus: SourceFocus) => void }) { return <button type="button" onClick={() => onSource({ label, span })} className="mt-2 inline-flex items-center gap-1 text-[10px] text-primary hover:underline"><ExternalLink className="h-3 w-3" />Line {span.start_line}:{span.start_column}</button>; }

function CopyButton({ value, label, iconOnly }: { value: string; label?: string; iconOnly?: boolean }) {
  const [copied, setCopied] = React.useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(value); setCopied(true); window.setTimeout(() => setCopied(false), 1200); } catch { setCopied(false); }
  };
  return <Button type="button" size={iconOnly ? "icon" : "sm"} variant="ghost" className={cn(iconOnly ? "h-6 w-6 shrink-0" : "h-7 gap-1 px-2 text-[11px]")} onClick={() => void copy()} title={copied ? "Copied" : "Copy"}>{copied ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> : iconOnly ? <Copy className="h-3 w-3" /> : <Clipboard className="h-3.5 w-3.5" />}{!iconOnly && (copied ? "Copied" : label ?? "Copy")}</Button>;
}

function SortableHead({ label, sort, active, ascending, onSort, className }: { label: string; sort: ColumnSort; active: ColumnSort; ascending: boolean; onSort: (sort: ColumnSort) => void; className?: string }) { return <th className={cn("px-3 py-2 font-semibold", className)}><button type="button" onClick={() => onSort(sort)} className="inline-flex items-center gap-1 hover:text-foreground">{label}{active === sort && <ChevronDown className={cn("h-3 w-3 transition-transform", !ascending && "rotate-180")} />}</button></th>; }

function KindBadge({ kind }: { kind: SpViewerColumnKind }) { const classes: Record<SpViewerColumnKind, string> = { direct: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300", derived: "border-amber-500/40 bg-amber-500/10 text-amber-300", aggregate: "border-violet-500/40 bg-violet-500/10 text-violet-300", constant: "border-sky-500/40 bg-sky-500/10 text-sky-300", variable: "border-cyan-500/40 bg-cyan-500/10 text-cyan-300", unknown: "border-red-500/40 bg-red-500/10 text-red-300" }; return <span className={cn("inline-flex rounded-md border px-2 py-0.5 text-[10px] font-medium capitalize", classes[kind])}>{kind}</span>; }
function EvidenceBadge({ evidence, compact }: { evidence: SpViewerEvidence; compact?: boolean }) { return <span className={cn("inline-flex shrink-0 items-center rounded-md border px-2 py-0.5 font-medium", compact ? "max-w-24 truncate text-[9px]" : "text-[10px]", evidence === "database_verified" && "border-emerald-500/40 bg-emerald-500/10 text-emerald-300", evidence === "statically_resolved" && "border-amber-500/40 bg-amber-500/10 text-amber-300", evidence === "unresolved" && "border-red-500/40 bg-red-500/10 text-red-300")} title={EVIDENCE_LABELS[evidence]}>{EVIDENCE_LABELS[evidence]}</span>; }
function StatusBadge({ status }: { status: SpViewerAnalysis["status"] }) { return <Badge variant="outline" className={cn("shrink-0 text-xs capitalize", status === "verified" && "border-emerald-500/40 text-emerald-300", status === "partial" && "border-amber-500/40 text-amber-300", status === "failed" && "border-red-500/40 text-red-300")}>{status}</Badge>; }
function DiagnosticIcon({ severity }: { severity: SpViewerDiagnostic["severity"] }) { return severity === "error" ? <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" /> : severity === "warning" ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" /> : <Info className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" />; }

function EmptyRows({ text, action }: { text: string; action?: React.ReactNode }) { return <div className="p-8 text-center"><p className="text-sm text-muted-foreground">{text}</p>{action && <div className="mt-3">{action}</div>}</div>; }

function CenterState({ icon: Icon, title, description, tone, children }: { icon: React.ElementType; title: string; description: string; tone?: "error"; children?: React.ReactNode }) { return <div className="flex h-full items-center justify-center p-6"><div className="max-w-xl text-center"><Icon className={cn("mx-auto h-9 w-9 text-muted-foreground", tone === "error" && "text-red-400")} /><h2 className={cn("mt-3 text-base font-semibold", tone === "error" && "text-red-400")}>{title}</h2><p className="mt-1 text-sm text-muted-foreground">{description}</p>{children && <div className="mt-4">{children}</div>}</div></div>; }

function LoadingState({ objectName }: { objectName: string }) { return <div className="space-y-4 p-4"><div className="flex items-center gap-3 rounded-md border bg-card p-4"><Loader2 className="h-5 w-5 animate-spin text-primary" /><div><p className="text-sm font-semibold">Analyzing {objectName}</p><p className="text-xs text-muted-foreground">Parsing T-SQL and cross-checking read-only SQL Server metadata…</p></div></div><div className="grid grid-cols-2 gap-3 lg:grid-cols-6">{Array.from({ length: 6 }).map((_, index) => <div key={index} className="h-24 animate-pulse rounded-md border bg-muted/40" />)}</div><div className="h-72 animate-pulse rounded-md border bg-muted/30" /></div>; }
