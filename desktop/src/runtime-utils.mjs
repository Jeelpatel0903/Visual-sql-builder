import path from "node:path";

export function isPathInside(candidate, parent) {
  const relative = path.relative(path.resolve(parent), path.resolve(candidate));
  return relative !== "" && !relative.startsWith("..") && !path.isAbsolute(relative);
}

export function findDeepLink(args, protocol = "visual-sql-builder") {
  for (const argument of args) {
    if (typeof argument !== "string" || !argument.toLowerCase().startsWith(`${protocol}://`)) continue;
    try {
      const value = new URL(argument);
      if (value.protocol !== `${protocol}:`) continue;
      const safe = new URL(`${protocol}://open`);
      const tab = value.searchParams.get("tab");
      if (["schema-explorer", "sp-profiler"].includes(tab)) {
        safe.searchParams.set("tab", tab);
      }
      for (const key of ["share", "layout", "object"]) {
        const item = value.searchParams.get(key);
        if (item && item.length <= 512 && /^[\w:.-]+$/.test(item)) safe.searchParams.set(key, item);
      }
      return safe.toString();
    } catch {
      return null;
    }
  }
  return null;
}

export function quotePowerShell(value) {
  return `'${String(value).replaceAll("'", "''")}'`;
}

export function recentTimestamps(values, windowMs, now = Date.now()) {
  if (!Array.isArray(values)) return [];
  return values
    .filter((value) => Number.isFinite(value) && value >= now - windowMs && value <= now + 60_000)
    .sort((left, right) => left - right);
}

export function safeModeTrigger(state, now = Date.now()) {
  const abnormalLaunches = recentTimestamps(state?.abnormalLaunches, 10 * 60_000, now);
  if (abnormalLaunches.length >= 3) return "Three abnormal launches occurred within ten minutes.";
  const rendererCrashes = recentTimestamps(state?.rendererCrashes, 5 * 60_000, now);
  if (rendererCrashes.length >= 2) return "The renderer crashed twice within five minutes.";
  if (state?.sqliteRecoveryFailed === true) return "SQLite recovery could not restore a verified database.";
  if (state?.criticalMemoryRepeats >= 2) return "The application repeatedly reached the critical memory limit.";
  if (state?.gpuFailureRepeats >= 2) return "The GPU process repeatedly failed.";
  return "";
}

export function restartBackoffMs(attempt) {
  return [1_000, 2_000, 5_000, 10_000][Math.max(0, Math.min(3, Number(attempt) || 0))];
}

export function memoryLimits(totalPhysicalBytes) {
  const total = Math.max(512 * 1024 * 1024, Number(totalPhysicalBytes) || 0);
  return {
    softLimitBytes: Math.min(1024 ** 3, Math.floor(total * 0.15)),
    criticalLimitBytes: Math.min(Math.floor(1.5 * 1024 ** 3), Math.floor(total * 0.25)),
  };
}

export function desktopAiEnvironment(safeModeReason = "") {
  const enabled = safeModeReason ? "false" : "true";
  return {
    AI_ASSISTANT_ENABLED: enabled,
    AI_GROUNDED_ASSISTANT_ENABLED: enabled,
    AI_READ_QUERY_ENABLED: enabled,
  };
}

export function desktopFeatureEnvironment(safeModeReason = "") {
  const enabled = safeModeReason ? "false" : "true";
  return {
    SCHEMA_EXPLORER_ENABLED: enabled,
    SP_PROFILER_ENABLED: enabled,
    VSB_ROADMAP_FEATURES_DEFAULT_ENABLED: "false",
    DAILY_WORKSPACE_V3_ENABLED: enabled,
    RESULT_WORKBENCH_ENABLED: enabled,
    QUERY_PARAMETERS_ENABLED: enabled,
    QUERY_ACCURACY_GATE_ENABLED: enabled,
    QUERY_PERFORMANCE_LAB_ENABLED: enabled,
    QUERY_HISTORY_V2_ENABLED: enabled,
    QUERY_AUTOMATION_ENABLED: enabled,
    GLOBAL_NAVIGATION_ENABLED: enabled,
    TEAM_QUERY_LIBRARY_ENABLED: enabled,
    TEAM_IDENTITY_MODE: safeModeReason ? "none" : "unique_sql_principal",
    COMPLEX_VISUAL_SQL_ENABLED: enabled,
    SP_REGRESSION_TESTING_ENABLED: enabled,
    // These capabilities execute additional database work or retain value
    // assertions. They remain separate opt-ins even in the all-features build.
    QUERY_ACCURACY_OBSERVATION_ENABLED: "false",
    QUERY_PERFORMANCE_ACTUAL_PLAN_ENABLED: "false",
    QUERY_AUTOMATION_PRODUCTION_ENABLED: "false",
    SP_REGRESSION_VALUE_ASSERTIONS_ENABLED: "false",
    SP_PROFILER_ALLOW_COMMIT: "false",
  };
}

export function sanitizeDiagnosticText(value) {
  return String(value)
    .replace(/(password|pwd|token|secret|encryption[_ -]?key)\s*[:=]\s*[^\s,;]+/gi, "$1=[REDACTED]")
    .replace(/(Data Source|Server|Initial Catalog|Database|User ID|UID)\s*=\s*[^;\r\n]+/gi, "$1=[REDACTED]")
    .replace(/[A-Za-z]:\\Users\\[^\\\r\n]+/gi, "%USERPROFILE%")
    .replace(/\bBearer\s+[A-Za-z0-9._~+/-]+=*/gi, "Bearer [REDACTED]")
    .slice(0, 2_000_000);
}

export function validateUpdateFeed(value, allowedHosts) {
  const url = new URL(value);
  if (url.protocol !== "https:") throw new Error("The production update feed must use HTTPS.");
  const allowed = new Set((allowedHosts || []).map((host) => String(host).trim().toLowerCase()).filter(Boolean));
  if (!allowed.has(url.hostname.toLowerCase())) throw new Error("The update feed host is not allow-listed.");
  return url.toString();
}

export function isNewerVersion(candidate, current) {
  const parse = (value) => String(value)
    .split("-")[0]
    .split(".")
    .map((part) => Number.parseInt(part, 10) || 0);
  const left = parse(candidate);
  const right = parse(current);
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    if ((left[index] || 0) !== (right[index] || 0)) {
      return (left[index] || 0) > (right[index] || 0);
    }
  }
  return false;
}
