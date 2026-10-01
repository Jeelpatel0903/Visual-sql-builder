import { expect, test, type Page, type Route } from "@playwright/test";
import { featurePreferences } from "./feature-fixtures";

const schema = {
  database: "Sales",
  tables: [
    { schema: "dbo", name: "Orders", type: "table", columns: [
      { name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true },
      { name: "CustomerId", data_type: "int", is_nullable: false, is_primary_key: false, is_identity: false },
    ] },
    { schema: "dbo", name: "Customers", type: "table", columns: [
      { name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true },
    ] },
  ],
  foreign_keys: [{ name: "FK_Orders_Customers", from_schema: "dbo", from_table: "Orders", from_column: "CustomerId", to_schema: "dbo", to_table: "Customers", to_column: "Id" }],
  relationships: [{ id: "fk", name: "FK_Orders_Customers", from_schema: "dbo", from_table: "Orders", to_schema: "dbo", to_table: "Customers", column_mappings: [{ ordinal: 1, from_column: "CustomerId", to_column: "Id" }], source_nullable: false, source_unique: false, target_unique: true, trusted: true, cardinality: "many_to_one", evidence: "database_foreign_key" }],
  procedures: [{ schema: "dbo", name: "usp_Report" }],
};

const destinations = [
  ["Overview", "Insights Overview"],
  ["Schema Search", "Schema Search"],
  ["Query Draft", "Query Draft"],
  ["Query Health", "Query Health"],
  ["Join & Performance", "Join & Performance"],
  ["Table Relationships", "Table Relationships"],
  ["Templates", "Templates"],
  ["History", "History"],
  ["Object Compare", "Object Compare"],
  ["Documentation / Flow", "Documentation / Flow"],
] as const;

async function routeApi(route: Route) {
  const path = new URL(route.request().url()).pathname;
  if (path === "/api/connections") return route.fulfill({ json: [] });
  if (path === "/api/connect") return route.fulfill({ json: { success: true, message: "Connected", session_id: "session", server: "test-server", database: "Sales" } });
  if (path === "/api/features/preferences") return route.fulfill({ json: featurePreferences("insights") });
  if (path === "/api/schema") return route.fulfill({ json: schema });
  if (path === "/api/schema-explorer/context") return route.fulfill({ json: {
    provider: "sqlserver", server: "test-server", database: "Sales", databases: ["Sales"], indexed_databases: ["Sales"], schemas: ["dbo"],
    capabilities: { provider: "sqlserver", engine_version: "16.0", metadata_read: true, unsupported: [] },
    permissions: { metadata_read: true, profiling: false, sample_values: false, performance: false, export: true, annotate: true, share: false },
    cache: { snapshot_id: "snapshot", created_at: "2026-07-21T00:00:00Z", age_seconds: 1, fresh: true, stale: false, item_count: 2 },
    warnings: [], limits: { graph_nodes: 500, graph_edges: 1500, max_depth: 5 },
  } });
  if (path === "/api/schema-explorer/search") return route.fulfill({ json: { items: [], total: 0, partial: false, warnings: [], cache: { snapshot_id: "snapshot", fresh: true, stale: false }, permissions: { metadata_read: true } } });
  return route.fulfill({ json: {} });
}

function captureConsole(page: Page) {
  const messages: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" || message.type() === "warning") messages.push(`${message.type()}: ${message.text()}`);
  });
  page.on("pageerror", (error) => messages.push(`pageerror: ${error.message}`));
  return messages;
}

async function connect(page: Page) {
  await page.route("**/api/**", routeApi);
  await page.goto("/");
  await page.getByRole("textbox", { name: "Server", exact: true }).fill("test-server");
  await page.getByRole("textbox", { name: "Username", exact: true }).fill("reader");
  await page.getByRole("textbox", { name: "Database", exact: true }).fill("Sales");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.locator(".cm-content").first()).toBeVisible();
}

for (const viewport of [
  { name: "desktop", width: 1280, height: 800, drawer: false },
  { name: "tablet", width: 900, height: 800, drawer: true },
  { name: "mobile", width: 390, height: 760, drawer: true },
] as const) {
  test(`Insights navigation renders every destination on ${viewport.name}`, async ({ page }) => {
    const consoleMessages = captureConsole(page);
    await connect(page);
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.getByRole("tab", { name: "Insights", exact: true }).click();

    for (const [label, heading] of destinations) {
      if (viewport.drawer) await page.getByRole("button", { name: "Features", exact: true }).click();
      const navigation = page.getByRole("navigation", { name: "Insights features" });
      await navigation.getByRole("button", { name: label }).click();
      await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
      if (viewport.drawer) {
        await page.getByRole("button", { name: "Features", exact: true }).click();
        await expect(page.getByRole("navigation", { name: "Insights features" }).getByRole("button", { name: label })).toHaveAttribute("aria-current", "page");
        await page.getByRole("complementary").getByRole("button", { name: "Close Insights menu", exact: true }).click();
      } else {
        await expect(navigation.getByRole("button", { name: label })).toHaveAttribute("aria-current", "page");
      }
    }

    expect(consoleMessages).toEqual([]);
  });
}
