import { beforeEach, describe, expect, it } from "vitest";
import { useSchemaExplorerStore } from "./schema-explorer-store";
import type { ExplorerGraph } from "@/lib/types";

const baseGraph: ExplorerGraph = {
  root_id: "one",
  snapshot_id: "snapshot",
  depth: 1,
  partial: false,
  warnings: [],
  cache: { fresh: true, stale: false, item_count: 2 },
  permissions: { metadata_read: true, profiling: false, sample_values: false, performance: false, export: true, annotate: true, share: true },
  nodes: [
    { id: "one", kind: "table", database: "db", schema: "dbo", name: "One", qualified_name: "db.dbo.One", columns: [], column_count: 0, warning_count: 0, depth: 0 },
  ],
  edges: [],
};

describe("Schema Explorer store", () => {
  beforeEach(() => useSchemaExplorerStore.getState().reset());

  it("defaults search and graphs to table/column relationship scope", () => {
    expect(useSchemaExplorerStore.getState().kinds).toEqual(["table", "view", "column"]);
    expect(useSchemaExplorerStore.getState().includeDependencies).toBe(false);
  });

  it("merges progressive graph expansions without duplicating nodes or edges", () => {
    useSchemaExplorerStore.getState().setGraph(baseGraph);
    useSchemaExplorerStore.getState().mergeGraph({
      ...baseGraph,
      root_id: "two",
      partial: true,
      warnings: ["limited"],
      nodes: [
        baseGraph.nodes[0],
        { id: "two", kind: "table", database: "db", schema: "dbo", name: "Two", qualified_name: "db.dbo.Two", columns: [], column_count: 0, warning_count: 0, depth: 1 },
      ],
      edges: [
        { id: "edge", kind: "relationship", source: "two", target: "one", label: "FK", column_mappings: [], cardinality: "many-to-one", depth: 1, derived: false, evidence: "catalog" },
      ],
    });
    const graph = useSchemaExplorerStore.getState().graph;
    expect(graph?.nodes.map((node) => node.id)).toEqual(["one", "two"]);
    expect(graph?.edges).toHaveLength(1);
    expect(graph?.partial).toBe(true);
    expect(graph?.warnings).toEqual(["limited"]);
  });

  it("limits comparison selection and resets all Explorer state", () => {
    for (let index = 0; index < 25; index++) useSchemaExplorerStore.getState().toggleSelectedId(String(index));
    expect(useSchemaExplorerStore.getState().selectedIds).toHaveLength(20);
    useSchemaExplorerStore.getState().setQuery("CustomerId");
    useSchemaExplorerStore.getState().reset();
    expect(useSchemaExplorerStore.getState().query).toBe("");
    expect(useSchemaExplorerStore.getState().selectedIds).toEqual([]);
  });

  it("deduplicates identical search identities before React renders them", () => {
    const item = {
      id: "constraint-id", kind: "constraint", name: "FK_Order_Customer",
      qualified_name: "db.dbo.FK_Order_Customer", database: "db", schema: "dbo",
      score: 1, highlights: [], flags: [],
    };
    useSchemaExplorerStore.getState().setResults([item, item], 2);
    expect(useSchemaExplorerStore.getState().results).toEqual([item]);
  });
});
