import { expect, test } from "@playwright/test";
import { featurePreferences } from "./feature-fixtures";

const capabilities = {
  engine: "sqlserver",
  edition: "Developer Edition",
  product_version: "16.0.1000.6",
  engine_edition: 3,
  platform: "sqlserver",
  highest_tier: "plan",
  actual_plans: { available: true, reason: "", permission: "SHOWPLAN" },
  live_profiles: { available: false, reason: "Performance-state permission is required." },
  extended_events: { available: false, reason: "Event-session permission is required." },
  execute_draft: { available: true, reason: "", permission: "CREATE PROCEDURE" },
  limitations: [
    "Live waits, blocking, and memory are unavailable without performance-state permission.",
  ],
};

test("exposes SP Profiler and honors its deep link", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/connections") return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });

  await page.goto("/?tab=sp-profiler");

  await expect(page.getByRole("tab", { name: "SP Profiler" })).toHaveAttribute(
    "aria-selected", "true"
  );
  await expect(page.getByText("Stored Procedure Profiler")).toBeVisible();
});

test.describe("retained SP Profiler workspace", () => {
test("opens before connection and catalogue loading without a render loop", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/connections") return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });

  await page.goto("/?tab=sp-profiler");

  await expect(page.getByRole("tab", { name: "SP Profiler" })).toHaveAttribute(
    "aria-selected", "true"
  );
  await expect(page.getByText("Stored Procedure Profiler")).toBeVisible();
  await expect(page.getByText(/Choose a procedure on the left/)).toBeVisible();
  await expect(page.getByText("The current workspace hit a rendering error")).toHaveCount(0);
  expect(pageErrors).toEqual([]);
});

test("preflights a classified catalog procedure in the lazy profiler workspace", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("vsb-database-session", JSON.stringify({
      sessionId: "profiler-session",
      server: "sql01",
      database: "Sales",
      environment: "test",
    }));
  });

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/session") {
      return route.fulfill({ json: {
        success: true,
        message: "Connected",
        session_id: "profiler-session",
        server: "sql01",
        database: "Sales",
        environment: "test",
        databases: ["Sales"],
        ...featurePreferences("sp_profiler"),
      } });
    }
    if (path === "/api/connections") return route.fulfill({ json: [] });
    if (path === "/api/schema") {
      return route.fulfill({ json: {
        database: "Sales",
        tables: [],
        foreign_keys: [],
        procedures: [{ schema: "dbo", name: "ProfileMe" }],
      } });
    }
    if (path === "/api/sp-profiler/runs" && request.method() === "GET") {
      return route.fulfill({ json: { items: [], total: 0, next_cursor: null } });
    }
    if (path === "/api/sp-profiler/preflight") {
      expect(request.headers()["x-database-session"]).toBe("profiler-session");
      expect(request.postDataJSON().source).toEqual({
        kind: "catalog",
        object_name: "dbo.ProfileMe",
      });
      return route.fulfill({ json: {
        preflight_id: "preflight-1",
        expires_at: "2099-01-01T00:00:00Z",
        request_hash: "signed",
        object_name: "dbo.ProfileMe",
        source_kind: "catalog",
        definition_hash: "a".repeat(64),
        database: "Sales",
        server: "sql01",
        environment: "test",
        safe_to_run: true,
        rollback_available: true,
        confirmation_required: false,
        confirmation_phrase: null,
        resolved_tier: "plan",
        capabilities,
        parameters: [],
        statements: [],
        offset_map: [],
        diagnostics: [{
          code: "CAPTURE_TIER_DOWNGRADED",
          severity: "warning",
          message: "Observed metrics are unavailable; Plan capture will be used.",
          remediation: "Review the capability report.",
        }],
      } });
    }
    return route.fulfill({ json: {} });
  });

  await page.goto("/?tab=sp-profiler");
  await expect(page.getByRole("tab", { name: "SP Profiler" })).toHaveAttribute(
    "aria-selected", "true"
  );
  await expect(page.getByText("TEST", { exact: true })).toBeVisible();

  await page.getByLabel("Catalog stored procedure").click();
  await page.getByRole("option", { name: "dbo.ProfileMe" }).click();

  await expect(page.getByRole("button", { name: "Run and show profile" })).toBeEnabled();
  await expect(page.getByText("Advanced settings")).toHaveCount(0);
  await expect(page.getByLabel("Transaction")).toHaveCount(0);
  await expect(page.getByLabel("Capture")).toHaveCount(0);
});

test("opens the default-off SP Regression surface when explicitly enabled", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("vsb-database-session", JSON.stringify({
      sessionId: "regression-session",
      server: "sql01",
      database: "Sales",
      environment: "test",
    }));
  });

  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/session") {
      return route.fulfill({ json: {
        success: true,
        message: "Connected",
        session_id: "regression-session",
        server: "sql01",
        database: "Sales",
        environment: "test",
        databases: ["Sales"],
        ...featurePreferences("sp_profiler", "sp_regression_testing"),
      } });
    }
    if (path === "/api/connections") return route.fulfill({ json: [] });
    if (path === "/api/schema") {
      return route.fulfill({ json: {
        database: "Sales",
        tables: [],
        foreign_keys: [],
        relationships: [],
        procedures: [{ schema: "dbo", name: "ProfileMe" }],
      } });
    }
    if (path === "/api/sp-profiler/runs") {
      return route.fulfill({ json: { items: [], total: 0, next_cursor: null } });
    }
    if (path === "/api/sp-regression/suites" || path === "/api/sp-regression/runs") {
      return route.fulfill({ json: [] });
    }
    return route.fulfill({ json: {} });
  });

  await page.goto("/?tab=sp-profiler");
  await page.getByRole("button", { name: "Regression suites", exact: true }).click();
  await expect(page.getByRole("heading", { name: "SP Regression suites" })).toBeVisible();
  await expect(page.getByText("No suites yet.")).toBeVisible();
  await expect(page.getByText(/Production and commit execution are impossible/)).toBeVisible();
});
});
