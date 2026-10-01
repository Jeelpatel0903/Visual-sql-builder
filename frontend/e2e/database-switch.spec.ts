import { expect, test } from "@playwright/test";
import { featurePreferences } from "./feature-fixtures";

function schema(database: string) {
  return {
    database,
    tables: [{
      schema: "dbo",
      name: database === "Payroll" ? "Employees" : "Reports",
      type: "table",
      columns: [{
        name: "Id",
        data_type: "int",
        is_nullable: false,
        is_primary_key: true,
        is_identity: true,
      }],
    }],
    foreign_keys: [],
    relationships: [],
    procedures: [],
  };
}

test("switches the database globally and clears database-scoped Query Builder state", async ({ page }) => {
  let activeDatabase = "Payroll";
  let switchCalls = 0;
  const consoleMessages: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" || message.type() === "warning") {
      consoleMessages.push(`${message.type()}: ${message.text()}`);
    }
  });
  page.on("pageerror", (error) => consoleMessages.push(`pageerror: ${error.message}`));

  await page.addInitScript(() => {
    window.localStorage.setItem("vsb-database-session", JSON.stringify({
      sessionId: "global-db-session",
      server: "sql-server",
      database: "Payroll",
    }));
  });

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === "/api/session" && request.method() === "GET") {
      return route.fulfill({ json: {
        success: true,
        message: "Connected",
        session_id: "global-db-session",
        server: "sql-server",
        database: activeDatabase,
        databases: ["Payroll", "Reporting"],
      } });
    }
    if (url.pathname === "/api/session/database" && request.method() === "PUT") {
      switchCalls += 1;
      expect(request.headers()["x-database-session"]).toBe("global-db-session");
      const body = request.postDataJSON() as { database: string };
      if (body.database === "Payroll") {
        return route.fulfill({ status: 422, json: { detail: "Cannot open database Payroll." } });
      }
      expect(body).toEqual({ database: "Reporting" });
      activeDatabase = "Reporting";
      return route.fulfill({ json: {
        success: true,
        message: "Database switched",
        database: activeDatabase,
        databases: ["Payroll", "Reporting"],
      } });
    }
    if (url.pathname === "/api/schema") return route.fulfill({ json: schema(activeDatabase) });
    if (url.pathname === "/api/features/preferences") {
      return route.fulfill({ json: featurePreferences("insights") });
    }
    if (url.pathname === "/api/connections") return route.fulfill({ json: [] });
    if (url.pathname === "/api/queries/saved") return route.fulfill({ json: [] });
    if (url.pathname === "/api/schema-explorer/context") {
      return route.fulfill({ json: {
        provider: "sqlserver",
        server: "sql-server",
        database: activeDatabase,
        databases: ["Payroll", "Reporting"],
        indexed_databases: [activeDatabase],
        schemas: ["dbo"],
        capabilities: { provider: "sqlserver", engine_version: "16.0", metadata_read: true, unsupported: [] },
        permissions: { metadata_read: true, profiling: false, sample_values: false, performance: false, export: true, annotate: true, share: false },
        cache: { snapshot_id: "snapshot", created_at: "2026-07-21T07:00:00Z", age_seconds: 1, fresh: true, stale: false, item_count: 1 },
        warnings: [],
        limits: { graph_nodes: 500, graph_edges: 1500, max_depth: 5 },
      } });
    }
    if (url.pathname === "/api/schema-explorer/search") {
      return route.fulfill({ json: {
        items: [], total: 0, partial: false, warnings: [],
        cache: { snapshot_id: "snapshot", fresh: true, stale: false },
        permissions: { metadata_read: true },
      } });
    }
    return route.fulfill({ json: {} });
  });

  await page.goto("/");
  const databaseSelect = page.getByRole("combobox", { name: "Global database" });
  await expect(databaseSelect).toContainText("Payroll");

  await page.getByRole("tab", { name: "Query Builder" }).click();
  const editor = page.locator(".cm-content").first();
  await expect(editor).toBeVisible();
  await editor.click();
  await page.keyboard.insertText("SELECT 1");
  await expect(editor).toContainText("SELECT 1");

  let confirmation = "";
  page.once("dialog", async (dialog) => {
    confirmation = dialog.message();
    await dialog.accept();
  });
  await databaseSelect.click();
  await page.getByRole("option", { name: "Reporting" }).click();

  await expect(databaseSelect).toContainText("Reporting");
  await expect.poll(() => switchCalls).toBe(1);
  expect(confirmation).toContain("current Query Builder canvas, SQL, and results will be cleared");
  await expect(page.locator(".cm-content").first()).not.toContainText("SELECT 1");
  await expect(page.getByText("dbo.Reports", { exact: true })).toBeVisible();

  await page.getByRole("tab", { name: "Insights" }).click();
  await expect(page.getByText("Connected to Reporting.")).toBeVisible();
  const persistedDatabase = await page.evaluate(() =>
    JSON.parse(window.localStorage.getItem("vsb-database-session") ?? "{}").database
  );
  expect(persistedDatabase).toBe("Reporting");

  await page.getByRole("tab", { name: "Query Builder" }).click();
  const reportingEditor = page.locator(".cm-content").first();
  await reportingEditor.click();
  await page.keyboard.insertText("SELECT 2");
  page.once("dialog", async (dialog) => dialog.accept());
  await databaseSelect.click();
  await page.getByRole("option", { name: "Payroll" }).click();
  await expect(page.getByText("Cannot open database Payroll.")).toBeVisible();
  await expect(databaseSelect).toContainText("Reporting");
  await expect(reportingEditor).toContainText("SELECT 2");
  await expect.poll(() => switchCalls).toBe(2);
  expect(consoleMessages.filter((message) =>
    !message.includes("Failed to load resource: the server responded with a status of 422")
  )).toEqual([]);
});
