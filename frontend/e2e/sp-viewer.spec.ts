import { expect, test } from "@playwright/test";

const schema = {
  database: "SalesDb",
  tables: [
    {
      schema: "dbo",
      name: "Orders",
      type: "table",
      columns: [
        { name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true },
        { name: "CustomerId", data_type: "int", is_nullable: false, is_primary_key: false, is_identity: false },
      ],
    },
  ],
  foreign_keys: [],
  procedures: [{ schema: "dbo", name: "usp_Report", created: null, modified: "2026-07-15T12:00:00" }],
};

const analysis = {
  analyzer_version: "sp-viewer-v2.0+scriptdom-e2e",
  analyzed_at: "2026-07-15T12:00:00Z",
  elapsed_ms: 28,
  status: "verified",
  safety: "Static analysis only; the selected procedure was not executed.",
  object: {
    database: "SalesDb", schema: "dbo", name: "usp_Report", kind: "procedure", object_id: 42,
    modified_at: "2026-07-15T12:00:00", definition_hash: "9c24f6c46a025d8f4718422805bff66d2f7a80d3bc85def6d223aebb8af4a4cb",
    source_mode: "live", server_major_version: 16,
  },
  coverage: {
    result_sets: 1, output_columns: 2, joins: 1,
    verified_result_sets: 1, resolved_result_sets: 0, unresolved_result_sets: 0,
    verified_columns: 2, resolved_columns: 0, unresolved_columns: 0,
    verified_joins: 0, resolved_joins: 1, unresolved_joins: 0,
  },
  cache: { hit: false, key: "e2e", ttl_seconds: 300 },
  diagnostics: [],
  result_sets: [{
    id: "result-1", ordinal: 1, title: "Result Set 1", path: "Always",
    statement: "SELECT o.Id AS OrderId, o.CustomerId FROM dbo.Orders o",
    evidence: "database_verified", diagnostics: [], filters: [], group_by: [], having: [], order_by: [],
    table_refs: [{ id: "orders", database: "SalesDb", schema: "dbo", table: "Orders", alias: "o", kind: "table", evidence: "database_verified" }],
    joins: [{ id: "join", scope_id: "scope", join_type: "INNER JOIN", left_source: "dbo.Orders", right_source: "dbo.Customers", right_alias: "c", condition: "c.Id = o.CustomerId", predicate_columns: [], evidence: "statically_resolved" }],
    output_columns: [
      { id: "id", ordinal: 1, output_name: "OrderId", data_type: "int", is_nullable: false, expression: "o.Id", kind: "direct", evidence: "database_verified", source_columns: [{ database: "SalesDb", schema: "dbo", table: "Orders", alias: "o", column: "Id", raw: "o.Id", evidence: "database_verified" }], source_tables: ["Orders"], formula_summary: "Direct column from Orders", unresolved_tokens: [] },
      { id: "customer", ordinal: 2, output_name: "CustomerId", data_type: "int", is_nullable: false, expression: "o.CustomerId", kind: "direct", evidence: "database_verified", source_columns: [{ database: "SalesDb", schema: "dbo", table: "Orders", alias: "o", column: "CustomerId", raw: "o.CustomerId", evidence: "database_verified" }], source_tables: ["Orders"], formula_summary: "Direct column from Orders", unresolved_tokens: [] },
    ],
  }],
};

test("connects, opens SP Viewer, and searches verified output columns", async ({ page }) => {
  await page.route("http://localhost:8000/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    let body: unknown = {};
    if (url.pathname === "/api/connections") body = [];
    else if (url.pathname === "/api/connect") body = { success: true, message: "Connected", session_id: "e2e-session", server: "mock-sql", database: "SalesDb" };
    else if (url.pathname === "/api/schema") body = schema;
    else if (url.pathname.startsWith("/api/sp/")) body = { schema: "dbo", name: "usp_Report", definition: "CREATE PROCEDURE dbo.usp_Report AS SELECT 1" };
    else if (url.pathname === "/api/sp-viewer/analyze") body = analysis;
    else body = { detail: `Unhandled E2E API: ${url.pathname}` };
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  });

  await page.goto("/");
  await page.getByLabel("Server", { exact: true }).fill("mock-sql");
  await page.getByLabel("Username", { exact: true }).fill("reader");
  await page.getByLabel("Password", { exact: true }).fill("secret");
  await page.getByLabel("Database", { exact: true }).fill("SalesDb");
  await page.getByRole("button", { name: "Connect", exact: true }).click();

  await page.getByRole("tab", { name: "SP Viewer", exact: true }).click();
  await page.getByRole("button", { name: /dbo\.usp_Report/ }).click();
  await expect(page.getByText("Static analysis only; the selected procedure was not executed.")).toBeVisible();

  const search = page.getByRole("textbox", { name: "Search output columns" });
  await search.fill("customerid");
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect(page.getByText("CustomerId", { exact: true })).toBeVisible();
  await expect(page.getByText("OrderId", { exact: true })).toHaveCount(0);
});
