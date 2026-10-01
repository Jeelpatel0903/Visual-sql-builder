import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import {
  featurePreferences,
  roadmapFeatureKeys,
} from "./feature-fixtures";

const now = "2026-08-05T09:00:00Z";
const sql = "SELECT @CustomerId AS CustomerId;";
const sourceHash = "c".repeat(64);
const span = {
  start_line: 1,
  start_column: 8,
  end_line: 1,
  end_column: 19,
  start_offset: 7,
  length: 11,
};
const binding = {
  installation_id: "e2e-installation",
  principal_key: "e2e-principal",
  server_key: "test-server",
  database_key: "sales",
  server_name: "test-server",
  database_name: "Sales",
  permission_fingerprint: "read-only",
  catalog_stamp: "e2e-catalogue",
  environment: "test",
};
const payload = {
  payload_version: 1,
  sql: "",
  consistency_mode: "client_nolock",
  document: { analyzer_version: "", source_hash: "" },
  canvas: { version: 3, state: {}, positions: {} },
  editor: { anchor: 0, head: 0, folds: [] },
  active_parameter_profile_id: null,
  parameter_definitions: [],
  ui: { panel_sizes: {}, mobile_view: "canvas" },
};
const workspace = {
  id: "workspace-1",
  name: "Query 1",
  revision: 1,
  source_hash: "0".repeat(64),
  state: "clean",
  pinned: false,
  display_order: 0,
  context_generation: 1,
  binding,
  created_at: now,
  updated_at: now,
  last_opened_at: now,
  payload,
};

function parsedDocument() {
  return {
    analyzer_version: "e2e",
    success: true,
    source_hash: sourceHash,
    document: {
      source_hash: sourceHash,
      statement_type: "SelectStatement",
      read_only: true,
      lossless: true,
      supports_visual_projection_edits: true,
      nodes: [],
      projections: [{
        id: "projection-1",
        ordinal: 1,
        expression: "@CustomerId",
        output_name: "CustomerId",
        alias: "CustomerId",
        is_wildcard: false,
        source_node_id: null,
        source_column: null,
        span,
      }],
      joins: [],
      clauses: [],
      parameters: [{
        name: "@CustomerId",
        canonical_name: "customerid",
        occurrences: [{
          ordinal: 1,
          span,
          context: "scalar_expression",
          allowed_context: true,
        }],
        contexts: ["scalar_expression"],
        external: true,
        allowed_context: true,
      }],
      performance_signals: [],
    },
    diagnostics: [],
  };
}

async function fulfilRoadmapApi(route: Route) {
  const request = route.request();
  const url = new URL(request.url());
  const path = url.pathname;
  if (path === "/api/connections") return route.fulfill({ json: [] });
  if (path === "/api/connect") {
    return route.fulfill({ json: {
      success: true,
      message: "Connected",
      session_id: "session",
      server: "test-server",
      database: "Sales",
      environment: "test",
    } });
  }
  if (path === "/api/features/preferences") {
    return route.fulfill({ json: featurePreferences(...roadmapFeatureKeys) });
  }
  if (path === "/api/catalogue/context") {
    return route.fulfill({ json: {
      database: "Sales",
      object_count: 0,
      column_count: 0,
      procedure_count: 0,
      large_database: false,
      catalogue_version: "roadmap-e2e",
      page_size: 100,
    } });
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
  if (path === "/api/workspaces" && request.method() === "GET") {
    return route.fulfill({ json: [workspace] });
  }
  if (path === "/api/workspaces/workspace-1") {
    return route.fulfill({ json: workspace });
  }
  if (path === "/api/workspaces/workspace-1/checkpoint") {
    return route.fulfill({ json: workspace });
  }
  if (path === "/api/workspaces/snippets") return route.fulfill({ json: [] });
  if (path === "/api/queries/saved") return route.fulfill({ json: [] });
  if (path === "/api/query-parameters/profiles") return route.fulfill({ json: [] });
  if (path === "/api/query/parse") return route.fulfill({ json: parsedDocument() });
  if (path === "/api/query-parameters/validate") {
    return route.fulfill({ json: {
      success: true,
      source_hash: sourceHash,
      definition_fingerprint: "typed-e2e",
      evidence_status: "database_verified",
      marker_count: 1,
      output_columns: [{ ordinal: 1, name: "CustomerId", data_type: "int", is_nullable: false }],
      diagnostics: [],
    } });
  }
  if (path === "/api/query-parameters/runs") {
    return route.fulfill({ status: 202, json: {
      id: "parameter-run",
      status: "completed",
      columns: ["CustomerId", "Label"],
      row_count: 2,
      page_count: 1,
      truncated: false,
      truncation_reason: null,
      elapsed_ms: 3.2,
      error_code: "",
      message: "Completed",
      created_at: now,
      updated_at: now,
      expires_at: "2026-08-06T09:00:00Z",
    } });
  }
  if (path === "/api/query-runs/parameter-run/pages") {
    return route.fulfill({ json: {
      run_id: "parameter-run",
      cursor: 0,
      next_cursor: null,
      columns: ["CustomerId", "Label"],
      rows: [[42, "North"], [84, "South"]],
    } });
  }
  if (path === "/api/results/parameter-run/descriptor") {
    return route.fulfill({ json: {
      run_id: "parameter-run",
      workspace_id: "workspace-1",
      workspace_revision: 1,
      source_hash: sourceHash,
      binding,
      context_generation: 1,
      columns: [
        { id: "column-1", ordinal: 0, name: "CustomerId", sql_type: "int", nullable: false, metadata_status: "database_verified", sensitivity: "unavailable", value_encoding: "json_scalar" },
        { id: "column-2", ordinal: 1, name: "Label", sql_type: "nvarchar", nullable: false, metadata_status: "database_verified", sensitivity: "unavailable", value_encoding: "json_scalar" },
      ],
      coverage: {
        status: "complete",
        evidence_status: "observed_exact",
        fetched_rows: 2,
        total_rows: 2,
        total_known: true,
        truncation_reason: null,
        limitations: [],
      },
      elapsed_ms: 3.2,
      created_at: now,
      expires_at: "2026-08-06T09:00:00Z",
      stale_reason: null,
    } });
  }
  if (path === "/api/automations") return route.fulfill({ json: [] });
  if (path === "/api/automations/runtime-capabilities") {
    return route.fulfill({ json: {
      run_now_available: true,
      scheduling_available: true,
      closed_app_scheduling_available: false,
      production_enabled: false,
      runtime_mode: "desktop_open_only",
      output_root_managed: true,
      supported_formats: ["csv", "json", "markdown", "xlsx"],
      limitations: [],
    } });
  }
  if (path === "/api/team-library/capability") {
    return route.fulfill({ json: {
      deployment_enabled: true,
      identity_available: true,
      actions_available: true,
      identity_mode: "unique_sql_principal",
      reason: null,
      limitations: [],
    } });
  }
  if (path === "/api/team-library/teams") return route.fulfill({ json: [] });
  if (path === "/api/query-history") {
    return route.fulfill({ json: {
      items: [],
      next_cursor: null,
      retention_days: 30,
      max_entries: 1000,
    } });
  }
  if (path === "/api/query-performance/runs") {
    return route.fulfill({ json: {
      items: [],
      next_cursor: null,
      retention_days: 30,
      max_runs: 200,
    } });
  }
  return route.fulfill({ json: {} });
}

async function connect(page: Page) {
  await page.goto("/");
  await page.getByRole("textbox", { name: "Server", exact: true }).fill("test-server");
  await page.getByRole("textbox", { name: "Username", exact: true }).fill("reader");
  await page.getByRole("textbox", { name: "Database", exact: true }).fill("Sales");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.locator(".cm-content").first()).toBeVisible();
  await expect(
    page.getByRole("toolbar", { name: "Query workspaces" })
      .getByRole("button", { name: /Query 1 clean/ })
  ).toHaveAttribute("aria-pressed", "true");
}

test("opt-in roadmap features run together and remain WCAG A/AA clean", async ({ page }) => {
  const runtimeErrors: string[] = [];
  page.on("pageerror", (error) => runtimeErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") runtimeErrors.push(message.text());
  });
  await page.route("**/api/**", fulfilRoadmapApi);
  await connect(page);

  await expect(page.getByRole("status", { name: "Current database environment and binding" })).toContainText("test-server / Sales");
  await expect(page.getByText(/Completion:.*encrypted personal snippet/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Query automation/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Team Query Library/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Complex Visual SQL/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Query Accuracy Gate/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Query Performance Lab/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Semantic Query History/i })).toBeVisible();

  const editor = page.locator(".cm-content").first();
  await editor.click();
  await page.keyboard.insertText(sql);
  await page.getByRole("button", { name: "Apply", exact: true }).click();
  const parameterPanel = page.getByRole("region", { name: "Typed query parameters" });
  await expect(parameterPanel).toBeVisible();
  await expect(parameterPanel.getByText("@CustomerId", { exact: true })).toBeVisible();
  await parameterPanel.getByRole("textbox", { name: "@CustomerId value" }).fill("42");
  await page.getByRole("button", { name: "Run", exact: true }).click();

  await expect(page.getByText("North", { exact: true })).toBeVisible();
  const resultViews = page.getByLabel("Result view");
  await expect(resultViews.getByRole("button", { name: "grid", exact: true })).toBeVisible();
  await resultViews.getByRole("button", { name: "pivot", exact: true }).click();
  await expect(page.getByLabel("Pivot row column")).toBeVisible();
  await resultViews.getByRole("button", { name: "chart", exact: true }).click();
  await expect(page.getByLabel("Chart category column")).toBeVisible();
  await resultViews.getByRole("button", { name: "grid", exact: true }).click();

  for (const name of [
    /Query automation/i,
    /Team Query Library/i,
    /Semantic Query History/i,
  ]) {
    const button = page.getByRole("button", { name }).first();
    await button.click();
    await expect(button).toHaveAttribute("aria-expanded", "true");
  }

  const scan = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  if (scan.violations.length > 0) {
    const details: string[] = [];
    for (const violation of scan.violations) {
      details.push(`${violation.id}: ${violation.help}`);
      for (const node of violation.nodes) {
        const selector = node.target.join(" ");
        const liveHtml = await page.locator(selector).evaluate(
          (element) => JSON.stringify({
            text: element.textContent,
            ariaLabel: element.getAttribute("aria-label"),
            title: element.getAttribute("title"),
            html: element.outerHTML,
            parent: element.parentElement?.outerHTML,
          })
        ).catch(() => node.html);
        details.push(`  ${selector} :: ${liveHtml.slice(0, 1600)}`);
      }
    }
    throw new Error(details.join("\n"));
  }
  expect(runtimeErrors).toEqual([]);
});
