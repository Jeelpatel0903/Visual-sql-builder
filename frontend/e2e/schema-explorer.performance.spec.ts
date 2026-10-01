import { expect, test } from "@playwright/test";
import { featurePreferences } from "./feature-fixtures";

test.describe.configure({ retries: 0 });

test("a 200-node cached graph becomes interactive within two seconds", async ({ page }) => {
  test.skip(process.env.RUN_SCHEMA_EXPLORER_PERF !== "1", "reference desktop performance acceptance is opt-in");
  const capabilities = { provider: "sqlserver", engine_version: "16.0", metadata_read: true, view_definition: true, performance_metadata: false, sensitivity_classification: true, profiling: false, sample_values: false, partitions: true, dependencies: true, missing_index_hints: false, usage_statistics: false, cross_database: false, unsupported: [] };
  const permissions = { metadata_read: true, profiling: false, sample_values: false, performance: false, export: true, annotate: true, share: true };
  const cache = { snapshot_id: "snapshot", created_at: "2026-07-16T10:00:00Z", age_seconds: 1, fresh: true, stale: false, item_count: 5000 };
  const context = { provider: "sqlserver", server: "perf", database: "PerfDb", databases: ["PerfDb"], schemas: ["dbo"], capabilities, permissions, cache, warnings: [], limits: { graph_nodes: 500, graph_edges: 1500, max_depth: 5 } };
  const columns = [{ id: "column-0", object_id: "node-0", name: "Id", ordinal: 1, data_type: "int", nullable: false, identity: false, computed: false, primary_key: true, foreign_key: false, unique: true, sensitive: false, constraint_names: [], index_names: [] }];
  const detail = { id: "node-0", native_id: 1, kind: "table", database: "PerfDb", schema: "dbo", name: "Table000", qualified_name: "PerfDb.dbo.Table000", description: "Performance root", row_count: 1000, data_size_bytes: 8192, index_size_bytes: 4096, partition_count: 1, columns, constraints: [], indexes: [], relationships: [], dependencies: [], triggers: [], warnings: [], raw_metadata: {}, capabilities, permissions, snapshot_id: "snapshot" };
  const nodes = Array.from({ length: 200 }, (_, index) => ({ id: `node-${index}`, kind: "table", database: "PerfDb", schema: "dbo", name: `Table${String(index).padStart(3, "0")}`, qualified_name: `PerfDb.dbo.Table${String(index).padStart(3, "0")}`, columns: index === 0 ? columns : [], column_count: index === 0 ? 1 : 10, row_count: 1000, warning_count: 0, depth: index === 0 ? 0 : 1 }));
  const edges = Array.from({ length: 199 }, (_, index) => ({ id: `edge-${index}`, kind: "relationship", source: `node-${index}`, target: `node-${index + 1}`, label: `FK_${index}`, column_mappings: [], cardinality: "many-to-one", depth: 1, derived: false, evidence: "catalog", delete_action: "NO_ACTION", update_action: "NO_ACTION" }));
  const graph = { root_id: "node-0", nodes, edges, snapshot_id: "snapshot", depth: 1, partial: false, warnings: [], cache };

  await page.route("**/api/connections", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/health/details", (route) => route.fulfill({ json: {
    overall: "healthy", generated_at: "2026-07-16T10:00:00Z",
    reliability: { status: "not_enough_data", score: null, period_days: 7, sample_size: 0, components: {} },
    components: [],
  } }));
  await page.route("**/api/connect", (route) => route.fulfill({ json: { success: true, message: "Connected", session_id: "session", server: "perf", database: "PerfDb" } }));
  await page.route("**/api/observability/preferences", (route) => route.fulfill({ json: {
    enabled: false, notice_acknowledged: true, idle_threshold_seconds: 300,
    raw_retention_days: 90, aggregate_retention_days: 400,
  } }));
  await page.route("**/api/tasks", (route) => route.fulfill({ json: { items: [] } }));
  await page.route("**/api/features/preferences", (route) => route.fulfill({ json: featurePreferences("schema_explorer") }));
  await page.route("**/api/schema?**", (route) => route.fulfill({ json: { database: "PerfDb", tables: [], foreign_keys: [], procedures: [] } }));
  await page.route("**/api/catalogue/context**", (route) => route.fulfill({ json: {
    database: "PerfDb", object_count: 0, column_count: 0, procedure_count: 0,
    large_database: false, catalogue_version: "e2e", page_size: 100,
  } }));
  await page.route("**/api/schema-explorer/context**", (route) => route.fulfill({ json: context }));
  await page.route("**/api/schema-explorer/search**", (route) => route.fulfill({ json: { items: [{ id: "node-0", kind: "table", name: "Table000", qualified_name: "PerfDb.dbo.Table000", database: "PerfDb", schema: "dbo", score: 1, highlights: [], flags: [] }], total: 1, partial: false, warnings: [], cache } }));
  await page.route("**/api/schema-explorer/objects/node-0**", (route) => route.fulfill({ json: detail }));
  await page.route("**/api/schema-explorer/graph?**", (route) => route.fulfill({ json: graph }));
  await page.route("**/api/schema-explorer/layouts**", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/schema-explorer/artifacts**", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/schema-explorer/diagnostics**", (route) => route.fulfill({ json: { items: [], limitations: [] } }));
  await page.route("**/api/schema-explorer/history**", (route) => route.fulfill({ json: { items: [], scope: "scope" } }));
  await page.route("**/api/schema-explorer/changes**", (route) => route.fulfill({ json: { items: [], scope: "scope" } }));
  await page.route("**/api/schema-explorer/telemetry", (route) => route.fulfill({ status: 204 }));

  await page.goto("/");
  await page.getByRole("textbox", { name: "Server", exact: true }).fill("perf");
  await page.getByRole("textbox", { name: "Username", exact: true }).fill("reader");
  await page.getByRole("textbox", { name: "Database", exact: true }).fill("PerfDb");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("tab", { name: "Schema Explorer" }).click();
  const search = page.getByRole("textbox", { name: "Search database metadata" });
  await search.fill("Table000");
  const result = page.getByRole("option", { name: /Table000/ });
  await expect(result).toBeVisible();
  const started = Date.now();
  await result.click();
  const fit = page.getByRole("button", { name: "Fit", exact: true });
  await expect(fit).toBeVisible();
  await fit.click();
  expect(Date.now() - started).toBeLessThan(2_000);
});
