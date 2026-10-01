import { CompletionContext } from "@codemirror/autocomplete";
import { EditorState } from "@codemirror/state";
import { describe, expect, it } from "vitest";
import { createSqlCompletionSource } from "@/lib/sql-completion";
import type { SchemaResponse, SnippetDetail } from "@/lib/types";

const schema: SchemaResponse = {
  database: "Sales",
  foreign_keys: [],
  relationships: [],
  procedures: [],
  tables: [
    {
      schema: "dbo",
      name: "Orders",
      type: "table",
      columns: [
        {
          name: "OrderId",
          data_type: "int",
          is_nullable: false,
          is_primary_key: true,
          is_identity: true,
        },
        {
          name: "Status",
          data_type: "nvarchar(20)",
          is_nullable: false,
          is_primary_key: false,
          is_identity: false,
        },
      ],
    },
  ],
};

async function complete(source: string, generation = 3) {
  const state = EditorState.create({ doc: source });
  const context = new CompletionContext(state, source.length, true);
  return createSqlCompletionSource({
    schema,
    snippets: [],
    catalogState: "current catalog",
    expectedContextGeneration: 3,
    getContextGeneration: () => generation,
  })(context);
}

describe("SQL completion", () => {
  it("uses current alias bindings for qualified columns", async () => {
    const result = await complete(
      "SELECT o. FROM dbo.Orders AS o"
    );
    expect(result?.options.map((item) => item.label)).toContain("OrderId");
    expect(result?.options.find((item) => item.label === "OrderId")?.apply).toBe("[OrderId]");
  });

  it("prefers safely bracketed sources after FROM", async () => {
    const result = await complete("SELECT * FROM ");
    const orders = result?.options.find((item) => item.label === "dbo.Orders");
    expect(orders?.apply).toBe("[dbo].[Orders]");
    expect(orders?.detail).toBe("current catalog");
  });

  it("discards completion when context generation changed", async () => {
    expect(await complete("SELECT ", 4)).toBeNull();
  });

  it("expands encrypted snippet payload as editor text", async () => {
    const snippet: SnippetDetail = {
      id: "snippet-1",
      name: "Status filter",
      description: "Adds a predicate",
      revision: 1,
      created_at: "2026-07-30T00:00:00Z",
      updated_at: "2026-07-30T00:00:00Z",
      payload: {
        payload_version: 1,
        source: "WHERE Status = ${Status}$0",
        placeholders: [
          { name: "Status", order: 1, default: "@Status", choices: [] },
        ],
        selected_text_placeholder: null,
        final_cursor_marker: "$0",
      },
    };
    const source = "SELECT ";
    const state = EditorState.create({ doc: source });
    const result = await createSqlCompletionSource({
      schema,
      snippets: [snippet],
      catalogState: "current catalog",
      expectedContextGeneration: 3,
      getContextGeneration: () => 3,
    })(new CompletionContext(state, source.length, true));
    expect(result?.options.find((item) => item.label === "Status filter")?.apply)
      .toBe("WHERE Status = @Status");
  });
});
