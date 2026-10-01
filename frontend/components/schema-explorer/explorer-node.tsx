"use client";

import * as React from "react";
import { Handle, Position, type NodeProps } from "reactflow";
import { AlertTriangle, ChevronRight, Columns3, Eye, KeyRound, Table2, Workflow } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ExplorerColumn, ExplorerGraphNode } from "@/lib/types";

export interface ExplorerNodeData {
  model: ExplorerGraphNode;
  active: boolean;
  activeColumnId?: string | null;
  highlighted: boolean;
  dimmed: boolean;
  onSelect: (id: string) => void;
  onExpand: (id: string) => void;
  onColumn: (id: string) => void;
}

function iconFor(kind: string) {
  if (kind === "view") return <Eye className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />;
  if (kind === "procedure" || kind === "function") return <Workflow className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400" />;
  return <Table2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />;
}

function columnKey(column: ExplorerColumn) {
  if (column.primary_key) return <KeyRound className="h-3 w-3 shrink-0 text-amber-700 dark:text-amber-400" aria-label="Primary key" />;
  if (column.foreign_key) return <ChevronRight className="h-3 w-3 shrink-0 text-cyan-700 dark:text-cyan-400" aria-label="Foreign key" />;
  return <Columns3 className="h-3 w-3 shrink-0 text-muted-foreground/60" />;
}

function ExplorerNodeImpl({ data }: NodeProps<ExplorerNodeData>) {
  const { model } = data;
  const visibleColumns = React.useMemo(() => {
    const limit = data.active ? 10 : 4;
    const first = model.columns.slice(0, limit);
    const selected = data.activeColumnId ? model.columns.find((column) => column.id === data.activeColumnId) : undefined;
    if (selected && !first.some((column) => column.id === selected.id)) return [...first.slice(0, Math.max(0, limit - 1)), selected];
    return first;
  }, [data.active, data.activeColumnId, model.columns]);
  if (model.kind === "cluster") {
    return (
      <button
        type="button"
        className="w-[220px] rounded-full border border-dashed border-primary bg-card px-4 py-3 text-left shadow-lg hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        aria-label={`Load ${model.cluster_count ?? 0} more related objects`}
        onClick={() => data.onExpand(model.id)}
      >
        <Handle type="target" position={Position.Left} className="!h-3 !w-3 !border-2 !border-primary !bg-card" />
        <span className="block text-xs font-semibold text-primary">{model.name}</span>
        <span className="block text-[10px] text-muted-foreground">Continue this relationship branch</span>
      </button>
    );
  }
  if (model.kind === "unresolved") {
    return (
      <article
        className="w-[240px] rounded-lg border border-dashed border-amber-600 bg-card px-3 py-2 text-card-foreground shadow-lg"
        aria-label={`Unresolved dependency ${model.qualified_name}`}
        tabIndex={0}
      >
        <Handle type="target" position={Position.Left} className="!h-3 !w-3 !border-2 !border-amber-500 !bg-card" />
        <span className="flex items-center gap-1 text-xs font-semibold text-amber-800 dark:text-amber-300"><AlertTriangle className="h-3.5 w-3.5" />Unresolved dependency</span>
        <span className="mt-1 block break-all font-mono text-[10px] text-muted-foreground">{model.qualified_name}</span>
      </article>
    );
  }
  return (
    <article
      className={cn(
        "w-[270px] overflow-hidden rounded-lg border bg-card shadow-lg transition-all",
        data.active ? "border-primary shadow-primary/20 ring-2 ring-primary/30" : "border-border",
        data.highlighted && "border-amber-400 ring-2 ring-amber-400/30",
        data.dimmed && "opacity-30"
      )}
      aria-label={`${model.kind} ${model.qualified_name}, ${model.column_count} columns`}
      tabIndex={0}
      onDoubleClick={() => data.onSelect(model.id)}
      onKeyDown={(event) => {
        if (event.key === "Enter") data.onSelect(model.id);
        if (event.key.toLowerCase() === "e") data.onExpand(model.id);
      }}
    >
      <Handle type="target" position={Position.Left} className="!h-3 !w-3 !border-2 !border-primary !bg-card" />
      <button
        type="button"
        className="flex w-full items-center gap-1.5 border-b bg-muted/55 px-2 py-2 text-left"
        onClick={() => data.onSelect(model.id)}
      >
        {iconFor(model.kind)}
        <span className="min-w-0 flex-1 truncate text-xs font-semibold">
          <span className="text-muted-foreground">{model.schema}.</span>{model.name}
        </span>
        {model.warning_count > 0 && (
          <span className="flex items-center gap-0.5 text-[10px] text-amber-700 dark:text-amber-400" title={`${model.warning_count} warnings`}>
            <AlertTriangle className="h-3 w-3" />{model.warning_count}
          </span>
        )}
      </button>
      {model.columns.length > 0 ? (
        <div className="max-h-64 overflow-y-auto py-1" role="list" aria-label={`Columns in ${model.name}`}>
          {visibleColumns.map((column) => (
            <button
              type="button"
              key={column.id}
              onClick={() => data.onColumn(column.id)}
              className={cn(
                "flex w-full items-center gap-1.5 px-2 py-1 text-left text-[11px] hover:bg-accent focus:bg-accent",
                column.id === data.activeColumnId && "bg-primary/15 font-semibold text-primary ring-1 ring-inset ring-primary/30"
              )}
              role="listitem"
            >
              {columnKey(column)}
              <span className={cn("truncate", column.sensitive && "font-medium text-amber-800 dark:text-amber-300")}>{column.name}</span>
              <span className="ml-auto shrink-0 font-mono text-[9px] text-muted-foreground">{column.data_type}</span>
              {!column.nullable && <span className="text-[9px] text-rose-600 dark:text-rose-400" title="Required" aria-label="Required">●</span>}
            </button>
          ))}
          {model.column_count > visibleColumns.length && (
            <button type="button" onClick={() => data.onSelect(model.id)} className="w-full px-2 py-1 text-left text-[10px] text-primary hover:underline">
              + {model.column_count - visibleColumns.length} more columns in details
            </button>
          )}
        </div>
      ) : (
        <p className="px-2 py-2 text-[10px] text-muted-foreground">No visible columns</p>
      )}
      <div className="flex items-center justify-between border-t px-2 py-1 text-[9px] text-muted-foreground">
        <span>{model.row_count == null ? model.kind : `${model.row_count.toLocaleString()} rows`}</span>
        <button type="button" onClick={() => data.onExpand(model.id)} className="rounded px-1.5 py-0.5 text-primary hover:bg-accent" aria-label={`Expand relationships for ${model.name}`}>
          Expand
        </button>
      </div>
      <Handle type="source" position={Position.Right} className="!h-3 !w-3 !border-2 !border-primary !bg-card" />
    </article>
  );
}

export const ExplorerNode = React.memo(ExplorerNodeImpl);
