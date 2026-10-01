import { expect, test } from "@playwright/test";
import { featurePreferences } from "./feature-fixtures";

const context = {
  provider: "sqlserver", server: "test-server", database: "Sales", databases: ["Sales"], indexed_databases: ["Sales"], schemas: ["dbo"],
  capabilities: { provider: "sqlserver", engine_version: "16.0", metadata_read: true, view_definition: true, performance_metadata: true, sensitivity_classification: true, profiling: false, sample_values: false, partitions: true, dependencies: true, missing_index_hints: true, usage_statistics: true, cross_database: false, unsupported: [] },
  permissions: { metadata_read: true, profiling: false, sample_values: false, performance: true, export: true, annotate: true, share: true },
  cache: { snapshot_id: "snapshot", created_at: "2026-07-16T10:00:00Z", age_seconds: 1, fresh: true, stale: false, item_count: 10 },
  warnings: [], limits: { graph_nodes: 500, graph_edges: 1500, max_depth: 5 },
};

const detail = {
  id: "orders", native_id: 1, kind: "table", database: "Sales", schema: "dbo", name: "Orders", qualified_name: "Sales.dbo.Orders",
  description: "Customer orders", row_count: 250, data_size_bytes: 8192, index_size_bytes: 4096, partition_count: 1,
  columns: [
    { id: "order-id", object_id: "orders", name: "OrderId", ordinal: 1, data_type: "int", nullable: false, identity: true, computed: false, primary_key: true, foreign_key: false, unique: true, sensitive: false, constraint_names: ["PK_Orders"], index_names: ["PK_Orders"] },
    { id: "customer-id", object_id: "orders", name: "CustomerId", ordinal: 2, data_type: "int", nullable: false, identity: false, computed: false, primary_key: false, foreign_key: true, unique: false, sensitive: false, constraint_names: ["FK_Orders_Customers"], index_names: [] },
  ],
  constraints: [], indexes: [], relationships: [], dependencies: [], triggers: [], warnings: [], raw_metadata: {},
  capabilities: context.capabilities, permissions: context.permissions, snapshot_id: "snapshot",
};

const graph = {
  root_id: "orders", snapshot_id: "snapshot", depth: 1, partial: false, warnings: [], cache: context.cache,
  nodes: [
    { id: "orders", kind: "table", database: "Sales", schema: "dbo", name: "Orders", qualified_name: "Sales.dbo.Orders", columns: detail.columns, column_count: 2, row_count: 250, warning_count: 0, depth: 0 },
    { id: "customers", kind: "table", database: "Sales", schema: "dbo", name: "Customers", qualified_name: "Sales.dbo.Customers", columns: [], column_count: 4, row_count: 50, warning_count: 0, depth: 1 },
  ],
  edges: [{ id: "fk", kind: "relationship", source: "orders", target: "customers", label: "FK_Orders_Customers", column_mappings: [{ source_column: "CustomerId", target_column: "CustomerId" }], cardinality: "many-to-one", depth: 1, derived: false, evidence: "catalog", delete_action: "NO_ACTION", update_action: "NO_ACTION" }],
};

test("searches metadata, renders relationships, and saves a graph layout", async ({ page }) => {
  let layouts: Array<Record<string, unknown>> = [];
  const graphRequests: string[] = [];
  const consoleErrors: string[] = [];
  page.on("console", (message) => { if (message.type() === "error") consoleErrors.push(message.text()); });
  await page.route("**/api/connections", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/health/details", (route) => route.fulfill({ json: {
    overall: "healthy", generated_at: "2026-07-16T10:00:00Z",
    reliability: { status: "not_enough_data", score: null, period_days: 7, sample_size: 0, components: {} },
    components: [],
  } }));
  await page.route("**/api/connect", (route) => route.fulfill({ json: { success: true, message: "Connected", session_id: "session", server: "test-server", database: "Sales" } }));
  await page.route("**/api/observability/preferences", (route) => route.fulfill({ json: {
    enabled: false, notice_acknowledged: true, idle_threshold_seconds: 300,
    raw_retention_days: 90, aggregate_retention_days: 400,
  } }));
  await page.route("**/api/tasks", (route) => route.fulfill({ json: { items: [] } }));
  await page.route("**/api/features/preferences", (route) => route.fulfill({ json: featurePreferences("schema_explorer") }));
  await page.route("**/api/schema?**", (route) => route.fulfill({ json: { database: "Sales", tables: [], foreign_keys: [], procedures: [] } }));
  await page.route("**/api/catalogue/context**", (route) => route.fulfill({ json: {
    database: "Sales", object_count: 0, column_count: 0, procedure_count: 0,
    large_database: false, catalogue_version: "e2e", page_size: 100,
  } }));
  await page.route("**/api/schema-explorer/context**", (route) => route.fulfill({ json: context }));
  const orderResult = { id: "orders", kind: "table", name: "Orders", qualified_name: "Sales.dbo.Orders", database: "Sales", schema: "dbo", score: 1, highlights: [], flags: [] };
  const columnResult = { id: "customer-id", kind: "column", name: "CustomerId", qualified_name: "Sales.dbo.Orders.CustomerId", database: "Sales", schema: "dbo", parent_id: "orders", parent_name: "Sales.dbo.Orders", data_type: "int", score: 1, highlights: [], flags: ["FK"] };
  await page.route("**/api/schema-explorer/search**", (route) => {
    const columnSearch = new URL(route.request().url()).searchParams.get("q")?.toLowerCase().includes("customerid");
    const items = columnSearch ? [columnResult] : [orderResult, orderResult];
    return route.fulfill({ json: { items, total: items.length, partial: false, warnings: [], cache: context.cache, permissions: context.permissions } });
  });
  await page.route("**/api/schema-explorer/objects/orders**", (route) => route.fulfill({ json: detail }));
  await page.route("**/api/schema-explorer/objects/customer-id**", (route) => route.fulfill({ json: detail }));
  await page.route("**/api/schema-explorer/graph?**", (route) => {
    graphRequests.push(route.request().url());
    const columnScope = new URL(route.request().url()).searchParams.get("depth") === "0";
    return route.fulfill({ json: columnScope ? { ...graph, depth: 0, nodes: [graph.nodes[0]], edges: [] } : graph });
  });
  await page.route("**/api/schema-explorer/graph/expand?**", (route) => route.fulfill({ json: graph }));
  await page.route("**/api/schema-explorer/layouts**", async (route) => {
    if (route.request().method() === "POST") {
      const body = route.request().postDataJSON();
      const saved = { id: "layout-1", name: body.name, database_scope: "scope", root_id: body.root_id, state: body.state, version: 1, created_at: "2026-07-16T10:00:00Z", updated_at: "2026-07-16T10:00:00Z" };
      layouts = [saved];
      await route.fulfill({ status: 201, json: saved });
    } else await route.fulfill({ json: layouts });
  });
  await page.route("**/api/schema-explorer/artifacts**", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/schema-explorer/diagnostics**", (route) => route.fulfill({ json: { items: [], limitations: [] } }));
  await page.route("**/api/schema-explorer/history**", (route) => route.fulfill({ json: { items: [], scope: "scope" } }));
  await page.route("**/api/schema-explorer/changes**", (route) => route.fulfill({ json: { items: [], scope: "scope" } }));
  await page.route("**/api/schema-explorer/telemetry", (route) => route.fulfill({ status: 204 }));

  await page.goto("/");
  await page.getByRole("textbox", { name: "Server", exact: true }).fill("test-server");
  await page.getByRole("textbox", { name: "Username", exact: true }).fill("reader");
  await page.getByRole("textbox", { name: "Database", exact: true }).fill("Sales");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("tab", { name: "Schema Explorer" }).click();

  const search = page.getByRole("textbox", { name: "Search database metadata" });
  await expect(search).toBeVisible();
  await page.getByTitle("Dark mode").click();
  const darkBackground = await page.getByLabel("Database Schema Explorer").evaluate((element) => getComputedStyle(element).backgroundColor);
  await page.getByTitle("Light mode").click();
  const lightBackground = await page.getByLabel("Database Schema Explorer").evaluate((element) => getComputedStyle(element).backgroundColor);
  expect(lightBackground).not.toBe(darkBackground);
  await search.fill("Orders");
  await page.getByRole("option", { name: /Orders/ }).click();

  await expect(page.getByText("Customer orders")).toBeVisible();
  await expect(page.getByLabel("table Sales.dbo.Orders, 2 columns")).toBeVisible();
  await expect(page.getByText("many-to-one")).toBeVisible();
  expect(graphRequests.some((url) => url.includes("include_dependencies=false"))).toBe(true);
  expect(graphRequests.every((url) => !url.includes("include_dependencies=true"))).toBe(true);

  await page.getByPlaceholder("Layout name").fill("Order relationships");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect.poll(() => layouts.length).toBe(1);

  await search.fill("CustomerId");
  await page.getByRole("option", { name: /CustomerId/ }).click();
  await expect(page.getByLabel("table Sales.dbo.Orders, 2 columns")).toBeVisible();
  await expect(page.getByLabel("table Sales.dbo.Customers, 4 columns")).toHaveCount(0);
  expect(graphRequests.some((url) => url.includes("depth=0") && url.includes("include_dependencies=false"))).toBe(true);
  expect(consoleErrors).toEqual([]);
});
