import { expect, test, type Page, type Route } from "@playwright/test";

const originalSql = `-- customer order lookup
SELECT o.Id
FROM dbo.Orders AS o
LEFT JOIN dbo.Customers AS c ON c.Id = o.CustomerId;`;
const nolockSql = originalSql.replace("dbo.Customers AS c ON", "dbo.Customers AS c WITH (NOLOCK) ON");
const finalSql = nolockSql.replace("SELECT o.Id", "SELECT o.Id,\n    [o].[OrderDate]");
const span = { start_line: 1, start_column: 1, end_line: 1, end_column: 2, start_offset: 0, length: 1 };

const schema = {
  database: "Sales",
  tables: [
    { schema: "dbo", name: "Orders", type: "table", columns: [
      { name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true },
      { name: "CustomerId", data_type: "int", is_nullable: false, is_primary_key: false, is_identity: false },
      { name: "OrderDate", data_type: "datetime2", is_nullable: false, is_primary_key: false, is_identity: false },
    ] },
    { schema: "dbo", name: "Customers", type: "table", columns: [
      { name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true },
      { name: "Name", data_type: "nvarchar(200)", is_nullable: false, is_primary_key: false, is_identity: false },
    ] },
  ],
  foreign_keys: [{ name: "FK_Orders_Customers", from_schema: "dbo", from_table: "Orders", from_column: "CustomerId", to_schema: "dbo", to_table: "Customers", to_column: "Id" }],
  relationships: [{ id: "fk", name: "FK_Orders_Customers", from_schema: "dbo", from_table: "Orders", to_schema: "dbo", to_table: "Customers", column_mappings: [{ ordinal: 1, from_column: "CustomerId", to_column: "Id" }], source_nullable: false, source_unique: false, target_unique: true, trusted: true, cardinality: "many_to_one", evidence: "database_foreign_key" }],
  procedures: [],
};

function parsedDocument(sql: string, hasNolock: boolean, includeOrderDate = false) {
  return {
    source_hash: hasNolock ? "b".repeat(64) : "a".repeat(64),
    statement_type: "SelectStatement",
    read_only: true,
    lossless: true,
    supports_visual_projection_edits: true,
    parameters: [],
    nodes: [
      { id: "n1_o", type: "table", schema: "dbo", table: "Orders", alias: "o", is_joined: false, nolock_eligible: true, has_nolock: false, table_hints: [], span },
      { id: "n2_c", type: "table", schema: "dbo", table: "Customers", alias: "c", is_joined: true, nolock_eligible: true, has_nolock: hasNolock, table_hints: hasNolock ? ["NoLock"] : [], span },
    ],
    projections: [
      { id: "projection-1-33", ordinal: 1, expression: "o.Id", output_name: "Id", alias: null, is_wildcard: false, source_node_id: "n1_o", source_column: "Id", span },
      ...(includeOrderDate ? [{ id: "projection-2-40", ordinal: 2, expression: "[o].[OrderDate]", output_name: "OrderDate", alias: null, is_wildcard: false, source_node_id: "n1_o", source_column: "OrderDate", span }] : []),
    ],
    joins: [{ id: "join-1", join_type: "LEFT", source_node: "n1_o", target_node: "n2_c", condition: "c.Id = o.CustomerId", source_column: "CustomerId", target_column: "Id", predicates: [{ source_column: "CustomerId", target_column: "Id", operator: "=" }], target_has_nolock: hasNolock, span }],
    clauses: [],
  };
}

function parseResponse(sql: string) {
  const hasNolock = sql.includes("WITH (NOLOCK)");
  return {
    analyzer_version: "e2e",
    success: true,
    source_hash: hasNolock ? "b".repeat(64) : "a".repeat(64),
    document: parsedDocument(sql, hasNolock, sql.includes("OrderDate")),
    diagnostics: hasNolock ? [] : [{ code: "JOIN_NOLOCK_REQUIRED", severity: "warning", blocking: true, message: "Joined source dbo.Customers requires WITH (NOLOCK).", remediation: "Apply the required NOLOCK fix before running this query.", span }],
  };
}

function explorerContext() {
  return {
    provider: "sqlserver", server: "test-server", database: "Sales", databases: ["Sales"], indexed_databases: ["Sales"], schemas: ["dbo"],
    capabilities: { provider: "sqlserver", engine_version: "16.0", metadata_read: true, unsupported: [] },
    permissions: { metadata_read: true, profiling: false, sample_values: false, performance: false, export: true, annotate: true, share: false },
    cache: { snapshot_id: "snapshot", created_at: "2026-07-17T09:00:00Z", age_seconds: 1, fresh: true, stale: false, item_count: 2 },
    warnings: [], limits: { graph_nodes: 500, graph_edges: 1500, max_depth: 5 },
  };
}

async function baseRoute(route: Route): Promise<boolean> {
  const request = route.request();
  const path = new URL(request.url()).pathname;
  if (path === "/api/connections") { await route.fulfill({ json: [] }); return true; }
  if (path === "/api/connect") { await route.fulfill({ json: { success: true, message: "Connected", session_id: "session", server: "test-server", database: "Sales" } }); return true; }
  if (path === "/api/catalogue/context") {
    await route.fulfill({ json: {
      database: "Sales",
      object_count: schema.tables.length,
      column_count: schema.tables.reduce((total, table) => total + table.columns.length, 0),
      procedure_count: 0,
      large_database: false,
      catalogue_version: "e2e",
      page_size: 100,
    } });
    return true;
  }
  if (path === "/api/schema") { await route.fulfill({ json: schema }); return true; }
  if (path === "/api/schema-explorer/context") { await route.fulfill({ json: explorerContext() }); return true; }
  if (path === "/api/schema-explorer/search") { await route.fulfill({ json: { items: [], total: 0, partial: false, warnings: [], cache: { snapshot_id: "snapshot", fresh: true, stale: false }, permissions: { metadata_read: true } } }); return true; }
  return false;
}

async function connect(page: Page) {
  await page.goto("/");
  await page.getByRole("textbox", { name: "Server", exact: true }).fill("test-server");
  await page.getByRole("textbox", { name: "Username", exact: true }).fill("reader");
  await page.getByRole("textbox", { name: "Database", exact: true }).fill("Sales");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.locator(".cm-content").first()).toBeVisible();
}

function captureConsole(page: Page) {
  const messages: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" || message.type() === "warning") messages.push(`${message.type()}: ${message.text()}`);
  });
  page.on("pageerror", (error) => messages.push(`pageerror: ${error.message}`));
  return messages;
}

test("round-trips SQL, fixes NOLOCK, edits a column, validates, runs, and saves", async ({ page }) => {
  const consoleMessages = captureConsole(page);
  const editOperations: string[] = [];
  let runSql = "";
  let savedSql = "";
  let savedCreated = false;
  await page.route("**/api/**", async (route) => {
    if (await baseRoute(route)) return;
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const body = request.postData() ? request.postDataJSON() : undefined;
    if (path === "/api/query/parse") return route.fulfill({ json: parseResponse(body.sql) });
    if (path === "/api/query/edit") {
      editOperations.push(body.operation.type);
      const source = body.operation.type === "apply_nolock" ? nolockSql : finalSql;
      return route.fulfill({ json: { ...parseResponse(source), source, changed_ranges: [{ start_offset: 1, old_length: 0, new_length: 1 }] } });
    }
    if (path === "/api/query/validate") return route.fulfill({ json: { ...parseResponse(body.sql), status: "verified", server_validated: true, server_major_version: 16, compatibility_level: 160, output_columns: [] } });
    if (path === "/api/query-runs" && request.method() === "POST") {
      runSql = body.sql;
      return route.fulfill({ status: 202, json: {
        id: "run-1", status: "completed", columns: ["Id", "OrderDate"],
        row_count: 1, page_count: 1, truncated: false, truncation_reason: null,
        elapsed_ms: 2.4, error_code: "", message: "OK",
        created_at: "2026-07-17T09:30:00Z", updated_at: "2026-07-17T09:30:00Z",
        expires_at: "2026-07-17T09:35:00Z",
      } });
    }
    if (path === "/api/query-runs/run-1/pages") {
      return route.fulfill({ json: {
        run_id: "run-1", cursor: 0, next_cursor: null,
        columns: ["Id", "OrderDate"], rows: [[42, "2026-07-17T09:30:00"]],
      } });
    }
    if (path === "/api/queries/saved" && request.method() === "POST") { savedSql = body.sql; savedCreated = true; return route.fulfill({ status: 201, json: { id: "saved-1", name: body.name, database: "Sales", sql: body.sql, source_hash: "c".repeat(64), consistency_mode: body.consistency_mode, layout: body.layout, revision: 1, created_at: "2026-07-17T09:00:00Z", updated_at: "2026-07-17T09:00:00Z" } }); }
    if (path === "/api/queries/saved") return route.fulfill({ json: savedCreated ? [{ id: "saved-1", name: "Customer order lookup", database: "Sales", source_hash: "c".repeat(64), consistency_mode: "client_nolock", revision: 1, created_at: "2026-07-17T09:00:00Z", updated_at: "2026-07-17T09:00:00Z" }] : [] });
    if (path === "/api/queries/saved/saved-1") return route.fulfill({ json: { id: "saved-1", name: "Customer order lookup", database: "Sales", sql: savedSql, source_hash: "c".repeat(64), consistency_mode: "client_nolock", layout: {}, revision: 1, created_at: "2026-07-17T09:00:00Z", updated_at: "2026-07-17T09:00:00Z" } });
    return route.fulfill({ json: {} });
  });

  await connect(page);
  const editor = page.locator(".cm-content").first();
  await editor.click();
  await page.keyboard.insertText(originalSql);
  await page.getByRole("button", { name: "Apply", exact: true }).click();
  await expect(page.getByText(/requires WITH \(NOLOCK\)/).first()).toBeVisible();
  await page.getByRole("button", { name: "Fix NOLOCK" }).click();
  const orderDateRow = page.getByText("OrderDate", { exact: true }).last().locator("..");
  await orderDateRow.getByRole("checkbox").click();
  await expect.poll(() => editOperations).toEqual(["apply_nolock", "add_projection"]);
  await page.getByRole("button", { name: "Validate", exact: true }).click();
  await expect(page.getByText("DB verified")).toBeVisible();
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByText("42", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Save as", exact: true }).click();
  await page.getByLabel("Query name").fill("Customer order lookup");
  await page.getByRole("button", { name: "Save query" }).click();
  await expect(page.getByText(/Customer order lookup.*r1/)).toBeVisible();

  expect(runSql).toBe(finalSql);
  expect(savedSql).toBe(finalSql);
  expect(consoleMessages).toEqual([]);
});

test("Select all toggles to Deselect all for the complete table and empty output stays non-runnable", async ({ page }) => {
  const consoleMessages = captureConsole(page);
  let generatedColumns = 0;
  await page.route("**/api/**", async (route) => {
    if (await baseRoute(route)) return;
    const path = new URL(route.request().url()).pathname;
    const body = route.request().postData() ? route.request().postDataJSON() : undefined;
    if (path === "/api/generate-sql") {
      generatedColumns = body.canvas.columns.length;
      return route.fulfill({ json: { sql: `SELECT ${body.canvas.columns.map((column: { column: string }) => `[Orders].[${column.column}]`).join(", ")} FROM [dbo].[Orders];`, warnings: [] } });
    }
    return route.fulfill({ json: {} });
  });

  await connect(page);
  const table = page.getByText("dbo.Orders", { exact: true }).first().locator("..");
  await table.dragTo(page.locator(".react-flow").first(), { targetPosition: { x: 400, y: 250 } });
  const selectAll = page.getByRole("button", { name: "Select all", exact: true });
  await expect(selectAll).toBeVisible();
  await selectAll.click();
  await expect(page.getByRole("button", { name: "Deselect all", exact: true })).toBeVisible();
  await expect.poll(() => generatedColumns).toBe(3);
  await page.getByRole("button", { name: "Deselect all", exact: true }).click();
  await expect(page.getByRole("button", { name: "Select all", exact: true })).toBeVisible();
  await expect(page.getByText("At least one output column is required.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Run", exact: true })).toBeDisabled();
  expect(consoleMessages).toEqual([]);
});

test("small screens expose full-width Query Builder workspace views", async ({ page }) => {
  const consoleMessages = captureConsole(page);
  await page.route("**/api/**", async (route) => {
    if (await baseRoute(route)) return;
    return route.fulfill({ json: {} });
  });
  await connect(page);
  await page.setViewportSize({ width: 390, height: 760 });
  const workspace = page.getByRole("navigation", { name: "Query Builder workspace views" });
  await expect(workspace).toBeVisible();
  await workspace.getByRole("button", { name: "Schema", exact: true }).click();
  await expect(page.getByPlaceholder("Search tables, columns, SPs…")).toBeVisible();
  await workspace.getByRole("button", { name: "Options", exact: true }).click();
  await expect(page.getByText("Filters", { exact: true })).toBeVisible();
  await workspace.getByRole("button", { name: "SQL/Results", exact: true }).click();
  await expect(page.locator(".cm-content").first()).toBeVisible();
  await workspace.getByRole("button", { name: "Canvas", exact: true }).click();
  await expect(page.locator(".react-flow__pane")).toBeVisible();
  expect(consoleMessages).toEqual([]);
});

test("join edges stay anchored after filtering, scrolling, dragging, zooming, and resizing", async ({ page }) => {
  const consoleMessages = captureConsole(page);
  const wideSchema = {
    ...schema,
    tables: schema.tables.map((table) => table.name === "Orders" ? {
      ...table,
      columns: [...table.columns, { name: "TenantId", data_type: "int", is_nullable: false, is_primary_key: false, is_identity: false }, ...Array.from({ length: 18 }, (_, index) => ({ name: `ExtraColumn${index + 1}`, data_type: "int", is_nullable: true, is_primary_key: false, is_identity: false }))],
    } : table.name === "Customers" ? {
      ...table,
      columns: [...table.columns, { name: "TenantId", data_type: "int", is_nullable: false, is_primary_key: false, is_identity: false }],
    } : table),
    relationships: schema.relationships.map((relationship) => ({
      ...relationship,
      column_mappings: [
        ...relationship.column_mappings,
        { ordinal: 2, from_column: "TenantId", to_column: "TenantId" },
      ],
    })),
  };
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/schema") return route.fulfill({ json: wideSchema });
    if (await baseRoute(route)) return;
    if (path === "/api/generate-sql") return route.fulfill({ json: { sql: "SELECT [Orders].[Id] FROM [dbo].[Orders] INNER JOIN [dbo].[Customers] WITH (NOLOCK) ON [Orders].[CustomerId] = [Customers].[Id];", warnings: [] } });
    return route.fulfill({ json: {} });
  });
  await connect(page);
  const canvas = page.locator(".react-flow__pane").first();
  for (const name of ["Orders", "Customers"]) {
    await page.locator('[draggable="true"]').filter({ hasText: `dbo.${name}` }).first().dragTo(canvas, { targetPosition: { x: name === "Orders" ? 180 : 470, y: 260 } });
  }
  const suggestionPanel = page.locator("aside").filter({ hasText: "Recommended connections" });
  await expect(suggestionPanel).toBeVisible();
  await suggestionPanel.getByRole("button", { name: "Apply", exact: true }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(2);

  const expectAnchored = async (edgeIndex: number, sourceColumn: string, targetColumn: string) => {
    await expect.poll(async () => page.evaluate(({ edgeIndex, sourceColumn, targetColumn }) => {
        const path = document.querySelectorAll<SVGPathElement>(".react-flow__edge-path")[edgeIndex];
        const source = document.querySelector<HTMLElement>(`.react-flow__node[data-id="n1_Orders"] .react-flow__handle.source[data-handleid="__edge_source__${sourceColumn}"]`);
        const target = document.querySelector<HTMLElement>(`.react-flow__node[data-id="n2_Customers"] .react-flow__handle.target[data-handleid="__edge_target__${targetColumn}"]`);
        if (!path || !source || !target) return Number.POSITIVE_INFINITY;
        const matrix = path.getScreenCTM();
        if (!matrix) return Number.POSITIVE_INFINITY;
        const toScreen = (point: DOMPoint) => point.matrixTransform(matrix);
        const startPoint = path.getPointAtLength(0);
        const start = toScreen(new DOMPoint(startPoint.x, startPoint.y));
        const endPoint = path.getPointAtLength(path.getTotalLength());
        const end = toScreen(new DOMPoint(endPoint.x, endPoint.y));
        const distanceToRect = (point: DOMPoint, rect: DOMRect) => {
          const dx = Math.max(rect.left - point.x, 0, point.x - rect.right);
          const dy = Math.max(rect.top - point.y, 0, point.y - rect.bottom);
          return Math.hypot(dx, dy);
        };
        return Math.max(
          distanceToRect(start, source.getBoundingClientRect()),
          distanceToRect(end, target.getBoundingClientRect())
        );
      }, { edgeIndex, sourceColumn, targetColumn })
    ).toBeLessThanOrEqual(1.5);
  };

  const expectCompositeAnchored = async () => {
    await expectAnchored(0, "CustomerId", "Id");
    await expectAnchored(1, "TenantId", "TenantId");
  };

  await expectCompositeAnchored();
  const ordersNode = page.locator('.react-flow__node[data-id="n1_Orders"]');
  const columnRegion = ordersNode.getByRole("region", { name: "Columns in dbo.Orders" });
  await columnRegion.evaluate((element) => { element.scrollTop = element.scrollHeight; element.dispatchEvent(new Event("scroll")); });
  await page.waitForTimeout(50);
  await expectCompositeAnchored();
  await expect(ordersNode.locator('[data-sticky-join-anchor="CustomerId"]')).toBeVisible();
  const stickyAnchorInsideCard = await ordersNode.evaluate((element) => {
    const card = element.getBoundingClientRect();
    const anchor = element.querySelector<HTMLElement>('[data-handleid="__edge_source__CustomerId"]')?.getBoundingClientRect();
    return Boolean(anchor && anchor.top >= card.top && anchor.bottom <= card.bottom);
  });
  expect(stickyAnchorInsideCard).toBe(true);
  await ordersNode.getByRole("textbox", { name: "Search columns in Orders" }).fill("ExtraColumn18");
  await expect(ordersNode.getByText("CustomerId", { exact: true })).toBeVisible();
  await expectCompositeAnchored();
  const header = ordersNode.locator("div").first();
  const box = await header.boundingBox();
  if (!box) throw new Error("Orders node header is not visible.");
  await page.mouse.move(box.x + 80, box.y + 15);
  await page.mouse.down();
  await page.mouse.move(box.x + 160, box.y + 75, { steps: 6 });
  await page.mouse.up();
  await expectCompositeAnchored();
  const horizontalDivider = page.locator('[data-panel-resize-handle-id][data-panel-group-direction="horizontal"]').last();
  const dividerBox = await horizontalDivider.boundingBox();
  if (!dividerBox) throw new Error("The SQL/results panel divider is not visible.");
  await page.mouse.move(dividerBox.x + dividerBox.width / 2, dividerBox.y + 40);
  await page.mouse.down();
  await page.mouse.move(dividerBox.x - 70, dividerBox.y + 40, { steps: 5 });
  await page.mouse.up();
  await expectCompositeAnchored();
  await page.getByRole("button", { name: "Auto layout", exact: true }).click();
  await page.waitForTimeout(600);
  await expectCompositeAnchored();
  await page.getByRole("button", { name: /zoom in/i }).click();
  await expectCompositeAnchored();
  await page.setViewportSize({ width: 1100, height: 720 });
  await expectCompositeAnchored();
  expect(consoleMessages).toEqual([]);
});

test("adds selected tables atomically while preserving existing nodes and joins", async ({ page }) => {
  const bulkSchema = {
    ...schema,
    tables: [
      ...schema.tables,
      {
        schema: "dbo",
        name: "Products",
        type: "table",
        columns: [
          { name: "Id", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true },
          { name: "Name", data_type: "nvarchar(100)", is_nullable: false, is_primary_key: false, is_identity: false },
        ],
      },
    ],
  };
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/schema") return route.fulfill({ json: bulkSchema });
    if (await baseRoute(route)) return;
    if (path === "/api/generate-sql") {
      return route.fulfill({ json: { sql: "SELECT 1;", warnings: [] } });
    }
    return route.fulfill({ json: {} });
  });
  await connect(page);

  await page.getByRole("checkbox", { name: "Select dbo.Orders for bulk add" }).check();
  await page.getByRole("checkbox", { name: "Select dbo.Customers for bulk add" }).check();
  await page.getByRole("button", { name: "Add Selected Tables (2)" }).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(2);
  const suggestionPanel = page.locator("aside").filter({ hasText: "Recommended connections" });
  await suggestionPanel.getByRole("button", { name: "Apply", exact: true }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);

  const orders = page.locator('.react-flow__node[data-id$="_Orders"]');
  const customers = page.locator('.react-flow__node[data-id$="_Customers"]');
  const before = {
    orders: await orders.boundingBox(),
    customers: await customers.boundingBox(),
  };
  await page.getByRole("checkbox", { name: "Select dbo.Orders for bulk add" }).check();
  await page.getByRole("checkbox", { name: "Select dbo.Products for bulk add" }).check();
  await page.getByRole("button", { name: "Add Selected Tables (2)" }).click();

  await expect(page.locator(".react-flow__node")).toHaveCount(3);
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);
  await expect(page.getByText("Added 1 table; skipped 1 duplicate.")).toBeVisible();
  expect(await orders.boundingBox()).toEqual(before.orders);
  expect(await customers.boundingBox()).toEqual(before.customers);
  const productBox = await page.locator('.react-flow__node[data-id$="_Products"]').boundingBox();
  expect(productBox?.x).toBeGreaterThan(
    Math.max(before.orders?.x ?? 0, before.customers?.x ?? 0)
  );
});

test("previews and confirms selected-row updates and filtered deletes", async ({ page }) => {
  const mutations: Array<Record<string, unknown>> = [];
  let rowLoads = 0;
  const capabilities = {
    target: { schema: "dbo", table: "Orders" },
    columns: [
      { name: "Id", data_type: "int", is_nullable: false, max_length: null, numeric_precision: 10, numeric_scale: 0, is_identity: true, is_computed: false, is_generated: false, is_rowversion: false, editable: false },
      { name: "Status", data_type: "nvarchar", is_nullable: false, max_length: 20, numeric_precision: null, numeric_scale: null, is_identity: false, is_computed: false, is_generated: false, is_rowversion: false, editable: true },
      { name: "Description", data_type: "nvarchar", is_nullable: true, max_length: 100, numeric_precision: null, numeric_scale: null, is_identity: false, is_computed: false, is_generated: false, is_rowversion: false, editable: true },
    ],
    key_candidates: [["Id"]],
    selected_key: ["Id"],
    permissions: { select: true, update: true, delete: true },
  };
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (await baseRoute(route)) return;
    if (path === "/api/data-mutations/capabilities") {
      return route.fulfill({ json: capabilities });
    }
    if (path === "/api/data-mutations/rows") {
      rowLoads += 1;
      return route.fulfill({ json: {
        columns: ["Id", "Status"],
        rows: [{ Id: 1, Status: "open" }, { Id: 2, Status: "closed" }],
        key_columns: ["Id"],
        offset: 0,
        has_more: false,
      } });
    }
    if (path === "/api/data-mutations/preview") {
      const mutation = request.postDataJSON() as Record<string, unknown>;
      mutations.push(mutation);
      const update = mutation.operation === "update";
      return route.fulfill({ json: {
        confirmation_token: `confirmation-token-${mutation.operation}`,
        sql: update
          ? "UPDATE [dbo].[Orders]\nSET [Status] = @p1\nWHERE ([Id] = @p2);"
          : "DELETE FROM [dbo].[Orders]\nWHERE ([Id] = @p1);",
        parameters: update
          ? [{ name: "@p1", value: "processed", data_type: "nvarchar" }, { name: "@p2", value: 1, data_type: "int" }]
          : [{ name: "@p1", value: 2, data_type: "int" }],
        matched_count: 1,
        expires_at: "2030-01-01T00:00:00Z",
      } });
    }
    if (path === "/api/data-mutations/execute") {
      const body = request.postDataJSON() as { mutation: Record<string, unknown> };
      mutations.push(body.mutation);
      return route.fulfill({ json: {
        success: true,
        message: "1 record affected.",
        affected_count: 1,
        audit_id: `audit-${body.mutation.operation}`,
      } });
    }
    return route.fulfill({ json: {} });
  });
  await connect(page);
  await page.getByRole("button", { name: "Data changes" }).click();
  const dialog = page.getByRole("dialog", { name: "Data changes" });
  await expect(dialog.getByText("SQL Server permits this action.")).toBeVisible();
  const dialogBox = await dialog.boundingBox();
  expect(dialogBox?.width).toBeLessThanOrEqual(902);
  expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth + 1)).toBe(true);

  await dialog.locator("tbody input[type=checkbox]").first().check();
  await dialog.getByRole("button", { name: "Continue", exact: true }).click();
  await dialog.getByRole("searchbox", { name: "Search editable columns" }).fill("status");
  const statusColumn = dialog.getByRole("checkbox", { name: "Select Status for update" });
  await expect(statusColumn).toBeVisible();
  await expect(dialog.getByRole("checkbox", { name: "Select Description for update" })).toHaveCount(0);
  await statusColumn.check();
  await dialog.getByRole("textbox", { name: "New value for Status" }).fill("processed");
  await dialog.getByRole("button", { name: "Review update" }).click();
  await expect(dialog.getByText("record will be updated")).toBeVisible();
  await dialog.getByText("Technical SQL and parameter values").click();
  await expect(dialog.getByText("@p1 = processed")).toBeVisible();

  await dialog.getByRole("button", { name: "Continue to confirmation" }).click();
  const confirmation = page.getByRole("alertdialog", { name: "Confirm update" });
  await expect(confirmation.getByText("The database has not been changed yet.")).toBeVisible();
  expect(mutations).toHaveLength(1);
  await page.keyboard.press("Escape");
  await expect(confirmation).not.toBeVisible();
  await expect(dialog).toBeVisible();
  expect(mutations).toHaveLength(1);
  await dialog.getByRole("button", { name: "Continue to confirmation" }).click();
  await page.getByRole("alertdialog", { name: "Confirm update" })
    .getByRole("button", { name: "Yes, update 1 record" }).click();
  await expect(dialog.getByText("1 record affected.")).toBeVisible();

  await dialog.getByRole("button", { name: "Delete", exact: true }).click();
  await dialog.getByRole("button", { name: "Filter", exact: true }).click();
  await dialog.getByRole("button", { name: "Review delete" }).click();
  await expect(dialog.getByText("Add at least one filter. Unrestricted changes are not allowed.")).toBeVisible();
  await dialog.getByRole("button", { name: "Add filter" }).click();
  await dialog.getByPlaceholder("Value").fill("2");
  await dialog.getByRole("button", { name: "Review delete" }).click();
  await dialog.getByText("Technical SQL and parameter values").click();
  await expect(dialog.getByText("DELETE FROM [dbo].[Orders]", { exact: false })).toBeVisible();

  await dialog.getByRole("button", { name: "Continue to confirmation" }).click();
  const deleteConfirmation = page.getByRole("alertdialog", { name: "Confirm delete" });
  expect(mutations).toHaveLength(3);
  await deleteConfirmation.getByRole("button", { name: "Yes, delete 1 record" }).click();
  await expect.poll(() => rowLoads).toBeGreaterThanOrEqual(3);
  expect(mutations.map((mutation) => mutation.operation)).toEqual([
    "update", "update", "delete", "delete",
  ]);
});

for (const [kind, source] of [
  ["view", "CREATE VIEW dbo.OrderView AS SELECT Id FROM dbo.Orders;"],
  ["procedure", "CREATE PROCEDURE dbo.usp_Report AS SELECT Id FROM dbo.Orders;"],
] as const) {
  test(`rejects pasted ${kind} definitions without invoking a graph endpoint`, async ({ page }) => {
    const consoleMessages = captureConsole(page);
    const requestedPaths: string[] = [];
    await page.route("**/api/**", async (route) => {
      requestedPaths.push(new URL(route.request().url()).pathname);
      if (await baseRoute(route)) return;
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/query/parse") return route.fulfill({ status: 200, json: { analyzer_version: "e2e", success: false, source_hash: "a".repeat(64), document: null, diagnostics: [{ code: "READ_ONLY_SELECT_REQUIRED", severity: "error", blocking: true, message: "Query Builder accepts exactly one read-only SELECT statement.", remediation: "Open procedures and views in SP Diagram or enter a SELECT statement.", span }] } });
      return route.fulfill({ json: {} });
    });
    await connect(page);
    const editor = page.locator(".cm-content").first();
    await editor.click();
    await page.keyboard.insertText(source);
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    await expect(page.getByText("Query Builder accepts exactly one read-only SELECT statement.").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Run", exact: true })).toBeDisabled();
    expect(requestedPaths.some((path) => path.includes("object"))).toBe(false);
    expect(consoleMessages).toEqual([]);
  });
}
