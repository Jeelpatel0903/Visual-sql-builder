import { describe, expect, it } from "vitest";
import { documentToCanvas } from "./query-document";
import type { QueryDocumentV2, SchemaResponse } from "./types";

const span = {
  start_line: 1,
  start_column: 1,
  end_line: 1,
  end_column: 2,
  start_offset: 0,
  length: 1,
};

function document(): QueryDocumentV2 {
  return {
    source_hash: "a".repeat(64),
    statement_type: "SelectStatement",
    read_only: true,
    lossless: true,
    supports_visual_projection_edits: true,
    parameters: [],
    nodes: [
      { id: "n1_o", type: "table", schema: "sales", table: "Orders", alias: "o", is_joined: false, nolock_eligible: true, has_nolock: false, table_hints: [], span },
      { id: "n2_c", type: "table", schema: "sales", table: "Customers", alias: "c", is_joined: true, nolock_eligible: true, has_nolock: true, table_hints: ["NoLock"], span },
    ],
    projections: [
      { id: "projection-1", ordinal: 1, expression: "o.Id", output_name: "Id", is_wildcard: false, source_node_id: "n1_o", source_column: "Id", span },
      { id: "projection-2", ordinal: 2, expression: "UPPER(c.Name)", output_name: "Customer", alias: "Customer", is_wildcard: false, source_node_id: "n2_c", source_column: "Name", span },
    ],
    joins: [
      { id: "join-1", join_type: "LEFT", source_node: "n1_o", target_node: "n2_c", condition: "c.Id = o.CustomerId", source_column: "CustomerId", target_column: "Id", target_has_nolock: true, span },
    ],
    clauses: [],
  };
}

describe("documentToCanvas", () => {
  it("projects live metadata, direct columns, complex expressions and joins", () => {
    const schema: SchemaResponse = {
      database: "Sales",
      foreign_keys: [],
      procedures: [],
      tables: [{
        schema: "sales",
        name: "Orders",
        type: "table",
        columns: [{ name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true }],
      }],
    };

    const converted = documentToCanvas(document(), schema);

    expect(converted.canvas.nodes).toHaveLength(2);
    expect(converted.canvas.joins[0]).toMatchObject({ join_type: "LEFT", source_column: "CustomerId", target_column: "Id" });
    expect(converted.canvas.columns[0].source_locked).toBe(false);
    expect(converted.canvas.columns[1]).toMatchObject({ expression: "UPPER(c.Name)", source_locked: true });
    expect(converted.tableMeta.n1_o.columns[0].data_type).toBe("int");
    expect(converted.tableMeta.n2_c.columns.map((column) => column.name)).toEqual(["Name", "Id"]);
  });

  it("preserves every verified predicate in a composite join", () => {
    const source = document();
    source.joins[0].predicates = [
      { source_column: "CustomerId", target_column: "Id", operator: "=" },
      { source_column: "TenantId", target_column: "TenantId", operator: "=" },
    ];

    const converted = documentToCanvas(source, null);

    expect(converted.canvas.joins[0].predicates).toEqual(source.joins[0].predicates);
    expect(converted.canvas.joins[0]).toMatchObject({ source_column: "CustomerId", target_column: "Id" });
  });

  it("uses explicit node handles only when a complex predicate has no safe column mapping", () => {
    const source = document();
    source.joins[0].condition = "COALESCE(c.Id, 0) = o.CustomerId";
    source.joins[0].predicates = [];

    const converted = documentToCanvas(source, null);

    expect(converted.canvas.joins[0]).toMatchObject({
      source_column: "__node__",
      target_column: "__node__",
      source_locked: true,
      predicates: [{ source_column: "__node__", target_column: "__node__", operator: "=" }],
    });
  });
});
