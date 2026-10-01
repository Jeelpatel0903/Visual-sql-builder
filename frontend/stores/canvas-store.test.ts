import { beforeEach, describe, expect, it } from "vitest";
import type { QueryDocumentResponse, TableInfo } from "@/lib/types";
import { useCanvasStore } from "./canvas-store";

const span = { start_line: 1, start_column: 1, end_line: 1, end_column: 2, start_offset: 0, length: 1 };

const response: QueryDocumentResponse = {
  analyzer_version: "test",
  success: true,
  source_hash: "a".repeat(64),
  diagnostics: [],
  document: {
    source_hash: "a".repeat(64),
    statement_type: "SelectStatement",
    read_only: true,
    lossless: true,
    supports_visual_projection_edits: true,
    parameters: [],
    nodes: [{ id: "n1", type: "table", schema: "dbo", table: "Orders", alias: "o", is_joined: false, nolock_eligible: true, has_nolock: false, table_hints: [], span }],
    projections: [],
    joins: [],
    clauses: [],
  },
};

const table = (schema: string, name: string): TableInfo => ({
  schema,
  name,
  type: "table",
  columns: [],
});

describe("canvas V2 document state", () => {
  beforeEach(() => useCanvasStore.getState().clearCanvas());

  it("tracks SQL drafts separately from the last applied source", () => {
    const store = useCanvasStore.getState();
    store.setSql("SELECT 1;");
    store.setDraftSql("SELECT 2;");

    expect(useCanvasStore.getState()).toMatchObject({
      sql: "SELECT 1;",
      draftSql: "SELECT 2;",
      sqlDirty: true,
    });
  });

  it("stages an AI candidate as an unapplied stale draft", () => {
    useCanvasStore.getState().setSql("SELECT 1;");
    useCanvasStore.getState().setResults({
      success: true,
      message: "ok",
      columns: ["value"],
      rows: [[1]],
      row_count: 1,
      truncated: false,
      elapsed_ms: 1,
    });

    useCanvasStore.getState().stageExternalSqlDraft("SELECT 2;");

    expect(useCanvasStore.getState()).toMatchObject({
      sql: "SELECT 1;",
      draftSql: "SELECT 2;",
      sqlDirty: true,
      resultsStale: true,
      validation: null,
    });
  });

  it("queues a minimal add-projection edit instead of rewriting imported SQL", () => {
    const store = useCanvasStore.getState();
    store.loadQueryDocument(
      "SELECT o.Id FROM dbo.Orders o;",
      response,
      { nodes: [{ id: "n1", type: "table", schema: "dbo", table: "Orders", alias: "o" }], joins: [], columns: [], filters: [], group_by: [], order_by: [], distinct: false, top: null },
      { n1: { schema: "dbo", name: "Orders", type: "table", columns: [{ name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true }] } },
      { n1: { x: 80, y: 80 } }
    );

    useCanvasStore.getState().toggleColumn("n1", "Id");

    expect(useCanvasStore.getState().pendingDocumentEdit).toMatchObject({
      type: "add_projection",
      nodeId: "n1",
      column: "Id",
    });
    expect(useCanvasStore.getState().sql).toBe("SELECT o.Id FROM dbo.Orders o;");
  });

  it("clears the active saved-query identity when the workspace is reset", () => {
    useCanvasStore.getState().setActiveSavedQuery({ id: "saved-1", name: "Orders", revision: 3 });

    useCanvasStore.getState().clearCanvas();

    expect(useCanvasStore.getState().activeSavedQuery).toBeNull();
  });

  it("selects all missing columns atomically for a visual query", () => {
    useCanvasStore.getState().loadCanvas(
      {
        nodes: [{ id: "n1", type: "table", schema: "dbo", table: "Orders", alias: "o" }],
        joins: [],
        columns: [{ node_id: "n1", column: "Id" }],
        filters: [], group_by: [], order_by: [], distinct: false, top: null,
      },
      { n1: { schema: "dbo", name: "Orders", type: "table", columns: [] } }
    );

    useCanvasStore.getState().selectAllColumns("n1", ["Id", "OrderDate", "Total", "Total"]);

    expect(useCanvasStore.getState().columns.map((item) => item.column)).toEqual([
      "Id", "OrderDate", "Total",
    ]);
  });

  it("queues one batch edit when selecting all imported columns", () => {
    useCanvasStore.getState().loadQueryDocument(
      "SELECT o.Id FROM dbo.Orders o;",
      response,
      { nodes: [{ id: "n1", type: "table", schema: "dbo", table: "Orders", alias: "o" }], joins: [], columns: [], filters: [], group_by: [], order_by: [], distinct: false, top: null },
      { n1: { schema: "dbo", name: "Orders", type: "table", columns: [] } },
      { n1: { x: 80, y: 80 } }
    );

    useCanvasStore.getState().selectAllColumns("n1", ["Id", "OrderDate", "Total"]);

    expect(useCanvasStore.getState().pendingDocumentEdit).toMatchObject({
      type: "add_projections",
      nodeId: "n1",
      columns: ["Id", "OrderDate", "Total"],
    });
  });

  it("deselects every visual table column in one atomic state update", () => {
    useCanvasStore.getState().loadCanvas({
      nodes: [{ id: "n1", type: "table", schema: "dbo", table: "Orders", alias: "o" }],
      joins: [],
      columns: [
        { node_id: "n1", column: "Id" },
        { node_id: "n1", column: "OrderDate" },
        { node_id: "n1", column: "Calculated", source_locked: true },
      ],
      filters: [], group_by: [], order_by: [], distinct: false, top: null,
    });

    useCanvasStore.getState().deselectAllColumns("n1", ["Id", "OrderDate", "Calculated"]);

    expect(useCanvasStore.getState().columns).toEqual([
      expect.objectContaining({ column: "Calculated", source_locked: true }),
    ]);
  });

  it("queues one imported removal for direct and wildcard projections", () => {
    const imported = structuredClone(response);
    imported.document!.projections = [
      { id: "projection-star", ordinal: 1, expression: "o.*", output_name: "*", alias: null, is_wildcard: true, source_node_id: "n1", source_column: "*", span },
      { id: "projection-id", ordinal: 2, expression: "o.Id", output_name: "Id", alias: null, is_wildcard: false, source_node_id: "n1", source_column: "Id", span },
      { id: "projection-computed", ordinal: 3, expression: "UPPER(o.Name)", output_name: "Name", alias: null, is_wildcard: false, source_node_id: "n1", source_column: "Name", span },
    ];
    useCanvasStore.getState().loadQueryDocument(
      "SELECT o.*, o.Id, UPPER(o.Name) FROM dbo.Orders o;",
      imported,
      {
        nodes: [{ id: "n1", type: "table", schema: "dbo", table: "Orders", alias: "o" }],
        joins: [],
        columns: [
          { node_id: "n1", column: "Id", projection_id: "projection-id", source_locked: false },
          { node_id: "n1", column: "Name", projection_id: "projection-computed", source_locked: true },
        ],
        filters: [], group_by: [], order_by: [], distinct: false, top: null,
      },
      { n1: { schema: "dbo", name: "Orders", type: "table", columns: [] } },
      { n1: { x: 80, y: 80 } }
    );

    useCanvasStore.getState().deselectAllColumns("n1", ["Id", "Name"]);

    expect(useCanvasStore.getState().pendingDocumentEdit).toMatchObject({
      type: "remove_projections",
      projectionIds: ["projection-id", "projection-star"],
    });
  });

  it("adds a canonical de-duplicated table selection atomically without changing existing work", () => {
    useCanvasStore.getState().loadCanvas(
      {
        nodes: [
          { id: "n1", type: "table", schema: "dbo", table: "Orders", alias: "o" },
          { id: "n2", type: "table", schema: "dbo", table: "Customers", alias: "c" },
        ],
        joins: [{
          id: "j1",
          source_node: "n1",
          source_column: "CustomerId",
          target_node: "n2",
          target_column: "Id",
          join_type: "INNER",
          predicates: [{ source_column: "CustomerId", target_column: "Id", operator: "=" }],
        }],
        columns: [{ node_id: "n1", column: "Id" }],
        filters: [],
        group_by: [],
        order_by: [],
        distinct: false,
        top: null,
      },
      {},
      { n1: { x: 120, y: 80 }, n2: { x: 480, y: 80 } }
    );
    useCanvasStore.getState().setSql("SELECT o.Id FROM dbo.Orders o");

    const before = useCanvasStore.getState();
    const result = before.addTableNodes([
      table("DBO", "orders"),
      table("sales", "Invoices"),
      table("sales", "Invoices"),
      table("dbo", "Products"),
    ]);
    const after = useCanvasStore.getState();

    expect(result.skipped).toEqual(["DBO.orders", "sales.Invoices"]);
    expect(result.added).toHaveLength(2);
    expect(after.nodes.slice(0, 2)).toEqual(before.nodes);
    expect(after.positions.n1).toEqual({ x: 120, y: 80 });
    expect(after.positions.n2).toEqual({ x: 480, y: 80 });
    expect(after.joins).toEqual(before.joins);
    expect(after.sql).toBe("SELECT o.Id FROM dbo.Orders o");
    expect(result.added.map((id) => after.positions[id].x).every((x) => x > 480)).toBe(true);
  });

  it("places only new bulk nodes on distinct deterministic grid coordinates", () => {
    const selection = [
      table("dbo", "Alpha"),
      table("dbo", "Beta"),
      table("dbo", "Gamma"),
      table("dbo", "Delta"),
    ];

    const first = useCanvasStore.getState().addTableNodes(selection);
    const firstPositions = first.added.map((id) => useCanvasStore.getState().positions[id]);

    expect(new Set(firstPositions.map(({ x, y }) => `${x}:${y}`)).size).toBe(4);
    expect(firstPositions).toEqual([
      { x: 80, y: 80 },
      { x: 440, y: 80 },
      { x: 80, y: 560 },
      { x: 440, y: 560 },
    ]);
  });
});
