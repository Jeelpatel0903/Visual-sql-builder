import { expect, test, type Route } from "@playwright/test";

test.describe.configure({ retries: 0 });

test("large-catalog palette open and cached search stay within budgets", async ({
  page,
}) => {
  test.skip(
    process.env.RUN_GLOBAL_NAVIGATION_PERF !== "1",
    "reference desktop performance acceptance is opt-in"
  );
  const tables = Array.from({ length: 5_000 }, (_, index) => ({
    schema: index % 2 ? "sales" : "archive",
    name: `Orders_${index.toString().padStart(5, "0")}`,
    type: "table",
    columns: [
      {
        name: "OrderId",
        data_type: "bigint",
        is_nullable: false,
        is_primary_key: true,
        is_identity: true,
      },
    ],
  }));
  const feature = (
    key: string,
    label: string,
    tab: string,
    enabled = true
  ) => ({
    key,
    label,
    tab,
    enabled,
    default_enabled: false,
    available: true,
  });

  await page.route("**/api/**", async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/connections") {
      await route.fulfill({ json: [] });
    } else if (path === "/api/connect") {
      await route.fulfill({
        json: {
          success: true,
          message: "Connected",
          session_id: "session",
          server: "test-server",
          database: "Sales",
        },
      });
    } else if (path === "/api/features/preferences") {
      await route.fulfill({
        json: {
          user: {
            key: "owner",
            display_name: "Owner",
            database_user: "owner",
            server: "test-server",
          },
          features: [
            feature("query_builder", "Query Builder", "builder"),
            feature(
              "global_navigation", "Global Navigation", "builder"
            ),
            feature(
              "schema_explorer", "Schema Explorer", "schema-explorer"
            ),
          ],
        },
      });
    } else if (path === "/api/catalogue/context") {
      await route.fulfill({
        json: {
          database: "Sales",
          object_count: tables.length,
          column_count: tables.length,
          procedure_count: 0,
          large_database: true,
          catalogue_version: "perf",
          page_size: 100,
        },
      });
    } else if (path === "/api/schema") {
      await route.fulfill({
        json: {
          database: "Sales",
          tables,
          foreign_keys: [],
          relationships: [],
          procedures: [],
        },
      });
    } else if (path === "/api/schema-explorer/search") {
      const q = url.searchParams.get("q") ?? "";
      if (q === "slow") {
        await new Promise((resolve) => setTimeout(resolve, 750));
      }
      await route.fulfill({
        json: {
          items: Array.from({ length: 50 }, (_, index) => ({
            id: `${q || "orders"}-${index}`,
            qualified_name: `sales.Orders_${index
              .toString().padStart(5, "0")}`,
            kind: "table",
            database: "Sales",
            highlights: ["cached"],
          })),
          total: 5_000,
          partial: false,
          warnings: [],
          cache: {
            snapshot_id: "perf-snapshot",
            fresh: true,
            stale: false,
          },
          permissions: { metadata_read: true },
        },
      });
    } else if (path === "/api/queries/saved") {
      await route.fulfill({ json: [] });
    } else {
      await route.fulfill({ json: {} });
    }
  });

  await page.goto("/");
  await page.getByRole("textbox", { name: "Server", exact: true })
    .fill("test-server");
  await page.getByRole("textbox", { name: "Username", exact: true })
    .fill("owner");
  await page.getByRole("textbox", { name: "Database", exact: true })
    .fill("Sales");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const opener = page.getByRole("button", {
    name: "Open global command palette",
  });
  await expect(opener).toBeVisible();
  await page.evaluate(() => new Promise<void>((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
  }));
  const openedIn = await page.evaluate(async () => {
    const trigger = document.querySelector<HTMLElement>(
      '[aria-label="Open global command palette"]'
    );
    if (!trigger) throw new Error("Global navigation trigger is missing.");
    const started = performance.now();
    trigger.click();
    for (let frame = 0; frame < 120; frame += 1) {
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
      if (document.querySelector('[role="dialog"]')) {
        return performance.now() - started;
      }
    }
    throw new Error("Global navigation dialog did not mount within 120 frames.");
  });
  await expect(
    page.getByRole("dialog", { name: "Global navigation" })
  ).toBeVisible();
  expect(openedIn).toBeLessThan(100);

  const search = page.getByPlaceholder(
    "Search actions, workspaces, objects, or columns"
  );
  await search.fill("slow");
  await page.waitForTimeout(90);
  const searchedIn = await page.evaluate(async () => {
    const input = document.querySelector<HTMLInputElement>(
      'input[placeholder="Search actions, workspaces, objects, or columns"]'
    );
    if (!input) throw new Error("Global navigation search input is missing.");
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype, "value"
    )?.set;
    if (!setter) throw new Error("The native input value setter is unavailable.");
    const started = performance.now();
    setter.call(input, "orders");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    for (let frame = 0; frame < 120; frame += 1) {
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
      const found = [...document.querySelectorAll<HTMLElement>('[role="option"]')]
        .some((item) => /sales\.Orders_00000/i.test(item.innerText));
      if (found) return performance.now() - started;
    }
    throw new Error("Cached catalog result did not render within 120 frames.");
  });
  await expect(
    page.getByRole("option", { name: /sales\.Orders_00000/i })
  ).toBeVisible();
  expect(searchedIn).toBeLessThan(200);
  await page.waitForTimeout(800);
  await expect(search).toHaveValue("orders");
});
