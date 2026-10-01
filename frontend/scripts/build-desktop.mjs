import { spawn } from "node:child_process";
import { rm } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const outputDir = join(frontendDir, "out");
await rm(outputDir, { recursive: true, force: true });

const nextBin = join(frontendDir, "node_modules", "next", "dist", "bin", "next");
const child = spawn(process.execPath, [nextBin, "build"], {
  cwd: frontendDir,
  stdio: "inherit",
  env: {
    ...process.env,
    VSB_DESKTOP_BUILD: "true",
    // With Next.js 15 static export, the custom distDir is itself the export
    // directory. Keep it at the packaging contract used by Electron/FastAPI.
    NEXT_DIST_DIR: "out",
    NEXT_PUBLIC_SCHEMA_EXPLORER_ENABLED: "true",
    NEXT_PUBLIC_AI_ASSISTANT_ENABLED: "true",
    NEXT_PUBLIC_SP_PROFILER_ENABLED: "true",
    NEXT_PUBLIC_ROADMAP_FEATURES_DEFAULT_ENABLED: "false",
    NEXT_PUBLIC_DAILY_WORKSPACE_V3_ENABLED: "true",
    NEXT_PUBLIC_RESULT_WORKBENCH_ENABLED: "true",
    NEXT_PUBLIC_QUERY_PARAMETERS_ENABLED: "true",
    NEXT_PUBLIC_QUERY_ACCURACY_GATE_ENABLED: "true",
    NEXT_PUBLIC_QUERY_PERFORMANCE_LAB_ENABLED: "true",
    NEXT_PUBLIC_QUERY_HISTORY_V2_ENABLED: "true",
    NEXT_PUBLIC_QUERY_AUTOMATION_ENABLED: "true",
    NEXT_PUBLIC_GLOBAL_NAVIGATION_ENABLED: "true",
    NEXT_PUBLIC_TEAM_QUERY_LIBRARY_ENABLED: "true",
    NEXT_PUBLIC_COMPLEX_VISUAL_SQL_ENABLED: "true",
    NEXT_PUBLIC_SP_REGRESSION_TESTING_ENABLED: "true",
  },
});

const exitCode = await new Promise((resolveExit, reject) => {
  child.once("error", reject);
  child.once("exit", (code) => resolveExit(code ?? 1));
});
if (exitCode !== 0) process.exit(exitCode);
