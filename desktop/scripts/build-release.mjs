import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const scriptsDir = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(scriptsDir, "..");
const signed = process.argv.includes("--signed");
const skipRuntime = process.argv.includes("--skip-runtime");
const env = { ...process.env, VSB_SIGNED_BUILD: signed ? "true" : "false" };
const releaseDir = path.resolve(
  desktopDir,
  process.env.VSB_RELEASE_DIR || "release",
);
const releaseRelative = path.relative(desktopDir, releaseDir);
if (
  !releaseRelative
  || releaseRelative.startsWith("..")
  || path.isAbsolute(releaseRelative)
) {
  throw new Error("VSB_RELEASE_DIR must resolve inside the desktop workspace.");
}

function run(command, args, runEnv = env) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { cwd: desktopDir, env: runEnv, stdio: "inherit", windowsHide: true });
    child.once("error", reject);
    child.once("exit", (code) => code === 0 ? resolve() : reject(new Error(`${command} exited with ${code}`)));
  });
}

async function sha256(file) {
  return createHash("sha256").update(await readFile(file)).digest("hex");
}

await rm(releaseDir, {
  recursive: true,
  force: true,
  maxRetries: 20,
  retryDelay: 250,
});
await run(process.execPath, [path.join(desktopDir, "scripts", "generate-icons.mjs")]);
if (!skipRuntime) {
  await run(process.execPath, [path.join(desktopDir, "scripts", "prepare-runtime.mjs")]);
}
await run(
  process.execPath,
  [
    path.join(desktopDir, "node_modules", "electron-builder", "out", "cli", "cli.js"),
    "--win", "nsis", "portable", "--x64", "--config", "electron-builder.config.cjs",
  ],
);

const sbomName = "visual-sql-builder.cdx.json";
const sbomPath = path.join(releaseDir, sbomName);
const backendPython = path.resolve(
  desktopDir,
  "..",
  "backend",
  ".venv",
  "Scripts",
  "python.exe",
);
await run(backendPython, [
  path.resolve(desktopDir, "..", "backend", "scripts", "check_product_references.py"),
  "--runtime", path.join(releaseDir, "win-unpacked", "resources", "runtime"),
]);
await run(backendPython, [
  path.resolve(desktopDir, "..", "backend", "scripts", "generate_sbom.py"),
  "--output",
  sbomPath,
]);

if (signed) {
  const stagingPercentage = Number(process.env.VSB_UPDATE_STAGING_PERCENTAGE || "5");
  if (![5, 25, 100].includes(stagingPercentage)) {
    throw new Error("VSB_UPDATE_STAGING_PERCENTAGE must be 5, 25, or 100.");
  }
  const updateManifest = path.join(releaseDir, "latest.yml");
  const current = await readFile(updateManifest, "utf8");
  const withoutExisting = current.replace(/^stagingPercentage:\s*.*(?:\r?\n)?/m, "");
  await writeFile(updateManifest, `${withoutExisting.trimEnd()}\nstagingPercentage: ${stagingPercentage}\n`);
}
const artifacts = (await readdir(releaseDir)).filter((name) => name.toLowerCase().endsWith(".exe")).sort();
const records = [];
for (const name of artifacts) records.push({ name, sha256: await sha256(path.join(releaseDir, name)) });
const packageJson = JSON.parse(await readFile(path.join(desktopDir, "package.json"), "utf8"));
const sbom = { name: sbomName, sha256: await sha256(sbomPath) };
if (signed) {
  const portable = records.find((item) => item.name.includes("-Portable-"));
  if (!portable) throw new Error("Signed portable release metadata could not find the portable artifact.");
  await writeFile(path.join(releaseDir, "portable-latest.json"), JSON.stringify({
    version: packageJson.version,
    path: portable.name,
    sha256: portable.sha256,
    stagingPercentage: Number(process.env.VSB_UPDATE_STAGING_PERCENTAGE || "5"),
  }, null, 2));
}
await writeFile(
  path.join(releaseDir, "SHA256SUMS.txt"),
  [...records, sbom].map((item) => `${item.sha256}  ${item.name}`).join("\r\n") + "\r\n",
);
await writeFile(path.join(releaseDir, "release-manifest.json"), JSON.stringify({
  product: "Visual SQL Builder",
  version: packageJson.version,
  platform: "win32",
  arch: "x64",
  signed,
  generated_at: new Date().toISOString(),
  artifacts: records,
  sbom,
  promotion: signed ? {
    staging_percentage: Number(process.env.VSB_UPDATE_STAGING_PERCENTAGE || "5"),
    canary_owner: process.env.VSB_CANARY_OWNER,
    monitoring_owner: process.env.VSB_MONITORING_OWNER,
    rollback_owner: process.env.VSB_ROLLBACK_OWNER,
    evidence: {
      windows_10_vm: process.env.VSB_WIN10_VM_EVIDENCE,
      windows_11_vm: process.env.VSB_WIN11_VM_EVIDENCE,
      memory_soak_8h: process.env.VSB_SOAK_8H_EVIDENCE,
      runtime_soak_24h: process.env.VSB_SOAK_24H_EVIDENCE,
      rollback: process.env.VSB_ROLLBACK_EVIDENCE,
      accessibility: process.env.VSB_ACCESSIBILITY_EVIDENCE,
      security: process.env.VSB_SECURITY_GATE_EVIDENCE,
      defect_gate: process.env.VSB_DEFECT_GATE_EVIDENCE,
    },
  } : { status: "internal_unsigned_rc" },
}, null, 2));
await writeFile(path.join(releaseDir, "INSTALL.txt"), [
  "Visual SQL Builder for Windows 10/11 x64",
  "",
  "Setup: run the Setup EXE and approve the UAC prompt.",
  "Portable: keep the Portable EXE anywhere writable and double-click it.",
  "The first launch may request UAC to install Microsoft ODBC Driver 18.",
  "Local profiles and queries are stored under %LOCALAPPDATA%\\Visual SQL Builder.",
  signed ? "This production release is Authenticode signed." : "WARNING: This is an UNSIGNED internal development build.",
  "",
].join("\r\n"));
await run(
  "powershell.exe",
  [
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
    path.join(scriptsDir, "validate-release.ps1"),
    "-ReleaseDir", releaseDir,
    ...(signed ? ["-Signed"] : []),
  ],
);
