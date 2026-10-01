"use client";

import * as React from "react";
import { Handle, Position, type NodeProps } from "reactflow";
import {
  AlertTriangle,
  ArrowDownToLine,
  CircleDot,
  Database,
  FileQuestion,
  Flag,
  GitBranch,
  GitMerge,
  ListPlus,
  Loader2,
  MessageSquare,
  Pencil,
  PlayCircle,
  Repeat,
  Save,
  Search,
  ShieldCheck,
  Table2,
  Trash2,
} from "lucide-react";
import { api } from "@/lib/api";
import type { DiagramObjectKind, FlowStepPreviewResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

export interface SpNodeData {
  nodeType: string;
  label: string;
  detail: string;
  tables: string[];
  sessionId?: string | null;
  objectName?: string | null;
  objectKind?: DiagramObjectKind;
}

interface TypeStyle {
  icon: React.ElementType;
  border: string;
  bg: string;
  iconColor: string;
  shape: "card" | "pill" | "diamond" | "soft" | "dashed";
}

const TYPE_STYLES: Record<string, TypeStyle> = {
  start: { icon: PlayCircle, border: "border-emerald-600", bg: "bg-emerald-950/70", iconColor: "text-emerald-300", shape: "pill" },
  end: { icon: Flag, border: "border-emerald-600", bg: "bg-emerald-950/70", iconColor: "text-emerald-300", shape: "pill" },
  params: { icon: ListPlus, border: "border-sky-600", bg: "bg-sky-950/70", iconColor: "text-sky-300", shape: "soft" },
  decision: { icon: GitBranch, border: "border-amber-500", bg: "bg-amber-950/80", iconColor: "text-amber-300", shape: "diamond" },
  loop: { icon: Repeat, border: "border-amber-600", bg: "bg-amber-950/70", iconColor: "text-amber-300", shape: "pill" },
  try: { icon: ShieldCheck, border: "border-indigo-600", bg: "bg-indigo-950/70", iconColor: "text-indigo-300", shape: "soft" },
  catch: { icon: AlertTriangle, border: "border-red-700", bg: "bg-red-950/70", iconColor: "text-red-300", shape: "soft" },
  temp_table: { icon: Table2, border: "border-purple-600", bg: "bg-purple-950/70", iconColor: "text-purple-300", shape: "soft" },
  cte: { icon: Database, border: "border-cyan-600", bg: "bg-cyan-950/70", iconColor: "text-cyan-300", shape: "dashed" },
  source: { icon: Database, border: "border-blue-600", bg: "bg-blue-950/70", iconColor: "text-blue-300", shape: "card" },
  join: { icon: GitMerge, border: "border-teal-600", bg: "bg-teal-950/70", iconColor: "text-teal-300", shape: "dashed" },
  filter: { icon: GitBranch, border: "border-amber-600", bg: "bg-amber-950/70", iconColor: "text-amber-300", shape: "soft" },
  aggregate: { icon: CircleDot, border: "border-fuchsia-600", bg: "bg-fuchsia-950/70", iconColor: "text-fuchsia-300", shape: "soft" },
  sort: { icon: ArrowDownToLine, border: "border-slate-500", bg: "bg-slate-900/80", iconColor: "text-slate-300", shape: "card" },
  output: { icon: Flag, border: "border-green-600", bg: "bg-green-950/70", iconColor: "text-green-300", shape: "pill" },
  select: { icon: ArrowDownToLine, border: "border-blue-600", bg: "bg-blue-950/70", iconColor: "text-blue-300", shape: "card" },
  insert: { icon: ListPlus, border: "border-green-600", bg: "bg-green-950/70", iconColor: "text-green-300", shape: "card" },
  update: { icon: Pencil, border: "border-yellow-600", bg: "bg-yellow-950/70", iconColor: "text-yellow-300", shape: "card" },
  delete: { icon: Trash2, border: "border-red-700", bg: "bg-red-950/70", iconColor: "text-red-300", shape: "card" },
  merge: { icon: GitMerge, border: "border-teal-600", bg: "bg-teal-950/70", iconColor: "text-teal-300", shape: "dashed" },
  exec: { icon: CircleDot, border: "border-pink-600", bg: "bg-pink-950/70", iconColor: "text-pink-300", shape: "soft" },
  message: { icon: MessageSquare, border: "border-slate-500", bg: "bg-slate-900/80", iconColor: "text-slate-300", shape: "soft" },
  transaction: { icon: Save, border: "border-orange-600", bg: "bg-orange-950/70", iconColor: "text-orange-300", shape: "soft" },
};

const FALLBACK: TypeStyle = {
  icon: FileQuestion,
  border: "border-border",
  bg: "bg-card",
  iconColor: "text-muted-foreground",
  shape: "card",
};

export const SP_NODE_WIDTH = 300;

const NO_PREVIEW_BUTTON_TYPES = new Set(["start", "end", "params"]);

function formatPreviewCell(value: unknown): string {
  if (value === null || value === undefined) return "NULL";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function PreviewResult({ preview }: { preview: FlowStepPreviewResponse }) {
  const visibleColumns = preview.columns.slice(0, 8);
  const hiddenColumnCount = Math.max(0, preview.columns.length - visibleColumns.length);

  return (
    <div className="mt-3 rounded-md border border-border bg-background/80">
      <div className="flex items-center justify-between gap-2 border-b border-border px-2 py-1.5">
        <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
          Sample rows
        </span>
        <span className="text-[10px] text-muted-foreground">
          {preview.row_count} row(s)
          {preview.elapsed_ms ? ` - ${preview.elapsed_ms}ms` : ""}
        </span>
      </div>
      <div className="px-2 py-1.5">
        <p className={cn("text-[11px]", preview.success ? "text-emerald-300" : "text-amber-300")}>
          {preview.message}
        </p>
        {preview.warnings.map((warning) => (
          <p key={warning} className="mt-1 text-[10px] text-amber-200/80">
            {warning}
          </p>
        ))}
      </div>
      {preview.columns.length > 0 && (
        <div className="max-h-56 overflow-auto border-t border-border">
          <table className="min-w-full border-collapse text-left text-[10px]">
            <thead className="sticky top-0 bg-muted text-muted-foreground">
              <tr>
                {visibleColumns.map((column, columnIndex) => (
                  <th key={`${column}-${columnIndex}`} className="max-w-36 border-r border-border px-2 py-1 font-medium">
                    <span className="block truncate">{column}</span>
                  </th>
                ))}
                {hiddenColumnCount > 0 && (
                  <th className="px-2 py-1 font-medium">+{hiddenColumnCount}</th>
                )}
              </tr>
            </thead>
            <tbody>
              {preview.rows.map((row, rowIndex) => (
                <tr key={rowIndex} className="border-t border-border/70 odd:bg-muted/20">
                  {visibleColumns.map((column, columnIndex) => (
                    <td key={`${rowIndex}-${column}-${columnIndex}`} className="max-w-36 border-r border-border/70 px-2 py-1 text-muted-foreground">
                      <span className="block truncate" title={formatPreviewCell(row[columnIndex])}>
                        {formatPreviewCell(row[columnIndex])}
                      </span>
                    </td>
                  ))}
                  {hiddenColumnCount > 0 && (
                    <td className="px-2 py-1 text-muted-foreground">...</td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function DetailHover({ data }: { data: SpNodeData }) {
  const [preview, setPreview] = React.useState<FlowStepPreviewResponse | null>(null);
  const [loadingPreview, setLoadingPreview] = React.useState(false);
  const [previewError, setPreviewError] = React.useState<string | null>(null);

  const canRequestPreview = Boolean(
    data.sessionId &&
      data.objectName &&
      data.objectKind &&
      !NO_PREVIEW_BUTTON_TYPES.has(data.nodeType)
  );

  if (!data.detail && data.tables.length === 0 && !canRequestPreview) return null;

  async function handlePreview(event: React.MouseEvent<HTMLButtonElement>) {
    event.preventDefault();
    event.stopPropagation();
    if (!data.sessionId || !data.objectName || !data.objectKind) return;

    setLoadingPreview(true);
    setPreviewError(null);
    try {
      const result = await api.previewFlowStep({
        session_id: data.sessionId,
        object_kind: data.objectKind,
        object_name: data.objectName,
        node_type: data.nodeType,
        label: data.label,
        detail: data.detail,
        tables: data.tables,
        limit: 20,
      });
      setPreview(result);
    } catch (error) {
      setPreviewError(error instanceof Error ? error.message : "Preview failed.");
    } finally {
      setLoadingPreview(false);
    }
  }

  return (
    <div className="nodrag nopan pointer-events-auto absolute left-[calc(100%+10px)] top-0 z-50 hidden w-[520px] max-w-[calc(100vw-3rem)] rounded-md border border-border bg-popover p-3 text-left shadow-2xl group-hover:block">
      <div className="mb-2 flex items-center gap-2">
        <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
          Step details
        </p>
        {canRequestPreview && (
          <button
            type="button"
            className="ml-auto inline-flex h-7 items-center gap-1.5 rounded border border-border bg-background px-2 text-[11px] font-medium text-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-60"
            onClick={handlePreview}
            onMouseDown={(event) => event.stopPropagation()}
            disabled={loadingPreview}
            title="Show sample rows for this flow step"
          >
            {loadingPreview ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Search className="h-3.5 w-3.5" />
            )}
            Preview data
          </button>
        )}
      </div>
      {data.tables.length > 0 && (
        <p className="mb-2 text-[11px] text-foreground">
          <span className="text-muted-foreground">Tables: </span>
          {data.tables.join(", ")}
        </p>
      )}
      {data.detail && (
        <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-black/40 p-2 font-mono text-[10px] leading-snug text-muted-foreground">
          {data.detail}
        </pre>
      )}
      {previewError && (
        <p className="mt-3 rounded-md border border-red-900/60 bg-red-950/40 px-2 py-1.5 text-[11px] text-red-200">
          {previewError}
        </p>
      )}
      {preview && <PreviewResult preview={preview} />}
    </div>
  );
}

function NodeContent({
  data,
  style,
}: {
  data: SpNodeData;
  style: TypeStyle;
}) {
  const Icon = style.icon;

  return (
    <div className="flex items-start gap-2 px-3 py-2">
      <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", style.iconColor)} />
      <div className="min-w-0 flex-1">
        <p className="text-xs font-semibold leading-snug text-foreground">
          {data.label}
        </p>
        {data.tables.length > 0 && (
          <p className="mt-0.5 truncate text-[10px] text-muted-foreground">
            Tables: {data.tables.join(", ")}
          </p>
        )}
        {data.detail && (
          <p className="mt-1 text-[10px] text-muted-foreground/80">
            Hover for SQL / preview
          </p>
        )}
      </div>
    </div>
  );
}

function SpFlowNodeInner({ data }: NodeProps<SpNodeData>) {
  const style = TYPE_STYLES[data.nodeType] ?? FALLBACK;
  const Icon = style.icon;

  if (style.shape === "diamond") {
    return (
      <div className="group relative flex h-[210px] items-center justify-center" style={{ width: SP_NODE_WIDTH }}>
        <Handle type="target" position={Position.Top} className="!h-2.5 !w-2.5 !bg-amber-300" />
        <div
          className={cn(
            "flex h-40 w-40 rotate-45 items-center justify-center border shadow-xl",
            style.border,
            style.bg
          )}
        >
          <div className="-rotate-45 px-3 text-center">
            <Icon className={cn("mx-auto mb-1 h-4 w-4", style.iconColor)} />
            <p className="text-[11px] font-semibold leading-snug text-foreground">
              {data.label}
            </p>
            {data.detail && (
              <p className="mt-1 line-clamp-2 text-[9px] text-muted-foreground">
                {data.detail}
              </p>
            )}
          </div>
        </div>
        <DetailHover data={data} />
        <Handle type="source" position={Position.Bottom} className="!h-2.5 !w-2.5 !bg-amber-300" />
      </div>
    );
  }

  return (
    <div
      className={cn(
        "group relative border shadow-lg transition-colors",
        style.border,
        style.bg,
        style.shape === "pill" && "rounded-full",
        style.shape === "soft" && "rounded-2xl",
        style.shape === "card" && "rounded-lg",
        style.shape === "dashed" && "rounded-lg border-dashed"
      )}
      style={{ width: SP_NODE_WIDTH }}
    >
      <Handle type="target" position={Position.Top} className="!h-2.5 !w-2.5 !bg-muted-foreground" />
      <NodeContent data={data} style={style} />
      <DetailHover data={data} />
      <Handle type="source" position={Position.Bottom} className="!h-2.5 !w-2.5 !bg-muted-foreground" />
    </div>
  );
}

export default React.memo(SpFlowNodeInner);
