import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";
import {
  desktopAiEnvironment,
  desktopFeatureEnvironment,
  findDeepLink,
  isPathInside,
  memoryLimits,
  quotePowerShell,
  restartBackoffMs,
  safeModeTrigger,
  sanitizeDiagnosticText,
  validateUpdateFeed,
  isNewerVersion,
} from "../src/runtime-utils.mjs";

test("deep links retain only supported same-PC schema parameters", () => {
  const result = findDeepLink([
    "visual-sql-builder://open?tab=schema-explorer&share=abc-123&evil=https%3A%2F%2Fexample.com",
  ]);
  assert.equal(result, "visual-sql-builder://open?tab=schema-explorer&share=abc-123");
});

test("unsafe deep-link values are discarded", () => {
  const result = findDeepLink([
    "visual-sql-builder://open?tab=schema-explorer&share=..%2F..%2Fsecret",
  ]);
  assert.equal(result, "visual-sql-builder://open?tab=schema-explorer");
});

test("desktop deep links retain the re-enabled profiler workspace", () => {
  const result = findDeepLink([
    "visual-sql-builder://open?tab=sp-profiler&object=dbo.usp_Test",
  ]);
  assert.equal(
    result,
    "visual-sql-builder://open?tab=sp-profiler&object=dbo.usp_Test",
  );
});

test("runtime process validation stays inside the packaged root", () => {
  const root = path.resolve("C:/Program Files/Visual SQL Builder/resources/runtime");
  assert.equal(isPathInside(path.join(root, "backend", "backend.exe"), root), true);
  assert.equal(isPathInside(path.resolve(root, "..", "other.exe"), root), false);
  assert.equal(isPathInside(root, root), false);
});

test("PowerShell arguments escape embedded quotes", () => {
  assert.equal(quotePowerShell("C:/Team's App/tool.exe"), "'C:/Team''s App/tool.exe'");
});

test("safe mode thresholds use bounded recent windows", () => {
  const now = 10_000_000;
  assert.match(safeModeTrigger({
    abnormalLaunches: [now - 500_000, now - 200_000, now - 10_000],
  }, now), /abnormal launches/i);
  assert.match(safeModeTrigger({
    rendererCrashes: [now - 200_000, now - 1_000],
  }, now), /renderer crashed/i);
  assert.equal(safeModeTrigger({
    abnormalLaunches: [now - 700_000, now - 10_000],
  }, now), "");
});

test("restart backoff is capped and deterministic", () => {
  assert.deepEqual([0, 1, 2, 3, 10].map(restartBackoffMs), [1000, 2000, 5000, 10000, 10000]);
});

test("memory limits follow the documented dynamic ceilings", () => {
  assert.deepEqual(memoryLimits(8 * 1024 ** 3), {
    softLimitBytes: 1024 ** 3,
    criticalLimitBytes: Math.floor(1.5 * 1024 ** 3),
  });
});

test("desktop enables the complete grounded AI workflow outside Safe Mode", () => {
  assert.deepEqual(desktopAiEnvironment(""), {
    AI_ASSISTANT_ENABLED: "true",
    AI_GROUNDED_ASSISTANT_ENABLED: "true",
    AI_READ_QUERY_ENABLED: "true",
  });
  assert.deepEqual(desktopAiEnvironment("recovery"), {
    AI_ASSISTANT_ENABLED: "false",
    AI_GROUNDED_ASSISTANT_ENABLED: "false",
    AI_READ_QUERY_ENABLED: "false",
  });
});

test("desktop exposes roadmap surfaces default-off while preserving risky capability ceilings", () => {
  assert.deepEqual(desktopFeatureEnvironment(""), {
    SCHEMA_EXPLORER_ENABLED: "true",
    SP_PROFILER_ENABLED: "true",
    VSB_ROADMAP_FEATURES_DEFAULT_ENABLED: "false",
    DAILY_WORKSPACE_V3_ENABLED: "true",
    RESULT_WORKBENCH_ENABLED: "true",
    QUERY_PARAMETERS_ENABLED: "true",
    QUERY_ACCURACY_GATE_ENABLED: "true",
    QUERY_PERFORMANCE_LAB_ENABLED: "true",
    QUERY_HISTORY_V2_ENABLED: "true",
    QUERY_AUTOMATION_ENABLED: "true",
    GLOBAL_NAVIGATION_ENABLED: "true",
    TEAM_QUERY_LIBRARY_ENABLED: "true",
    TEAM_IDENTITY_MODE: "unique_sql_principal",
    COMPLEX_VISUAL_SQL_ENABLED: "true",
    SP_REGRESSION_TESTING_ENABLED: "true",
    QUERY_ACCURACY_OBSERVATION_ENABLED: "false",
    QUERY_PERFORMANCE_ACTUAL_PLAN_ENABLED: "false",
    QUERY_AUTOMATION_PRODUCTION_ENABLED: "false",
    SP_REGRESSION_VALUE_ASSERTIONS_ENABLED: "false",
    SP_PROFILER_ALLOW_COMMIT: "false",
  });
  const safeMode = desktopFeatureEnvironment("recovery");
  assert.equal(safeMode.VSB_ROADMAP_FEATURES_DEFAULT_ENABLED, "false");
  assert.equal(safeMode.TEAM_QUERY_LIBRARY_ENABLED, "false");
  assert.equal(safeMode.TEAM_IDENTITY_MODE, "none");
});

test("diagnostics redact credentials, user paths, and bearer tokens", () => {
  const clean = sanitizeDiagnosticText(
    "Server=db01;Password=hunter2 C:\\Users\\alice\\AppData Bearer abc.def token=secret",
  );
  assert.doesNotMatch(clean, /hunter2|alice|abc\.def|token=secret/i);
  assert.match(clean, /\[REDACTED\]/);
});

test("update feeds require HTTPS and an allow-listed host", () => {
  assert.equal(
    validateUpdateFeed("https://updates.example.com/vsb/", ["updates.example.com"]),
    "https://updates.example.com/vsb/",
  );
  assert.throws(() => validateUpdateFeed("http://updates.example.com/vsb/", ["updates.example.com"]), /HTTPS/);
  assert.throws(() => validateUpdateFeed("https://evil.example/vsb/", ["updates.example.com"]), /allow-listed/);
});

test("portable update versions compare numeric release segments", () => {
  assert.equal(isNewerVersion("1.2.0", "1.1.9"), true);
  assert.equal(isNewerVersion("1.10.0", "1.9.9"), true);
  assert.equal(isNewerVersion("1.0.0", "1.0.0"), false);
  assert.equal(isNewerVersion("0.9.9", "1.0.0"), false);
});
