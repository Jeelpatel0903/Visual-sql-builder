/// <reference lib="webworker" />
import { layoutGraph } from "@/lib/layered-layout";

interface LayoutRequest {
  requestId: string;
  nodes: Array<{ id: string; height: number }>;
  edges: Array<{ id: string; source: string; target: string }>;
}

const scope = self as unknown as DedicatedWorkerGlobalScope;

scope.onmessage = async (event: MessageEvent<LayoutRequest>) => {
  const { requestId, nodes, edges } = event.data;
  try {
    const positions = layoutGraph(
      nodes.map((node) => ({ id: node.id, width: 300, height: node.height })),
      edges,
      { direction: "RIGHT", layerGap: 300, nodeGap: 140, componentGap: 180, padding: 60 }
    );
    scope.postMessage({
      requestId,
      positions,
    });
  } catch (error) {
    scope.postMessage({
      requestId,
      error: error instanceof Error ? error.message : "Query auto-layout failed.",
    });
  }
};

export {};
