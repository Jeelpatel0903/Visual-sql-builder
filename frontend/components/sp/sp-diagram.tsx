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
import { Download, FileText } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { DiagramObjectKind, SpFlowResponse } from "@/lib/types";
import SpFlowNode, { SP_NODE_WIDTH, type SpNodeData } from "./sp-flow-node";

const nodeTypes = { spNode: SpFlowNode };

const V_SPACING = 175;
const BRANCH_X_OFFSET = 340;

interface SpDiagramProps {
  flow: SpFlowResponse;
  sessionId: string | null;
  objectName: string | null;
  objectKind: DiagramObjectKind;
}

/**
 * Simple top-down layout: nodes flow vertically in parse order.
 * Nodes that are targets of a "No" branch get a horizontal offset so the
 * alternate path reads as a side branch.
 */
function layoutNodes({
  flow,
  sessionId,
  objectName,
  objectKind,
}: SpDiagramProps): Node<SpNodeData>[] {
  const noTargets = new Set(
    flow.edges.filter((e) => e.label === "No").map((e) => e.target)
  );

  return flow.nodes.map((n, i) => ({
    id: n.id,
    type: "spNode",
    position: {
      x: noTargets.has(n.id) ? BRANCH_X_OFFSET : 0,
      y: i * V_SPACING,
    },
    data: {
      nodeType: n.type,
      label: n.label,
      detail: n.detail,
      tables: n.tables,
      sessionId,
      objectName,
      objectKind,
    },
    style: { width: SP_NODE_WIDTH },
  }));
}

function buildEdges(flow: SpFlowResponse): Edge[] {
  return flow.edges.map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    label: e.label ?? undefined,
    type: "smoothstep",
    animated: e.label === "Yes" || e.label === "No",
    labelStyle: { fill: "#e2e8f0", fontSize: 11, fontWeight: 600 },
    labelBgStyle: { fill: "#1e293b", fillOpacity: 0.9 },
    labelBgPadding: [4, 2] as [number, number],
    style: {
      stroke: e.label === "No" ? "#f87171" : e.label === "Yes" ? "#4ade80" : "#64748b",
      strokeWidth: 1.5,
    },
    markerEnd: {
      type: MarkerType.ArrowClosed,
      color: e.label === "No" ? "#f87171" : e.label === "Yes" ? "#4ade80" : "#64748b",
    },
  }));
}

function escapeXml(value: string) {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function downloadBlob(name: string, type: string, content: BlobPart) {
  try {
    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    URL.revokeObjectURL(url);
  } catch {
    // Export is optional; a blocked download must not break the diagram.
  }
}

function exportFlowPng(flow: SpFlowResponse) {
  const width = 920;
  const height = Math.max(360, flow.nodes.length * 120 + 80);
  const rows = flow.nodes
    .map((node, index) => {
      const y = 40 + index * 120;
      return `
        <rect x="270" y="${y}" width="380" height="68" rx="8" fill="#0f172a" stroke="#22c55e" stroke-width="1.5"/>
        <text x="290" y="${y + 26}" fill="#e2e8f0" font-family="Arial" font-size="14" font-weight="700">${escapeXml(node.label)}</text>
        <text x="290" y="${y + 48}" fill="#94a3b8" font-family="Arial" font-size="11">${escapeXml(node.type)}</text>
        ${
          index < flow.nodes.length - 1
            ? `<line x1="460" y1="${y + 68}" x2="460" y2="${y + 115}" stroke="#64748b" stroke-width="2" marker-end="url(#arrow)"/>`
            : ""
        }`;
    })
    .join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">
    <defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto"><path d="M0,0 L0,6 L6,3 z" fill="#64748b"/></marker></defs>
    <rect width="100%" height="100%" fill="#020617"/>
    <text x="24" y="28" fill="#e2e8f0" font-family="Arial" font-size="18" font-weight="700">${escapeXml(flow.name)}</text>
    ${rows}
  </svg>`;
  const image = new Image();
  const url = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  image.onload = () => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(image, 0, 0);
    canvas.toBlob((blob) => {
      if (blob) downloadBlob(`${flow.name.replace(/[^\w.-]+/g, "_")}-flow.png`, "image/png", blob);
    });
  };
  image.src = url;
}

function printFlowReport(flow: SpFlowResponse) {
  const win = window.open("", "_blank", "width=980,height=720");
  if (!win) return;
  const rows = flow.nodes
    .map(
      (node, index) =>
        `<tr><td>${index + 1}</td><td>${escapeXml(node.type)}</td><td>${escapeXml(node.label)}</td><td>${escapeXml(node.detail)}</td><td>${escapeXml(node.tables.join(", "))}</td></tr>`
    )
    .join("");
  win.document.write(`<!doctype html><html><head><title>${escapeXml(flow.name)} report</title>
    <style>body{font-family:Arial,sans-serif;margin:24px;color:#111827}table{width:100%;border-collapse:collapse;font-size:12px}th,td{border:1px solid #d1d5db;padding:6px;text-align:left;vertical-align:top}th{background:#f3f4f6}h1{font-size:20px}</style>
    </head><body><h1>${escapeXml(flow.name)}</h1><p>${flow.nodes.length} step(s), ${flow.params.length} parameter(s)</p>
    <table><thead><tr><th>#</th><th>Type</th><th>Step</th><th>Detail</th><th>Tables</th></tr></thead><tbody>${rows}</tbody></table>
    <script>window.print();</script></body></html>`);
  win.document.close();
}

export default function SpDiagram({
  flow,
  sessionId,
  objectName,
  objectKind,
}: SpDiagramProps) {
  const nodes = React.useMemo(
    () => layoutNodes({ flow, sessionId, objectName, objectKind }),
    [flow, sessionId, objectName, objectKind]
  );
  const edges = React.useMemo(() => buildEdges(flow), [flow]);

  return (
    <div className="relative h-full w-full">
      <div className="absolute right-3 top-3 z-10 flex items-center gap-2">
        <Button
          size="sm"
          variant="outline"
          className="h-7 gap-1.5 text-xs"
          onClick={() => exportFlowPng(flow)}
        >
          <Download className="h-3.5 w-3.5" />
          PNG
        </Button>
        <Button
          size="sm"
          variant="outline"
          className="h-7 gap-1.5 text-xs"
          onClick={() => printFlowReport(flow)}
        >
          <FileText className="h-3.5 w-3.5" />
          PDF
        </Button>
      </div>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.15, maxZoom: 1 }}
        minZoom={0.1}
        proOptions={{ hideAttribution: true }}
        nodesConnectable={false}
        nodesDraggable={false}
        deleteKeyCode={null}
        key={`${objectKind}:${objectName ?? flow.name}`}
      >
        <Background gap={18} size={1} className="!bg-background" />
        <Controls className="!border-border !bg-card [&>button]:!border-border [&>button]:!bg-card [&>button]:!fill-foreground" />
      </ReactFlow>
    </div>
  );
}
