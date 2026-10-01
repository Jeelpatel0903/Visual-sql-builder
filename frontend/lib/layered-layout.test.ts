import { describe, expect, it } from "vitest";
import { layoutGraph } from "./layered-layout";

const nodes = [
  { id: "orders", width: 300, height: 180 },
  { id: "customers", width: 260, height: 140 },
  { id: "lines", width: 280, height: 220 },
];
const edges = [
  { source: "orders", target: "customers" },
  { source: "orders", target: "lines" },
];

describe("layoutGraph", () => {
  it("is deterministic and separates connected nodes", () => {
    const options = { direction: "RIGHT" as const, layerGap: 100, nodeGap: 40, componentGap: 80 };
    const first = layoutGraph(nodes, edges, options);
    const second = layoutGraph([...nodes].reverse(), [...edges].reverse(), options);
    expect(second).toEqual(first);
    expect(first.customers.x).toBeGreaterThanOrEqual(first.orders.x + 300 + 100);
    expect(Math.abs(first.customers.y - first.lines.y)).toBeGreaterThanOrEqual(140 + 40);
  });

  it("handles cycles and disconnected nodes without overlap", () => {
    const result = layoutGraph(
      [...nodes, { id: "audit", width: 240, height: 100 }],
      [...edges, { source: "customers", target: "orders" }],
      { direction: "DOWN", layerGap: 80, nodeGap: 30, componentGap: 90 }
    );
    expect(Object.keys(result).sort()).toEqual(["audit", "customers", "lines", "orders"]);
    expect(Math.min(result.orders.x, result.customers.x, result.lines.x)).toBeGreaterThanOrEqual(result.audit.x + 240 + 90);
  });
});
