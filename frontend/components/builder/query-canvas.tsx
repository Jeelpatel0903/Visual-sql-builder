"use client";

import * as React from "react";
import ReactFlow, {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlowProvider,
  useReactFlow,
  useStoreApi,
  useUpdateNodeInternals,
  type Connection,
  type Edge,
  type EdgeMouseHandler,
  type Node,
  type NodeChange,
} from "reactflow";
import "reactflow/dist/style.css";
import type { JoinType, TableInfo } from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useSchemaStore } from "@/stores/schema-store";
import { TABLE_DRAG_MIME } from "@/components/schema/schema-sidebar";
import {
  edgeSourceHandleId,
  edgeTargetHandleId,
  TableNode,
  type TableNodeData,
} from "@/components/builder/table-node";
import { Button } from "@/components/ui/button";
import { AlertTriangle, ChevronDown, ChevronUp, Lightbulb, ShieldCheck, Sparkles, Trash2, X } from "lucide-react";
import { suggestJoins } from "@/lib/sql-insights";

const QUERY_NODE_TYPES = Object.freeze({ table: TableNode });
const QUERY_EDGE_TYPES = Object.freeze({});
const JOIN_TYPES: JoinType[] = ["INNER", "LEFT", "RIGHT", "FULL"];
const JOIN_COLORS: Record<JoinType, string> = {
  INNER: "#34d399",
  LEFT: "#60a5fa",
  RIGHT: "#f59e0b",
  FULL: "#c084fc",
};

function handleQueryFlowError(code: string, message: string) {
  // React Flow 11 reports error 002 during React 18 Strict Mode's intentional
  // double invocation of memo initializers, even when both registries are stable.
  // The registries below are state-pinned; keep every other warning observable.
  if (code === "002") return;
  // Edge proxy handles are registered dynamically after join metadata reaches
  // each virtualized table node. React Flow can inspect the edge one frame
  // earlier and emit 008; updateNodeInternals then registers the proxy and the
  // edge is anchored normally. Only silence this known custom-handle race.
  if (
    code === "008"
    && (message.includes("__edge_source__") || message.includes("__edge_target__"))
  ) return;
  console.warn(`[React Flow ${code}] ${message}`);
}

function QueryFlowErrorPolicy() {
  const store = useStoreApi();
  if (store.getState().onError !== handleQueryFlowError) {
    store.setState({ onError: handleQueryFlowError });
  }
  return null;
}

function CanvasInner() {
  // Keep this identity stable even across development Fast Refresh boundaries.
  // React Flow invalidates its internal registries and warns when this object changes.
  const [nodeTypes] = React.useState(() => QUERY_NODE_TYPES);
  const [edgeTypes] = React.useState(() => QUERY_EDGE_TYPES);
  const nodes = useCanvasStore((state) => state.nodes);
  const positions = useCanvasStore((state) => state.positions);
  const joins = useCanvasStore((state) => state.joins);
  const pendingJoin = useCanvasStore((state) => state.pendingJoin);
  const tableMeta = useCanvasStore((state) => state.tableMeta);
  const document = useCanvasStore((state) => state.document);
  const addTableNode = useCanvasStore((state) => state.addTableNode);
  const moveNode = useCanvasStore((state) => state.moveNode);
  const removeNode = useCanvasStore((state) => state.removeNode);
  const addJoin = useCanvasStore((state) => state.addJoin);
  const updateJoin = useCanvasStore((state) => state.updateJoin);
  const removeJoin = useCanvasStore((state) => state.removeJoin);
  const setPendingJoin = useCanvasStore((state) => state.setPendingJoin);
  const clearCanvas = useCanvasStore((state) => state.clearCanvas);
  const schema = useSchemaStore((state) => state.schema);
  const { screenToFlowPosition, fitView } = useReactFlow();
  const updateNodeInternals = useUpdateNodeInternals();
  const canvasRef = React.useRef<HTMLDivElement>(null);
  const workerRef = React.useRef<Worker | null>(null);
  const layoutRequestRef = React.useRef<string | null>(null);
  const resizeFrameRef = React.useRef<number | null>(null);
  const [selectedJoin, setSelectedJoin] = React.useState<string | null>(null);
  const [suggestionsOpen, setSuggestionsOpen] = React.useState(true);
  const [dismissedSuggestions, setDismissedSuggestions] = React.useState<Set<string>>(() => new Set());
  const [suggestionJoinTypes, setSuggestionJoinTypes] = React.useState<Record<string, "INNER" | "LEFT">>({});
  const refreshAllNodeInternals = React.useCallback(() => {
    if (resizeFrameRef.current !== null) cancelAnimationFrame(resizeFrameRef.current);
    resizeFrameRef.current = requestAnimationFrame(() => {
      resizeFrameRef.current = null;
      updateNodeInternals(nodes.map((node) => node.id));
    });
  }, [nodes, updateNodeInternals]);

  const runAutoLayout = React.useCallback(() => {
    if (nodes.length < 2 || typeof Worker === "undefined") return;
    workerRef.current?.terminate();
    const requestId = crypto.randomUUID();
    layoutRequestRef.current = requestId;
    const worker = new Worker(new URL("./query-layout-worker.ts", import.meta.url));
    workerRef.current = worker;
    worker.onmessage = (event: MessageEvent<{
      requestId: string;
      positions?: Record<string, { x: number; y: number }>;
    }>) => {
      if (event.data.requestId !== requestId || layoutRequestRef.current !== requestId) return;
      if (event.data.positions) {
        for (const [nodeId, position] of Object.entries(event.data.positions)) moveNode(nodeId, position);
        requestAnimationFrame(() => requestAnimationFrame(() => {
          updateNodeInternals(nodes.map((node) => node.id));
          void fitView({ padding: 0.2, duration: 500, maxZoom: 1 });
        }));
      }
      worker.terminate();
      if (workerRef.current === worker) workerRef.current = null;
    };
    worker.onerror = (event) => {
      event.preventDefault();
      worker.terminate();
      if (workerRef.current === worker) workerRef.current = null;
    };
    worker.postMessage({
      requestId,
      nodes: nodes.map((node) => ({ id: node.id, height: Math.min(430, 105 + (tableMeta[node.id]?.columns.length ?? 0) * 22) })),
      edges: joins.map((join) => ({ id: join.id, source: join.source_node, target: join.target_node })),
    });
  }, [fitView, joins, moveNode, nodes, tableMeta, updateNodeInternals]);

  React.useEffect(() => () => workerRef.current?.terminate(), []);
  React.useEffect(() => {
    const element = canvasRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(refreshAllNodeInternals);
    observer.observe(element);
    return () => {
      observer.disconnect();
      if (resizeFrameRef.current !== null) cancelAnimationFrame(resizeFrameRef.current);
    };
  }, [refreshAllNodeInternals]);

  const rfNodes: Node<TableNodeData>[] = React.useMemo(
    () => nodes.map((node) => ({
      id: node.id,
      type: "table",
      position: positions[node.id] ?? { x: 0, y: 0 },
      data: { nodeId: node.id },
    })),
    [nodes, positions]
  );
  const nodeIds = React.useMemo(() => new Set(nodes.map((node) => node.id)), [nodes]);
  const columnHandles = React.useMemo(() => Object.fromEntries(
    Object.entries(tableMeta).map(([nodeId, table]) => [
      nodeId,
      new Map(table.columns.map((column) => [column.name.toLocaleLowerCase(), column.name])),
    ])
  ), [tableMeta]);
  const rfEdges: Edge<{ joinId: string }>[] = React.useMemo(
    () => joins.flatMap((join) => {
      if (!nodeIds.has(join.source_node) || !nodeIds.has(join.target_node)) return [];
      const predicates = join.predicates?.length
        ? join.predicates
        : [{ source_column: join.source_column, target_column: join.target_column, operator: "=" as const }];
      return predicates.map((predicate, index) => ({
        id: `${join.id}::${index}`,
        data: { joinId: join.id },
        source: join.source_node,
        target: join.target_node,
        sourceHandle: predicate.source_column.startsWith("__")
          ? "__node__"
          : edgeSourceHandleId(
              columnHandles[join.source_node]?.get(predicate.source_column.toLocaleLowerCase())
                ?? predicate.source_column
            ),
        targetHandle: predicate.target_column.startsWith("__")
          ? "__node__"
          : edgeTargetHandleId(
              columnHandles[join.target_node]?.get(predicate.target_column.toLocaleLowerCase())
                ?? predicate.target_column
            ),
        label: index === 0 ? `${join.join_type}${predicate.source_column.startsWith("__") ? " · complex predicate" : ""}` : "AND",
        animated: join.id === selectedJoin,
        style: { stroke: JOIN_COLORS[join.join_type], strokeWidth: 2 },
        type: "smoothstep",
        pathOptions: { borderRadius: 18, offset: 34 + index * 10 },
        markerEnd: { type: MarkerType.ArrowClosed, color: JOIN_COLORS[join.join_type], width: 14, height: 14 },
        labelStyle: { fill: JOIN_COLORS[join.join_type], fontSize: 10, fontWeight: 700 },
        labelBgStyle: { fill: "hsl(var(--card))", fillOpacity: 0.9 },
      }));
    }),
    [columnHandles, joins, nodeIds, selectedJoin]
  );

  const onNodesChange = React.useCallback((changes: NodeChange[]) => {
    for (const change of changes) {
      if (change.type === "position" && change.position) moveNode(change.id, change.position);
      else if (change.type === "remove") removeNode(change.id);
    }
  }, [moveNode, removeNode]);

  const onConnect = React.useCallback((connection: Connection) => {
    if (!connection.source || !connection.target || connection.source === connection.target || !connection.sourceHandle || !connection.targetHandle) return;
    addJoin({
      source_node: connection.source,
      source_column: connection.sourceHandle,
      target_node: connection.target,
      target_column: connection.targetHandle,
      join_type: "INNER",
    });
    setPendingJoin(null);
  }, [addJoin, setPendingJoin]);

  const onEdgeClick: EdgeMouseHandler = React.useCallback((_, edge) => {
    const joinId = (edge.data as { joinId?: string } | undefined)?.joinId ?? edge.id.split("::")[0];
    setSelectedJoin((current) => current === joinId ? null : joinId);
  }, []);

  const onDrop = React.useCallback((event: React.DragEvent) => {
    event.preventDefault();
    const raw = event.dataTransfer.getData(TABLE_DRAG_MIME);
    if (!raw) return;
    try {
      const table = JSON.parse(raw) as TableInfo;
      addTableNode(table, screenToFlowPosition({ x: event.clientX, y: event.clientY }));
    } catch {
      useCanvasStore.getState().setRunError("The dragged table metadata was invalid.");
    }
  }, [addTableNode, screenToFlowPosition]);

  const activeJoin = joins.find((join) => join.id === selectedJoin) ?? null;
  const joinSuggestions = React.useMemo(
    () => document ? [] : suggestJoins(schema, nodes, tableMeta, joins)
      .filter((suggestion) => !dismissedSuggestions.has(suggestion.id))
      .slice(0, 12),
    [dismissedSuggestions, document, joins, nodes, schema, tableMeta]
  );
  const applySuggestion = React.useCallback((suggestion: (typeof joinSuggestions)[number]) => {
    if (!suggestion.can_apply) return;
    addJoin({
      source_node: suggestion.source_node,
      source_column: suggestion.source_column,
      target_node: suggestion.target_node,
      target_column: suggestion.target_column,
      predicates: suggestion.predicates,
      join_type: suggestionJoinTypes[suggestion.id] ?? suggestion.join_type,
    });
    setDismissedSuggestions((current) => new Set(current).add(suggestion.id));
  }, [addJoin, suggestionJoinTypes]);

  return (
    <div ref={canvasRef} className="relative h-full w-full">
      <ReactFlow
        nodes={rfNodes}
        edges={rfEdges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onError={handleQueryFlowError}
        onNodesChange={onNodesChange}
        onConnect={onConnect}
        onMove={refreshAllNodeInternals}
        onEdgeClick={onEdgeClick}
        onPaneClick={() => { setSelectedJoin(null); setPendingJoin(null); }}
        onDrop={onDrop}
        onDragOver={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; }}
        fitView
        proOptions={{ hideAttribution: true }}
        deleteKeyCode={document ? null : ["Delete", "Backspace"]}
      >
        <Background gap={16} size={1} />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable className="!bg-card" />
      </ReactFlow>

      {nodes.length === 0 && <div className="pointer-events-none absolute inset-0 flex items-center justify-center"><p className="rounded-lg border border-dashed border-border px-6 py-4 text-sm text-muted-foreground">Drag tables from the sidebar to start building a query</p></div>}

      {nodes.length > 0 && <div className="absolute right-2 top-2 z-10 flex items-center gap-2">
        {pendingJoin && <div className="flex items-center gap-2 rounded-md border border-primary/40 bg-card px-2.5 py-1.5 text-xs shadow-lg"><span className="text-muted-foreground">Join from</span><span className="font-mono text-primary">{pendingJoin.table}.{pendingJoin.column}</span><button type="button" onClick={() => setPendingJoin(null)} className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground" title="Cancel join"><X className="h-3 w-3" /></button></div>}
        <Button variant="outline" size="sm" onClick={runAutoLayout} disabled={nodes.length < 2} className="h-7 gap-1 text-xs"><Sparkles className="h-3 w-3" /> Auto layout</Button>
        <Button variant="outline" size="sm" onClick={() => { if (window.confirm("Clear the current query, SQL draft, and results?")) clearCanvas(); }} className="h-7 gap-1 text-xs"><Trash2 className="h-3 w-3" /> Clear</Button>
      </div>}

      {document && <div className="absolute bottom-3 right-3 z-10 rounded-md border border-sky-900 bg-card/95 px-2.5 py-1.5 text-[10px] text-sky-200 shadow-lg">Lossless source mode · unchanged SQL text is preserved</div>}

      {joinSuggestions.length > 0 && <aside className="absolute right-2 top-12 z-10 w-[410px] max-w-[calc(100%-1rem)] overflow-hidden rounded-lg border border-amber-500/40 bg-card/95 shadow-2xl backdrop-blur">
        <button type="button" onClick={() => setSuggestionsOpen((current) => !current)} className="flex w-full items-center gap-2 border-b border-border px-3 py-2 text-left text-xs font-semibold text-amber-300" aria-expanded={suggestionsOpen}>
          <Lightbulb className="h-3.5 w-3.5" /> Recommended connections <span className="rounded-full bg-amber-950 px-1.5 py-0.5 text-[9px]">{joinSuggestions.length}</span>{suggestionsOpen ? <ChevronUp className="ml-auto h-3.5 w-3.5" /> : <ChevronDown className="ml-auto h-3.5 w-3.5" />}
        </button>
        {suggestionsOpen && <div className="nowheel nodrag max-h-[min(68vh,620px)] space-y-2 overflow-y-auto p-2.5">
          {joinSuggestions.map((suggestion) => {
            const selectedType = suggestionJoinTypes[suggestion.id] ?? suggestion.join_type;
            const EvidenceIcon = suggestion.confidence === "verified" ? ShieldCheck : AlertTriangle;
            return <article key={suggestion.id} className="rounded-md border border-border bg-background/75 p-2.5">
              <div className="flex items-start gap-2">
                <EvidenceIcon className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${suggestion.confidence === "verified" ? "text-emerald-400" : "text-amber-400"}`} />
                <div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-1.5 text-[10px]"><span className={suggestion.confidence === "verified" ? "text-emerald-300" : suggestion.confidence === "strong" ? "text-sky-300" : "text-amber-300"}>{suggestion.confidence === "verified" ? "Verified database relationship" : suggestion.confidence === "strong" ? "Strong key match" : "Review needed"}</span>{suggestion.predicates.length > 1 && <span className="rounded bg-muted px-1 py-0.5 text-muted-foreground">{suggestion.predicates.length} columns</span>}</div><p className="mt-1 text-[11px] leading-4 text-foreground">{suggestion.explanation}</p></div>
                <button type="button" onClick={() => setDismissedSuggestions((current) => new Set(current).add(suggestion.id))} className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground" title="Dismiss this recommendation"><X className="h-3.5 w-3.5" /></button>
              </div>
              <div className="mt-2 break-words rounded bg-card px-2 py-1.5 font-mono text-[9px] leading-4 text-muted-foreground">{suggestion.condition}</div>
              <div className="mt-2 flex items-center gap-1.5">
                {suggestion.alternatives.map((joinType) => <button type="button" key={joinType} onClick={() => setSuggestionJoinTypes((current) => ({ ...current, [suggestion.id]: joinType }))} className="rounded px-2 py-1 text-[9px] font-bold" style={{ color: JOIN_COLORS[joinType], outline: selectedType === joinType ? `1px solid ${JOIN_COLORS[joinType]}` : "1px solid #334155", background: selectedType === joinType ? `${JOIN_COLORS[joinType]}18` : "transparent" }}>{joinType} JOIN</button>)}
                <button type="button" disabled={!suggestion.can_apply} onClick={() => applySuggestion(suggestion)} className="ml-auto rounded px-2.5 py-1 text-[10px] font-semibold text-background disabled:cursor-not-allowed disabled:opacity-50" style={{ backgroundColor: JOIN_COLORS[selectedType] }}>{suggestion.can_apply ? "Apply" : "Review columns"}</button>
              </div>
            </article>;
          })}
        </div>}
      </aside>}

      {activeJoin && !document && <div className="absolute bottom-3 left-1/2 z-10 flex -translate-x-1/2 items-center gap-2 rounded-lg border border-border bg-card px-3 py-2 shadow-xl">
        <span className="text-xs text-muted-foreground">Join type:</span>
        {JOIN_TYPES.map((joinType) => <button type="button" key={joinType} onClick={() => updateJoin(activeJoin.id, { join_type: joinType })} className="rounded px-2 py-0.5 text-xs font-semibold transition-colors" style={{ color: JOIN_COLORS[joinType], backgroundColor: activeJoin.join_type === joinType ? `${JOIN_COLORS[joinType]}22` : "transparent", outline: activeJoin.join_type === joinType ? `1px solid ${JOIN_COLORS[joinType]}` : "1px solid transparent" }}>{joinType}</button>)}
        <button type="button" onClick={() => { removeJoin(activeJoin.id); setSelectedJoin(null); }} className="ml-1 rounded p-1 text-muted-foreground hover:bg-red-950 hover:text-red-400" title="Delete join"><Trash2 className="h-3.5 w-3.5" /></button>
      </div>}
    </div>
  );
}

export default function QueryCanvas() {
  return <ReactFlowProvider><QueryFlowErrorPolicy /><CanvasInner /></ReactFlowProvider>;
}
