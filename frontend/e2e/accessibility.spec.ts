import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("connection entry surface has no automated WCAG A/AA violations", async ({
  page,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: /connect|visual sql builder/i }).first()
  ).toBeVisible();

  const scan = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();

  expect(
    scan.violations,
    scan.violations
      .map(
        (violation) =>
          `${violation.id}: ${violation.help} (${violation.nodes.length} nodes)`
      )
      .join("\n")
  ).toEqual([]);
});

test("global navigation modal is named, keyboard-contained, and WCAG clean", async ({
  page,
}) => {
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/connections") {
      await route.fulfill({ json: [] });
      return;
    }
    if (path === "/api/connect") {
      await route.fulfill({
        json: {
          success: true,
          message: "Connected",
          session_id: "session",
          server: "test-server",
          database: "Sales",
        },
      });
      return;
    }
    if (path === "/api/features/preferences") {
      await route.fulfill({
        json: {
          user: {
            key: "owner",
            display_name: "Owner",
            database_user: "owner",
            server: "test-server",
          },
          features: [
            {
              key: "query_builder",
              label: "Query Builder",
              tab: "builder",
              enabled: true,
              default_enabled: true,
              available: true,
            },
            {
              key: "global_navigation",
              label: "Global Navigation",
              tab: "builder",
              enabled: true,
              default_enabled: false,
              available: true,
            },
            {
              key: "schema_explorer",
              label: "Schema Explorer",
              tab: "schema-explorer",
              enabled: true,
              default_enabled: false,
              available: true,
            },
          ],
        },
      });
      return;
    }
    if (path === "/api/catalogue/context") {
      await route.fulfill({
        json: {
          database: "Sales",
          object_count: 0,
          column_count: 0,
          procedure_count: 0,
          large_database: false,
          catalogue_version: "a11y",
          page_size: 100,
        },
      });
      return;
    }
    if (path === "/api/schema") {
      await route.fulfill({
        json: {
          database: "Sales",
          tables: [],
          foreign_keys: [],
          relationships: [],
          procedures: [],
        },
      });
      return;
    }
    if (path === "/api/queries/saved") {
      await route.fulfill({ json: [] });
      return;
    }
    if (path === "/api/schema-explorer/search") {
      await route.fulfill({
        json: {
          items: [{
            id: "orders-object",
            qualified_name: "dbo.Orders",
            kind: "table",
            database: "Sales",
            highlights: ["exact"],
          }],
          total: 1,
          partial: false,
          warnings: [],
          cache: {
            snapshot_id: "a11y-snapshot",
            fresh: true,
            stale: false,
          },
          permissions: { metadata_read: true },
        },
      });
      return;
    }
    if (path === "/api/schema-explorer/context") {
      await route.fulfill({
        json: {
          provider: "sqlserver",
          server: "test-server",
          database: "Sales",
          databases: ["Sales"],
          indexed_databases: ["Sales"],
          schemas: ["dbo"],
          capabilities: {
            provider: "sqlserver",
            engine_version: "16",
            metadata_read: true,
            unsupported: [],
          },
          permissions: {
            metadata_read: true,
            profiling: false,
            sample_values: false,
            performance: false,
            export: true,
            annotate: true,
            share: false,
          },
          cache: {
            snapshot_id: "a11y-snapshot",
            created_at: "2026-07-30T00:00:00Z",
            age_seconds: 1,
            fresh: true,
            stale: false,
            item_count: 1,
          },
          warnings: [],
          limits: {
            graph_nodes: 500,
            graph_edges: 1500,
            max_depth: 5,
          },
        },
      });
      return;
    }
    await route.fulfill({ json: {} });
  });

  await page.goto("/");
  await page.getByRole("textbox", { name: "Server", exact: true }).fill("test-server");
  await page.getByRole("textbox", { name: "Username", exact: true }).fill("owner");
  await page.getByRole("textbox", { name: "Database", exact: true }).fill("Sales");
  await page.getByRole("button", { name: "Connect", exact: true }).click();

  const opener = page.getByRole("button", {
    name: "Open global command palette",
  });
  await expect(opener).toBeVisible();
  await opener.focus();
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Global navigation" });
  await expect(dialog).toBeVisible();
  await expect(
    page.getByPlaceholder("Search actions, workspaces, objects, or columns")
  ).toBeFocused();

  const scan = await new AxeBuilder({ page })
    .include('[role="dialog"]')
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    scan.violations,
    scan.violations
      .map(
        (violation) =>
          `${violation.id}: ${violation.help} (${violation.nodes.length} nodes)`
      )
      .join("\n")
  ).toEqual([]);

  await page.getByPlaceholder(
    "Search actions, workspaces, objects, or columns"
  ).fill("Orders");
  await page.getByRole("option", { name: /dbo\.Orders/i }).click();
  await expect(dialog).toBeHidden();
  await expect(page).toHaveURL(/object=orders-object/);

  await page.goBack();
  await expect(page).not.toHaveURL(/object=orders-object/);
  await expect(opener).toBeFocused();
});
