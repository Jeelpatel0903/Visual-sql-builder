import { expect, test } from "@playwright/test";

test("restores the opaque database session after a browser reload without console errors", async ({ page }) => {
  let resumeCalls = 0;
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });

  await page.addInitScript(() => {
    window.localStorage.setItem("vsb-database-session", JSON.stringify({
      sessionId: "restart-safe-session",
      server: "sql-server",
      database: "Payroll",
    }));
  });

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      await route.fulfill({ status: 204, headers: { "Access-Control-Allow-Origin": "*" } });
      return;
    }
    if (url.pathname === "/api/session") {
      resumeCalls += 1;
      expect(request.headers()["x-database-session"]).toBe("restart-safe-session");
      await route.fulfill({ json: {
        success: true,
        message: "Connected",
        session_id: "restart-safe-session",
        server: "sql-server",
        database: "Payroll",
        databases: ["Payroll", "Reporting"],
      } });
      return;
    }
    if (url.pathname === "/api/schema") {
      await route.fulfill({ json: { database: "Payroll", tables: [], foreign_keys: [], procedures: [] } });
      return;
    }
    if (url.pathname === "/api/connections") {
      await route.fulfill({ json: [] });
      return;
    }
    if (url.pathname === "/api/schema-explorer/context") {
      await route.fulfill({ json: {
        provider: "sqlserver",
        server: "sql-server",
        database: "Payroll",
        databases: ["Payroll"],
        indexed_databases: ["Payroll"],
        schemas: ["dbo"],
        capabilities: { provider: "sqlserver", engine_version: "16.0", metadata_read: true, unsupported: [] },
        permissions: { metadata_read: true, profiling: false, sample_values: false, performance: false, export: true, annotate: true, share: true },
        cache: { snapshot_id: "snapshot", created_at: "2026-07-16T10:00:00Z", age_seconds: 1, fresh: true, stale: false, item_count: 0 },
        warnings: [],
        limits: { graph_nodes: 500, graph_edges: 1500, max_depth: 5 },
      } });
      return;
    }
    if (url.pathname === "/api/schema-explorer/search") {
      await route.fulfill({ json: {
        items: [], total: 0, partial: false, warnings: [],
        cache: { snapshot_id: "snapshot", fresh: true, stale: false },
        permissions: { metadata_read: true },
      } });
      return;
    }
    await route.fulfill({ json: {} });
  });

  await page.goto("/");
  await expect(page.getByTitle("sql-server")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Global database" })).toContainText("Payroll");
  await expect.poll(() => resumeCalls).toBe(1);

  await page.reload();
  await expect(page.getByRole("combobox", { name: "Global database" })).toContainText("Payroll");
  await expect.poll(() => resumeCalls).toBe(2);
  expect(consoleErrors).toEqual([]);
});
