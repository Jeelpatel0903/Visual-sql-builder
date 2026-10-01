"use client";

import * as React from "react";
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
} from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  AlertTriangle,
  BarChart3,
  Calculator,
  ChevronLeft,
  ChevronRight,
  Clipboard,
  Download,
  Filter,
  Search,
  Table2,
  X,
} from "lucide-react";
import {
  calculateLoadedColumn,
  chartLoadedResult,
  loadedExportMime,
  resultCoverageLabel,
  serializeLoadedResult,
  pivotLoadedResult,
  transformLoadedResult,
  type LoadedExportFormat,
  type LoadedAggregate,
  type ResultFilter,
  type ResultFilterOperator,
  type ResultSort,
} from "@/lib/result-workbench";
import { api, downloadResultExport } from "@/lib/api";
import type { ResultDescriptor, ResultExportJob } from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";

function valueText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function saveTextFile(content: string, format: LoadedExportFormat) {
  const blob = new Blob([content], { type: loadedExportMime(format) });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `loaded-result-${new Date().toISOString().replaceAll(":", "-")}.${format}`;
  link.click();
  URL.revokeObjectURL(url);
}

export default function ResultWorkbenchGrid() {
  const results = useCanvasStore((state) => state.results);
  const resultsStale = useCanvasStore((state) => state.resultsStale);
  const sessionId = useConnectionStore((state) => state.sessionId);
  const [descriptor, setDescriptor] = React.useState<ResultDescriptor | null>(null);
  const [page, setPage] = React.useState(0);
  const [search, setSearch] = React.useState("");
  const [filters, setFilters] = React.useState<ResultFilter[]>([]);
  const [sorts, setSorts] = React.useState<ResultSort[]>([]);
  const [hidden, setHidden] = React.useState<Set<number>>(() => new Set());
  const [filterOrdinal, setFilterOrdinal] = React.useState(0);
  const [filterOperator, setFilterOperator] = React.useState<ResultFilterOperator>("contains");
  const [filterValue, setFilterValue] = React.useState("");
  const [selectedOrdinal, setSelectedOrdinal] = React.useState<number | null>(null);
  const [format, setFormat] = React.useState<LoadedExportFormat>("csv");
  const [fullExportFormat, setFullExportFormat] = React.useState<"csv" | "json">("csv");
  const [fullExport, setFullExport] = React.useState<ResultExportJob | null>(null);
  const [status, setStatus] = React.useState<string | null>(null);
  const [viewMode, setViewMode] = React.useState<"grid" | "pivot" | "chart">("grid");
  const [rowOrdinal, setRowOrdinal] = React.useState(0);
  const [columnOrdinal, setColumnOrdinal] = React.useState(1);
  const [valueOrdinal, setValueOrdinal] = React.useState(0);
  const [aggregate, setAggregate] = React.useState<LoadedAggregate>("count");
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const downloadedExportRef = React.useRef<string | null>(null);

  React.useEffect(() => {
    setPage(0);
    setSearch("");
    setFilters([]);
    setSorts([]);
    setHidden(new Set());
    setSelectedOrdinal(null);
    setDescriptor(null);
    setFullExport(null);
    downloadedExportRef.current = null;
    setStatus(null);
    setViewMode("grid");
    setRowOrdinal(0);
    setColumnOrdinal(Math.min(1, Math.max(0, (results?.columns.length ?? 1) - 1)));
    setValueOrdinal(0);
    if (!results?.run_id || !sessionId) return;
    const controller = new AbortController();
    void api.resultDescriptor(sessionId, results.run_id).then((response) => {
      if (!controller.signal.aborted) setDescriptor(response);
    }).catch(() => {
      // The grid remains usable with unresolved coverage if descriptor access
      // is unavailable. It must never promote unresolved coverage to exact.
    });
    return () => controller.abort();
  }, [results, sessionId]);

  React.useEffect(() => {
    if (
      !fullExport
      || !sessionId
      || !["queued", "running"].includes(fullExport.status)
    ) return;
    let active = true;
    const timer = window.setTimeout(() => {
      void api.resultExport(sessionId, fullExport.id).then((job) => {
        if (active) setFullExport(job);
      }).catch((error) => {
        if (active) {
          setStatus(error instanceof Error ? error.message : "Full export status could not be loaded.");
        }
      });
    }, 750);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [fullExport, sessionId]);

  React.useEffect(() => {
    if (!fullExport || !sessionId) return;
    if (fullExport.status === "succeeded" && fullExport.download_available) {
      if (downloadedExportRef.current === fullExport.id) return;
      downloadedExportRef.current = fullExport.id;
      void downloadResultExport(
        sessionId,
        fullExport.id,
        fullExport.run_id,
        fullExport.format
      ).then(() => {
        setStatus(
          `Downloaded ${fullExport.row_count.toLocaleString()} rows from a fresh, revalidated rerun.`
        );
      }).catch((error) => {
        downloadedExportRef.current = null;
        setStatus(error instanceof Error ? error.message : "Full export download failed.");
      });
      return;
    }
    if (fullExport.status === "failed" || fullExport.status === "cancelled") {
      setStatus(fullExport.message);
    }
  }, [fullExport, sessionId]);

  const transformed = React.useMemo(
    () => results ? transformLoadedResult(results, filters, sorts) : null,
    [filters, results, sorts]
  );
  const searchedRows = React.useMemo(() => {
    const rows = transformed?.rows ?? [];
    const term = search.trim().toLocaleLowerCase();
    if (!term) return rows;
    return rows.filter((row) => row.some(
      (value, ordinal) => !hidden.has(ordinal)
        && valueText(value).toLocaleLowerCase().includes(term)
    ));
  }, [hidden, search, transformed?.rows]);
  const visibleOrdinals = React.useMemo(
    () => (results?.columns ?? []).map((_, ordinal) => ordinal).filter((ordinal) => !hidden.has(ordinal)),
    [hidden, results?.columns]
  );
  const pivot = React.useMemo(
    () => viewMode === "pivot"
      ? pivotLoadedResult(
        searchedRows, rowOrdinal, columnOrdinal, valueOrdinal, aggregate
      )
      : null,
    [
      aggregate,
      columnOrdinal,
      rowOrdinal,
      searchedRows,
      valueOrdinal,
      viewMode,
    ]
  );
  const chart = React.useMemo(
    () => viewMode === "chart"
      ? chartLoadedResult(
        searchedRows, rowOrdinal, valueOrdinal, aggregate
      )
      : null,
    [aggregate, rowOrdinal, searchedRows, valueOrdinal, viewMode]
  );
  const rowsPerPage = React.useMemo(
    () => Math.max(1, Math.min(100, Math.floor(5000 / Math.max(1, visibleOrdinals.length)))),
    [visibleOrdinals.length]
  );
  const pageCount = Math.max(1, Math.ceil(searchedRows.length / rowsPerPage));
  const pageRows = React.useMemo(
    () => searchedRows.slice(page * rowsPerPage, (page + 1) * rowsPerPage),
    [page, rowsPerPage, searchedRows]
  );

  React.useEffect(() => {
    if (page >= pageCount) setPage(pageCount - 1);
  }, [page, pageCount]);

  const cycleSort = React.useCallback((ordinal: number, additive: boolean) => {
    setSorts((current) => {
      const existing = current.find((item) => item.ordinal === ordinal);
      const others = additive
        ? current.filter((item) => item.ordinal !== ordinal)
        : [];
      if (!existing) return [...others, { ordinal, direction: "asc" }];
      if (existing.direction === "asc") return [...others, { ordinal, direction: "desc" }];
      return others;
    });
    setPage(0);
  }, []);

  const columns = React.useMemo<ColumnDef<unknown[]>[]>(() => (
    visibleOrdinals.map((ordinal) => ({
      id: `result-column-${ordinal}`,
      header: () => {
        const sort = sorts.find((item) => item.ordinal === ordinal);
        return (
          <button
            type="button"
            className="flex w-full items-center gap-1 text-left"
            onClick={(event) => cycleSort(ordinal, event.shiftKey)}
            title="Click to sort; Shift+click adds a secondary sort"
          >
            <span className="truncate">{results?.columns[ordinal] || `(column ${ordinal + 1})`}</span>
            {sort && <span aria-label={sort.direction === "asc" ? "ascending" : "descending"}>
              {sort.direction === "asc" ? "↑" : "↓"}
            </span>}
          </button>
        );
      },
      accessorFn: (row) => row[ordinal],
      cell: (info) => {
        const value = info.getValue();
        if (value === null || value === undefined) {
          return <span className="italic text-muted-foreground">NULL</span>;
        }
        if (value === "") return <span title="Empty string">&quot;&quot;</span>;
        if (typeof value === "string" && value.trim() === "") {
          return <span title="Whitespace-only string">␠×{value.length}</span>;
        }
        return valueText(value);
      },
      meta: { ordinal },
    }))
  ), [cycleSort, results?.columns, sorts, visibleOrdinals]);
  const table = useReactTable({
    data: pageRows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });
  const tableColumns = table.getVisibleLeafColumns();
  const columnVirtualizer = useVirtualizer({
    count: tableColumns.length,
    getScrollElement: () => scrollRef.current,
    horizontal: true,
    estimateSize: () => 180,
    overscan: 4,
    initialRect: { width: 1024, height: 400 },
  });
  const virtualColumns = columnVirtualizer.getVirtualItems();
  const virtualPaddingLeft = virtualColumns.length ? virtualColumns[0].start : 0;
  const virtualPaddingRight = virtualColumns.length
    ? columnVirtualizer.getTotalSize() - virtualColumns[virtualColumns.length - 1].end
    : 0;

  if (!results) return null;
  if (!results.success) {
    return <div className="m-2 rounded-md border border-red-900 bg-red-950/40 p-2 text-xs text-red-300">{results.message}</div>;
  }

  const firstRow = searchedRows.length === 0 ? 0 : page * rowsPerPage + 1;
  const lastRow = Math.min(searchedRows.length, (page + 1) * rowsPerPage);
  const coverage = resultCoverageLabel(results, descriptor, searchedRows.length);
  const selectedAggregate = selectedOrdinal === null
    ? null
    : calculateLoadedColumn(searchedRows, selectedOrdinal);
  const renderedColumnSpan = Math.max(
    1,
    virtualColumns.length
      + (virtualPaddingLeft > 0 ? 1 : 0)
      + (virtualPaddingRight > 0 ? 1 : 0)
  );

  const copyVisible = async () => {
    try {
      const content = serializeLoadedResult(results, searchedRows, visibleOrdinals, "tsv");
      await navigator.clipboard.writeText(content);
      setStatus(`Copied ${searchedRows.length.toLocaleString()} loaded row(s) as TSV.`);
    } catch {
      setStatus("Clipboard access was denied. Use Export instead.");
    }
  };

  const exportVisible = () => {
    const content = serializeLoadedResult(results, searchedRows, visibleOrdinals, format);
    saveTextFile(content, format);
    setStatus(
      `Exported ${searchedRows.length.toLocaleString()} loaded row(s). This did not rerun the query.`
    );
  };

  const startFullExport = async () => {
    if (!sessionId || !results.run_id || !descriptor?.workspace_id) return;
    setStatus(
      "Revalidating the immutable workspace revision and current database scope."
    );
    try {
      const job = await api.createResultExport(
        sessionId, results.run_id, fullExportFormat
      );
      downloadedExportRef.current = null;
      setFullExport(job);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Full rerun export could not start.");
    }
  };

  const cancelFullExport = async () => {
    if (!sessionId || !fullExport) return;
    try {
      setFullExport(await api.cancelResultExport(sessionId, fullExport.id));
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Full export could not be cancelled.");
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-2 py-1 text-[11px] text-muted-foreground">
        <Badge
          variant="outline"
          className={results.truncated ? "border-amber-700 text-amber-300" : "border-emerald-800 text-emerald-300"}
          title={descriptor?.coverage.limitations.join(" ") || undefined}
        >
          {coverage}
        </Badge>
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
          {results.columns.length} columns
        </Badge>
        {resultsStale && (
          <Badge variant="outline" className="border-amber-700 px-1.5 py-0 text-[10px] text-amber-300">
            Stale after source or data change
          </Badge>
        )}
        <span>{results.elapsed_ms} ms</span>
        {transformed?.limitation && (
          <span className="flex items-center gap-1 text-amber-400" title={transformed.limitation}>
            <AlertTriangle className="h-3 w-3" />
            {transformed.transformBlocked ? "Transform limit reached" : "Client collation"}
          </span>
        )}
        {pageCount > 1 && (
          <div className="ml-auto flex items-center gap-1" aria-label="Result pages">
            <span>{firstRow}–{lastRow} of {searchedRows.length}</span>
            <Button variant="ghost" size="sm" className="h-6 w-6 p-0" disabled={page === 0} onClick={() => setPage((value) => Math.max(0, value - 1))} aria-label="Previous result page">
              <ChevronLeft className="h-3 w-3" />
            </Button>
            <Button variant="ghost" size="sm" className="h-6 w-6 p-0" disabled={page + 1 >= pageCount} onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))} aria-label="Next result page">
              <ChevronRight className="h-3 w-3" />
            </Button>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1 border-b border-border px-2 py-1">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2 top-1.5 h-3 w-3 text-muted-foreground" />
          <Input
            aria-label="Find in loaded result"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setPage(0);
            }}
            placeholder="Find loaded values"
            className="h-6 w-44 pl-7 text-[11px]"
          />
        </div>
        <Select aria-label="Filter column" className="h-6 max-w-40 rounded border border-border bg-background px-1 text-[11px]" value={filterOrdinal} onChange={(event) => setFilterOrdinal(Number(event.target.value))}>
          {results.columns.map((name, ordinal) => <option key={ordinal} value={ordinal}>{ordinal + 1}: {name || "(empty)"}</option>)}
        </Select>
        <Select aria-label="Filter operator" className="h-6 rounded border border-border bg-background px-1 text-[11px]" value={filterOperator} onChange={(event) => setFilterOperator(event.target.value as ResultFilterOperator)}>
          <option value="contains">contains</option>
          <option value="equals">equals</option>
          <option value="not_equals">not equals</option>
          <option value="starts_with">starts with</option>
          <option value="ends_with">ends with</option>
          <option value="greater_than">greater than</option>
          <option value="less_than">less than</option>
          <option value="is_null">is NULL</option>
          <option value="is_not_null">is not NULL</option>
        </Select>
        {!["is_null", "is_not_null"].includes(filterOperator) && (
          <Input aria-label="Filter value" value={filterValue} onChange={(event) => setFilterValue(event.target.value)} className="h-6 w-28 text-[11px]" />
        )}
        <Button
          variant="ghost"
          size="sm"
          className="h-6 gap-1 px-2 text-[11px]"
          onClick={() => {
            setFilters((current) => [...current, {
              ordinal: filterOrdinal,
              operator: filterOperator,
              value: filterValue,
            }]);
            setPage(0);
          }}
        >
          <Filter className="h-3 w-3" />Add filter
        </Button>
        {(filters.length > 0 || sorts.length > 0) && (
          <Button variant="ghost" size="sm" className="h-6 gap-1 px-2 text-[11px]" onClick={() => {
            setFilters([]);
            setSorts([]);
          }}>
            <X className="h-3 w-3" />Clear view
          </Button>
        )}
        <div className="flex rounded border border-border" aria-label="Result view">
          {(["grid", "pivot", "chart"] as const).map((mode) => (
            <Button
              key={mode}
              type="button"
              variant={viewMode === mode ? "secondary" : "ghost"}
              size="sm"
              className="h-6 gap-1 rounded-none px-2 text-[10px]"
              onClick={() => setViewMode(mode)}
            >
              {mode === "chart"
                ? <BarChart3 className="h-3 w-3" />
                : <Table2 className="h-3 w-3" />}
              {mode}
            </Button>
          ))}
        </div>
        {viewMode !== "grid" && (
          <>
            <Select
              aria-label={viewMode === "pivot" ? "Pivot row column" : "Chart category column"}
              className="h-6 max-w-36 rounded border border-border bg-background px-1 text-[10px]"
              value={rowOrdinal}
              onChange={(event) => setRowOrdinal(Number(event.target.value))}
            >
              {results.columns.map((name, ordinal) => (
                <option key={ordinal} value={ordinal}>
                  {viewMode === "pivot" ? "row" : "category"}: {ordinal + 1} {name || "(empty)"}
                </option>
              ))}
            </Select>
            {viewMode === "pivot" && (
              <Select
                aria-label="Pivot column"
                className="h-6 max-w-36 rounded border border-border bg-background px-1 text-[10px]"
                value={columnOrdinal}
                onChange={(event) => setColumnOrdinal(Number(event.target.value))}
              >
                {results.columns.map((name, ordinal) => (
                  <option key={ordinal} value={ordinal}>
                    column: {ordinal + 1} {name || "(empty)"}
                  </option>
                ))}
              </Select>
            )}
            <Select
              aria-label="Aggregate value column"
              className="h-6 max-w-36 rounded border border-border bg-background px-1 text-[10px]"
              value={valueOrdinal}
              onChange={(event) => setValueOrdinal(Number(event.target.value))}
            >
              {results.columns.map((name, ordinal) => (
                <option key={ordinal} value={ordinal}>
                  value: {ordinal + 1} {name || "(empty)"}
                </option>
              ))}
            </Select>
            <Select
              aria-label="Loaded aggregate"
              className="h-6 rounded border border-border bg-background px-1 text-[10px]"
              value={aggregate}
              onChange={(event) => setAggregate(
                event.target.value as LoadedAggregate
              )}
            >
              <option value="count">count</option>
              <option value="sum">sum</option>
              <option value="average">average</option>
              <option value="min">minimum</option>
              <option value="max">maximum</option>
            </Select>
          </>
        )}
        <details className="relative">
          <summary className="cursor-pointer list-none rounded px-2 py-1 text-[11px] hover:bg-accent">Columns</summary>
          <div className="absolute left-0 z-30 max-h-64 min-w-56 overflow-auto rounded border border-border bg-popover p-2 shadow-lg">
            {results.columns.map((name, ordinal) => (
              <label key={ordinal} className="flex items-center gap-2 py-0.5 text-[11px]">
                <input
                  type="checkbox"
                  checked={!hidden.has(ordinal)}
                  onChange={() => setHidden((current) => {
                    const next = new Set(current);
                    if (next.has(ordinal)) next.delete(ordinal);
                    else next.add(ordinal);
                    return next;
                  })}
                />
                <span className="truncate">{ordinal + 1}: {name || "(empty)"}</span>
              </label>
            ))}
          </div>
        </details>
        <Button variant="ghost" size="sm" className="h-6 gap-1 px-2 text-[11px]" disabled={visibleOrdinals.length === 0} onClick={() => void copyVisible()}>
          <Clipboard className="h-3 w-3" />Copy loaded
        </Button>
        <Select aria-label="Loaded export format" className="h-6 rounded border border-border bg-background px-1 text-[11px]" value={format} onChange={(event) => setFormat(event.target.value as LoadedExportFormat)}>
          <option value="csv">CSV</option>
          <option value="tsv">TSV</option>
          <option value="json">JSON</option>
          <option value="markdown">Markdown</option>
          <option value="html">HTML</option>
        </Select>
        <Button variant="ghost" size="sm" className="h-6 gap-1 px-2 text-[11px]" disabled={visibleOrdinals.length === 0} onClick={exportVisible}>
          <Download className="h-3 w-3" />Export loaded
        </Button>
        <span
          className="mx-1 h-4 border-l border-border"
          aria-hidden="true"
        />
        <Select
          aria-label="Full rerun export format"
          className="h-6 rounded border border-border bg-background px-1 text-[11px]"
          value={fullExportFormat}
          disabled={fullExport?.status === "queued" || fullExport?.status === "running"}
          onChange={(event) => setFullExportFormat(event.target.value as "csv" | "json")}
        >
          <option value="csv">Full CSV</option>
          <option value="json">Full JSON</option>
        </Select>
        {fullExport?.status === "queued" || fullExport?.status === "running" ? (
          <Button
            variant="outline"
            size="sm"
            className="h-6 gap-1 px-2 text-[11px]"
            onClick={() => void cancelFullExport()}
          >
            <X className="h-3 w-3" />
            Cancel full export ({fullExport.row_count.toLocaleString()})
          </Button>
        ) : (
          <Button
            variant="outline"
            size="sm"
            className="h-6 gap-1 px-2 text-[11px]"
            disabled={!descriptor?.workspace_id || resultsStale}
            title={
              !descriptor?.workspace_id
                ? "Save this query in Daily Workspace before a full rerun export."
                : resultsStale
                  ? "Rerun the changed query before requesting a full export."
                  : "Fresh rerun of the immutable workspace revision; loaded filters and pivots are not applied."
            }
            onClick={() => void startFullExport()}
          >
            <Download className="h-3 w-3" />
            Rerun full result
          </Button>
        )}
      </div>

      {filters.length > 0 && (
        <div className="flex flex-wrap gap-1 border-b border-border px-2 py-1">
          {filters.map((filter, index) => (
            <button key={`${filter.ordinal}-${filter.operator}-${index}`} type="button" className="rounded border border-border px-1.5 py-0.5 text-[10px]" onClick={() => setFilters((current) => current.filter((_, itemIndex) => itemIndex !== index))}>
              {filter.ordinal + 1}: {filter.operator.replaceAll("_", " ")} {filter.value} ×
            </button>
          ))}
        </div>
      )}

      {selectedAggregate && selectedOrdinal !== null && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-card/50 px-2 py-1 text-[10px]" role="status">
          <Calculator className="h-3 w-3" />
          <strong>{results.columns[selectedOrdinal] || `Column ${selectedOrdinal + 1}`}</strong>
          <span>visible count {selectedAggregate.count}</span>
          <span>distinct {selectedAggregate.distinctCount}</span>
          <span>NULL {selectedAggregate.nullCount}</span>
          {selectedAggregate.sum !== null && <span>sum {selectedAggregate.sum}</span>}
          {selectedAggregate.average !== null && <span>average {selectedAggregate.average}</span>}
          <span>min {valueText(selectedAggregate.min) || "—"}</span>
          <span>max {valueText(selectedAggregate.max) || "—"}</span>
          {selectedAggregate.numericError && <span className="text-amber-400">{selectedAggregate.numericError}</span>}
          <span className="text-muted-foreground">covers {searchedRows.length} loaded visible rows</span>
        </div>
      )}

      {viewMode === "grid" && (
      <div ref={scrollRef} data-testid="result-workbench-scroll" className="min-h-0 flex-1 overflow-auto">
        <table
          className="border-collapse text-xs"
          aria-colcount={visibleOrdinals.length}
          style={{ width: columnVirtualizer.getTotalSize(), minWidth: "100%", tableLayout: "fixed" }}
        >
          <thead className="sticky top-0 z-10 bg-card">
            {table.getHeaderGroups().map((group) => (
              <tr key={group.id}>
                {virtualPaddingLeft > 0 && <th aria-hidden="true" style={{ width: virtualPaddingLeft }} />}
                {virtualColumns.map((virtualColumn) => {
                  const header = group.headers[virtualColumn.index];
                  if (!header) return null;
                  const ordinal = visibleOrdinals[virtualColumn.index];
                  return (
                    <th
                      key={header.id}
                      aria-colindex={virtualColumn.index + 1}
                      className={`truncate whitespace-nowrap border-b border-r border-border px-2 py-1 text-left font-semibold ${selectedOrdinal === ordinal ? "bg-accent" : ""}`}
                      style={{ width: virtualColumn.size, maxWidth: virtualColumn.size }}
                      title={`${results.columns[ordinal] || `(column ${ordinal + 1})`} · ordinal ${ordinal}`}
                    >
                      {flexRender(header.column.columnDef.header, header.getContext())}
                    </th>
                  );
                })}
                {virtualPaddingRight > 0 && <th aria-hidden="true" style={{ width: virtualPaddingRight }} />}
              </tr>
            ))}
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
                    const ordinal = visibleOrdinals[virtualColumn.index];
                    return (
                      <td
                        key={cell.id}
                        aria-colindex={virtualColumn.index + 1}
                        className={`truncate whitespace-nowrap border-b border-r border-border/60 px-2 py-0.5 font-mono text-[11px] ${selectedOrdinal === ordinal ? "bg-accent/40" : ""}`}
                        style={{ width: virtualColumn.size, maxWidth: virtualColumn.size }}
                        title={cell.getValue() === null || cell.getValue() === undefined ? "NULL" : valueText(cell.getValue())}
                        onClick={() => setSelectedOrdinal(ordinal)}
                      >
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    );
                  })}
                  {virtualPaddingRight > 0 && <td aria-hidden="true" style={{ width: virtualPaddingRight }} />}
                </tr>
              );
            })}
            {searchedRows.length === 0 && (
              <tr>
                <td colSpan={renderedColumnSpan} className="px-2 py-3 text-center text-muted-foreground">
                  {results.rows.length === 0 ? "Query returned no rows" : "No loaded rows match this view"}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      )}
      {viewMode === "pivot" && pivot && (
        <div className="min-h-0 flex-1 overflow-auto p-2">
          {pivot.blockedReason ? (
            <p className="rounded border border-amber-700 p-2 text-xs text-amber-300" role="status">
              {pivot.blockedReason}
            </p>
          ) : (
            <table className="min-w-full border-collapse text-[11px]">
              <caption className="pb-1 text-left text-[10px] text-muted-foreground">
                {aggregate} pivot · {pivot.inputRows.toLocaleString()} loaded rows ·{" "}
                {pivot.outputCells.toLocaleString()} output cells. {pivot.limitation}
              </caption>
              <thead className="sticky top-0 bg-card">
                <tr>
                  {pivot.columns.map((column, index) => (
                    <th key={`${index}:${column}`} className="border border-border px-2 py-1 text-left">
                      {column || "(empty)"}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {pivot.rows.map((row, rowIndex) => (
                  <tr key={rowIndex}>
                    {row.map((value, columnIndex) => (
                      <td key={columnIndex} className="border border-border/60 px-2 py-1 font-mono">
                        {value === null ? "NULL" : String(value)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
      {viewMode === "chart" && chart && (
        <div className="min-h-0 flex-1 overflow-auto p-2">
          {chart.blockedReason ? (
            <p className="rounded border border-amber-700 p-2 text-xs text-amber-300" role="status">
              {chart.blockedReason}
            </p>
          ) : (
            <>
              <p className="mb-1 text-[10px] text-muted-foreground">
                User-configured {aggregate} bar chart · {chart.points.length} categories.{" "}
                {chart.limitation}
              </p>
              {(() => {
                const maximum = Math.max(
                  1, ...chart.points.map((point) => Math.abs(point.value))
                );
                const height = Math.max(80, chart.points.length * 24 + 20);
                return (
                  <svg
                    role="img"
                    aria-label={`Bar chart of ${aggregate} by ${results.columns[rowOrdinal] || `column ${rowOrdinal + 1}`}`}
                    viewBox={`0 0 900 ${height}`}
                    className="min-w-[700px]"
                    style={{ height }}
                  >
                    <line x1="450" x2="450" y1="0" y2={height} stroke="currentColor" opacity="0.35" />
                    {chart.points.map((point, index) => {
                      const width = Math.abs(point.value) / maximum * 330;
                      const negative = point.value < 0;
                      const y = index * 24 + 4;
                      return (
                        <g key={`${point.category}:${index}`}>
                          <text x="4" y={y + 14} fontSize="10">
                            {point.category.slice(0, 45) || "(empty)"}
                          </text>
                          <rect
                            x={negative ? 450 - width : 450}
                            y={y}
                            width={width}
                            height="16"
                            fill="currentColor"
                            opacity="0.65"
                          />
                          <text
                            x={negative ? 445 - width : 455 + width}
                            y={y + 13}
                            textAnchor={negative ? "end" : "start"}
                            fontSize="10"
                          >
                            {point.value}
                          </text>
                        </g>
                      );
                    })}
                  </svg>
                );
              })()}
              <table className="mt-2 border-collapse text-[11px]">
                <caption className="sr-only">Accessible chart data</caption>
                <thead>
                  <tr><th className="border p-1">Category</th><th className="border p-1">Value</th></tr>
                </thead>
                <tbody>
                  {chart.points.map((point, index) => (
                    <tr key={`${point.category}:${index}`}>
                      <td className="border p-1">{point.category || "(empty)"}</td>
                      <td className="border p-1 font-mono">{point.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}
      {(status || transformed?.transformBlocked) && (
        <div className="border-t border-border px-2 py-1 text-[10px] text-muted-foreground" role="status">
          {status || transformed?.limitation}
        </div>
      )}
    </div>
  );
}
