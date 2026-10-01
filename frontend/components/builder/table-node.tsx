"use client";

import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Handle, Position, type NodeProps, useUpdateNodeInternals } from "reactflow";
import { CheckCheck, KeyRound, Search, Table2, X } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import type { ColumnInfo } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useCanvasStore } from "@/stores/canvas-store";

export interface TableNodeData {
  nodeId: string;
}

export const edgeSourceHandleId = (column: string) => `__edge_source__${column}`;
export const edgeTargetHandleId = (column: string) => `__edge_target__${column}`;

const EMPTY_COLUMNS: ColumnInfo[] = [];
const COLUMN_ROW_HEIGHT = 28;

function TableNodeImpl({ data }: NodeProps<TableNodeData>) {
  const { nodeId } = data;
  const {
    node,
    meta,
    pendingJoin,
    document,
    pendingDocumentEdit,
  } = useCanvasStore(useShallow((state) => ({
    node: state.nodes.find((item) => item.id === nodeId),
    meta: state.tableMeta[nodeId],
    pendingJoin: state.pendingJoin,
    document: state.document,
    pendingDocumentEdit: state.pendingDocumentEdit,
  })));
  const selectedColumns = useCanvasStore(useShallow((state) =>
    state.columns.filter((item) => item.node_id === nodeId)
  ));
  const nodeJoins = useCanvasStore(useShallow((state) =>
    state.joins.filter(
      (join) => join.source_node === nodeId || join.target_node === nodeId
    )
  ));
  const joinedEndpoints = React.useMemo(() => {
    const endpoints = new Map<string, { column: string; source: boolean; target: boolean }>();
    for (const join of nodeJoins) {
      const predicates = join.predicates?.length
        ? join.predicates
        : [{ source_column: join.source_column, target_column: join.target_column }];
      if (join.source_node === nodeId) {
        for (const predicate of predicates) {
          if (predicate.source_column.startsWith("__")) continue;
          const key = predicate.source_column.toLocaleLowerCase();
          const current = endpoints.get(key) ?? { column: predicate.source_column, source: false, target: false };
          current.source = true;
          endpoints.set(key, current);
        }
      }
      if (join.target_node === nodeId) {
        for (const predicate of predicates) {
          if (predicate.target_column.startsWith("__")) continue;
          const key = predicate.target_column.toLocaleLowerCase();
          const current = endpoints.get(key) ?? { column: predicate.target_column, source: false, target: false };
          current.target = true;
          endpoints.set(key, current);
        }
      }
    }
    return [...endpoints.values()];
  }, [nodeId, nodeJoins]);
  const setPendingJoin = useCanvasStore((state) => state.setPendingJoin);
  const addJoin = useCanvasStore((state) => state.addJoin);
  const toggleColumn = useCanvasStore((state) => state.toggleColumn);
  const selectAllColumns = useCanvasStore((state) => state.selectAllColumns);
  const deselectAllColumns = useCanvasStore((state) => state.deselectAllColumns);
  const removeNode = useCanvasStore((state) => state.removeNode);
  const updateNodeInternals = useUpdateNodeInternals();
  const rootRef = React.useRef<HTMLDivElement>(null);
  const columnViewportRef = React.useRef<HTMLDivElement>(null);
  const rowRefs = React.useRef(new Map<string, HTMLDivElement>());
  const frameRef = React.useRef<number | null>(null);
  const [columnSearch, setColumnSearch] = React.useState("");
  const [edgeAnchors, setEdgeAnchors] = React.useState<Record<string, { top: number; clamped: "top" | "bottom" | null }>>({});
  const deferredColumnSearch = React.useDeferredValue(columnSearch);

  const joinedColumns = React.useMemo(
    () => joinedEndpoints.map((endpoint) => endpoint.column),
    [joinedEndpoints]
  );
  const metaColumns = meta?.columns ?? EMPTY_COLUMNS;
  const normalizedSearch = React.useMemo(
    () => deferredColumnSearch.trim().toLocaleLowerCase(),
    [deferredColumnSearch]
  );
  const joinedNames = React.useMemo(
    () => new Set(joinedColumns.map((name) => name.toLocaleLowerCase())),
    [joinedColumns]
  );
  const visibleColumns = React.useMemo(
    () => normalizedSearch
      ? metaColumns.filter((column) => {
          const name = column.name.toLocaleLowerCase();
          return joinedNames.has(name) || name.includes(normalizedSearch) ||
            column.data_type.toLocaleLowerCase().includes(normalizedSearch);
        })
      : metaColumns,
    [joinedNames, metaColumns, normalizedSearch]
  );
  const visibleColumnIndexes = React.useMemo(
    () => new Map(
      visibleColumns.map((column, index) => [column.name.toLocaleLowerCase(), index])
    ),
    [visibleColumns]
  );
  const selectedByName = React.useMemo(
    () => new Map(
      selectedColumns.map((item) => [item.column.toLocaleLowerCase(), item])
    ),
    [selectedColumns]
  );
  const selectedNames = React.useMemo(
    () => new Set(
      selectedColumns
        .filter((item) => !item.source_locked)
        .map((item) => item.column.toLocaleLowerCase())
    ),
    [selectedColumns]
  );
  const endpointsByColumn = React.useMemo(
    () => new Map(
      joinedEndpoints.map((endpoint) => [endpoint.column.toLocaleLowerCase(), endpoint])
    ),
    [joinedEndpoints]
  );
  const pendingColumns = React.useMemo(
    () => new Set(pendingDocumentEdit?.columns ?? []),
    [pendingDocumentEdit?.columns]
  );
  const pendingProjectionIds = React.useMemo(
    () => new Set(pendingDocumentEdit?.projectionIds ?? []),
    [pendingDocumentEdit?.projectionIds]
  );
  const edgeHandleColumns = joinedColumns;
  const rowVirtualizer = useVirtualizer({
    count: visibleColumns.length,
    getScrollElement: () => columnViewportRef.current,
    estimateSize: () => COLUMN_ROW_HEIGHT,
    getItemKey: (index) => visibleColumns[index]?.name ?? index,
    overscan: 6,
    initialRect: { width: 320, height: 224 },
  });

  const refreshHandles = React.useCallback(() => {
    if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
    frameRef.current = requestAnimationFrame(() => {
      frameRef.current = null;
      const root = rootRef.current;
      const viewport = columnViewportRef.current;
      if (!root || !viewport) {
        updateNodeInternals(nodeId);
        return;
      }
      const rootRect = root.getBoundingClientRect();
      const viewportRect = viewport.getBoundingClientRect();
      const minimum = viewportRect.top - rootRect.top + 8;
      const maximum = viewportRect.bottom - rootRect.top - 8;
      const next: Record<string, { top: number; clamped: "top" | "bottom" | null }> = {};
      const topColumns: string[] = [];
      const bottomColumns: string[] = [];
      for (const endpoint of joinedEndpoints) {
        const key = endpoint.column.toLocaleLowerCase();
        const row = rowRefs.current.get(key);
        const rowRect = row?.getBoundingClientRect();
        const visibleIndex = visibleColumnIndexes.get(key);
        const desired = rowRect
          ? rowRect.top + rowRect.height / 2 - rootRect.top
          : visibleIndex === undefined
            ? minimum
            : viewportRect.top - rootRect.top
              + visibleIndex * COLUMN_ROW_HEIGHT
              - viewport.scrollTop
              + COLUMN_ROW_HEIGHT / 2;
        const clamped = desired < minimum ? "top" : desired > maximum ? "bottom" : null;
        next[key] = {
          top: Math.min(maximum, Math.max(minimum, desired)),
          clamped,
        };
        if (clamped === "top") topColumns.push(key);
        if (clamped === "bottom") bottomColumns.push(key);
      }
      topColumns.forEach((key, index) => {
        next[key].top = Math.min(maximum, minimum + index * 12);
      });
      bottomColumns.forEach((key, index) => {
        next[key].top = Math.max(minimum, maximum - index * 12);
      });
      setEdgeAnchors((current) => {
        const unchanged = Object.keys(current).length === Object.keys(next).length &&
          Object.entries(next).every(([key, value]) =>
            current[key]?.top === value.top && current[key]?.clamped === value.clamped
          );
        return unchanged ? current : next;
      });
      requestAnimationFrame(() => updateNodeInternals(nodeId));
    });
  }, [joinedEndpoints, nodeId, updateNodeInternals, visibleColumnIndexes]);

  React.useLayoutEffect(() => {
    refreshHandles();
  }, [joinedColumns, refreshHandles, visibleColumns]);

  React.useEffect(() => {
    const element = rootRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(refreshHandles);
    observer.observe(element);
    if (columnViewportRef.current) observer.observe(columnViewportRef.current);
    return () => observer.disconnect();
  }, [refreshHandles]);

  React.useEffect(() => () => {
    if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
  }, []);

  if (!node || !meta) return null;
  const currentNode = node;

  const lockedCount = selectedColumns.filter((item) => item.source_locked).length;
  const qualifier = (node.alias || node.table).toLocaleLowerCase();
  const wildcardSelected = Boolean(document?.projections.some((projection) => {
    if (!projection.is_wildcard) return false;
    const expression = projection.expression.replace(/[\[\]\s]/g, "").toLocaleLowerCase();
    return expression === "*" || expression === `${qualifier}.*`;
  }));
  const selectedCount = wildcardSelected
    ? meta.columns.length
    : meta.columns.filter((column) => selectedNames.has(column.name.toLocaleLowerCase())).length;
  const allSelected = meta.columns.length > 0 && selectedCount === meta.columns.length;
  const changingAll = pendingDocumentEdit?.nodeId === nodeId &&
    (pendingDocumentEdit.type === "add_projections" || pendingDocumentEdit.type === "remove_projections");
  const nodeKindLabel = node.type === "cte"
    ? "CTE"
    : node.type === "temp_table"
      ? "TEMP"
      : node.type === "subquery"
        ? "DERIVED"
        : null;
  function handleColumnDotClick(event: React.MouseEvent, column: string) {
    event.preventDefault();
    event.stopPropagation();
    if (!pendingJoin) {
      setPendingJoin({ nodeId, column, table: currentNode.table });
      return;
    }
    if (pendingJoin.nodeId === nodeId && pendingJoin.column === column) {
      setPendingJoin(null);
      return;
    }
    if (pendingJoin.nodeId === nodeId) {
      setPendingJoin({ nodeId, column, table: currentNode.table });
      return;
    }
    addJoin({
      source_node: pendingJoin.nodeId,
      source_column: pendingJoin.column,
      target_node: nodeId,
      target_column: column,
      join_type: "INNER",
    });
  }

  const allColumnNames = meta.columns.map((column) => column.name);
  return (
    <div ref={rootRef} className="relative min-w-[240px] max-w-[320px] rounded-lg border border-emerald-700/60 bg-card shadow-lg">
      {edgeHandleColumns.map((column) => {
        const endpoint = endpointsByColumn.get(column.toLocaleLowerCase());
        const anchor = edgeAnchors[column.toLocaleLowerCase()] ?? { top: 48, clamped: null };
        return (
          <React.Fragment key={`edge-anchor-${column}`}>
            <Handle
              type="target"
              position={Position.Left}
              id={edgeTargetHandleId(column)}
              isConnectable={false}
              className={cn(
                "pointer-events-none !z-20 !h-2 !w-2",
                endpoint?.target
                  ? "!border-emerald-400 !bg-emerald-700"
                  : "!border-transparent !bg-transparent opacity-0"
              )}
              style={{ left: -4, top: anchor.top, transform: "translateY(-50%)" }}
            />
            <Handle
              type="source"
              position={Position.Right}
              id={edgeSourceHandleId(column)}
              isConnectable={false}
              className={cn(
                "pointer-events-none !z-20 !h-2 !w-2",
                endpoint?.source
                  ? "!border-emerald-400 !bg-emerald-700"
                  : "!border-transparent !bg-transparent opacity-0"
              )}
              style={{ right: -4, top: anchor.top, transform: "translateY(-50%)" }}
            />
            {endpoint && anchor.clamped && (
              <span
                data-sticky-join-anchor={column}
                className={cn(
                  "pointer-events-none absolute z-10 max-w-28 -translate-y-1/2 truncate rounded bg-blue-950/95 px-1 py-0.5 text-[8px] text-blue-200 shadow",
                  endpoint.source ? "right-2" : "left-2"
                )}
                style={{ top: anchor.top }}
                title={`${column} is outside the visible column list`}
              >
                {anchor.clamped === "top" ? "↑" : "↓"} {column}
              </span>
            )}
          </React.Fragment>
        );
      })}
      <div className="relative flex items-center gap-1.5 rounded-t-lg border-b border-emerald-700/60 bg-emerald-950/60 px-2 py-1.5">
        <Handle type="target" position={Position.Left} id="__node__" isConnectable={false} className="!h-2 !w-2 !border-sky-500 !bg-sky-900" style={{ left: -4 }} />
        <Table2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
        <span className="truncate text-xs font-semibold">
          {node.type === "table" && <span className="text-muted-foreground">{node.schema}.</span>}
          {node.table}
        </span>
        {nodeKindLabel && <span className="rounded bg-cyan-950 px-1 py-0.5 text-[8px] font-bold text-cyan-300">{nodeKindLabel}</span>}
        {document?.nodes.find((item) => item.id === nodeId)?.is_joined && (
          <span className={`rounded px-1 py-0.5 text-[8px] font-bold ${document.nodes.find((item) => item.id === nodeId)?.has_nolock ? "bg-emerald-950 text-emerald-300" : "bg-amber-950 text-amber-300"}`}>
            {document.nodes.find((item) => item.id === nodeId)?.has_nolock ? "NOLOCK" : "NOLOCK?"}
          </span>
        )}
        <button
          type="button"
          onClick={() => removeNode(nodeId)}
          className="ml-auto shrink-0 rounded p-0.5 text-muted-foreground hover:bg-red-950 hover:text-red-400"
          title="Remove table"
          aria-label={`Remove ${node.schema}.${node.table}`}
        >
          <X className="h-3 w-3" />
        </button>
        <Handle type="source" position={Position.Right} id="__node__" isConnectable={false} className="!h-2 !w-2 !border-sky-500 !bg-sky-900" style={{ right: -4 }} />
      </div>

      <div className="nodrag nopan nowheel border-b border-border/70 bg-background/70 px-2 py-1.5">
        <div className="flex items-center gap-1.5">
          <label className="relative min-w-0 flex-1">
            <span className="sr-only">Search columns in {node.table}</span>
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-muted-foreground" />
            <input
              value={columnSearch}
              onChange={(event) => setColumnSearch(event.target.value)}
              onKeyDown={(event) => event.stopPropagation()}
              placeholder="Search columns"
              className="h-7 w-full rounded border border-input bg-card pl-7 pr-2 text-[10px] outline-none focus:border-emerald-500 focus:ring-1 focus:ring-emerald-500/40"
            />
          </label>
          <button
            type="button"
            disabled={meta.columns.length === 0 || Boolean(pendingDocumentEdit)}
            onClick={() => allSelected
              ? deselectAllColumns(nodeId, allColumnNames)
              : selectAllColumns(nodeId, allColumnNames)}
            className="flex h-7 shrink-0 items-center gap-1 rounded border border-emerald-700/70 bg-emerald-950/50 px-2 text-[10px] font-medium text-emerald-300 hover:bg-emerald-900/70 disabled:cursor-not-allowed disabled:opacity-50"
            title={allSelected ? "Remove every editable column from this table" : "Add every missing column from this table"}
          >
            <CheckCheck className="h-3 w-3" />
            {changingAll ? "Updating..." : allSelected ? "Deselect all" : "Select all"}
          </button>
        </div>
        <div className="mt-1 flex items-center justify-between text-[9px] text-muted-foreground">
          <span>{selectedCount} of {meta.columns.length} selected{lockedCount > 0 ? ` · ${lockedCount} locked expression${lockedCount === 1 ? "" : "s"}` : ""}</span>
          {normalizedSearch && <span>{visibleColumns.length} shown</span>}
        </div>
      </div>

      <div
        ref={columnViewportRef}
        className="nodrag nopan nowheel max-h-56 overflow-y-auto overflow-x-hidden overscroll-contain py-1 [scrollbar-gutter:stable]"
        tabIndex={0}
        role="region"
        aria-label={`Columns in ${node.schema}.${node.table}`}
        onScroll={refreshHandles}
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMove={(event) => event.stopPropagation()}
      >
        {visibleColumns.length > 0 && (
          <div
            className="relative w-full"
            style={{ height: rowVirtualizer.getTotalSize() }}
          >
            {rowVirtualizer.getVirtualItems().map((virtualRow) => {
              const column = visibleColumns[virtualRow.index];
              if (!column) return null;
              const normalizedName = column.name.toLocaleLowerCase();
              const selectedItem = selectedByName.get(normalizedName);
              const selected = wildcardSelected || Boolean(selectedItem);
              const locked = Boolean(selectedItem?.source_locked);
              const joined = joinedNames.has(normalizedName);
              const dotActive = pendingJoin?.nodeId === nodeId && pendingJoin.column === column.name;
              const canComplete = Boolean(pendingJoin && pendingJoin.nodeId !== nodeId);
              const changing = pendingDocumentEdit?.nodeId === nodeId && (
                pendingDocumentEdit.column === column.name ||
                pendingColumns.has(column.name) ||
                pendingProjectionIds.has(selectedItem?.projection_id ?? "")
              );
              const hiddenOnlyForJoin = Boolean(normalizedSearch && joined &&
                !normalizedName.includes(normalizedSearch) &&
                !column.data_type.toLocaleLowerCase().includes(normalizedSearch));
              return (
                <div
                  ref={(element) => {
                    if (element) rowRefs.current.set(normalizedName, element);
                    else rowRefs.current.delete(normalizedName);
                  }}
                  key={virtualRow.key}
                  className={cn(
                    "absolute left-0 top-0 flex w-full items-center gap-1.5 px-6 text-[11px] transition-colors",
                    selected && "bg-emerald-950/40",
                    dotActive && "bg-primary/15",
                    canComplete && "hover:bg-primary/10",
                    hiddenOnlyForJoin && "opacity-70"
                  )}
                  style={{
                    height: virtualRow.size,
                    transform: `translateY(${virtualRow.start}px)`,
                  }}
                  data-column-index={virtualRow.index}
                  data-join-column={joined ? "true" : undefined}
                >
                  <Handle
                    type="target"
                    position={Position.Left}
                    id={column.name}
                    onClick={(event) => handleColumnDotClick(event, column.name)}
                    title={dotActive ? "Click again to cancel" : pendingJoin ? "Click to connect this column" : "Click to start a join"}
                    className={cn(
                      "!h-5 !w-5 !cursor-pointer !border-2 !border-emerald-500 !bg-emerald-900 transition-all hover:!scale-125 hover:!bg-primary",
                      dotActive && "!border-primary !bg-primary shadow-[0_0_0_4px_rgba(59,130,246,0.25)]",
                      canComplete && "!border-primary"
                    )}
                    style={{ left: 1 }}
                  />
                  <input
                    type="checkbox"
                    checked={selected}
                    disabled={Boolean(changing) || locked || wildcardSelected}
                    onChange={() => toggleColumn(nodeId, column.name)}
                    className="h-3 w-3 cursor-pointer accent-emerald-500 disabled:cursor-not-allowed"
                    aria-label={`${selected ? "Deselect" : "Select"} ${column.name}`}
                  />
                  {column.is_primary_key && <KeyRound className="h-2.5 w-2.5 shrink-0 text-amber-400" />}
                  <span className="truncate" title={column.name}>{column.name}</span>
                  {joined && <span className="rounded bg-blue-950 px-1 text-[8px] text-blue-300">JOIN</span>}
                  {locked && <span className="rounded bg-slate-800 px-1 text-[8px] text-slate-300">LOCKED</span>}
                  <span className="ml-auto max-w-24 shrink-0 truncate font-mono text-[9px] text-muted-foreground" title={column.data_type}>
                    {changing ? "updating..." : column.data_type}
                  </span>
                  <Handle
                    type="source"
                    position={Position.Right}
                    id={column.name}
                    onClick={(event) => handleColumnDotClick(event, column.name)}
                    title={dotActive ? "Click again to cancel" : pendingJoin ? "Click to connect this column" : "Click to start a join"}
                    className={cn(
                      "!h-5 !w-5 !cursor-pointer !border-2 !border-emerald-500 !bg-emerald-900 transition-all hover:!scale-125 hover:!bg-primary",
                      dotActive && "!border-primary !bg-primary shadow-[0_0_0_4px_rgba(59,130,246,0.25)]",
                      canComplete && "!border-primary"
                    )}
                    style={{ right: 1 }}
                  />
                </div>
              );
            })}
          </div>
        )}
        {meta.columns.length === 0 && <p className="px-3 py-3 text-[10px] text-muted-foreground">Column metadata is unavailable. The SQL source is still preserved.</p>}
        {meta.columns.length > 0 && visibleColumns.length === 0 && <p className="px-3 py-4 text-center text-[10px] text-muted-foreground">No columns match “{columnSearch}”.</p>}
      </div>
    </div>
  );
}

export const TableNode = React.memo(TableNodeImpl);
