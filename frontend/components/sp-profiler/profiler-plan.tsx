"use client";

import * as React from "react";
import ReactFlow, {
  Background,
  Controls,
  MarkerType,
  type Edge,
  type Node,
} from "reactflow";
import "reactflow/dist/style.css";
import { AlertTriangle, GitBranch } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { PlanOperator, ProfilerPlan } from "@/lib/types";

function metric(value: number | null | undefined) {
  if (value == null) return "—";
  if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}m`;
  if (Math.abs(value) >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function planGraph(operators: PlanOperator[]): { nodes: Node[]; edges: Edge[] } {
  const byId = new Map(operators.map((operator) => [operator.id, operator]));
  const depthMemo = new Map<string, number>();
  function depth(operator: PlanOperator): number {
    const known = depthMemo.get(operator.id);
    if (known != null) return known;
    const parent = operator.parent_id ? byId.get(operator.parent_id) : undefined;
    const value = parent ? Math.min(12, depth(parent) + 1) : 0;
    depthMemo.set(operator.id, value);
    return value;
  }
  const lanes = new Map<number, number>();
  const nodes = operators.map((operator) => {
    const column = depth(operator);
    const row = lanes.get(column) ?? 0;
    lanes.set(column, row + 1);
    const skew = operator.actual_rows != null
      && operator.estimated_rows != null
      && operator.estimated_rows > 0
      ? operator.actual_rows / operator.estimated_rows
      : null;
    return {
      id: operator.id,
      position: { x: column * 255, y: row * 148 },
      data: {
        label: (
          <div className="w-48 text-left">
            <div className="flex items-center justify-between gap-2">
              <strong className="truncate text-xs">{operator.physical_op}</strong>
              <span className="text-[9px] text-muted-foreground">#{operator.node_id}</span>
            </div>
            <p className="truncate text-[10px] text-muted-foreground">
              {operator.object_name || operator.logical_op}
            </p>
            <div className="mt-2 grid grid-cols-2 gap-x-2 text-[9px]">
              <span>Actual rows</span><span className="text-right">{metric(operator.actual_rows)}</span>
              <span>Estimated</span><span className="text-right">{metric(operator.estimated_rows)}</span>
              <span>Executions</span><span className="text-right">{metric(operator.actual_executions)}</span>
              <span>Elapsed</span><span className="text-right">{operator.elapsed_ms == null ? "—" : `${metric(operator.elapsed_ms)} ms`}</span>
            </div>
            {skew != null && (skew >= 10 || skew <= 0.1) && (
              <p className="mt-1 text-[9px] font-medium text-amber-500">
                Cardinality skew {metric(skew)}×
              </p>
            )}
            {operator.warning && (
              <p className="mt-1 truncate text-[9px] text-red-500" title={operator.warning}>
                {operator.warning}
              </p>
            )}
          </div>
        ),
      },
      style: {
        width: 218,
        borderRadius: 8,
        border: operator.warning
          ? "1px solid rgba(245,158,11,.8)"
          : "1px solid rgba(127,127,127,.35)",
        background: "hsl(var(--card))",
        color: "hsl(var(--foreground))",
        padding: 10,
      },
    };
  });
  const edges = operators
    .filter((operator) => operator.parent_id && byId.has(operator.parent_id))
    .map((operator) => ({
      id: `${operator.parent_id}-${operator.id}`,
      source: operator.parent_id as string,
      target: operator.id,
      markerEnd: { type: MarkerType.ArrowClosed },
      label: operator.actual_rows == null ? undefined : `${metric(operator.actual_rows)} rows`,
      labelStyle: { fontSize: 9 },
      style: { stroke: "rgba(14,165,233,.75)" },
    }));
  return { nodes, edges };
}

export default function ProfilerPlanTree({
  plan,
}: {
  plan: ProfilerPlan | null;
}) {
  const graph = React.useMemo(
    () => planGraph(plan?.operators ?? []),
    [plan?.operators]
  );
  return (
    <section aria-label="Execution plan" className="overflow-hidden rounded-lg border bg-card">
      <div className="flex items-center gap-2 border-b px-3 py-2">
        <GitBranch className="h-4 w-4 text-primary" />
        <div>
          <h3 className="text-sm font-semibold">Execution plan</h3>
          <p className="text-[11px] text-muted-foreground">
            Actual and estimated row flow from session-scoped STATISTICS XML.
          </p>
        </div>
        {plan?.estimated && <Badge variant="outline" className="ml-auto">Estimated</Badge>}
      </div>
      {!plan ? (
        <div className="flex h-[420px] items-center justify-center px-6 text-center text-sm text-muted-foreground">
          Select an operation with plan evidence, or use Plan capture when SHOWPLAN is available.
        </div>
      ) : plan.oversized ? (
        <div className="flex h-[420px] flex-col items-center justify-center gap-2 px-6 text-center text-sm text-muted-foreground">
          <AlertTriangle className="h-6 w-6 text-amber-500" />
          This plan exceeded the configured size limit. Its metadata is retained, but the tree is unavailable.
        </div>
      ) : graph.nodes.length === 0 ? (
        <div className="flex h-[420px] items-center justify-center text-sm text-muted-foreground">
          This plan did not contain readable relational operators.
        </div>
      ) : (
        <div className="h-[520px]">
          <ReactFlow
            nodes={graph.nodes}
            edges={graph.edges}
            fitView
            fitViewOptions={{ padding: 0.2 }}
            minZoom={0.1}
            maxZoom={2}
            nodesDraggable={false}
            nodesConnectable={false}
            elementsSelectable
          >
            <Background gap={20} size={1} />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      )}
    </section>
  );
}
