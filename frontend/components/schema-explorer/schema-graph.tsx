"use client";

import * as React from "react";
import ReactFlow, {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  Panel,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow,
  type Edge,
  type Node,
  type Viewport,
} from "reactflow";
import "reactflow/dist/style.css";
import { Download, Eye, Fullscreen, LayoutDashboard, List, Maximize2, Search, ZoomIn } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ExplorerNode, type ExplorerNodeData } from "./explorer-node";
import type { ExplorerGraph, ExplorerGraphEdge, ExplorerGraphNode } from "@/lib/types";
import { cn } from "@/lib/utils";

const nodeTypes = { explorerTable: ExplorerNode };

export interface SchemaGraphHandle {
  fit: () => void;
  autoLayout: () => void;
  getLayoutState: () => Record<string, unknown>;
  applyLayoutState: (state: Record<string, unknown>) => void;
  exportGraph: (format: "png" | "svg" | "pdf") => Promise<void>;
}

interface SchemaGraphProps {
  graph: ExplorerGraph | null;
  activeObjectId?: string | null;
  activeColumnId?: string | null;
  activeEdgeId?: string | null;
  loading: boolean;
  onSelectObject: (id: string) => void;
  onSelectColumn: (id: string) => void;
  onSelectEdge: (edge: ExplorerGraphEdge) => void;
  onExpand: (id: string) => void;
}

function initialPosition(graph: ExplorerGraph, model: ExplorerGraphNode, index: number) {
  if (model.id === graph.root_id) return { x: 0, y: 0 };
  const related = graph.nodes.filter((node) => node.id !== graph.root_id);
  const relatedIndex = Math.max(0, related.findIndex((node) => node.id === model.id));
  if (graph.depth <= 1) {
    const perRing = 12;
    const ring = Math.floor(relatedIndex / perRing);
    const ringItems = Math.min(perRing, related.length - ring * perRing);
    const positionInRing = relatedIndex % perRing;
    const radius = 620 + ring * 440;
    const angle = -Math.PI / 2 + (positionInRing * Math.PI * 2) / Math.max(1, ringItems);
    return { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius };
  }
  return { x: model.depth * 480, y: index * 230 };
}

function edgeStyle(edge: ExplorerGraphEdge, showLabel: boolean): Edge {
  const dependency = edge.kind === "dependency";
  const derived = edge.derived;
  const color = dependency ? "hsl(var(--explorer-dependency))" : derived ? "hsl(var(--explorer-derived))" : "hsl(var(--explorer-fk))";
  return {
    id: edge.id,
    source: edge.source,
    target: edge.target,
    label: showLabel ? (edge.cardinality === "dependency" ? edge.label : edge.cardinality) : undefined,
    data: edge,
    animated: derived,
    markerEnd: { type: MarkerType.ArrowClosed, color },
    style: {
      stroke: color,
      strokeWidth: dependency ? 1.2 : 1.8,
      strokeDasharray: dependency || derived ? "5 4" : undefined,
    },
    labelStyle: { fill: "currentColor", fontSize: 9 },
    labelBgStyle: { fill: "hsl(var(--card))", fillOpacity: 0.9 },
    labelBgPadding: [4, 2],
    labelBgBorderRadius: 3,
  };
}

function download(blob: Blob, filename: string) {
  try {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    anchor.click();
    URL.revokeObjectURL(url);
  } catch {
    // A blocked download must not break graph navigation.
  }
}

const SchemaGraphInner = React.forwardRef<SchemaGraphHandle, SchemaGraphProps>(function SchemaGraphInner(
  { graph, activeObjectId, activeColumnId, activeEdgeId, loading, onSelectObject, onSelectColumn, onSelectEdge, onExpand },
  ref
) {
  const containerRef = React.useRef<HTMLDivElement>(null);
  const flowRef = React.useRef<HTMLDivElement>(null);
  const workerRef = React.useRef<Worker | null>(null);
  const positionScopeRef = React.useRef("");
  const [graphQuery, setGraphQuery] = React.useState("");
  const deferredGraphQuery = React.useDeferredValue(graphQuery);
  const [listView, setListView] = React.useState(false);
  const [hideUnrelated, setHideUnrelated] = React.useState(false);
  const [layoutError, setLayoutError] = React.useState("");
  const { fitView, getViewport, setCenter, setViewport } = useReactFlow();
  const [nodes, setNodes, onNodesChange] = useNodesState<ExplorerNodeData>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);

  const connectedToActive = React.useMemo(() => {
    if (!activeObjectId || !graph) return new Set<string>();
    const values = new Set([activeObjectId]);
    graph.edges.forEach((edge) => {
      if (edge.source === activeObjectId) values.add(edge.target);
      if (edge.target === activeObjectId) values.add(edge.source);
    });
    return values;
  }, [activeObjectId, graph]);

  React.useEffect(() => {
    if (!graph) {
      setNodes([]);
      setEdges([]);
      return;
    }
    setNodes((current) => {
      const positionScope = `${graph.snapshot_id}:${graph.root_id}`;
      const preservePositions = positionScopeRef.current === positionScope;
      positionScopeRef.current = positionScope;
      const positions = preservePositions ? new Map(current.map((node) => [node.id, node.position])) : new Map();
      return graph.nodes.map((model, index): Node<ExplorerNodeData> => ({
        id: model.id,
        type: "explorerTable",
        position: positions.get(model.id) ?? initialPosition(graph, model, index),
        data: {
          model,
          active: model.id === activeObjectId,
          activeColumnId: model.id === graph.root_id ? activeColumnId : null,
          highlighted: Boolean(
            deferredGraphQuery
            && model.qualified_name.toLowerCase().includes(deferredGraphQuery.toLowerCase())
          ),
          dimmed: hideUnrelated && connectedToActive.size > 0 && !connectedToActive.has(model.id),
          onSelect: onSelectObject,
          onExpand,
          onColumn: onSelectColumn,
        },
      }));
    });
    setEdges(graph.edges.map((edge) => ({
      ...edgeStyle(edge, graph.nodes.length <= 8 || edge.id === activeEdgeId),
      selected: edge.id === activeEdgeId,
    })));
  }, [graph, activeObjectId, activeColumnId, activeEdgeId, deferredGraphQuery, hideUnrelated, connectedToActive, onExpand, onSelectColumn, onSelectObject, setEdges, setNodes]);

  React.useEffect(() => {
    if (!graph) return;
    const root = graph.nodes.find((node) => node.id === graph.root_id);
    const position = root ? initialPosition(graph, root, 0) : { x: 0, y: 0 };
    const timer = window.setTimeout(() => void setCenter(position.x + 135, position.y + 130, { zoom: 0.78, duration: 350 }), 60);
    return () => window.clearTimeout(timer);
  }, [graph, setCenter]);

  const autoLayout = React.useCallback(() => {
    if (!graph || graph.nodes.length === 0) return;
    setLayoutError("");
    if (graph.depth <= 1) {
      setNodes((current) => current.map((node, index) => ({
        ...node,
        position: initialPosition(graph, node.data.model, index),
      })));
      window.setTimeout(() => void setCenter(135, 130, { zoom: 0.78, duration: 350 }), 40);
      return;
    }
    workerRef.current?.terminate();
    const worker = new Worker(new URL("./layout-worker.ts", import.meta.url));
    workerRef.current = worker;
    worker.onmessage = (event: MessageEvent<{ positions?: Record<string, { x: number; y: number }>; error?: string }>) => {
      if (event.data.error) {
        setLayoutError(event.data.error);
        worker.terminate();
        return;
      }
      setNodes((current) => current.map((node) => ({ ...node, position: event.data.positions?.[node.id] ?? node.position })));
      const rootPosition = event.data.positions?.[graph.root_id];
      requestAnimationFrame(() => rootPosition
        ? void setCenter(rootPosition.x + 135, rootPosition.y + 130, { zoom: 0.72, duration: 450 })
        : fitView({ padding: 0.2, duration: 450, maxZoom: 0.9 }));
      worker.terminate();
    };
    worker.postMessage({
      nodes: graph.nodes.map((node) => ({
        id: node.id,
        width: node.kind === "cluster" ? 220 : node.kind === "unresolved" ? 240 : 270,
        height: node.kind === "cluster" ? 64 : node.kind === "unresolved" ? 72 : 84 + Math.min(node.columns.length, node.id === graph.root_id ? 10 : 4) * 24,
      })),
      edges: graph.edges.map((edge) => ({ id: edge.id, source: edge.source, target: edge.target })),
      direction: "RIGHT",
    });
  }, [fitView, graph, setCenter, setNodes]);

  React.useEffect(() => () => workerRef.current?.terminate(), []);

  const exportGraph = React.useCallback(async (format: "png" | "svg" | "pdf") => {
    if (!flowRef.current || !graph) return;
    const { toBlob, toPng, toSvg } = await import("html-to-image");
    const filter = (node: HTMLElement) => !node.classList?.contains("react-flow__controls") && !node.classList?.contains("react-flow__minimap");
    const filename = `schema-graph-${graph.snapshot_id.slice(0, 8)}`;
    if (format === "svg") {
      const value = await toSvg(flowRef.current, { filter, backgroundColor: "hsl(var(--background))" });
      download(await (await fetch(value)).blob(), `${filename}.svg`);
      return;
    }
    if (format === "png") {
      const blob = await toBlob(flowRef.current, { filter, backgroundColor: "hsl(var(--background))", pixelRatio: 2 });
      if (blob) download(blob, `${filename}.png`);
      return;
    }
    const rootStyle = getComputedStyle(document.documentElement);
    const background = `hsl(${rootStyle.getPropertyValue("--background").trim()})`;
    const image = await toPng(flowRef.current, { filter, backgroundColor: background, pixelRatio: 1.5 });
    const { jsPDF } = await import("jspdf");
    const pdf = new jsPDF({ orientation: "landscape", unit: "pt", format: "a4" });
    const width = pdf.internal.pageSize.getWidth() - 32;
    const height = pdf.internal.pageSize.getHeight() - 32;
    pdf.addImage(image, "PNG", 16, 16, width, height, undefined, "FAST");
    pdf.save(`${filename}.pdf`);
  }, [graph]);

  React.useImperativeHandle(ref, () => ({
    fit: () => fitView({ padding: 0.15, duration: 300 }),
    autoLayout,
    getLayoutState: () => ({
      positions: Object.fromEntries(nodes.map((node) => [node.id, node.position])),
      viewport: getViewport(),
      graph_snapshot_id: graph?.snapshot_id,
      root_id: graph?.root_id,
    }),
    applyLayoutState: (state) => {
      const positions = state.positions as Record<string, { x: number; y: number }> | undefined;
      if (positions) setNodes((current) => current.map((node) => ({ ...node, position: positions[node.id] ?? node.position })));
      const viewport = state.viewport as Viewport | undefined;
      if (viewport) void setViewport(viewport, { duration: 250 });
    },
    exportGraph,
  }), [autoLayout, exportGraph, fitView, getViewport, graph, nodes, setNodes, setViewport]);

  if (listView) {
    return (
      <div ref={containerRef} className="flex h-full flex-col overflow-hidden bg-background">
        <div className="flex items-center gap-2 border-b p-2">
          <Button size="sm" variant="outline" onClick={() => setListView(false)}><Eye className="mr-1 h-3.5 w-3.5" />Graph view</Button>
          <span className="text-xs text-muted-foreground">Accessible relationship list</span>
        </div>
        <div className="min-h-0 flex-1 overflow-auto p-3">
          <table className="w-full text-left text-xs">
            <thead><tr><th className="p-2">Object</th><th className="p-2">Kind</th><th className="p-2">Columns</th><th className="p-2">Depth</th></tr></thead>
            <tbody>{graph?.nodes.map((node) => (
              <tr key={node.id} tabIndex={0} onClick={() => node.kind === "cluster" ? onExpand(node.id) : node.kind !== "unresolved" && onSelectObject(node.id)} onKeyDown={(event) => event.key === "Enter" && (node.kind === "cluster" ? onExpand(node.id) : node.kind !== "unresolved" && onSelectObject(node.id))} className={cn("border-t", node.kind !== "unresolved" && "cursor-pointer")}>
                <td className="p-2 font-medium">{node.qualified_name}</td><td className="p-2">{node.kind}</td><td className="p-2">{node.column_count}</td><td className="p-2">{node.depth}</td>
              </tr>
            ))}</tbody>
          </table>
          <h3 className="mt-5 text-sm font-semibold">Relationships</h3>
          <ul className="mt-2 space-y-1 text-xs">{graph?.edges.map((edge) => <li key={edge.id}>{edge.source} → {edge.target}: {edge.label}</li>)}</ul>
        </div>
      </div>
    );
  }

  return (
    <div ref={containerRef} className="relative h-full min-h-0 bg-background" onKeyDown={(event) => {
      if (event.key.toLowerCase() === "f" && !(event.target instanceof HTMLInputElement)) fitView({ padding: 0.15 });
    }}>
      {loading && !graph && <div className="absolute inset-0 z-20 flex items-center justify-center gap-2 bg-background/80 text-sm text-muted-foreground backdrop-blur-sm"><span className="h-4 w-4 animate-spin rounded-full border-2 border-primary border-r-transparent" />Loading relationship graph...</div>}
      {loading && graph && <div className="pointer-events-none absolute right-3 top-3 z-30 flex items-center gap-1.5 rounded-md border bg-card/95 px-2 py-1 text-[10px] text-card-foreground shadow-sm"><span className="h-3 w-3 animate-spin rounded-full border-2 border-primary border-r-transparent" />Updating graph</div>}
      {!graph && !loading && <div className="flex h-full items-center justify-center p-6 text-center text-sm text-muted-foreground">Search for a table or column, then select it to open the relationship graph.</div>}
      <div ref={flowRef} className="schema-explorer-flow h-full">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onNodeClick={(_, node) => node.data.model.kind === "cluster" ? onExpand(node.id) : node.data.model.kind !== "unresolved" && onSelectObject(node.id)}
          onEdgeClick={(_, edge) => onSelectEdge(edge.data as ExplorerGraphEdge)}
          onlyRenderVisibleElements
          minZoom={0.12}
          maxZoom={2}
          nodesDraggable
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={18} size={1} className="!bg-background" />
          <Controls showInteractive={false} className="!border-border !bg-card [&>button]:!border-border [&>button]:!bg-card [&>button]:!fill-foreground" />
          <MiniMap pannable zoomable nodeColor={(node) => node.id === activeObjectId ? "hsl(var(--primary))" : "hsl(var(--explorer-minimap-node))"} maskColor="hsl(var(--background) / 0.65)" className="!border !border-border !bg-card" />
          <Panel position="top-left" className="flex max-w-[calc(100%-100px)] flex-wrap items-center gap-1 rounded-md border bg-card/95 p-1 shadow">
            <div className="relative w-44">
              <Search className="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input value={graphQuery} onChange={(event) => setGraphQuery(event.target.value)} placeholder="Search loaded graph" className="h-7 pl-7 text-xs" />
            </div>
            <Button size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={() => fitView({ padding: 0.15 })}><Maximize2 className="mr-1 h-3.5 w-3.5" />Fit</Button>
            <Button size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={autoLayout}><LayoutDashboard className="mr-1 h-3.5 w-3.5" />Auto-layout</Button>
            <Button size="sm" variant={hideUnrelated ? "secondary" : "ghost"} className="h-7 px-2 text-xs" onClick={() => setHideUnrelated((value) => !value)}><ZoomIn className="mr-1 h-3.5 w-3.5" />Focus</Button>
            <Button size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={() => setListView(true)}><List className="mr-1 h-3.5 w-3.5" />List</Button>
            <Button size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={() => containerRef.current?.requestFullscreen()}><Fullscreen className="h-3.5 w-3.5" /></Button>
            <div className="group relative">
              <Button size="sm" variant="ghost" className="h-7 px-2 text-xs"><Download className="mr-1 h-3.5 w-3.5" />Graph</Button>
              <div className="invisible absolute left-0 top-full z-30 mt-1 flex rounded border bg-popover p-1 opacity-0 shadow group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100">
                {(["png", "svg", "pdf"] as const).map((format) => <button type="button" key={format} onClick={() => void exportGraph(format)} className="rounded px-2 py-1 text-xs uppercase hover:bg-accent">{format}</button>)}
              </div>
            </div>
          </Panel>
          <Panel position="bottom-left" className="rounded border bg-card/90 px-2 py-1 text-[10px] text-muted-foreground">
            <span style={{ color: "hsl(var(--explorer-fk))" }}>━ Foreign key</span> · <span style={{ color: "hsl(var(--explorer-derived))" }}>┅ derived path</span> · table relationships only
          </Panel>
        </ReactFlow>
      </div>
      {layoutError && <div className="absolute bottom-2 left-1/2 z-30 -translate-x-1/2 rounded border border-destructive/40 bg-card px-3 py-1 text-xs text-destructive shadow">{layoutError}</div>}
      {graph?.partial && <div className="absolute bottom-2 right-2 z-20 rounded border border-amber-500/50 bg-card/95 px-2 py-1 text-[10px] text-amber-800 shadow dark:text-amber-200">Readable overview: use the “more related tables” node to continue</div>}
    </div>
  );
});

const SchemaGraphWithRef = React.forwardRef<SchemaGraphHandle, SchemaGraphProps>(function SchemaGraph(props, ref) {
  return <ReactFlowProvider><SchemaGraphInner ref={ref} {...props} /></ReactFlowProvider>;
});

export const SchemaGraph = React.memo(SchemaGraphWithRef);
