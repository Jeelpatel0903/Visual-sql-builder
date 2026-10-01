import { _electron as electron, expect, test } from "@playwright/test";
import { spawn } from "node:child_process";
import { access, mkdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { runSpSwitchScenario } from "../../frontend/e2e/sp-switch-scenario.mjs";

const desktopDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const desktopVersion = JSON.parse(
  await readFile(path.join(desktopDir, "package.json"), "utf8"),
).version;
const packaged = process.env.VSB_E2E_PACKAGED === "true";
const electronExecutable = packaged
  ? path.join(desktopDir, process.env.VSB_RELEASE_DIR || "release", "win-unpacked", "Visual SQL Builder.exe")
  : undefined;
const playwrightElectronLoader = path.join(
  desktopDir, "node_modules", "playwright-core", "lib", "server", "electron", "loader.js"
);
// Playwright automatically injects its readiness loader when it resolves the
// development Electron binary. A custom packaged executable needs the same
// preload explicitly or its BrowserWindow events cannot be observed.
const applicationArguments = packaged
  ? ["-r", playwrightElectronLoader]
  : [desktopDir];
const localAppData = path.join(desktopDir, ".cache", "e2e-localappdata");
const userRoot = path.join(localAppData, "Visual SQL Builder");

let electronApp;
let page;
let launchEnvironment;
let splashDurationMs;
const rendererErrors = [];

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  if (electronExecutable) await access(electronExecutable);
  await rm(localAppData, { recursive: true, force: true });
  await mkdir(localAppData, { recursive: true });
  launchEnvironment = { ...process.env, LOCALAPPDATA: localAppData };
  delete launchEnvironment.ELECTRON_RUN_AS_NODE;
  electronApp = await electron.launch({
    ...(electronExecutable ? { executablePath: electronExecutable } : {}),
    args: applicationArguments,
    cwd: desktopDir,
    env: launchEnvironment,
  });
  // Cold Windows launches may spend time in SmartScreen/antivirus inspection of
  // the bundled backend and parser before Electron emits its first window.
  const firstWindow = await electronApp.firstWindow({ timeout: 90_000 });
  if ((await firstWindow.title()) === "Visual SQL Builder — Starting") {
    const splashObservedAt = Date.now();
    await expect(firstWindow.getByRole("heading", { name: "Visual SQL Builder" })).toBeVisible();
    await expect(firstWindow.getByText("Preparing your workspace")).toBeVisible();
    page = await electronApp.waitForEvent("window", {
      predicate: (candidate) => candidate !== firstWindow,
      timeout: 90_000,
    });
    await firstWindow.waitForEvent("close");
    splashDurationMs = Date.now() - splashObservedAt;
  } else {
    page = firstWindow;
  }
  page.on("pageerror", (error) => rendererErrors.push(error.message));
  await page.getByRole("tab", { name: "Connection", exact: true }).waitFor();
});

test.afterAll(async () => {
  await electronApp?.close();
  const log = await readFile(path.join(userRoot, "logs", "desktop.log"), "utf8");
  expect(log).toContain("Desktop runtime stopped.");
  expect(log).not.toContain("Force-stopping");
});

test("desktop host exposes only the read-only bridge and loopback UI", async () => {
  await expect(page).toHaveTitle("Visual SQL Builder");
  const runtime = await page.evaluate(() => ({
    apiBaseUrl: window.vsbDesktop.apiBaseUrl,
    appVersion: window.vsbDesktop.appVersion,
    isPackaged: window.vsbDesktop.isPackaged,
    processType: typeof window.process,
    requireType: typeof window.require,
    url: window.location.href,
  }));
  expect(runtime.apiBaseUrl).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/);
  expect(runtime.appVersion).toBe(desktopVersion);
  expect(runtime.isPackaged).toBe(packaged);
  expect(runtime.processType).toBe("undefined");
  expect(runtime.requireType).toBe("undefined");
  expect(new URL(runtime.url).hostname).toBe("127.0.0.1");

  const unauthorized = await fetch(`${runtime.apiBaseUrl}/api/health`);
  expect(unauthorized.status).toBe(401);
});

test("startup splash remains visible for the branded animation", async () => {
  expect(splashDurationMs).toBeGreaterThanOrEqual(4_000);
});

test("default and required application areas match the shared feature registry", async () => {
  const labels = [
    "Connection",
    "Query Builder",
    "SP Diagram",
    "SP Viewer",
    "SP Profiler",
    "Feature Settings",
  ];
  for (const label of labels) {
    await expect(page.getByRole("tab", { name: label, exact: true })).toBeVisible();
  }
  for (const label of ["SP Builder", "Schema Explorer", "Insights"]) {
    await expect(page.getByRole("tab", { name: label, exact: true })).toHaveCount(0);
  }
});

test("profiler workspace is available in the desktop renderer", async () => {
  await page.getByRole("tab", { name: "SP Profiler", exact: true }).click();
  await expect(page.getByText("Stored Procedure Profiler")).toBeVisible();
  await expect(page.getByText("The current workspace hit a rendering error")).toHaveCount(0);
  expect(rendererErrors).toEqual([]);
  await page.getByRole("tab", { name: "Connection", exact: true }).click();
});

test("roadmap workspaces are available but disabled by default", async () => {
  const roadmapFeatures = [
    "Daily Workspace V3",
    "Result Workbench",
    "Typed Query Parameters",
    "Query Accuracy Gate",
    "Query Performance Lab",
    "Semantic Query History",
    "Read-only Query Automation",
    "Global Navigation",
    "Team Query Library",
    "Complex Visual SQL",
    "SP Regression Testing",
  ];
  await page.getByRole("tab", { name: "Feature Settings", exact: true }).click();
  for (const label of roadmapFeatures) {
    const feature = page.getByRole("checkbox", {
      name: `${label} Disabled by default`,
      exact: true,
    });
    await expect(feature).toBeVisible();
    await expect(feature).not.toBeChecked();
  }
  await page.getByRole("tab", { name: "Connection", exact: true }).click();
});

test("a second launch reuses the window and guards a disabled-feature deep link", async () => {
  await new Promise((resolve, reject) => {
    const second = spawn(
      electronExecutable ?? path.join(desktopDir, "node_modules", "electron", "dist", "electron.exe"),
      [
        ...(packaged ? [] : [desktopDir]),
        "visual-sql-builder://open?tab=schema-explorer&share=e2e-token",
      ],
      { cwd: desktopDir, env: launchEnvironment, windowsHide: true },
    );
    second.once("error", reject);
    second.once("exit", (code) => code === 0 ? resolve() : reject(new Error(`second instance exited with ${code}`)));
  });
  await expect(page.getByRole("tab", { name: "Feature Settings", exact: true })).toHaveAttribute("aria-selected", "true");
  expect(electronApp.windows()).toHaveLength(1);
  await page.getByRole("tab", { name: "Connection", exact: true }).click();
});

for (const [width, height] of [[1366, 768], [1920, 1080]]) {
  test(`connection screen remains pixel-stable at ${width}x${height}`, async () => {
    const browserWindow = await electronApp.browserWindow(page);
    await browserWindow.evaluate((win, size) => win.setContentSize(size.width, size.height), { width, height });
    await page.waitForTimeout(300);
    await expect(page).toHaveScreenshot(`connection-${width}x${height}.png`, { fullPage: true });
  });
}

test("desktop user state stays in the isolated LocalAppData directory", async () => {
  await access(path.join(userRoot, "config", "encryption-key.bin"));
  await access(path.join(userRoot, "data", "app.db"));
  await access(path.join(userRoot, "logs", "desktop.log"));
});

test("packaged Run tab survives rapid procedure switches and cancelled requests", async () => {
  await runSpSwitchScenario(page, expect);
  expect(rendererErrors).toEqual([]);
});
