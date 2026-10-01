"use client";

import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  ChevronDown,
  ChevronRight,
  Columns3,
  Eye,
  KeyRound,
  ListPlus,
  Loader2,
  RefreshCw,
  Search,
  Table2,
  Workflow,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { StoredProcedureInfo, TableInfo } from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useSpStore } from "@/stores/sp-store";
import { useCanvasStore } from "@/stores/canvas-store";
import { recordActivity } from "@/lib/observability";
import { api } from "@/lib/api";

export const TABLE_DRAG_MIME = "application/x-vsb-table";

function tableKey(t: TableInfo) {
  return `${t.schema}.${t.name}`;
}

function TableRow({
  table,
  checked,
  onCheckedChange,
  onNeedDetails,
}: {
  table: TableInfo;
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  onNeedDetails: (table: TableInfo) => Promise<TableInfo>;
}) {
  const [open, setOpen] = React.useState(false);
  const [detailsLoading, setDetailsLoading] = React.useState(false);

  const loadDetails = React.useCallback(async () => {
    if (table.columns.length || detailsLoading) return table;
    setDetailsLoading(true);
    try {
      return await onNeedDetails(table);
    } finally {
      setDetailsLoading(false);
    }
  }, [detailsLoading, onNeedDetails, table]);

  return (
    <div style={{ contentVisibility: "auto", containIntrinsicSize: "32px" }}>
      <div
        draggable
        onDragStart={(e) => {
          if (!table.columns.length) {
            e.preventDefault();
            void loadDetails();
            return;
          }
          e.dataTransfer.setData(TABLE_DRAG_MIME, JSON.stringify(table));
          e.dataTransfer.effectAllowed = "copy";
        }}
        onMouseEnter={() => {
          if (!table.columns.length) void loadDetails();
        }}
        className="group flex cursor-grab items-center gap-1 rounded-md px-1.5 py-1 text-sm hover:bg-accent active:cursor-grabbing"
        title="Drag onto the canvas"
      >
        <input
          type="checkbox"
          checked={checked}
          onChange={(event) => onCheckedChange(event.target.checked)}
          onClick={(event) => event.stopPropagation()}
          onPointerDown={(event) => event.stopPropagation()}
          aria-label={`Select ${table.schema}.${table.name} for bulk add`}
          className="h-3.5 w-3.5 shrink-0 accent-primary"
        />
        <button
          onClick={(e) => {
            e.stopPropagation();
            setOpen((current) => {
              if (!current && !table.columns.length) void loadDetails();
              return !current;
            });
          }}
          className="shrink-0 rounded p-0.5 text-muted-foreground hover:text-foreground"
          aria-label={open ? "Collapse columns" : "Expand columns"}
        >
          {open ? (
            <ChevronDown className="h-3.5 w-3.5" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5" />
          )}
        </button>
        {table.type === "view" ? (
          <Eye className="h-3.5 w-3.5 shrink-0 text-sky-400" />
        ) : (
          <Table2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
        )}
        <span className="truncate">
          <span className="text-muted-foreground">{table.schema}.</span>
          {table.name}
        </span>
        <span className="ml-auto hidden text-[10px] text-muted-foreground group-hover:inline">
          {detailsLoading ? "loading…" : table.columns.length ? `${table.columns.length} cols` : "load columns"}
        </span>
      </div>

      {open && (
        <div className="ml-6 border-l pl-2">
          {table.columns.map((col) => (
            <div
              key={col.name}
              className="flex items-center gap-1.5 py-0.5 text-xs text-muted-foreground"
            >
              {col.is_primary_key ? (
                <KeyRound className="h-3 w-3 shrink-0 text-amber-400" />
              ) : (
                <Columns3 className="h-3 w-3 shrink-0 opacity-50" />
              )}
              <span className="truncate text-foreground/90">{col.name}</span>
              <span className="ml-auto shrink-0 font-mono text-[10px]">
                {col.data_type}
                {col.is_nullable ? "" : " •"}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function VirtualTableList({
  tables,
  selectedTables,
  onCheckedChange,
  onNeedDetails,
}: {
  tables: TableInfo[];
  selectedTables: Set<string>;
  onCheckedChange: (table: TableInfo, checked: boolean) => void;
  onNeedDetails: (table: TableInfo) => Promise<TableInfo>;
}) {
  const parent = React.useRef<HTMLDivElement>(null);
  const virtualizer = useVirtualizer({
    count: tables.length,
    getScrollElement: () => parent.current,
    estimateSize: () => 30,
    overscan: 8,
  });
  return (
    <div ref={parent} className="max-h-[45vh] min-h-0 overflow-y-auto">
      <div className="relative w-full" style={{ height: virtualizer.getTotalSize() }}>
        {virtualizer.getVirtualItems().map((row) => {
          const table = tables[row.index];
          return (
            <div
              key={tableKey(table)}
              ref={virtualizer.measureElement}
              data-index={row.index}
              className="absolute left-0 top-0 w-full"
              style={{ transform: `translateY(${row.start}px)` }}
            >
              <TableRow
                table={table}
                checked={selectedTables.has(tableKey(table).toLocaleLowerCase())}
                onCheckedChange={(checked) => onCheckedChange(table, checked)}
                onNeedDetails={onNeedDetails}
              />
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function SchemaSidebar({
  onSelectProcedure,
}: {
  onSelectProcedure?: (proc: StoredProcedureInfo) => void;
}) {
  const [query, setQuery] = React.useState("");
  const [refreshing, setRefreshing] = React.useState(false);
  const [selectedTables, setSelectedTables] = React.useState<Set<string>>(() => new Set());
  const [bulkMessage, setBulkMessage] = React.useState<string | null>(null);
  const [remoteTables, setRemoteTables] = React.useState<TableInfo[] | null>(null);
  const [remoteProcedures, setRemoteProcedures] = React.useState<StoredProcedureInfo[] | null>(null);
  const [remoteTotals, setRemoteTotals] = React.useState({ tables: 0, procedures: 0 });
  const [searching, setSearching] = React.useState(false);

  const sessionId = useConnectionStore((s) => s.sessionId);
  const {
    schema,
    loading,
    error,
    loadSchema,
    catalogue,
    tableTotal,
    tableNextCursor,
    procedureTotal,
    procedureNextCursor,
    loadingMore,
    loadMoreCatalogue,
    ensureTableDetails,
  } = useSchemaStore();
  const { selectedSp, setSelectedSp } = useSpStore();
  const addTableNodes = useCanvasStore((state) => state.addTableNodes);

  async function refresh() {
    if (!sessionId) return;
    setRefreshing(true);
    try {
      await loadSchema(sessionId, { force: true });
    } catch {
      // The shared schema store exposes the actionable error state.
    } finally {
      setRefreshing(false);
    }
  }

  // Auto-load schema when the builder tab opens with a session but no schema yet
  React.useEffect(() => {
    if (sessionId && !schema && !loading) {
      void loadSchema(sessionId).catch(() => undefined);
    }
  }, [sessionId, schema, loading, loadSchema]);

  const deferredQuery = React.useDeferredValue(query.trim());
  const q = deferredQuery.toLowerCase();
  React.useEffect(() => {
    if (!sessionId || !catalogue?.large_database || !deferredQuery) {
      setRemoteTables(null);
      setRemoteProcedures(null);
      setSearching(false);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setSearching(true);
      void Promise.all([
        api.catalogueTables(sessionId, deferredQuery, 0, catalogue.page_size, controller.signal),
        api.catalogueProcedures(sessionId, deferredQuery, 0, catalogue.page_size, controller.signal),
      ]).then(([tablePage, procedurePage]) => {
        if (controller.signal.aborted) return;
        setRemoteTables(tablePage.items);
        setRemoteProcedures(procedurePage.items);
        setRemoteTotals({ tables: tablePage.total_count, procedures: procedurePage.total_count });
      }).catch(() => undefined).finally(() => {
        if (!controller.signal.aborted) setSearching(false);
      });
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [catalogue, deferredQuery, sessionId]);

  const tables = React.useMemo(() => {
    if (remoteTables) return remoteTables;
    const all = schema?.tables ?? [];
    if (catalogue?.large_database) return all;
    if (!q) return all;
    return all.filter(
      (t) =>
        tableKey(t).toLowerCase().includes(q) ||
        t.columns.some((c) => c.name.toLowerCase().includes(q))
    );
  }, [catalogue?.large_database, q, remoteTables, schema]);

  const procedures = React.useMemo(() => {
    if (remoteProcedures) return remoteProcedures;
    const all = schema?.procedures ?? [];
    if (catalogue?.large_database) return all;
    if (!q) return all;
    return all.filter((p) =>
      `${p.schema}.${p.name}`.toLowerCase().includes(q)
    );
  }, [catalogue?.large_database, q, remoteProcedures, schema]);

  React.useEffect(() => {
    const valid = new Set((schema?.tables ?? []).map((table) => tableKey(table).toLocaleLowerCase()));
    setSelectedTables((current) => new Set([...current].filter((key) => valid.has(key))));
  }, [schema]);

  async function addSelectedTables() {
    if (!sessionId) return;
    const selected = tables.filter(
      (table) => selectedTables.has(tableKey(table).toLocaleLowerCase())
    );
    const resolved = await Promise.all(
      selected.map((table) => ensureTableDetails(sessionId, table))
    );
    const result = addTableNodes(resolved);
    if (result.added.length > 0) {
      recordActivity("tables_bulk_added", {
        workspace: "query_builder",
        outcome: "success",
        count: result.added.length,
        workflow_key: `bulk-${Date.now()}`,
        detail: { table_count: result.added.length },
      });
    }
    setBulkMessage(
      result.added.length > 0
        ? `Added ${result.added.length} table${result.added.length === 1 ? "" : "s"}${result.skipped.length ? `; skipped ${result.skipped.length} duplicate${result.skipped.length === 1 ? "" : "s"}` : ""}.`
        : result.skipped.length > 0
          ? "Every selected table is already on the canvas."
          : null
    );
    setSelectedTables(new Set());
  }

  return (
    <aside className="flex h-full w-full min-w-0 flex-col bg-card/30">
      <div className="flex items-center gap-2 border-b p-2">
        <div className="relative flex-1">
          <Search className="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search tables, columns, SPs…"
            className="h-8 pl-7 text-sm"
          />
        </div>
        <Button
          size="icon"
          variant="ghost"
          className="h-8 w-8 shrink-0"
          onClick={refresh}
          disabled={!sessionId || refreshing}
          title="Refresh schema"
        >
          <RefreshCw className={cn("h-3.5 w-3.5", refreshing && "animate-spin")} />
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {!sessionId && (
          <p className="p-2 text-sm text-muted-foreground">
            Connect to a database to browse its schema.
          </p>
        )}

        {sessionId && loading && (
          <div className="flex items-center gap-2 p-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading schema…
          </div>
        )}

        {sessionId && !loading && error && (
          <p className="break-words p-2 text-sm text-red-400">{error}</p>
        )}

        {sessionId && !loading && schema && (
          <>
            <p className="px-1.5 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
              Tables &amp; Views ({tables.length}{catalogue?.large_database ? ` loaded / ${remoteTables ? remoteTotals.tables : tableTotal}` : ""})
            </p>
            <div className="mb-1 flex items-center gap-1 px-1.5">
              <Button
                size="sm"
                variant="outline"
                className="h-7 gap-1 px-2 text-[10px]"
                disabled={selectedTables.size === 0}
                onClick={() => void addSelectedTables()}
              >
                <ListPlus className="h-3 w-3" />
                Add Selected Tables ({selectedTables.size})
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="h-7 px-2 text-[10px]"
                disabled={selectedTables.size === 0}
                onClick={() => setSelectedTables(new Set())}
              >
                Clear
              </Button>
            </div>
            {bulkMessage && <p className="mx-1.5 mb-1 rounded border bg-background px-2 py-1 text-[10px] text-muted-foreground">{bulkMessage}</p>}
            {tables.length === 0 && (
              <p className="px-1.5 py-1 text-xs text-muted-foreground">
                No tables match.
              </p>
            )}
            {searching && (
              <div className="flex items-center gap-1.5 px-1.5 py-2 text-[10px] text-muted-foreground">
                <Loader2 className="h-3 w-3 animate-spin" /> Searching the SQL catalogue…
              </div>
            )}
            <VirtualTableList
              tables={tables}
              selectedTables={selectedTables}
              onNeedDetails={(table) => sessionId ? ensureTableDetails(sessionId, table) : Promise.resolve(table)}
              onCheckedChange={(table, checked) => {
                setBulkMessage(null);
                setSelectedTables((current) => {
                  const next = new Set(current);
                  const key = tableKey(table).toLocaleLowerCase();
                  if (checked) next.add(key);
                  else next.delete(key);
                  return next;
                });
              }}
            />
            {catalogue?.large_database && !remoteTables && (tableNextCursor !== null || procedureNextCursor !== null) && (
              <Button
                variant="ghost"
                size="sm"
                className="mt-1 h-7 w-full text-[10px]"
                disabled={loadingMore}
                onClick={() => sessionId && void loadMoreCatalogue(sessionId)}
              >
                {loadingMore ? <Loader2 className="h-3 w-3 animate-spin" /> : <ListPlus className="h-3 w-3" />}
                Load more catalogue objects
              </Button>
            )}

            <p className="px-1.5 pb-1 pt-4 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
              Stored Procedures ({procedures.length}{catalogue?.large_database ? ` loaded / ${remoteProcedures ? remoteTotals.procedures : procedureTotal}` : ""})
            </p>
            {procedures.length === 0 && (
              <p className="px-1.5 py-1 text-xs text-muted-foreground">
                No procedures match.
              </p>
            )}
            {procedures.map((p) => {
              const full = `${p.schema}.${p.name}`;
              return (
                <button
                  key={full}
                  onClick={() => {
                    setSelectedSp(full);
                    onSelectProcedure?.(p);
                  }}
                  className={cn(
                    "flex w-full items-center gap-1.5 rounded-md px-1.5 py-1 text-left text-sm hover:bg-accent",
                    selectedSp === full && "bg-accent"
                  )}
                  title="Open in SP Diagram"
                >
                  <Workflow className="h-3.5 w-3.5 shrink-0 text-violet-400" />
                  <span className="truncate">
                    <span className="text-muted-foreground">{p.schema}.</span>
                    {p.name}
                  </span>
                </button>
              );
            })}
          </>
        )}
      </div>

      {schema && (
        <div className="flex items-center justify-between border-t px-3 py-1.5">
          <span className="text-[11px] text-muted-foreground">
            {schema.database}
          </span>
          <Badge variant="outline" className="text-[10px]">
            {catalogue?.large_database
              ? `${schema.tables.length}/${tableTotal} tables · ${schema.procedures.length}/${procedureTotal} SPs`
              : `${schema.tables.length} tables · ${schema.procedures.length} SPs`}
          </Badge>
        </div>
      )}
    </aside>
  );
}
