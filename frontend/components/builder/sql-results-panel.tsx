"use client";

import * as React from "react";
import CodeMirror from "@uiw/react-codemirror";
import { autocompletion } from "@codemirror/autocomplete";
import { sql as sqlLang } from "@codemirror/lang-sql";
import type { Extension } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { flexRender, getCoreRowModel, useReactTable, type ColumnDef } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { AlertTriangle, Braces, Check, ChevronLeft, ChevronRight, CircleCheck, Copy, FileCheck2, Loader2, Play, RefreshCw, WandSparkles, Wrench } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import {
  executeCurrentCanvasQuery,
  executeParameterizedCanvasQuery,
} from "@/lib/query-execution";
import { diagnosticLocation, groupQueryDiagnostics } from "@/lib/diagnostics";
import { documentToCanvas } from "@/lib/query-document";
import { createSqlCompletionSource } from "@/lib/sql-completion";
import type { QueryFormatResponse, SnippetDetail } from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useFeatureStore } from "@/stores/feature-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useParameterStore } from "@/stores/parameter-store";
import { useUiStore } from "@/stores/ui-store";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { ResizablePanelGroup, ResizablePanel, ResizableHandle } from "@/components/ui/resizable";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import SnippetManager from "@/components/builder/snippet-manager";
import ResultWorkbenchGrid from "@/components/builder/result-workbench-grid";
import QueryParameterPanel from "@/components/builder/query-parameter-panel";
import QueryAutomationPanel from "@/components/builder/query-automation-panel";
import TeamQueryLibraryPanel from "@/components/builder/team-query-library-panel";
import ComplexVisualSqlPanel from "@/components/builder/complex-visual-sql-panel";
import QueryPerformancePanel from "@/components/builder/query-performance-panel";
import QueryAccuracyPanel from "@/components/builder/query-accuracy-panel";
import QueryHistoryPanel from "@/components/builder/query-history-panel";

let sqlGeneration = 0;

function isAbort(error: unknown) {
  return error instanceof DOMException && error.name === "AbortError";
}

function emptySelectionDiagnostic() {
  return {
    code: "OUTPUT_COLUMN_REQUIRED",
    severity: "error" as const,
    blocking: true,
    message: "At least one output column is required.",
    remediation: "Select one or more columns before validating or running this query.",
  };
}

function useDebouncedSqlGeneration() {
  const nodes = useCanvasStore((state) => state.nodes);
  const joins = useCanvasStore((state) => state.joins);
  const columns = useCanvasStore((state) => state.columns);
  const filters = useCanvasStore((state) => state.filters);
  const groupBy = useCanvasStore((state) => state.groupBy);
  const orderBy = useCanvasStore((state) => state.orderBy);
  const distinct = useCanvasStore((state) => state.distinct);
  const top = useCanvasStore((state) => state.top);
  const document = useCanvasStore((state) => state.document);

  React.useEffect(() => {
    const store = useCanvasStore.getState();
    if (document) return;
    const generation = ++sqlGeneration;
    const controller = new AbortController();
    if (nodes.length === 0) {
      store.setSql("", []);
      store.setDocumentDiagnostics([]);
      store.setGenerating(false);
      return () => controller.abort();
    }
    if (columns.length === 0) {
      store.setSql("", []);
      store.setDocumentDiagnostics([emptySelectionDiagnostic()]);
      store.setGenerating(false);
      return () => controller.abort();
    }

    store.setGenerating(true);
    const timeout = window.setTimeout(async () => {
      try {
        const response = await api.generateSql(useCanvasStore.getState().toCanvasState(), controller.signal);
        if (generation !== sqlGeneration || controller.signal.aborted) return;
        const current = useCanvasStore.getState();
        current.setSql(response.sql, response.warnings);
        current.setDocumentDiagnostics([]);
        current.setRunError(null);
      } catch (error) {
        if (isAbort(error) || generation !== sqlGeneration) return;
        const message = error instanceof ApiError ? error.message : "SQL generation failed.";
        const current = useCanvasStore.getState();
        current.setSql("", []);
        current.setRunError(message);
      } finally {
        if (generation === sqlGeneration) useCanvasStore.getState().setGenerating(false);
      }
    }, 250);
    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [nodes, joins, columns, filters, groupBy, orderBy, distinct, top, document]);
}

function quoteIdentifier(value: string) {
  return `[${value.replace(/]/g, "]]" )}]`;
}

function applyDocumentResponse(source: string, response: Awaited<ReturnType<typeof api.parseQueryDocument>>) {
  if (!response.document) return false;
  const converted = documentToCanvas(response.document, useSchemaStore.getState().schema);
  useCanvasStore.getState().loadQueryDocument(
    source,
    response,
    converted.canvas,
    converted.tableMeta,
    converted.positions
  );
  return true;
}

function usePendingDocumentEditSync() {
  const pending = useCanvasStore((state) => state.pendingDocumentEdit);

  React.useEffect(() => {
    if (!pending) return;
    const controller = new AbortController();
    const store = useCanvasStore.getState();
    const document = store.document;
    const node = store.nodes.find((item) => item.id === pending.nodeId);
    if (!document || !node) {
      store.clearPendingDocumentEdit();
      return () => controller.abort();
    }

    const qualifier = node.alias || node.table;
    const expression = pending.column
      ? `${quoteIdentifier(qualifier)}.${quoteIdentifier(pending.column)}`
      : null;
    const expressions = (pending.columns ?? []).map(
      (column) => `${quoteIdentifier(qualifier)}.${quoteIdentifier(column)}`
    );
    const operation = pending.type === "add_projection"
      ? { type: "add_projection" as const, expression }
      : pending.type === "add_projections"
        ? { type: "add_projections" as const, expressions }
        : pending.type === "remove_projections"
          ? { type: "remove_projections" as const, projection_ids: pending.projectionIds ?? [] }
          : { type: "remove_projection" as const, projection_id: pending.projectionId };
    const isCurrent = () => useCanvasStore.getState().pendingDocumentEdit?.id === pending.id;
    const finish = () => {
      if (!isCurrent()) return;
      const current = useCanvasStore.getState();
      current.clearPendingDocumentEdit();
      current.setGenerating(false);
    };

    store.setGenerating(true);
    void api.editQueryDocument({
      session_id: useConnectionStore.getState().sessionId,
      sql: store.sql,
      base_source_hash: document.source_hash,
      consistency_mode: store.consistencyMode,
      operation,
    }, controller.signal).then((response) => {
      if (!isCurrent() || controller.signal.aborted) return;
      if (!response.success || !response.document) {
        finish();
        const current = useCanvasStore.getState();
        current.setDocumentDiagnostics(response.diagnostics);
        current.setRunError(response.diagnostics[0]?.message || "The column edit could not be applied safely.");
        return;
      }
      finish();
      applyDocumentResponse(response.source, response);
    }).catch((error) => {
      if (!isCurrent() || isAbort(error)) return;
      finish();
      useCanvasStore.getState().setRunError(error instanceof ApiError ? error.message : "The column edit failed.");
    });

    return () => controller.abort();
  }, [pending]);
}

function LegacyResultsGrid() {
  const results = useCanvasStore((state) => state.results);
  const resultsStale = useCanvasStore((state) => state.resultsStale);
  const [page, setPage] = React.useState(0);
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const rowsPerPage = React.useMemo(
    () => Math.max(1, Math.min(100, Math.floor(5000 / Math.max(1, results?.columns.length ?? 1)))),
    [results?.columns.length]
  );
  const pageCount = Math.max(1, Math.ceil((results?.rows.length ?? 0) / rowsPerPage));
  const pageRows = React.useMemo(
    () => results?.rows.slice(page * rowsPerPage, (page + 1) * rowsPerPage) ?? [],
    [page, results?.rows, rowsPerPage]
  );

  React.useEffect(() => setPage(0), [results]);
  React.useEffect(() => {
    if (page >= pageCount) setPage(pageCount - 1);
  }, [page, pageCount]);

  const columns = React.useMemo<ColumnDef<unknown[]>[]>(
    () => (results?.columns ?? []).map((name, index) => ({
      id: `${index}_${name}`,
      header: name,
      accessorFn: (row) => row[index],
      cell: (info) => {
        const value = info.getValue();
        if (value === null || value === undefined) return <span className="italic text-muted-foreground">NULL</span>;
        return String(value);
      },
    })),
    [results?.columns]
  );
  const table = useReactTable({ data: pageRows, columns, getCoreRowModel: getCoreRowModel() });
  const visibleColumns = table.getVisibleLeafColumns();
  const columnVirtualizer = useVirtualizer({
    count: visibleColumns.length,
    getScrollElement: () => scrollRef.current,
    horizontal: true,
    estimateSize: () => 180,
    overscan: 4,
    initialRect: { width: 1024, height: 400 },
  });
  const virtualColumns = columnVirtualizer.getVirtualItems();
  const virtualPaddingLeft = virtualColumns.length > 0 ? virtualColumns[0].start : 0;
  const virtualPaddingRight = virtualColumns.length > 0
    ? columnVirtualizer.getTotalSize() - virtualColumns[virtualColumns.length - 1].end
    : 0;

  if (!results) return null;
  if (!results.success) {
    return <div className="m-2 rounded-md border border-red-900 bg-red-950/40 p-2 text-xs text-red-300">{results.message}</div>;
  }

  const firstRow = results.rows.length === 0 ? 0 : page * rowsPerPage + 1;
  const lastRow = Math.min(results.rows.length, (page + 1) * rowsPerPage);
  const truncationTitle = results.truncation_reason === "result_size"
    ? `All ${results.columns.length} columns were retained. Rows were truncated because the configured result payload size was reached.`
    : results.truncation_reason === "cell_limit"
      ? `All ${results.columns.length} columns were retained. The row count was reduced because the configured result-grid cell limit was reached.`
      : `All ${results.columns.length} columns were retained. The configured row limit was reached.`;
  const renderedColumnSpan = Math.max(
    1,
    virtualColumns.length
      + (virtualPaddingLeft > 0 ? 1 : 0)
      + (virtualPaddingRight > 0 ? 1 : 0)
  );
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-2 border-b border-border px-2 py-1 text-[11px] text-muted-foreground">
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">{results.row_count} rows</Badge>
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">{results.columns.length} columns</Badge>
        {resultsStale && (
          <Badge variant="outline" className="border-amber-700 px-1.5 py-0 text-[10px] text-amber-300">
            Stale after data change
          </Badge>
        )}
        <span>{results.elapsed_ms} ms</span>
        {results.truncated && (
          <span className="flex items-center gap-1 text-amber-400" title={truncationTitle}>
            <AlertTriangle className="h-3 w-3" />
            {results.truncation_reason === "result_size"
              ? "row data size limit reached; all columns kept"
              : results.truncation_reason === "cell_limit"
                ? "row count limited; all columns kept"
                : "row limit reached; all columns kept"}
          </span>
        )}
        {pageCount > 1 && (
          <div className="ml-auto flex items-center gap-1" aria-label="Result pages">
            <span>{firstRow}–{lastRow} of {results.rows.length}</span>
            <Button variant="ghost" size="sm" className="h-6 w-6 p-0" disabled={page === 0} onClick={() => setPage((value) => Math.max(0, value - 1))} aria-label="Previous result page">
              <ChevronLeft className="h-3 w-3" />
            </Button>
            <Button variant="ghost" size="sm" className="h-6 w-6 p-0" disabled={page + 1 >= pageCount} onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))} aria-label="Next result page">
              <ChevronRight className="h-3 w-3" />
            </Button>
          </div>
        )}
      </div>
      <div ref={scrollRef} data-testid="sql-results-scroll" className="min-h-0 flex-1 overflow-auto">
        <table
          className="border-collapse text-xs"
          aria-colcount={results.columns.length}
          style={{ width: columnVirtualizer.getTotalSize(), minWidth: "100%", tableLayout: "fixed" }}
        >
          <thead className="sticky top-0 z-10 bg-card">
            {table.getHeaderGroups().map((group) => {
              const headers = group.headers;
              return (
                <tr key={group.id}>
                  {virtualPaddingLeft > 0 && <th aria-hidden="true" style={{ width: virtualPaddingLeft }} />}
                  {virtualColumns.map((virtualColumn) => {
                    const header = headers[virtualColumn.index];
                    if (!header) return null;
                    return (
                      <th
                        key={header.id}
                        aria-colindex={virtualColumn.index + 1}
                        className="truncate whitespace-nowrap border-b border-r border-border px-2 py-1 text-left font-semibold"
                        style={{ width: virtualColumn.size, maxWidth: virtualColumn.size }}
                        title={results.columns[virtualColumn.index]}
                      >
                        {flexRender(header.column.columnDef.header, header.getContext())}
                      </th>
                    );
                  })}
                  {virtualPaddingRight > 0 && <th aria-hidden="true" style={{ width: virtualPaddingRight }} />}
                </tr>
              );
            })}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((row) => {
              const cells = row.getVisibleCells();
              return (
                <tr key={`${page}-${row.id}`} className="hover:bg-accent/40">
                  {virtualPaddingLeft > 0 && <td aria-hidden="true" style={{ width: virtualPaddingLeft }} />}
                  {virtualColumns.map((virtualColumn) => {
                    const cell = cells[virtualColumn.index];
                    if (!cell) return null;
                    return (
                      <td
                        key={cell.id}
                        aria-colindex={virtualColumn.index + 1}
                        className="truncate whitespace-nowrap border-b border-r border-border/60 px-2 py-0.5 font-mono text-[11px]"
                        style={{ width: virtualColumn.size, maxWidth: virtualColumn.size }}
                        title={cell.getValue() === null || cell.getValue() === undefined ? "NULL" : String(cell.getValue())}
                      >
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    );
                  })}
                  {virtualPaddingRight > 0 && <td aria-hidden="true" style={{ width: virtualPaddingRight }} />}
                </tr>
              );
            })}
            {results.rows.length === 0 && (
              <tr>
                <td colSpan={renderedColumnSpan} className="px-2 py-3 text-center text-muted-foreground">
                  Query returned no rows
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ResultsGrid() {
  const resultWorkbenchEnabled = useFeatureStore((state) => state.features.some(
    (feature) => feature.key === "result_workbench" && feature.enabled && feature.available
  ));
  return resultWorkbenchEnabled ? <ResultWorkbenchGrid /> : <LegacyResultsGrid />;
}

export default function SqlResultsPanel() {
  const theme = useUiStore((state) => state.theme);
  useDebouncedSqlGeneration();
  usePendingDocumentEditSync();

  const sql = useCanvasStore((state) => state.sql);
  const draftSql = useCanvasStore((state) => state.draftSql);
  const sqlDirty = useCanvasStore((state) => state.sqlDirty);
  const warnings = useCanvasStore((state) => state.warnings);
  const document = useCanvasStore((state) => state.document);
  const diagnostics = useCanvasStore((state) => state.documentDiagnostics);
  const consistencyMode = useCanvasStore((state) => state.consistencyMode);
  const applying = useCanvasStore((state) => state.applying);
  const validating = useCanvasStore((state) => state.validating);
  const validation = useCanvasStore((state) => state.validation);
  const generating = useCanvasStore((state) => state.generating);
  const running = useCanvasStore((state) => state.running);
  const runError = useCanvasStore((state) => state.runError);
  const sessionId = useConnectionStore((state) => state.sessionId);
  const contextGeneration = useConnectionStore((state) => state.contextGeneration);
  const schema = useSchemaStore((state) => state.schema);
  const catalogue = useSchemaStore((state) => state.catalogue);
  const schemaLoading = useSchemaStore((state) => state.loading);
  const schemaError = useSchemaStore((state) => state.error);
  const dailyWorkspaceEnabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "daily_workspace_v3"
      && feature.enabled
      && feature.available
    )
  ));
  const queryParametersEnabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "query_parameters"
      && feature.enabled
      && feature.available
    )
  ));
  const queryPerformanceEnabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "query_performance_lab"
      && feature.enabled
      && feature.available
    )
  ));
  const queryAccuracyEnabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "query_accuracy_gate"
      && feature.enabled
      && feature.available
    )
  ));
  const queryHistoryEnabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "query_history_v2"
      && feature.enabled
      && feature.available
    )
  ));
  const queryAutomationEnabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "query_automation"
      && feature.enabled
      && feature.available
    )
  ));
  const teamLibraryEnabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "team_query_library"
      && feature.enabled
      && feature.available
    )
  ));
  const complexVisualSqlEnabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "complex_visual_sql"
      && feature.enabled
      && feature.available
    )
  ));
  const [copied, setCopied] = React.useState(false);
  const [snippetManagerOpen, setSnippetManagerOpen] = React.useState(false);
  const [snippetRefresh, setSnippetRefresh] = React.useState(0);
  const [snippets, setSnippets] = React.useState<SnippetDetail[]>([]);
  const [formatPreview, setFormatPreview] = React.useState<QueryFormatResponse | null>(null);
  const [formatting, setFormatting] = React.useState(false);
  const editorView = React.useRef<EditorView | null>(null);
  const applyController = React.useRef<AbortController | null>(null);
  const validationController = React.useRef<AbortController | null>(null);
  const runController = React.useRef<AbortController | null>(null);
  const applySequence = React.useRef(0);
  const validationSequence = React.useRef(0);
  const runSequence = React.useRef(0);

  React.useEffect(() => {
    if (!dailyWorkspaceEnabled || !sessionId) {
      setSnippets([]);
      return;
    }
    const controller = new AbortController();
    void api.listSnippets(sessionId, "", controller.signal).then(async (items) => {
      const details = await Promise.all(
        items.slice(0, 100).map((item) => (
          api.getSnippet(sessionId, item.id, controller.signal)
        ))
      );
      if (!controller.signal.aborted) setSnippets(details);
    }).catch((error) => {
      if (!isAbort(error)) {
        useCanvasStore.getState().setRunError(
          error instanceof Error ? error.message : "Personal snippets could not be loaded."
        );
      }
    });
    return () => controller.abort();
  }, [dailyWorkspaceEnabled, sessionId, snippetRefresh]);

  const catalogState = schemaError
    ? "unavailable" as const
    : schemaLoading
      ? "stale snapshot" as const
      : catalogue?.large_database
        ? "quick catalogue" as const
        : schema
          ? "current catalog" as const
          : "unavailable" as const;
  const editorExtensions = React.useMemo(() => {
    const extensions: Extension[] = [
      sqlLang(),
      EditorView.contentAttributes.of({ "aria-label": "SQL query editor" }),
    ];
    if (dailyWorkspaceEnabled) {
      extensions.push(autocompletion({
        override: [createSqlCompletionSource({
          schema,
          snippets,
          catalogState,
          expectedContextGeneration: contextGeneration,
          getContextGeneration: () => useConnectionStore.getState().contextGeneration,
        })],
        activateOnTyping: true,
        maxRenderedOptions: 100,
      }));
    }
    return extensions;
  }, [
    catalogState,
    contextGeneration,
    dailyWorkspaceEnabled,
    schema,
    snippets,
  ]);

  React.useEffect(() => () => {
    applyController.current?.abort();
    validationController.current?.abort();
    runController.current?.abort();
  }, []);

  React.useEffect(() => {
    const provideContext = () => {
      const view = editorView.current;
      const store = useCanvasStore.getState();
      if (!view) return;
      window.dispatchEvent(new CustomEvent("vsb:editor-context", {
        detail: {
          cursor: view.state.selection.main.head,
          sql: store.sqlDirty ? store.draftSql : store.sql,
          sourceHash: store.document?.source_hash ?? null,
          dirty: store.sqlDirty,
          consistencyMode: store.consistencyMode,
        },
      }));
    };
    window.addEventListener("vsb:request-editor-context", provideContext);
    return () => window.removeEventListener(
      "vsb:request-editor-context", provideContext
    );
  }, []);

  React.useEffect(() => {
    const navigate = (event: Event) => {
      const detail = (event as CustomEvent<{ start: number; length: number }>).detail;
      const view = editorView.current;
      if (!view || !detail) return;
      const start = Math.max(0, Math.min(view.state.doc.length, detail.start));
      const end = Math.max(start, Math.min(view.state.doc.length, start + detail.length));
      view.dispatch({
        selection: { anchor: start, head: end },
        scrollIntoView: true,
      });
      view.focus();
    };
    window.addEventListener("vsb:navigate-sql-span", navigate);
    return () => window.removeEventListener("vsb:navigate-sql-span", navigate);
  }, []);

  React.useEffect(() => {
    const releaseForMemory = () => {
      runController.current?.abort();
      const store = useCanvasStore.getState();
      store.setResults(null);
      store.setRunError("The active query was cancelled and old results were released to protect application memory.");
    };
    window.addEventListener("vsb:critical-memory", releaseForMemory);
    return () => window.removeEventListener("vsb:critical-memory", releaseForMemory);
  }, []);

  const displayedDiagnostics = React.useMemo(() => groupQueryDiagnostics(diagnostics), [diagnostics]);
  const blockingDiagnostics = React.useMemo(() => diagnostics.filter((item) => item.blocking), [diagnostics]);
  const needsNolock = diagnostics.some((item) => item.code === "JOIN_NOLOCK_REQUIRED");
  const canRun = Boolean(sessionId && sql && !sqlDirty && !running && !generating && blockingDiagnostics.length === 0);

  const handleApply = React.useCallback(async () => {
    const store = useCanvasStore.getState();
    if (!store.draftSql.trim()) {
      store.setRunError("Enter one read-only SELECT statement before applying.");
      return;
    }
    applyController.current?.abort();
    const controller = new AbortController();
    applyController.current = controller;
    const sequence = ++applySequence.current;
    const source = store.draftSql;
    const isCurrent = () => sequence === applySequence.current && !controller.signal.aborted && useCanvasStore.getState().draftSql === source;
    store.setApplying(true);
    store.setRunError(null);
    try {
      const response = await api.parseQueryDocument({
        session_id: useConnectionStore.getState().sessionId,
        sql: source,
        consistency_mode: store.consistencyMode,
      }, controller.signal);
      if (!isCurrent()) return;
      store.setDocumentDiagnostics(response.diagnostics);
      if (!response.success || !response.document || !applyDocumentResponse(source, response)) {
        store.setRunError(response.diagnostics[0]?.message || "SQL could not be applied to Visual.");
      }
    } catch (error) {
      if (!isAbort(error) && isCurrent()) store.setRunError(error instanceof ApiError ? error.message : "SQL parsing failed.");
    } finally {
      if (sequence === applySequence.current) store.setApplying(false);
    }
  }, []);

  const handleFixNolock = React.useCallback(async () => {
    const store = useCanvasStore.getState();
    if (!store.document) return;
    if (store.sqlDirty) {
      store.setRunError("Apply or discard the current SQL draft before fixing NOLOCK hints.");
      return;
    }
    applyController.current?.abort();
    const controller = new AbortController();
    applyController.current = controller;
    const sequence = ++applySequence.current;
    store.setApplying(true);
    store.setRunError(null);
    try {
      const response = await api.editQueryDocument({
        session_id: useConnectionStore.getState().sessionId,
        sql: store.sql,
        base_source_hash: store.document.source_hash,
        consistency_mode: store.consistencyMode,
        operation: { type: "apply_nolock" },
      }, controller.signal);
      if (sequence !== applySequence.current || controller.signal.aborted) return;
      store.setDocumentDiagnostics(response.diagnostics);
      if (!response.success || !response.document || !applyDocumentResponse(response.source, response)) {
        store.setRunError(response.diagnostics[0]?.message || "NOLOCK hints could not be applied safely.");
      }
    } catch (error) {
      if (!isAbort(error) && sequence === applySequence.current) store.setRunError(error instanceof ApiError ? error.message : "NOLOCK update failed.");
    } finally {
      if (sequence === applySequence.current) store.setApplying(false);
    }
  }, []);

  const handleValidate = React.useCallback(async () => {
    const store = useCanvasStore.getState();
    if (store.sqlDirty) {
      store.setRunError("Apply the current SQL to Visual before validation.");
      return;
    }
    if (!store.sql) return;
    validationController.current?.abort();
    const controller = new AbortController();
    validationController.current = controller;
    const sequence = ++validationSequence.current;
    const source = store.sql;
    store.setValidating(true);
    store.setRunError(null);
    try {
      if (
        useFeatureStore.getState().features.some(
          (feature) => feature.key === "query_parameters"
            && feature.enabled
            && feature.available
        )
        && store.document?.parameters.some((item) => item.external)
      ) {
        const parameterState = useParameterStore.getState();
        const response = await api.validateQueryParameters(
          useConnectionStore.getState().sessionId ?? "",
          {
            sql: source,
            consistency_mode: store.consistencyMode,
            definitions: parameterState.definitions,
            values: parameterState.values,
          },
          controller.signal
        );
        if (
          sequence !== validationSequence.current
          || controller.signal.aborted
          || useCanvasStore.getState().sql !== source
        ) return;
        store.setDocumentDiagnostics(response.diagnostics);
        useParameterStore.getState().setValidationMessage(
          response.success
            ? `Database verified ${response.marker_count} positional binding(s).`
            : response.diagnostics[0]?.message || "Parameter validation is unresolved."
        );
        if (!response.success) {
          store.setRunError(
            response.diagnostics.find((item) => item.blocking)?.message
            || "Typed parameter validation blocked this query."
          );
        }
        return;
      }
      const response = await api.validateQueryDocument({
        session_id: useConnectionStore.getState().sessionId,
        sql: source,
        consistency_mode: store.consistencyMode,
      }, controller.signal);
      if (sequence !== validationSequence.current || controller.signal.aborted || useCanvasStore.getState().sql !== source) return;
      store.setValidation(response);
      store.setDocumentDiagnostics(response.diagnostics);
      if (response.status === "blocked") store.setRunError(response.diagnostics.find((item) => item.blocking)?.message || "Validation blocked this query.");
    } catch (error) {
      if (!isAbort(error) && sequence === validationSequence.current) store.setRunError(error instanceof ApiError ? error.message : "Database validation failed.");
    } finally {
      if (sequence === validationSequence.current) store.setValidating(false);
    }
  }, []);

  const handleConsistencyChange = React.useCallback(async () => {
    const store = useCanvasStore.getState();
    const next = store.consistencyMode === "client_nolock" ? "exact" : "client_nolock";
    store.setConsistencyMode(next);
    if (store.sqlDirty || !store.sql) return;
    applyController.current?.abort();
    const controller = new AbortController();
    applyController.current = controller;
    const sequence = ++applySequence.current;
    const source = store.sql;
    store.setApplying(true);
    try {
      const response = await api.parseQueryDocument({ session_id: useConnectionStore.getState().sessionId, sql: source, consistency_mode: next }, controller.signal);
      if (sequence !== applySequence.current || controller.signal.aborted) return;
      if (response.document) applyDocumentResponse(source, response);
      else store.setDocumentDiagnostics(response.diagnostics);
    } catch (error) {
      if (!isAbort(error) && sequence === applySequence.current) store.setRunError(error instanceof ApiError ? error.message : "Consistency mode could not be changed.");
    } finally {
      if (sequence === applySequence.current) store.setApplying(false);
    }
  }, []);

  const handleFormat = React.useCallback(async (selectionOnly: boolean) => {
    const store = useCanvasStore.getState();
    const sid = useConnectionStore.getState().sessionId;
    if (!dailyWorkspaceEnabled || !sid || !store.draftSql.trim()) return;
    const selection = editorView.current?.state.selection.main;
    if (selectionOnly && (!selection || selection.empty)) {
      store.setRunError("Select a complete SQL range before formatting the selection.");
      return;
    }
    setFormatting(true);
    store.setRunError(null);
    try {
      const response = await api.formatQueryDocument({
        session_id: sid,
        sql: store.draftSql,
        consistency_mode: store.consistencyMode,
        selection_start: selectionOnly ? selection?.from : null,
        selection_length: selectionOnly && selection
          ? selection.to - selection.from
          : null,
        keyword_case: "upper",
        indent_size: 4,
        new_line_before_clauses: true,
        new_line_after_select_comma: true,
      });
      store.setDocumentDiagnostics(response.diagnostics);
      if (!response.success || !response.token_equivalent) {
        store.setRunError(
          response.diagnostics[0]?.message
          || "Formatting was blocked because token equivalence could not be proven."
        );
        return;
      }
      setFormatPreview(response);
    } catch (error) {
      store.setRunError(
        error instanceof ApiError ? error.message : "Safe formatting failed."
      );
    } finally {
      setFormatting(false);
    }
  }, [dailyWorkspaceEnabled]);

  const applyFormatPreview = React.useCallback(() => {
    if (!formatPreview?.success || !formatPreview.token_equivalent) return;
    const store = useCanvasStore.getState();
    store.stageExternalSqlDraft(formatPreview.source);
    store.setDocumentDiagnostics(formatPreview.diagnostics);
    store.setRunError(
      formatPreview.changed_ranges.length
        ? "Token-equivalent formatting was applied as an unapplied draft. Review it, then Apply before Run."
        : "The SQL already matches this formatting profile."
    );
    setFormatPreview(null);
  }, [formatPreview]);

  const handleRun = React.useCallback(async () => {
    const store = useCanvasStore.getState();
    const sid = useConnectionStore.getState().sessionId;
    if (!sid || !store.sql) return;
    if (store.sqlDirty) {
      store.setRunError("Apply the current SQL before running it.");
      return;
    }
    runController.current?.abort();
    const controller = new AbortController();
    runController.current = controller;
    const sequence = ++runSequence.current;
    const source = store.sql;
    store.setRunning(true);
    store.setRunError(null);
    try {
      const parameterized = useFeatureStore.getState().features.some(
        (feature) => feature.key === "query_parameters"
          && feature.enabled
          && feature.available
      ) && Boolean(store.document?.parameters.some((item) => item.external));
      if (parameterized) {
        await executeParameterizedCanvasQuery(sid, controller.signal);
      } else {
        await executeCurrentCanvasQuery(sid, controller.signal);
      }
      if (sequence !== runSequence.current || controller.signal.aborted || useCanvasStore.getState().sql !== source) return;
    } catch (error) {
      if (isAbort(error) || sequence !== runSequence.current) return;
      store.setResults(null);
      store.setRunError(error instanceof Error ? error.message : "Query execution failed.");
    } finally {
      if (sequence === runSequence.current) store.setRunning(false);
    }
  }, []);

  const handleCopy = React.useCallback(async () => {
    if (!draftSql) return;
    try {
      await navigator.clipboard.writeText(draftSql);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    } catch {
      useCanvasStore.getState().setRunError("Clipboard access was denied. Select and copy the SQL manually.");
    }
  }, [draftSql]);

  React.useEffect(() => {
    const command = (event: Event) => {
      const name = (event as CustomEvent<{ command?: string }>).detail?.command;
      if (name === "validate") void handleValidate();
      else if (name === "run") void handleRun();
      else if (name === "format") void handleFormat(false);
      else if (name === "snippets") setSnippetManagerOpen(true);
      else if (name === "history") {
        window.dispatchEvent(new Event("vsb:open-query-history"));
      }
    };
    window.addEventListener("vsb:query-command", command);
    return () => window.removeEventListener("vsb:query-command", command);
  }, [handleFormat, handleRun, handleValidate]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-2 py-1.5">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">SQL Workspace</h3>
        {generating && <Loader2 className="h-3 w-3 animate-spin text-muted-foreground" />}
        {sqlDirty && <Badge variant="outline" className="border-amber-700 text-[10px] text-amber-300">Unapplied</Badge>}
        {!sqlDirty && validation?.status === "verified" && <Badge variant="outline" className="gap-1 border-emerald-700 text-[10px] text-emerald-300"><CircleCheck className="h-3 w-3" /> DB verified</Badge>}
        <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5">
          <Button variant="ghost" size="sm" onClick={handleConsistencyChange} disabled={applying || running || generating} className="h-6 gap-1 px-2 text-xs" title={consistencyMode === "client_nolock" ? "Joined physical sources require NOLOCK" : "Use normal database read consistency"}>
            <RefreshCw className="h-3 w-3" />{consistencyMode === "client_nolock" ? "NOLOCK" : "Exact"}
          </Button>
          {dailyWorkspaceEnabled && (
            <>
              <Button variant="ghost" size="sm" onClick={() => void handleFormat(false)} disabled={!draftSql.trim() || formatting || applying || running} className="h-6 gap-1 px-2 text-xs" title="Preview token-equivalent formatting for the whole document">
                {formatting ? <Loader2 className="h-3 w-3 animate-spin" /> : <WandSparkles className="h-3 w-3" />}Format
              </Button>
              <Button variant="ghost" size="sm" onClick={() => void handleFormat(true)} disabled={!draftSql.trim() || formatting || applying || running} className="h-6 px-2 text-xs" title="Preview formatting for the selected SQL range">
                Format selection
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setSnippetManagerOpen(true)} className="h-6 gap-1 px-2 text-xs">
                <Braces className="h-3 w-3" />Snippets
              </Button>
            </>
          )}
          <Button variant="ghost" size="sm" onClick={handleApply} disabled={!draftSql.trim() || applying || running || generating} className="h-6 gap-1 px-2 text-xs">
            {applying ? <Loader2 className="h-3 w-3 animate-spin" /> : <FileCheck2 className="h-3 w-3" />}Apply
          </Button>
          {needsNolock && document && consistencyMode === "client_nolock" && (
            <Button variant="ghost" size="sm" onClick={handleFixNolock} disabled={sqlDirty || applying || running || generating} className="h-6 gap-1 px-2 text-xs text-amber-300"><Wrench className="h-3 w-3" /> Fix NOLOCK</Button>
          )}
          <Button variant="ghost" size="sm" onClick={handleValidate} disabled={!sql || sqlDirty || validating || running || generating} className="h-6 gap-1 px-2 text-xs">
            {validating ? <Loader2 className="h-3 w-3 animate-spin" /> : <FileCheck2 className="h-3 w-3" />}Validate
          </Button>
          <Button variant="ghost" size="sm" onClick={handleCopy} disabled={!draftSql} className="h-6 gap-1 px-2 text-xs">
            {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}Copy
          </Button>
          <Button size="sm" onClick={handleRun} disabled={!canRun} className="h-6 gap-1 px-2.5 text-xs" title={!sessionId ? "Connect to a database first" : sqlDirty ? "Apply SQL before running" : blockingDiagnostics[0]?.message || "Validate and run query"}>
            {running ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}Run
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1">
        <ResizablePanelGroup direction="vertical" autoSaveId="vsb-sql-results">
          <ResizablePanel defaultSize={40} minSize={10} collapsible collapsedSize={0}>
            <div className="h-full overflow-auto">
              <CodeMirror
                value={draftSql}
                placeholder="-- Drag tables onto the canvas or write one read-only SELECT statement"
                extensions={editorExtensions}
                editable
                onChange={(value) => useCanvasStore.getState().setDraftSql(value)}
                onCreateEditor={(view) => {
                  editorView.current = view;
                }}
                theme={theme}
                basicSetup={{ lineNumbers: true, foldGutter: false, highlightActiveLine: true }}
                className="text-xs"
              />
            </div>
          </ResizablePanel>
          <ResizableHandle withHandle />
          <ResizablePanel defaultSize={60} minSize={15}>
            <div className="flex h-full min-h-0 flex-col overflow-hidden">
              {warnings.length > 0 && <div className="shrink-0 border-b border-border bg-amber-950/30 px-2 py-1">{warnings.map((warning) => <p key={warning} className="flex items-center gap-1 text-[11px] text-amber-400"><AlertTriangle className="h-3 w-3 shrink-0" /> {warning}</p>)}</div>}
              {displayedDiagnostics.length > 0 && (
                <div className="max-h-36 shrink-0 overflow-auto border-b border-border bg-card/60 px-2 py-1.5">
                  {displayedDiagnostics.map(({ diagnostic, lines, occurrences }) => {
                    const location = diagnosticLocation(lines, occurrences);
                    return <div key={`${diagnostic.code}-${diagnostic.message}-${diagnostic.remediation ?? ""}`} className="mb-1 flex items-start gap-1.5 text-[11px] last:mb-0">
                      <AlertTriangle className={`mt-0.5 h-3 w-3 shrink-0 ${diagnostic.blocking ? "text-red-400" : "text-amber-400"}`} />
                      <div className="min-w-0"><p className={diagnostic.blocking ? "text-red-300" : "text-amber-300"}>{diagnostic.message}{location ? ` (${location})` : ""}</p>{diagnostic.remediation && <p className="text-muted-foreground">{diagnostic.remediation}</p>}</div>
                    </div>;
                  })}
                </div>
              )}
              {runError && <div className="m-2 shrink-0 rounded-md border border-red-900 bg-red-950/40 p-2 text-xs text-red-300">{runError}</div>}
              {queryParametersEnabled && <QueryParameterPanel />}
              {queryHistoryEnabled && <QueryHistoryPanel />}
              {queryAutomationEnabled && <QueryAutomationPanel />}
              {teamLibraryEnabled && <TeamQueryLibraryPanel />}
              {complexVisualSqlEnabled && <ComplexVisualSqlPanel />}
              {queryAccuracyEnabled && <QueryAccuracyPanel />}
              {queryPerformanceEnabled && <QueryPerformancePanel />}
              <ResultsGrid />
            </div>
          </ResizablePanel>
        </ResizablePanelGroup>
      </div>
      {dailyWorkspaceEnabled && (
        <div className="flex shrink-0 items-center gap-2 border-t border-border px-2 py-1 text-[10px] text-muted-foreground" role="status">
          <span>Completion: {catalogState}</span>
          <span>· context {contextGeneration}</span>
          <span>· {snippets.length} encrypted personal snippet{snippets.length === 1 ? "" : "s"}</span>
        </div>
      )}
      <SnippetManager
        open={snippetManagerOpen}
        onOpenChange={setSnippetManagerOpen}
        onChanged={() => setSnippetRefresh((value) => value + 1)}
      />
      <Dialog open={Boolean(formatPreview)} onOpenChange={(open) => !open && setFormatPreview(null)}>
        <DialogContent className="max-h-[85vh] max-w-4xl overflow-hidden">
          <DialogHeader>
            <DialogTitle>Formatting preview</DialogTitle>
            <p className="text-sm text-muted-foreground">
              ScriptDOM reparsed this candidate and confirmed token equivalence. Applying it creates an unapplied, undoable editor draft; it does not validate or run SQL.
            </p>
          </DialogHeader>
          <div className="grid min-h-0 gap-3 md:grid-cols-2">
            <div className="min-h-0">
              <p className="mb-1 text-xs font-medium">Current source</p>
              <pre className="max-h-[52vh] overflow-auto whitespace-pre-wrap rounded-md border border-border bg-card/40 p-3 font-mono text-[11px]">{draftSql}</pre>
            </div>
            <div className="min-h-0">
              <p className="mb-1 text-xs font-medium">Formatted candidate</p>
              <pre className="max-h-[52vh] overflow-auto whitespace-pre-wrap rounded-md border border-border bg-card/40 p-3 font-mono text-[11px]">{formatPreview?.source}</pre>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setFormatPreview(null)}>Cancel</Button>
            <Button onClick={applyFormatPreview} disabled={!formatPreview?.token_equivalent}>Apply formatting</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
