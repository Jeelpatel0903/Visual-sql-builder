"use client";

import * as React from "react";
import ReactFlow, {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlowProvider,
  type Edge,
  type Node,
  type NodeProps,
} from "reactflow";
import "reactflow/dist/style.css";
import { AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, GripVertical, Plus, Trash2 } from "lucide-react";
import {
  BLOCK_BY_KIND,
  SP_BUILDER_DRAG_MIME,
  type SpBlock,
  type SpBlockKind,
} from "@/components/sp-builder/blocks/block-types";
import type { SpValidationIssue } from "@/components/sp-builder/validation/sp-validator";
import { cn } from "@/lib/utils";
import { useSpBuilderStore } from "@/stores/sp-builder-store";

interface SpNodeData {
  block: SpBlock;
  index: number;
  selected: boolean;
  issues: SpValidationIssue[];
  onSelect: (id: string) => void;
  onInsertAfter: (id: string) => void;
  onMove: (id: string, direction: -1 | 1) => void;
  onRemove: (id: string) => void;
}

const nodeTypes = { spBlock: SpBlockNode };
const NODE_WIDTH = 360;

function issueTone(issues: SpValidationIssue[]) {
  if (issues.some((issue) => issue.severity === "error")) {
    return "border-red-300 bg-red-50";
  }
  if (issues.length > 0) return "border-amber-300 bg-amber-50";
  return "border-border bg-card";
}

function blockSummary(block: SpBlock) {
  const prop = (key: string) => String(block.props[key] ?? "").trim();
  switch (block.kind) {
    case "select":
      return `${prop("columns") || "*"} FROM ${prop("from") || "source"}`;
    case "join":
      return `${prop("joinType") || "INNER"} JOIN ${prop("tableName") || "table"} ON ${prop("on") || "condition"}`;
    case "where":
      return prop("condition") || "WHERE condition";
    case "insert":
      return `INSERT INTO ${prop("target") || "target"}`;
    case "update":
      return `UPDATE ${prop("target") || "target"}`;
    case "delete":
      return `DELETE FROM ${prop("target") || "target"}`;
    case "exec_sp":
      return `EXEC ${prop("procedureName") || "procedure"}`;
    case "input_param":
    case "output_param":
    case "local_var":
      return `${prop("name") || "@value"} ${prop("dataType") || ""}`;
    case "real_table":
      return `${prop("tableName") || "dbo.TableName"} ${prop("alias") || ""}`;
    case "temp_table":
      return prop("name") || "#Temp";
    default:
      return BLOCK_BY_KIND[block.kind].description;
  }
}

function SpBlockNode({ data }: NodeProps<SpNodeData>) {
  const definition = BLOCK_BY_KIND[data.block.kind];
  const Icon = definition.icon;
  const hasError = data.issues.some((issue) => issue.severity === "error");
  const hasWarning = data.issues.length > 0 && !hasError;
  const summary = blockSummary(data.block);

  function selectWithKeyboard(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    data.onSelect(data.block.id);
  }

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => data.onSelect(data.block.id)}
      onKeyDown={selectWithKeyboard}
      className={cn(
        "group relative block rounded-lg border p-0 text-left shadow-lg outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
        issueTone(data.issues),
        data.selected && "ring-2 ring-primary"
      )}
      style={{ width: NODE_WIDTH }}
    >
      <Handle type="target" position={Position.Top} className="!h-2.5 !w-2.5 !bg-muted-foreground" />
      <div className="flex items-start gap-2 px-3 py-2.5">
        <GripVertical className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground opacity-60" />
        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-muted text-[10px] font-semibold text-muted-foreground">
          {data.index + 1}
        </span>
        <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", definition.accent)} />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-start gap-2">
            <p className="min-w-0 flex-1 truncate text-xs font-semibold text-foreground">
              {data.block.label}
            </p>
            <div className="flex shrink-0 items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
              <NodeActionButton title="Move up" onClick={() => data.onMove(data.block.id, -1)}>
                <ArrowUp className="h-3.5 w-3.5" />
              </NodeActionButton>
              <NodeActionButton title="Move down" onClick={() => data.onMove(data.block.id, 1)}>
                <ArrowDown className="h-3.5 w-3.5" />
              </NodeActionButton>
              <NodeActionButton title="Insert SELECT after" onClick={() => data.onInsertAfter(data.block.id)}>
                <Plus className="h-3.5 w-3.5" />
              </NodeActionButton>
              <NodeActionButton
                title="Delete block"
                onClick={() => data.onRemove(data.block.id)}
                className="text-red-500 hover:bg-red-100"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </NodeActionButton>
            </div>
          </div>
          <p className="truncate text-[10px] text-muted-foreground">
            {definition.category} / {definition.title}
          </p>
          <p className="mt-1 truncate rounded bg-background/70 px-1.5 py-1 font-mono text-[10px] text-muted-foreground">
            {summary}
          </p>
          {data.issues[0] && (
            <p className={cn("mt-1 flex items-center gap-1 text-[10px]", hasError ? "text-red-600" : "text-amber-600")}>
              <AlertTriangle className="h-3 w-3 shrink-0" />
              {data.issues[0].title}
            </p>
          )}
          {!data.issues[0] && (
            <p className="mt-1 flex items-center gap-1 text-[10px] text-emerald-600">
              <CheckCircle2 className="h-3 w-3 shrink-0" />
              Valid block
            </p>
          )}
        </div>
      </div>
      {hasWarning && <div className="absolute right-2 top-2 h-2 w-2 rounded-full bg-amber-400" />}
      {hasError && <div className="absolute right-2 top-2 h-2 w-2 rounded-full bg-red-400" />}
      <Handle type="source" position={Position.Bottom} className="!h-2.5 !w-2.5 !bg-muted-foreground" />
    </div>
  );
}

function NodeActionButton({
  children,
  className,
  onClick,
  title,
}: {
  children: React.ReactNode;
  className?: string;
  onClick: () => void;
  title: string;
}) {
  return (
    <button
      type="button"
      title={title}
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
      className={cn(
        "flex h-6 w-6 items-center justify-center rounded border border-border bg-background text-muted-foreground shadow-sm hover:bg-accent hover:text-foreground",
        className
      )}
    >
      {children}
    </button>
  );
}

function flattenBlocks(blocks: SpBlock[], depth = 0): Array<{ block: SpBlock; depth: number }> {
  return blocks.flatMap((block) => [
    { block, depth },
    ...flattenBlocks(block.children ?? [], depth + 1),
    ...flattenBlocks(block.elseChildren ?? [], depth + 1),
  ]);
}

function CanvasInner({ issues }: { issues: SpValidationIssue[] }) {
  const procedure = useSpBuilderStore((state) => state.procedure);
  const selectedBlockId = useSpBuilderStore((state) => state.selectedBlockId);
  const selectBlock = useSpBuilderStore((state) => state.selectBlock);
  const addBlock = useSpBuilderStore((state) => state.addBlock);
  const insertBlock = useSpBuilderStore((state) => state.insertBlock);
  const moveBlock = useSpBuilderStore((state) => state.moveBlock);
  const removeBlock = useSpBuilderStore((state) => state.removeBlock);

  const visibleBlocks = React.useMemo(() => flattenBlocks(procedure.blocks), [procedure.blocks]);
  const issueMap = React.useMemo(() => {
    const map = new Map<string, SpValidationIssue[]>();
    for (const issue of issues) {
      map.set(issue.blockId, [...(map.get(issue.blockId) ?? []), issue]);
    }
    return map;
  }, [issues]);

  const nodes = React.useMemo<Node<SpNodeData>[]>(
    () =>
      visibleBlocks.map(({ block, depth }, index) => ({
        id: block.id,
        type: "spBlock",
        position: { x: depth * 120, y: index * 135 },
        data: {
          block,
          index,
          selected: selectedBlockId === block.id,
          issues: issueMap.get(block.id) ?? [],
          onSelect: selectBlock,
          onInsertAfter: (id) => insertBlock("select", id, "after"),
          onMove: moveBlock,
          onRemove: removeBlock,
        },
      })),
    [visibleBlocks, selectedBlockId, issueMap, selectBlock, insertBlock, moveBlock, removeBlock]
  );

  const edges = React.useMemo<Edge[]>(
    () =>
      visibleBlocks.slice(0, -1).map((item, index) => ({
        id: `e-${item.block.id}-${visibleBlocks[index + 1].block.id}`,
        source: item.block.id,
        target: visibleBlocks[index + 1].block.id,
        type: "smoothstep",
        style: { stroke: "#64748b", strokeWidth: 1.5 },
        markerEnd: { type: MarkerType.ArrowClosed, color: "#64748b" },
      })),
    [visibleBlocks]
  );

  function handleDrop(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault();
    const kind = event.dataTransfer.getData(SP_BUILDER_DRAG_MIME) as SpBlockKind;
    if (!kind) return;
    if (selectedBlockId) insertBlock(kind, selectedBlockId, "after");
    else addBlock(kind);
  }

  return (
    <div className="relative h-full w-full" onDrop={handleDrop} onDragOver={(event) => event.preventDefault()}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.18, maxZoom: 1 }}
        minZoom={0.15}
        proOptions={{ hideAttribution: true }}
        nodesDraggable={false}
        nodesConnectable={false}
        deleteKeyCode={null}
      >
        <Background gap={18} size={1} className="!bg-background" />
        <Controls className="!border-border !bg-card [&>button]:!border-border [&>button]:!bg-card [&>button]:!fill-foreground" />
        <MiniMap pannable zoomable className="!bg-card" />
      </ReactFlow>

      {visibleBlocks.length === 0 && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <p className="rounded-md border border-dashed border-border bg-card/80 px-5 py-3 text-sm text-muted-foreground">
            Drag blocks from the palette to start the procedure.
          </p>
        </div>
      )}
    </div>
  );
}

export default function SpCanvas({ issues }: { issues: SpValidationIssue[] }) {
  return (
    <ReactFlowProvider>
      <CanvasInner issues={issues} />
    </ReactFlowProvider>
  );
}
