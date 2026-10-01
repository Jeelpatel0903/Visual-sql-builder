import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.PLAYWRIGHT_BASE_URL || "http://localhost:3000";
const defaultWebServerCommand = process.platform === "win32"
  ? "powershell -NoProfile -Command \"$env:NO_COLOR=$null; npm run dev\""
  : "env -u NO_COLOR npm run dev";
const webServerCommand = process.env.PLAYWRIGHT_WEB_SERVER_COMMAND || defaultWebServerCommand;
const webServerEnv = { ...process.env };
delete webServerEnv.NO_COLOR;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: process.env.CI ? 2 : 4,
  retries: 0,
  reporter: "list",
  expect: {
    timeout: 10_000,
  },
  use: {
    baseURL,
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chrome",
      use: { ...devices["Desktop Chrome"], channel: "chrome" },
    },
  ],
  webServer: {
    command: webServerCommand,
    env: {
      ...webServerEnv,
      NEXT_PUBLIC_SCHEMA_EXPLORER_ENABLED: "true",
      NEXT_PUBLIC_SP_PROFILER_ENABLED: "true",
      NEXT_PUBLIC_ROADMAP_FEATURES_DEFAULT_ENABLED: "false",
      NEXT_PUBLIC_GLOBAL_NAVIGATION_ENABLED: "true",
      NEXT_PUBLIC_DAILY_WORKSPACE_V3_ENABLED: "true",
      NEXT_PUBLIC_RESULT_WORKBENCH_ENABLED: "true",
      NEXT_PUBLIC_QUERY_PARAMETERS_ENABLED: "true",
      NEXT_PUBLIC_QUERY_ACCURACY_GATE_ENABLED: "true",
      NEXT_PUBLIC_QUERY_PERFORMANCE_LAB_ENABLED: "true",
      NEXT_PUBLIC_QUERY_HISTORY_V2_ENABLED: "true",
      NEXT_PUBLIC_QUERY_AUTOMATION_ENABLED: "true",
      NEXT_PUBLIC_TEAM_QUERY_LIBRARY_ENABLED: "true",
      NEXT_PUBLIC_COMPLEX_VISUAL_SQL_ENABLED: "true",
      NEXT_PUBLIC_SP_REGRESSION_TESTING_ENABLED: "true",
    },
    url: baseURL,
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
