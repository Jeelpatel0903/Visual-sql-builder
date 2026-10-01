/** Shared browser/packaged-renderer regression. API fixtures never execute SQL. */
export async function runSpSwitchScenario(page, expect) {
  const errors = [];
  const onError = (error) => errors.push(error.message);
  page.on("pageerror", onError);
  let releaseSource;
  let releaseExecution;
  let sourceStarted = false;
  let executionStarted = false;
  let delaySource = true;
  let executionCalls = 0;
  const sourceGate = new Promise((resolve) => { releaseSource = resolve; });
  const executionGate = new Promise((resolve) => { releaseExecution = resolve; });
  const connection = { success: true, session_id: "sp-switch-fixture", server: "fixture", database: "Sales", databases: ["Sales"] };
  const handler = async (route) => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;
    let json = {};
    if (pathname === "/api/connect" || pathname === "/api/session") json = connection;
    else if (pathname === "/api/connections") json = [];
    else if (pathname === "/api/features/preferences") json = {
      user: { key: "fixture", display_name: "Fixture", database_user: "reader", server: "fixture" },
      features: [["query_builder", "builder"], ["sp_diagram", "sp"], ["sp_viewer", "sp-viewer"]].map(([key, tab]) => ({ key, label: key, tab, enabled: true, available: true, default_enabled: true })),
    };
    else if (pathname === "/api/catalogue/context") json = { database: "Sales", large_database: false, page_size: 100 };
    else if (pathname === "/api/schema") json = { database: "Sales", tables: [], foreign_keys: [], procedures: ["usp_GetFirst", "usp_GetSecond"].map((name) => ({ schema: "dbo", name, created: null, modified: null })) };
    else if (pathname === "/api/sp/execute") {
      executionCalls += 1;
      if (executionCalls === 1) {
        executionStarted = true;
        await executionGate;
        json = { success: true, message: "OBSOLETE EXECUTION", columns: ["Id"], rows: [[999]], rowcount: 1, messages: [] };
      } else json = { success: true, message: "Current execution", columns: ["Id", "Id"], rows: Array.from({ length: 2000 }, (_, i) => [i, null]), rowcount: 2000, truncated: true, messages: [] };
    } else if (pathname.startsWith("/api/sp/")) {
      const name = decodeURIComponent(pathname.slice("/api/sp/".length));
      if (name === "dbo.usp_GetSecond" && delaySource) {
        sourceStarted = true;
        await sourceGate;
      }
      json = { schema: "dbo", name, definition: "SELECT 1;" };
    } else if (pathname === "/api/parse-sp") {
      json = { name: request.postDataJSON().name, params: [], nodes: [{ id: "start", type: "start", label: "Start", detail: "", tables: [] }], edges: [] };
    }
    await route.fulfill({ json }).catch((error) => {
      // Chromium can drop a route whose fetch was cancelled during a switch.
      if (!/interception|Invalid InterceptionId|Target closed|already handled/i.test(String(error))) throw error;
    });
  };
  await page.route("**/api/**", handler);
  try {
    await page.getByRole("tab", { name: "Connection", exact: true }).click();
    await page.getByLabel("Server", { exact: true }).fill("fixture");
    await page.getByLabel("Username", { exact: true }).fill("reader");
    await page.getByLabel("Password", { exact: true }).fill("fixture");
    await page.getByLabel("Database", { exact: true }).fill("Sales");
    await page.getByRole("button", { name: "Connect", exact: true }).click();
    await page.getByRole("tab", { name: "SP Diagram", exact: true }).click();
    const first = page.getByRole("button", { name: /dbo\.usp_GetFirst/ });
    const second = page.getByRole("button", { name: /dbo\.usp_GetSecond/ });
    await first.click();
    await page.getByRole("button", { name: "Run", exact: true }).click();
    const run = page.getByRole("button", { name: "Run Procedure", exact: true });
    await expect(run).toBeEnabled();
    await second.click();
    await expect.poll(() => sourceStarted).toBe(true);
    await expect(page.getByText("Loading procedure parameters...")).toBeVisible();
    await expect(run).toHaveCount(0);
    await first.click();
    releaseSource();
    delaySource = false;
    await expect(run).toBeEnabled();
    await run.click();
    await expect.poll(() => executionStarted).toBe(true);
    await expect(run).toBeDisabled();
    await second.click();
    await expect(run).toBeEnabled();
    releaseExecution();
    await run.click();
    await expect(page.getByText("Current execution", { exact: true })).toBeVisible();
    await expect(page.getByText("OBSOLETE EXECUTION", { exact: true })).toHaveCount(0);
    await expect(page.getByText(/Results truncated/)).toBeVisible();
    const results = page.getByRole("region", { name: "Procedure results" });
    await expect(results.getByRole("columnheader", { name: "Id", exact: true })).toHaveCount(2);
    await expect(results.getByText("NULL", { exact: true }).first()).toBeVisible();
    expect(await results.getByRole("row").count()).toBeLessThan(60);
    await results.evaluate((element) => { element.scrollTop = element.scrollHeight; });
    await expect(results.getByText("1999", { exact: true })).toBeVisible();
    await expect(page.getByText("SP Diagram could not render this object")).toHaveCount(0);
    expect(errors).toEqual([]);
    await page.screenshot({ path: "test-results/sp-switch-results.png", fullPage: true });
  } finally {
    releaseSource();
    releaseExecution();
    await page.unroute("**/api/**", handler);
    page.off("pageerror", onError);
  }
}
