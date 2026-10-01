/// <reference lib="webworker" />
import { layoutGraph } from "@/lib/layered-layout";

interface LayoutMessage {
  nodes: Array<{ id: string; width: number; height: number }>;
  edges: Array<{ id: string; source: string; target: string }>;
  direction: "RIGHT" | "DOWN";
}

const scope = self as unknown as DedicatedWorkerGlobalScope;

scope.onmessage = async (event: MessageEvent<LayoutMessage>) => {
  const { nodes, edges, direction } = event.data;
  try {
    const positions = layoutGraph(nodes, edges, {
      direction,
      layerGap: 220,
      nodeGap: 110,
      componentGap: 160,
    });
    scope.postMessage({
      positions,
    });
  } catch (error) {
    scope.postMessage({ error: error instanceof Error ? error.message : "Auto-layout failed" });
  }
};

export {};
