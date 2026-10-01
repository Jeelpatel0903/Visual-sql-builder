import { describe, expect, it } from "vitest";
import type { CanvasNode, SchemaResponse, TableInfo } from "./types";
import { suggestJoins } from "./sql-insights";

const nodes: CanvasNode[] = [
  { id: "orders", type: "table", schema: "dbo", table: "Orders", alias: "o" },
  { id: "customers", type: "table", schema: "dbo", table: "Customers", alias: "c" },
];

function table(name: string, columns: TableInfo["columns"]): TableInfo {
  return { schema: "dbo", name, type: "table", columns };
}

function schema(nullable: boolean): SchemaResponse {
  return {
    database: "Sales",
    tables: [],
    procedures: [],
    foreign_keys: [],
    relationships: [{
      id: "dbo.Orders.FK_Orders_Customers",
      name: "FK_Orders_Customers",
      from_schema: "dbo",
      from_table: "Orders",
      to_schema: "dbo",
      to_table: "Customers",
      column_mappings: [{ ordinal: 1, from_column: "CustomerId", to_column: "Id" }],
      source_nullable: nullable,
      source_unique: false,
      target_unique: true,
      trusted: true,
      cardinality: "many_to_one",
      evidence: "database_foreign_key",
    }],
  };
}

describe("join recommendations", () => {
  it("recommends LEFT for a nullable child foreign key", () => {
    const suggestion = suggestJoins(schema(true), nodes, {}, [])[0];
    expect(suggestion).toMatchObject({
      confidence: "verified",
      join_type: "LEFT",
      source_node: "orders",
      source_column: "CustomerId",
      target_column: "Id",
    });
  });

  it("recommends INNER for a required trusted child foreign key", () => {
    expect(suggestJoins(schema(false), nodes, {}, [])[0].join_type).toBe("INNER");
  });

  it("keeps the parent when the parent is the canvas anchor", () => {
    const suggestion = suggestJoins(schema(false), [nodes[1], nodes[0]], {}, [])[0];
    expect(suggestion).toMatchObject({
      source_node: "customers",
      target_node: "orders",
      join_type: "LEFT",
    });
  });

  it("keeps every mapping in a composite database relationship", () => {
    const value = schema(true);
    value.relationships![0].column_mappings.push({
      ordinal: 2, from_column: "TenantId", to_column: "TenantId",
    });
    const suggestion = suggestJoins(value, nodes, {}, [])[0];
    expect(suggestion.predicates).toHaveLength(2);
    expect(suggestion.condition).toContain("TenantId");
  });

  it("never suggests unrelated generic Id columns", () => {
    const metadata = {
      orders: table("Orders", [{ name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true }]),
      customers: table("Customers", [{ name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true }]),
    };
    expect(suggestJoins({ database: "x", tables: [], foreign_keys: [], procedures: [] }, nodes, metadata, [])).toEqual([]);
  });

  it("uses a strong typed CustomerId to Customers.Id heuristic when no FK exists", () => {
    const metadata = {
      orders: table("Orders", [{ name: "CustomerId", data_type: "int", is_nullable: false, is_primary_key: false, is_identity: false }]),
      customers: table("Customers", [{ name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true }]),
    };
    const suggestion = suggestJoins({ database: "x", tables: [], foreign_keys: [], procedures: [] }, nodes, metadata, [])[0];
    expect(suggestion).toMatchObject({ confidence: "strong", can_apply: true, join_type: "INNER" });
  });
});
