import { expect, test } from "@playwright/test";
import { featurePreferences } from "./feature-fixtures";

test("feature defaults, saved preferences, and disabled deep links are guarded", async ({ page }) => {
  let preferences = featurePreferences();
  let savedBody: Record<string, boolean> = {};
  const appCenterRequests: string[] = [];
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/connections") return route.fulfill({ json: [] });
    if (path === "/api/connect") {
      return route.fulfill({ json: {
        success: true,
        message: "Connected",
        session_id: "feature-session",
        server: "test-server",
        database: "Sales",
        databases: ["Sales"],
      } });
    }
    if (path === "/api/session") {
      return route.fulfill({ json: {
        success: true,
        message: "Connected",
        session_id: "feature-session",
        server: "test-server",
        database: "Sales",
        databases: ["Sales"],
        ...preferences,
      } });
    }
    if (path === "/api/features/preferences") {
      if (request.method() === "PUT") {
        savedBody = request.postDataJSON().preferences;
        preferences = featurePreferences("insights");
      }
      return route.fulfill({ json: preferences });
    }
    if (path === "/api/schema") {
      return route.fulfill({ json: {
        database: "Sales",
        tables: [],
        foreign_keys: [],
        relationships: [],
        procedures: [],
      } });
    }
    if (path === "/api/queries/saved") return route.fulfill({ json: [] });
    if (path === "/api/sp-profiler/settings") {
      return route.fulfill({ json: {
        enabled: true,
        preferred_tier: "auto",
        max_execution_seconds: 300,
        retention_days: 30,
        max_history_runs: 200,
        max_captured_statements: 100000,
        max_plan_bytes: 10485760,
        sample_interval_ms: 250,
        collect_actual_plans: true,
        collect_waits: true,
        collect_row_counts: true,
        automatic_bottlenecks: true,
        mask_parameter_values: true,
        mask_sql_text: false,
        rollback_first: true,
        slow_statement_ms: 1000,
        cpu_threshold_ms: 1000,
        io_threshold_reads: 10000,
        memory_threshold_mb: 256,
      } });
    }
    if (path === "/api/observability/preferences") {
      return route.fulfill({ json: {
        enabled: false,
        notice_acknowledged: true,
        idle_threshold_seconds: 300,
        raw_retention_days: 90,
        aggregate_retention_days: 400,
      } });
    }
    if (path === "/api/productivity/summary") {
      return route.fulfill({ json: {
        from: "2026-07-17",
        to: "2026-07-23",
        totals: {
          active_seconds: 0, idle_seconds: 0, workflows: 0, successes: 0,
          failures: 0, cancelled: 0, estimated_saved_seconds: 0, sessions: 0,
          crashes: 0, crash_free_rate: null,
        },
        daily: [],
        features: [],
        baselines: {},
      } });
    }
    if (path === "/api/activity" || path === "/api/tasks") {
      return route.fulfill({ json: { items: [] } });
    }
    if (path === "/api/health/details" || path.startsWith("/api/workspaces/drafts")) {
      appCenterRequests.push(path);
      return route.fulfill({ status: 410, json: { detail: "Removed" } });
    }
    return route.fulfill({ json: {} });
  });

  await page.goto("/?tab=insights");
  await expect(page.getByRole("tab", { name: "Feature Settings" })).toHaveAttribute(
    "aria-selected", "true"
  );
  await expect(page.getByRole("tab", { name: "Insights" })).toHaveCount(0);

  await page.getByRole("tab", { name: "Connection" }).click();
  await page.getByRole("textbox", { name: "Server", exact: true }).fill("test-server");
  await page.getByRole("textbox", { name: "Username", exact: true }).fill("reader");
  await page.getByRole("textbox", { name: "Database", exact: true }).fill("Sales");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByRole("tab", { name: "Query Builder" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "SP Diagram" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "SP Viewer" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "SP Profiler" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Insights" })).toHaveCount(0);

  await page.getByRole("tab", { name: "Feature Settings" }).click();
  await expect(page.getByText("Stored Procedure Profiler")).toBeVisible();
  await expect(page.getByText("Profiler settings", { exact: true })).toBeVisible();
  await page.getByLabel("Insights").check();
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Insights" })).toBeVisible();
  expect(savedBody.insights).toBe(true);

  await page.reload();
  await expect(page.getByRole("tab", { name: "Insights" })).toBeVisible();

  await page.getByRole("tab", { name: "App Center" }).click();
  await expect(page.getByRole("tab", { name: "Overview" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Health" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Recovery" })).toHaveCount(0);
  expect(appCenterRequests).toEqual([]);
});
