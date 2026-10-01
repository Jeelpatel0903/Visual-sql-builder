import { spawn, spawnSync } from "node:child_process";
import {
  appendFileSync,
  copyFileSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  statSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { appendFile } from "node:fs/promises";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { createHash, randomBytes } from "node:crypto";
import { fileURLToPath } from "node:url";
import {
  app,
  BrowserWindow,
  crashReporter,
  dialog,
  ipcMain,
  Menu,
  powerMonitor,
  safeStorage,
  screen,
  session,
  shell,
} from "electron";
import electronUpdater from "electron-updater";
import {
  desktopAiEnvironment,
  desktopFeatureEnvironment,
  findDeepLink,
  isPathInside,
  isNewerVersion,
  memoryLimits,
  quotePowerShell,
  recentTimestamps,
  restartBackoffMs,
  safeModeTrigger,
  sanitizeDiagnosticText,
  validateUpdateFeed,
} from "./runtime-utils.mjs";

const { autoUpdater } = electronUpdater;
const PRODUCT_NAME = "Visual SQL Builder";
const PROTOCOL = "visual-sql-builder";
const SPLASH_MIN_DURATION_MS = 4_500;
const SPLASH_FADE_DURATION_MS = 320;
const launchStartedAt = Date.now();
const sourceDir = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(sourceDir, "..");
const localAppData = process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
const userRoot = path.resolve(localAppData, PRODUCT_NAME);
app.setPath("userData", userRoot);

const dataDir = path.join(userRoot, "data");
const configDir = path.join(userRoot, "config");
const logsDir = path.join(userRoot, "logs");
const cacheDir = path.join(userRoot, "cache");
const crashDir = path.join(userRoot, "crashes");
const supportDir = path.join(userRoot, "support");
for (const directory of [userRoot, dataDir, configDir, logsDir, cacheDir, crashDir, supportDir]) {
  mkdirSync(directory, { recursive: true });
}
app.setPath("crashDumps", crashDir);
crashReporter.start({
  productName: PRODUCT_NAME,
  companyName: "Visual SQL Builder Team",
  submitURL: "",
  uploadToServer: false,
  compress: false,
});

const logPath = path.join(logsDir, "desktop.log");
const MAX_LOG_BYTES = 10 * 1024 * 1024;
const MAX_LOG_FILES = 5;

let mainWindow = null;
let splashWindow = null;
let splashShownAt = 0;
let backendUrl = "";
let backendToken = "";
let parserProcess = null;
let backendProcess = null;
let parserUrl = "";
let parserToken = "";
let pendingDeepLink = findDeepLink(process.argv);
let shutdownComplete = false;
let shuttingDown = false;
let runtimeStopping = false;
let serviceMonitor = null;
let memoryMonitor = null;
let recoveryPromise = null;
let rendererRecreations = [];
let restartAttempts = [];
let backendHealthFailures = 0;
let parserHealthFailures = 0;
let memoryDialogOpen = false;
let logBuffer = [];
let logFlushTimer = null;
let logWriteChain = Promise.resolve();
let updateStatus = { state: "disabled", message: "Updates are unavailable in this build." };
let portableBuild = false;
let portableDownloadUrl = "";
let updateAllowedHosts = [];
let manualUpdateCheck = null;
const runtimeLedgerPath = path.join(configDir, "runtime-ledger.json");
const secureSessionPath = path.join(configDir, "resume-session.bin");
const totalMemoryBytes = os.totalmem();
const resourceLimits = memoryLimits(totalMemoryBytes);
const installationId = createHash("sha256").update(`${userRoot}|${process.arch}`).digest("hex").slice(0, 32);

function readJson(file, fallback) {
  try {
    return JSON.parse(readFileSync(file, "utf8"));
  } catch {
    return fallback;
  }
}

function writeJsonAtomic(file, value) {
  const temporary = `${file}.${process.pid}.tmp`;
  writeFileSync(temporary, JSON.stringify(value, null, 2), { mode: 0o600 });
  renameSync(temporary, file);
}

const previousLedger = readJson(runtimeLedgerPath, {});
const runtimeLedger = {
  ...previousLedger,
  abnormalLaunches: recentTimestamps(previousLedger.abnormalLaunches, 10 * 60_000),
  rendererCrashes: recentTimestamps(previousLedger.rendererCrashes, 5 * 60_000),
  lastLaunchHealthy: false,
  currentLaunchStartedAt: Date.now(),
};
if (
  previousLedger.lastLaunchHealthy === false
  && Number.isFinite(previousLedger.currentLaunchStartedAt)
  && previousLedger.currentLaunchStartedAt >= Date.now() - 10 * 60_000
) {
  runtimeLedger.abnormalLaunches.push(previousLedger.currentLaunchStartedAt);
}
let safeModeReason = process.argv.includes("--safe-mode")
  ? "Safe Mode was requested for this launch."
  : safeModeTrigger(runtimeLedger);
if (runtimeLedger.gpuFailureRepeats >= 2) app.disableHardwareAcceleration();
writeJsonAtomic(runtimeLedgerPath, runtimeLedger);

function log(message) {
  const clean = String(message).replace(/[\r\n]+/g, " ").slice(0, 4000);
  logBuffer.push(`${new Date().toISOString()} ${clean}\n`);
  if (logFlushTimer) return;
  logFlushTimer = setTimeout(() => {
    logFlushTimer = null;
    void flushLogs();
  }, 250);
  logFlushTimer.unref();
}

async function flushLogs() {
  if (logFlushTimer) {
    clearTimeout(logFlushTimer);
    logFlushTimer = null;
  }
  const output = logBuffer.join("");
  logBuffer = [];
  if (!output) {
    await logWriteChain;
    return;
  }
  logWriteChain = logWriteChain.then(async () => {
    try {
      if (existsSync(logPath) && statSync(logPath).size + Buffer.byteLength(output) > MAX_LOG_BYTES) {
        rotateLog(logPath, MAX_LOG_FILES);
      }
      await appendFile(logPath, output, "utf8");
    } catch {
      // Best-effort diagnostics must never break a user operation.
    }
  });
  await logWriteChain;
}

function fatalLog(message) {
  try {
    if (logFlushTimer) {
      clearTimeout(logFlushTimer);
      logFlushTimer = null;
    }
    const output = logBuffer.join("") + `${new Date().toISOString()} ${sanitizeDiagnosticText(message)}\n`;
    logBuffer = [];
    appendFileSync(logPath, output, "utf8");
  } catch {
    // The fatal path has no further recovery available.
  }
}

function rotateLog(file, copies) {
  try {
    const oldest = `${file}.${copies - 1}`;
    if (existsSync(oldest)) unlinkSync(oldest);
    for (let index = copies - 2; index >= 1; index -= 1) {
      const source = `${file}.${index}`;
      const target = `${file}.${index + 1}`;
      if (existsSync(source)) renameSync(source, target);
    }
    if (existsSync(file)) renameSync(file, `${file}.1`);
  } catch {
    // Logging must never prevent application startup.
  }
}

function runtimeRoot() {
  return app.isPackaged ? path.join(process.resourcesPath, "runtime") : path.join(desktopDir, ".runtime");
}

function runtimePaths() {
  const root = runtimeRoot();
  return {
    root,
    backend: app.isPackaged
      ? path.join(root, "backend", "VisualSqlBuilderBackend.exe")
      : path.join(root, "VisualSqlBuilderBackend", "VisualSqlBuilderBackend.exe"),
    parser: path.join(root, "parser", "TsqlParserService.exe"),
    frontend: app.isPackaged
      ? path.join(root, "frontend")
      : path.resolve(desktopDir, "..", "frontend", "out"),
    prerequisiteHelper: path.join(root, "prerequisites", "VsbPrerequisiteHelper.exe"),
    vcRedist: path.join(root, "prerequisites", "vc_redist.x64.exe"),
    odbcMsi: path.join(root, "prerequisites", "msodbcsql18-x64.msi"),
  };
}

function registerProtocol() {
  if (!app.isPackaged) return;
  const portableExecutable = process.env.PORTABLE_EXECUTABLE_FILE;
  if (portableExecutable && path.isAbsolute(portableExecutable)) {
    app.setAsDefaultProtocolClient(PROTOCOL, portableExecutable);
  }
}

function hasRequiredOdbc18() {
  const result = spawnSync(
    "powershell.exe",
    [
      "-NoProfile", "-NonInteractive", "-Command",
      "$k='Registry::HKEY_LOCAL_MACHINE\\SOFTWARE\\ODBC\\ODBCINST.INI\\ODBC Driver 18 for SQL Server'; "
        + "$p=(Get-ItemProperty -LiteralPath $k -ErrorAction Stop).Driver; "
        + "$v=[version](Get-Item -LiteralPath $p -ErrorAction Stop).VersionInfo.ProductVersion; "
        + "if ($v -ge [version]'18.6.2.1') { exit 0 } else { exit 1 }",
    ],
    { windowsHide: true, encoding: "utf8" },
  );
  return result.status === 0;
}

async function ensurePrerequisites() {
  if (hasRequiredOdbc18()) return true;
  const paths = runtimePaths();
  const missing = [paths.prerequisiteHelper, paths.vcRedist, paths.odbcMsi].filter((item) => !existsSync(item));
  if (missing.length) {
    await dialog.showMessageBox({
      type: "error",
      title: `${PRODUCT_NAME} prerequisites`,
      message: "Microsoft ODBC Driver 18 is required, but the bundled installer is unavailable.",
      detail: `Reinstall the application or ask IT for ODBC Driver 18.\n\nMissing: ${missing.map(path.basename).join(", ")}`,
    });
    return false;
  }
  const answer = await dialog.showMessageBox({
    type: "warning",
    title: `${PRODUCT_NAME} prerequisites`,
    message: "Microsoft ODBC Driver 18 is not installed.",
    detail: "Install the bundled Microsoft VC++ runtime and ODBC Driver 18 now? Windows will request administrator approval.",
    buttons: ["Install prerequisites", "Exit"],
    defaultId: 0,
    cancelId: 1,
    noLink: true,
  });
  if (answer.response !== 0) return false;
  const command = [
    `$p=Start-Process -FilePath ${quotePowerShell(paths.prerequisiteHelper)}`,
    `-ArgumentList @('--vc',${quotePowerShell(paths.vcRedist)},'--odbc',${quotePowerShell(paths.odbcMsi)})`,
    "-Verb RunAs -Wait -PassThru; exit $p.ExitCode",
  ].join(" ");
  const result = spawnSync(
    "powershell.exe",
    ["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
    { windowsHide: true, encoding: "utf8" },
  );
  if (![0, 3010].includes(result.status ?? 1) || !hasRequiredOdbc18()) {
    log(`Prerequisite installation failed with exit code ${result.status ?? "unknown"}.`);
    await dialog.showMessageBox({
      type: "error",
      title: `${PRODUCT_NAME} prerequisites`,
      message: "The SQL Server prerequisite installation did not complete.",
      detail: "Approve the UAC prompt, or ask IT to install Microsoft ODBC Driver 18 for SQL Server.",
    });
    return false;
  }
  return true;
}

async function loadEncryptionKey() {
  const keyFile = path.join(configDir, "encryption-key.bin");
  if (existsSync(keyFile)) {
    const encrypted = readFileSync(keyFile);
    if (safeStorage.decryptStringAsync) {
      return (await safeStorage.decryptStringAsync(encrypted)).result;
    }
    return safeStorage.decryptString(encrypted);
  }
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error("Windows DPAPI encryption is unavailable for the application key.");
  }
  const key = randomBytes(32).toString("base64url") + "=";
  const encrypted = safeStorage.encryptStringAsync
    ? await safeStorage.encryptStringAsync(key)
    : safeStorage.encryptString(key);
  writeFileSync(keyFile, encrypted, { mode: 0o600 });
  return key;
}

async function allocatePort() {
  return await new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : 0;
      server.close((error) => error ? reject(error) : resolve(port));
    });
  });
}

function attachProcessLogs(child, name) {
  child.stdout?.on("data", (chunk) => log(`[${name}] ${chunk.toString("utf8")}`));
  child.stderr?.on("data", (chunk) => log(`[${name}:error] ${chunk.toString("utf8")}`));
  child.once("exit", (code, signal) => {
    log(`[${name}] exited code=${code ?? "none"} signal=${signal ?? "none"}`);
    if (!shuttingDown && !runtimeStopping) void handleUnexpectedServiceExit(name, code, signal);
  });
}

async function waitForHealth(url, token = "", timeoutMs = 20_000) {
  const deadline = Date.now() + timeoutMs;
  let lastError = null;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url, {
        cache: "no-store",
        headers: token ? { "X-VSB-Desktop-Token": token } : undefined,
      });
      if (response.ok) return;
      lastError = new Error(`HTTP ${response.status}`);
    } catch (error) {
      lastError = error;
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Timed out waiting for ${url}: ${lastError?.message || "unreachable"}`);
}

function validateRuntimePaths() {
  const paths = runtimePaths();
  for (const required of [paths.backend, paths.parser, path.join(paths.frontend, "index.html")]) {
    if (!existsSync(required)) throw new Error(`Required packaged resource is missing: ${required}`);
  }
  return paths;
}

async function startParserService(paths = runtimePaths()) {
  if (!parserUrl) parserUrl = `http://127.0.0.1:${await allocatePort()}`;
  if (!parserToken) parserToken = randomBytes(32).toString("hex");
  const child = spawn(paths.parser, ["--urls", parserUrl], {
    cwd: path.dirname(paths.parser),
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
    env: {
      ...process.env,
      ASPNETCORE_ENVIRONMENT: "Production",
      ASPNETCORE_URLS: parserUrl,
      DOTNET_NOLOGO: "1",
      DOTNET_BUNDLE_EXTRACT_BASE_DIR: path.join(cacheDir, "dotnet"),
      VSB_PARSER_TOKEN: parserToken,
    },
  });
  parserProcess = child;
  attachProcessLogs(child, "parser");
  await waitForHealth(`${parserUrl}/health`, "", 20_000);
}

async function startBackendService(encryptionKey, paths = runtimePaths()) {
  if (!backendUrl) backendUrl = `http://127.0.0.1:${await allocatePort()}`;
  if (!backendToken) backendToken = randomBytes(32).toString("hex");
  const child = spawn(paths.backend, [], {
    cwd: path.dirname(paths.backend),
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
    env: {
      ...process.env,
      PYTHONUNBUFFERED: "1",
      ENCRYPTION_KEY: encryptionKey,
      SQLITE_PATH: path.join(dataDir, "app.db"),
      VSB_BACKUP_DIRECTORY: path.join(dataDir, "backups"),
      VSB_MANAGED_BACKUP_ENABLED: "true",
      ALLOWED_ORIGINS: backendUrl,
      VSB_DESKTOP_TOKEN: backendToken,
      VSB_FRONTEND_DIR: paths.frontend,
      VSB_HOST: "127.0.0.1",
      VSB_PORT: new URL(backendUrl).port,
      VSB_APP_VERSION: app.getVersion(),
      VSB_SAFE_MODE: safeModeReason ? "true" : "false",
      SP_VIEWER_V2: "true",
      ...desktopFeatureEnvironment(safeModeReason),
      ...desktopAiEnvironment(safeModeReason),
      TSQL_PARSER_URL: parserUrl,
    },
  });
  backendProcess = child;
  attachProcessLogs(child, "backend");
  await waitForHealth(`${backendUrl}/api/health`, backendToken, 25_000);
}

async function startRuntime() {
  const paths = validateRuntimePaths();
  const parserPort = await allocatePort();
  const backendPort = await allocatePort();
  parserUrl = `http://127.0.0.1:${parserPort}`;
  backendUrl = `http://127.0.0.1:${backendPort}`;
  backendToken = randomBytes(32).toString("hex");
  parserToken = randomBytes(32).toString("hex");
  const encryptionKey = await loadEncryptionKey();
  await startParserService(paths);
  await startBackendService(encryptionKey, paths);
}

function waitForExit(child, timeoutMs) {
  if (!child || child.exitCode !== null) return Promise.resolve(true);
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(false), timeoutMs);
    child.once("exit", () => {
      clearTimeout(timer);
      resolve(true);
    });
  });
}

async function stopChild(child, label, shutdownUrl, token, headerName) {
  if (!child || child.exitCode !== null) return;
  const executable = child.spawnfile;
  if (!isPathInside(executable, runtimeRoot())) {
    log(`Refused to stop untrusted ${label} path: ${executable}`);
    return;
  }
  const deadline = Date.now() + 5_000;
  try {
    const response = await fetch(shutdownUrl, {
      method: "POST",
      headers: { [headerName]: token },
      signal: AbortSignal.timeout(1_000),
    });
    if (!response.ok) log(`${label} graceful shutdown returned HTTP ${response.status}.`);
  } catch (error) {
    log(`${label} graceful shutdown request failed: ${error?.message || error}`);
  }
  const remaining = Math.max(0, deadline - Date.now());
  if (await waitForExit(child, remaining)) return;
  log(`Force-stopping ${label} PID ${child.pid}.`);
  spawnSync("taskkill.exe", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true });
}

async function stopRuntime() {
  runtimeStopping = true;
  const backend = backendProcess;
  const parser = parserProcess;
  const currentBackendUrl = backendUrl;
  const currentBackendToken = backendToken;
  const currentParserUrl = parserUrl;
  const currentParserToken = parserToken;
  backendProcess = null;
  parserProcess = null;
  try {
    await Promise.all([
      stopChild(backend, "backend", `${currentBackendUrl}/api/desktop/shutdown`, currentBackendToken, "X-VSB-Desktop-Token"),
      stopChild(parser, "parser", `${currentParserUrl}/shutdown`, currentParserToken, "X-VSB-Parser-Token"),
    ]);
  } finally {
    runtimeStopping = false;
  }
}

function runtimeStatusPayload(status = "healthy", reason = "") {
  const metrics = app.isReady() ? app.getAppMetrics() : [];
  const totalBytes = metrics.reduce((sum, metric) => (
    sum + Math.max(0, Number(metric.memory?.workingSetSize || 0) * 1024)
  ), 0);
  const cpuPercent = metrics.reduce(
    (sum, metric) => sum + Math.max(0, Number(metric.cpu?.percentCPUUsage || 0)),
    0,
  );
  return {
    status,
    safeMode: Boolean(safeModeReason),
    reason: safeModeReason || reason || undefined,
    services: {
      backend: backendProcess?.exitCode === null ? "healthy" : "unavailable",
      parser: parserProcess?.exitCode === null ? "healthy" : "unavailable",
      renderer: mainWindow && !mainWindow.isDestroyed() ? "healthy" : "unknown",
      update: updateStatus.state,
    },
    memory: {
      totalBytes,
      ...resourceLimits,
    },
    metrics: { cpuPercent },
    update: updateStatus,
    checkedAt: new Date().toISOString(),
  };
}

function emitRuntimeStatus(status = "healthy", reason = "") {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("vsb-runtime-status", runtimeStatusPayload(status, reason));
  }
}

async function recordRuntimeIncident(payload) {
  if (!backendUrl || !backendToken) return;
  try {
    await fetch(`${backendUrl}/api/runtime/incidents`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-VSB-Desktop-Token": backendToken,
      },
      body: JSON.stringify({
        installation_id: installationId,
        app_version: app.getVersion(),
        occurred_at: new Date().toISOString(),
        correlation_id: randomBytes(12).toString("hex"),
        ...payload,
      }),
      signal: AbortSignal.timeout(2_000),
    });
  } catch {
    // The runtime may be the failed component; the local desktop log remains available.
  }
}

async function stopService(component) {
  runtimeStopping = true;
  try {
    if (component === "backend") {
      const child = backendProcess;
      backendProcess = null;
      await stopChild(
        child,
        "backend",
        `${backendUrl}/api/desktop/shutdown`,
        backendToken,
        "X-VSB-Desktop-Token",
      );
    } else {
      const child = parserProcess;
      parserProcess = null;
      await stopChild(child, "parser", `${parserUrl}/shutdown`, parserToken, "X-VSB-Parser-Token");
    }
  } finally {
    runtimeStopping = false;
  }
}

async function enterSafeMode(reason) {
  safeModeReason = reason;
  runtimeLedger.lastSafeModeReason = reason;
  writeJsonAtomic(runtimeLedgerPath, runtimeLedger);
  emitRuntimeStatus("unavailable", reason);
  await recordRuntimeIncident({
    component: "desktop_host",
    incident_type: "recovery",
    outcome: "safe_mode",
    reason,
    recovery_attempted: true,
    recovery_succeeded: false,
  });
  if (shuttingDown) return;
  const answer = await dialog.showMessageBox({
    type: "warning",
    title: `${PRODUCT_NAME} needs attention`,
    message: "Automatic recovery reached its safety limit.",
    detail: `${reason}\n\nSafe Mode keeps Connection, App Center, and a limited SQL workspace available.`,
    buttons: ["Restart in Safe Mode", "Open Logs", "Continue"],
    defaultId: 0,
    cancelId: 2,
    noLink: true,
  });
  if (answer.response === 1) await shell.openPath(logsDir);
  if (answer.response === 0) {
    app.relaunch({ args: process.argv.slice(1).filter((item) => item !== "--safe-mode").concat("--safe-mode") });
    app.quit();
  }
}

async function recoverService(component, reason) {
  if (recoveryPromise || shuttingDown) return recoveryPromise;
  recoveryPromise = (async () => {
    const started = Date.now();
    emitRuntimeStatus("recovering", `${component} recovery is in progress.`);
    log(`Recovering ${component}: ${reason}`);
    let lastError = null;
    while (!shuttingDown) {
      restartAttempts = recentTimestamps(restartAttempts, 5 * 60_000);
      if (restartAttempts.length >= 3) {
        await enterSafeMode(`The ${component} failed repeatedly and used all three automatic restarts in five minutes.`);
        return;
      }
      const attempt = restartAttempts.length;
      restartAttempts.push(Date.now());
      await new Promise((resolve) => {
        const timer = setTimeout(resolve, restartBackoffMs(attempt));
        timer.unref();
      });
      try {
        await stopService(component);
        if (component === "parser") {
          await startParserService(validateRuntimePaths());
          parserHealthFailures = 0;
        } else {
          await startBackendService(await loadEncryptionKey(), validateRuntimePaths());
          backendHealthFailures = 0;
        }
        log(`${component} recovered in ${Date.now() - started} ms.`);
        emitRuntimeStatus("healthy");
        await recordRuntimeIncident({
          component,
          incident_type: "recovery",
          outcome: "recovered",
          reason,
          recovery_attempted: true,
          recovery_succeeded: true,
          duration_ms: Date.now() - started,
        });
        return;
      } catch (error) {
        lastError = error;
        log(`${component} restart failed: ${error?.message || error}`);
      }
    }
    if (lastError) throw lastError;
  })().catch(async (error) => {
    log(`Recovery failed: ${error?.stack || error}`);
    await enterSafeMode(`${component} recovery failed: ${error?.message || "unknown error"}`);
  }).finally(() => {
    recoveryPromise = null;
  });
  return recoveryPromise;
}

async function handleUnexpectedServiceExit(component, code, signal) {
  await recordRuntimeIncident({
    component,
    incident_type: "exit",
    outcome: "observed",
    reason: `code=${code ?? "none"} signal=${signal ?? "none"}`,
    recovery_attempted: true,
    recovery_succeeded: false,
  });
  await recoverService(component, "The service process exited unexpectedly.");
}

async function probeService(component, url, token = "") {
  try {
    const response = await fetch(url, {
      cache: "no-store",
      headers: token ? { "X-VSB-Desktop-Token": token } : undefined,
      signal: AbortSignal.timeout(2_000),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    if (component === "backend") backendHealthFailures = 0;
    else parserHealthFailures = 0;
  } catch (error) {
    if (component === "backend") backendHealthFailures += 1;
    else parserHealthFailures += 1;
    const count = component === "backend" ? backendHealthFailures : parserHealthFailures;
    emitRuntimeStatus(count >= 3 ? "recovering" : "degraded", `${component} health check failed.`);
    if (count >= 3) {
      await recordRuntimeIncident({
        component,
        incident_type: "health_timeout",
        outcome: "observed",
        reason: error?.message || "Health probe timed out.",
        recovery_attempted: true,
        recovery_succeeded: false,
      });
      await recoverService(component, "Three consecutive health probes failed.");
    }
  }
}

function startServiceMonitoring() {
  if (serviceMonitor) clearInterval(serviceMonitor);
  serviceMonitor = setInterval(() => {
    if (shuttingDown || recoveryPromise) return;
    void Promise.all([
      probeService("backend", `${backendUrl}/api/health`, backendToken),
      probeService("parser", `${parserUrl}/health`),
    ]);
  }, 5_000);
  serviceMonitor.unref();
}

async function startRuntimeWithRecovery() {
  let lastError = null;
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      await startRuntime();
      return true;
    } catch (error) {
      lastError = error;
      log(`Startup attempt ${attempt} failed: ${error?.stack || error}`);
      await stopRuntime();
    }
  }
  while (true) {
    const response = await dialog.showMessageBox({
      type: "error",
      title: `${PRODUCT_NAME} could not start`,
      message: "The local application services could not be started.",
      detail: `${lastError?.message || "Unknown startup error"}\n\nLog: ${logPath}`,
      buttons: ["Retry", "Open Logs", "Quit"],
      defaultId: 0,
      cancelId: 2,
      noLink: true,
    });
    if (response.response === 1) {
      await shell.openPath(logsDir);
      continue;
    }
    if (response.response === 2) return false;
    try {
      await startRuntime();
      return true;
    } catch (error) {
      lastError = error;
      log(`Manual startup retry failed: ${error?.stack || error}`);
      await stopRuntime();
    }
  }
}

function loadWindowState() {
  const fallback = { width: 1440, height: 900 };
  const stateFile = path.join(configDir, "window-state.json");
  try {
    const value = JSON.parse(readFileSync(stateFile, "utf8"));
    if (Number.isFinite(value.width) && Number.isFinite(value.height)) {
      const width = Math.max(1100, Math.min(7680, value.width));
      const height = Math.max(700, Math.min(4320, value.height));
      const hasPosition = Number.isFinite(value.x) && Number.isFinite(value.y);
      const positionIsVisible = hasPosition && screen.getAllDisplays().some(({ workArea }) => (
        value.x + Math.min(width, 100) > workArea.x
        && value.y + Math.min(height, 100) > workArea.y
        && value.x < workArea.x + workArea.width
        && value.y < workArea.y + workArea.height
      ));
      return {
        width,
        height,
        ...(positionIsVisible ? { x: value.x, y: value.y } : {}),
        maximized: value.maximized === true,
      };
    }
  } catch {
    // First launch or a corrupt non-sensitive preference uses defaults.
  }
  return fallback;
}

function saveWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const bounds = mainWindow.getNormalBounds();
  const display = screen.getDisplayMatching(bounds);
  const area = display.workArea;
  const x = Math.min(Math.max(bounds.x, area.x), area.x + Math.max(0, area.width - 100));
  const y = Math.min(Math.max(bounds.y, area.y), area.y + Math.max(0, area.height - 100));
  writeFileSync(path.join(configDir, "window-state.json"), JSON.stringify({
    ...bounds,
    x,
    y,
    maximized: mainWindow.isMaximized(),
  }));
}

function collisionSafeDownload(filename) {
  const downloads = app.getPath("downloads");
  const parsed = path.parse(path.basename(filename));
  let candidate = path.join(downloads, `${parsed.name}${parsed.ext}`);
  let counter = 1;
  while (existsSync(candidate)) {
    candidate = path.join(downloads, `${parsed.name} (${counter})${parsed.ext}`);
    counter += 1;
  }
  return candidate;
}

function setupSessionSecurity() {
  const filter = { urls: [`${backendUrl}/api/*`] };
  session.defaultSession.webRequest.onBeforeSendHeaders(filter, (details, callback) => {
    details.requestHeaders["X-VSB-Desktop-Token"] = backendToken;
    callback({ requestHeaders: details.requestHeaders });
  });
  session.defaultSession.setPermissionRequestHandler((webContents, permission, callback) => {
    const trusted = webContents.getURL().startsWith(backendUrl);
    callback(trusted && permission === "clipboard-sanitized-write");
  });
  session.defaultSession.on("will-download", (_event, item) => {
    item.setSavePath(collisionSafeDownload(item.getFilename()));
  });
}

function trustedIpcSender(event) {
  const source = event.senderFrame?.url || event.sender?.getURL?.() || "";
  return Boolean(backendUrl) && source.startsWith(backendUrl);
}

function assertTrustedIpc(event) {
  if (!trustedIpcSender(event)) throw new Error("The desktop request did not originate from the local application.");
}

async function encryptLocalString(value) {
  if (!safeStorage.isEncryptionAvailable()) throw new Error("Windows DPAPI encryption is unavailable.");
  return safeStorage.encryptStringAsync
    ? await safeStorage.encryptStringAsync(value)
    : safeStorage.encryptString(value);
}

async function decryptLocalString(value) {
  if (!safeStorage.isEncryptionAvailable()) throw new Error("Windows DPAPI encryption is unavailable.");
  if (safeStorage.decryptStringAsync) {
    const output = await safeStorage.decryptStringAsync(value);
    return typeof output === "string" ? output : output.result;
  }
  return safeStorage.decryptString(value);
}

function validSecureSession(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const sessionId = String(value.sessionId || "");
  const server = String(value.server || "");
  const database = String(value.database || "");
  const environment = [
    "development",
    "test",
    "staging",
    "production",
    "unclassified",
  ].includes(String(value.environment))
    ? String(value.environment)
    : "unclassified";
  if (
    !/^[A-Za-z0-9_-]{16,512}$/.test(sessionId)
    || !server
    || server.length > 512
    || !database
    || database.length > 256
  ) return null;
  return { sessionId, server, database, environment };
}

async function readSecureSession() {
  if (!existsSync(secureSessionPath)) return null;
  try {
    return validSecureSession(JSON.parse(await decryptLocalString(readFileSync(secureSessionPath))));
  } catch (error) {
    log(`Secure resume state could not be read: ${error?.message || error}`);
    return null;
  }
}

async function writeSecureSession(value) {
  if (value === null) {
    if (existsSync(secureSessionPath)) unlinkSync(secureSessionPath);
    return true;
  }
  const valid = validSecureSession(value);
  if (!valid) throw new Error("The secure resume state is invalid.");
  const encrypted = await encryptLocalString(JSON.stringify(valid));
  writeFileSync(secureSessionPath, encrypted, { mode: 0o600 });
  return true;
}

function pruneCrashDumps() {
  const cutoff = Date.now() - 30 * 24 * 60 * 60_000;
  const dumps = readdirSync(crashDir, { withFileTypes: true })
    .filter((entry) => entry.isFile() && entry.name.toLowerCase().endsWith(".dmp"))
    .map((entry) => {
      const file = path.join(crashDir, entry.name);
      return { file, modified: statSync(file).mtimeMs };
    })
    .sort((left, right) => right.modified - left.modified);
  for (const item of dumps) {
    if (item.modified < cutoff || dumps.indexOf(item) >= 10) unlinkSync(item.file);
  }
}

function supportBundleManifest(includeCrashDumps = false) {
  const dumpFiles = includeCrashDumps
    ? readdirSync(crashDir, { withFileTypes: true })
      .filter((entry) => entry.isFile() && entry.name.toLowerCase().endsWith(".dmp"))
      .slice(0, 10)
      .map((entry) => `crash-dumps/${path.basename(entry.name)}`)
    : [];
  return {
    included: ["manifest.json", "desktop.log", ...dumpFiles],
    excluded: [
      "SQLite database",
      "encryption keys",
      "credentials and session tokens",
      "SQL text",
      "query results and data values",
      ...(includeCrashDumps ? [] : ["crash dumps"]),
    ],
    crashDumpsIncluded: Boolean(includeCrashDumps),
  };
}

function createSupportBundle(includeCrashDumps = false) {
  const temporary = mkdtempSync(path.join(cacheDir, "support-"));
  const stamp = new Date().toISOString().replaceAll(":", "-").replaceAll(".", "-");
  const destination = path.join(supportDir, `Visual-SQL-Builder-Support-${stamp}.zip`);
  try {
    const preview = supportBundleManifest(includeCrashDumps);
    const manifest = {
      product: PRODUCT_NAME,
      version: app.getVersion(),
      electron: process.versions.electron,
      chromium: process.versions.chrome,
      node: process.versions.node,
      platform: process.platform,
      architecture: process.arch,
      packaged: app.isPackaged,
      safeMode: Boolean(safeModeReason),
      safeModeReason: safeModeReason || null,
      runtime: runtimeStatusPayload(),
      ...preview,
      createdAt: new Date().toISOString(),
    };
    writeFileSync(path.join(temporary, "manifest.json"), JSON.stringify(manifest, null, 2));
    const diagnosticLog = existsSync(logPath)
      ? sanitizeDiagnosticText(readFileSync(logPath, "utf8"))
      : "No desktop log is available.";
    writeFileSync(path.join(temporary, "desktop.log"), diagnosticLog);
    if (includeCrashDumps) {
      const destinationDumps = path.join(temporary, "crash-dumps");
      mkdirSync(destinationDumps);
      for (const entry of readdirSync(crashDir, { withFileTypes: true }).slice(0, 10)) {
        if (entry.isFile() && entry.name.toLowerCase().endsWith(".dmp")) {
          copyFileSync(path.join(crashDir, entry.name), path.join(destinationDumps, path.basename(entry.name)));
        }
      }
      writeFileSync(path.join(temporary, "manifest.json"), JSON.stringify(manifest, null, 2));
    }
    const command = `Compress-Archive -Path ${quotePowerShell(path.join(temporary, "*"))} -DestinationPath ${quotePowerShell(destination)} -CompressionLevel Optimal -Force`;
    const result = spawnSync(
      "powershell.exe",
      ["-NoProfile", "-NonInteractive", "-Command", command],
      { windowsHide: true, encoding: "utf8" },
    );
    if (result.status !== 0 || !existsSync(destination)) {
      throw new Error(sanitizeDiagnosticText(result.stderr || "Support package compression failed."));
    }
    shell.showItemInFolder(destination);
    return destination;
  } finally {
    if (isPathInside(temporary, cacheDir)) rmSync(temporary, { recursive: true, force: true });
  }
}

async function requestSafeCheckpoint(timeoutMs = 10_000) {
  if (!mainWindow || mainWindow.isDestroyed()) return false;
  return await new Promise((resolve) => {
    let completed = false;
    const channel = `vsb:shutdown-ready:${randomBytes(8).toString("hex")}`;
    const timer = setTimeout(() => {
      if (completed) return;
      completed = true;
      ipcMain.removeAllListeners(channel);
      resolve(false);
    }, timeoutMs);
    ipcMain.once(channel, () => {
      if (completed) return;
      completed = true;
      clearTimeout(timer);
      resolve(true);
    });
    mainWindow.webContents.send("vsb-shutdown-ready-request", channel);
  });
}

async function createVerifiedPreUpdateBackup() {
  try {
    const response = await fetch(`${backendUrl}/api/maintenance/backup`, {
      method: "POST",
      headers: { "X-VSB-Desktop-Token": backendToken },
      signal: AbortSignal.timeout(30_000),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const result = await response.json();
    if (result.success !== true) throw new Error("No verified backup was created.");
    return true;
  } catch (error) {
    log(`Pre-update backup failed: ${error?.message || error}`);
    emitUpdateStatus("error", "The update was paused because a verified local-data backup could not be created.");
    return false;
  }
}

function emitUpdateStatus(state, message, detail = {}) {
  updateStatus = { state, message, ...detail, checkedAt: new Date().toISOString() };
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("vsb-update-status", updateStatus);
  }
  emitRuntimeStatus(state === "error" ? "degraded" : "healthy");
}

async function verifyUpdateFeed(feedUrl, allowedHosts) {
  const initial = validateUpdateFeed(feedUrl, allowedHosts);
  const response = await fetch(initial, { method: "HEAD", redirect: "manual", signal: AbortSignal.timeout(5_000) });
  if (response.status >= 300 && response.status < 400) {
    const location = response.headers.get("location");
    if (!location) throw new Error("The update feed returned an invalid redirect.");
    validateUpdateFeed(new URL(location, initial).toString(), allowedHosts);
  }
  return initial;
}

function setupUpdater() {
  portableBuild = Boolean(process.env.PORTABLE_EXECUTABLE_FILE);
  const packagedMetadata = readJson(path.join(app.getAppPath(), "package.json"), {});
  const feed = process.env.VSB_UPDATE_FEED_URL || packagedMetadata.vsbUpdateFeedUrl || "";
  updateAllowedHosts = (
    process.env.VSB_UPDATE_ALLOWED_HOSTS
    || packagedMetadata.vsbUpdateAllowedHosts
    || ""
  ).split(",").map((item) => item.trim()).filter(Boolean);
  if (!app.isPackaged || !feed || updateAllowedHosts.length === 0) {
    emitUpdateStatus(portableBuild ? "manual" : "disabled", portableBuild
      ? "This portable build has no signed release feed. Download updates manually."
      : "Signed automatic updates are not configured for this build.");
    return;
  }
  if (portableBuild) {
    try {
      const validatedFeed = validateUpdateFeed(feed, updateAllowedHosts);
      const base = validatedFeed.endsWith("/") ? validatedFeed : `${validatedFeed}/`;
      const manifestUrl = validateUpdateFeed(
        new URL("portable-latest.json", base).toString(),
        updateAllowedHosts,
      );
      manualUpdateCheck = async () => {
        emitUpdateStatus("checking", "Checking for a signed portable release.");
        const response = await fetch(manifestUrl, {
          cache: "no-store",
          redirect: "error",
          signal: AbortSignal.timeout(10_000),
        });
        if (!response.ok) throw new Error(`Portable update manifest returned HTTP ${response.status}.`);
        const manifest = await response.json();
        if (
          typeof manifest.version !== "string"
          || typeof manifest.path !== "string"
          || manifest.path.length > 512
          || !/^[A-Za-z0-9._-]+\.exe$/i.test(manifest.path)
        ) {
          throw new Error("The portable update manifest is invalid.");
        }
        portableDownloadUrl = validateUpdateFeed(
          new URL(manifest.path, base).toString(),
          updateAllowedHosts,
        );
        const stagingPercentage = Number(manifest.stagingPercentage ?? 100);
        if (![5, 25, 100].includes(stagingPercentage)) {
          throw new Error("The portable update staging percentage is invalid.");
        }
        const rolloutBucket = Number.parseInt(installationId.slice(0, 8), 16) % 100;
        if (
          isNewerVersion(manifest.version, app.getVersion())
          && rolloutBucket < stagingPercentage
        ) {
          emitUpdateStatus(
            "available",
            `Portable version ${manifest.version} is available. Download and replace this application manually.`,
            { version: manifest.version, portable: true, sha256: String(manifest.sha256 || "") },
          );
        } else {
          portableDownloadUrl = "";
          emitUpdateStatus(
            "current",
            isNewerVersion(manifest.version, app.getVersion())
              ? "A newer portable release exists but is not in this installation's current rollout stage."
              : "This portable application is up to date.",
            { portable: true },
          );
        }
        return updateStatus;
      };
      emitUpdateStatus("scheduled", "Portable release checks are scheduled after startup.", { portable: true });
      const firstCheck = setTimeout(() => void manualUpdateCheck().catch((error) => {
        emitUpdateStatus("error", sanitizeDiagnosticText(error?.message || error), { portable: true });
      }), 30_000);
      firstCheck.unref();
      const dailyCheck = setInterval(() => void manualUpdateCheck().catch((error) => {
        emitUpdateStatus("error", sanitizeDiagnosticText(error?.message || error), { portable: true });
      }), 24 * 60 * 60_000);
      dailyCheck.unref();
    } catch (error) {
      emitUpdateStatus("error", sanitizeDiagnosticText(error?.message || error), { portable: true });
    }
    return;
  }
  autoUpdater.autoDownload = !portableBuild;
  autoUpdater.autoInstallOnAppQuit = !portableBuild;
  autoUpdater.allowPrerelease = false;
  autoUpdater.on("checking-for-update", () => emitUpdateStatus("checking", "Checking for a signed update."));
  autoUpdater.on("update-available", (info) => {
    if (portableBuild) {
      try {
        const candidate = info.files?.find((file) => String(file.url || "").toLowerCase().endsWith(".exe"))
          || info.files?.[0];
        portableDownloadUrl = candidate
          ? validateUpdateFeed(new URL(candidate.url, feed).toString(), updateAllowedHosts)
          : validateUpdateFeed(feed, updateAllowedHosts);
        emitUpdateStatus(
          "available",
          `Version ${info.version} is available. Portable builds download and replace the application manually.`,
          { version: info.version, portable: true },
        );
      } catch (error) {
        portableDownloadUrl = "";
        emitUpdateStatus("error", sanitizeDiagnosticText(error?.message || error));
      }
      return;
    }
    emitUpdateStatus("downloading", `Downloading version ${info.version}.`, { version: info.version });
  });
  autoUpdater.on("update-not-available", () => emitUpdateStatus("current", "The application is up to date."));
  autoUpdater.on("download-progress", (progress) => emitUpdateStatus("downloading", "Downloading the signed update.", {
    percent: Math.max(0, Math.min(100, progress.percent)),
  }));
  autoUpdater.on("update-downloaded", (info) => emitUpdateStatus("ready", `Version ${info.version} is ready and will install on exit.`, { version: info.version }));
  autoUpdater.on("error", (error) => emitUpdateStatus("error", sanitizeDiagnosticText(error?.message || error)));
  void verifyUpdateFeed(feed, updateAllowedHosts).then((validated) => {
    autoUpdater.setFeedURL({ provider: "generic", url: validated });
    emitUpdateStatus("scheduled", "Update check is scheduled after startup.");
    const firstCheck = setTimeout(() => void autoUpdater.checkForUpdates().catch((error) => {
      emitUpdateStatus("error", sanitizeDiagnosticText(error?.message || error));
    }), 30_000);
    firstCheck.unref();
    const dailyCheck = setInterval(() => void autoUpdater.checkForUpdates().catch((error) => {
      emitUpdateStatus("error", sanitizeDiagnosticText(error?.message || error));
    }), 24 * 60 * 60_000);
    dailyCheck.unref();
  }).catch((error) => emitUpdateStatus("error", sanitizeDiagnosticText(error?.message || error)));
}

function setupIpcHandlers() {
  ipcMain.handle("vsb:get-secure-session", async (event) => {
    assertTrustedIpc(event);
    return await readSecureSession();
  });
  ipcMain.handle("vsb:set-secure-session", async (event, value) => {
    assertTrustedIpc(event);
    return await writeSecureSession(value);
  });
  ipcMain.handle("vsb:get-runtime-status", (event) => {
    assertTrustedIpc(event);
    return runtimeStatusPayload();
  });
  ipcMain.handle("vsb:restart-normal", (event) => {
    assertTrustedIpc(event);
    app.relaunch({ args: process.argv.slice(1).filter((item) => item !== "--safe-mode") });
    app.quit();
    return true;
  });
  ipcMain.handle("vsb:restart-safe-mode", (event) => {
    assertTrustedIpc(event);
    app.relaunch({ args: process.argv.slice(1).filter((item) => item !== "--safe-mode").concat("--safe-mode") });
    app.quit();
    return true;
  });
  ipcMain.handle("vsb:open-logs", async (event) => {
    assertTrustedIpc(event);
    return await shell.openPath(logsDir);
  });
  ipcMain.handle("vsb:clear-caches", async (event) => {
    assertTrustedIpc(event);
    await session.defaultSession.clearCache();
    await session.defaultSession.clearStorageData({ storages: ["serviceworkers", "cachestorage"] });
    log("Recoverable renderer caches were cleared by the user.");
    return true;
  });
  ipcMain.handle("vsb:create-support-bundle", async (event, includeCrashDumps) => {
    assertTrustedIpc(event);
    return createSupportBundle(includeCrashDumps === true);
  });
  ipcMain.handle("vsb:preview-support-bundle", async (event, includeCrashDumps) => {
    assertTrustedIpc(event);
    return supportBundleManifest(includeCrashDumps === true);
  });
  ipcMain.handle("vsb:get-update-status", (event) => {
    assertTrustedIpc(event);
    return updateStatus;
  });
  ipcMain.handle("vsb:check-for-updates", async (event) => {
    assertTrustedIpc(event);
    if (manualUpdateCheck) return await manualUpdateCheck();
    if (!["scheduled", "current", "error", "available"].includes(updateStatus.state)) return updateStatus;
    const result = await autoUpdater.checkForUpdates();
    return { ...updateStatus, version: result?.updateInfo?.version };
  });
  ipcMain.handle("vsb:open-update-download", async (event) => {
    assertTrustedIpc(event);
    if (!portableBuild || updateStatus.state !== "available" || !portableDownloadUrl) return false;
    const validated = validateUpdateFeed(portableDownloadUrl, updateAllowedHosts);
    await shell.openExternal(validated, { activate: true });
    return true;
  });
  ipcMain.handle("vsb:install-update", async (event) => {
    assertTrustedIpc(event);
    if (updateStatus.state !== "ready") return false;
    if (!await requestSafeCheckpoint()) throw new Error("Active work did not reach a safe stopping point. The update was not started.");
    if (!await createVerifiedPreUpdateBackup()) {
      throw new Error("A verified pre-update backup could not be created. The update was not started.");
    }
    shuttingDown = true;
    await stopRuntime();
    shutdownComplete = true;
    autoUpdater.quitAndInstall(false, true);
    return true;
  });
}

function startMemoryMonitoring() {
  let criticalSamples = 0;
  if (memoryMonitor) clearInterval(memoryMonitor);
  memoryMonitor = setInterval(() => {
    if (!mainWindow || mainWindow.isDestroyed() || !mainWindow.isVisible()) return;
    const status = runtimeStatusPayload();
    const total = status.memory.totalBytes;
    if (total >= resourceLimits.criticalLimitBytes) {
      criticalSamples += 1;
      mainWindow.webContents.send("vsb-resource-pressure", { level: "critical", memory: status.memory });
      if (criticalSamples >= 2) {
        runtimeLedger.criticalMemoryRepeats = Number(runtimeLedger.criticalMemoryRepeats || 0) + 1;
        writeJsonAtomic(runtimeLedgerPath, runtimeLedger);
        void recordRuntimeIncident({
          component: "renderer",
          incident_type: "memory",
          outcome: "observed",
          reason: "The total Electron working set exceeded the dynamic critical limit.",
          recovery_attempted: false,
          recovery_succeeded: false,
        });
        if (!memoryDialogOpen) {
          memoryDialogOpen = true;
          void dialog.showMessageBox(mainWindow, {
            type: "warning",
            title: `${PRODUCT_NAME} memory protection`,
            message: "The application is using unusually high memory.",
            detail: "Nonessential results are being released. Reloading can recover more memory, but unsaved workspace state may be lost. Queries and data changes are never replayed.",
            buttons: ["Keep working", "Reload safely", "Open diagnostics"],
            defaultId: 1,
            cancelId: 0,
            noLink: true,
          }).then(async (answer) => {
            if (answer.response === 1 && await requestSafeCheckpoint() && mainWindow && !mainWindow.isDestroyed()) {
              mainWindow.reload();
            }
            if (answer.response === 2) await shell.openPath(logsDir);
          }).finally(() => {
            memoryDialogOpen = false;
          });
        }
      }
    } else if (total >= resourceLimits.softLimitBytes) {
      criticalSamples = 0;
      mainWindow.webContents.send("vsb-resource-pressure", { level: "soft", memory: status.memory });
    } else {
      criticalSamples = 0;
    }
    emitRuntimeStatus(total >= resourceLimits.softLimitBytes ? "degraded" : "healthy");
  }, 30_000);
  memoryMonitor.unref();
}

function initialUiUrl() {
  const url = new URL(backendUrl);
  if (pendingDeepLink) {
    const deepLink = new URL(pendingDeepLink);
    url.search = deepLink.search;
    pendingDeepLink = null;
  } else if (safeModeReason) {
    url.searchParams.set("tab", "app-center");
  }
  return url.toString();
}

async function createSplashWindow() {
  splashWindow = new BrowserWindow({
    title: `${PRODUCT_NAME} — Starting`,
    show: false,
    width: 580,
    height: 400,
    resizable: false,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    frame: false,
    transparent: true,
    backgroundColor: "#00000000",
    center: true,
    skipTaskbar: true,
    icon: app.isPackaged ? process.execPath : path.join(desktopDir, "build", "icon.png"),
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      devTools: false,
    },
  });
  const currentSplash = splashWindow;
  currentSplash.on("closed", () => {
    if (splashWindow === currentSplash) splashWindow = null;
  });
  await new Promise((resolve, reject) => {
    currentSplash.once("ready-to-show", () => {
      splashShownAt = Date.now();
      currentSplash.show();
      resolve();
    });
    currentSplash.webContents.once("did-fail-load", (_event, code, description) => {
      reject(new Error(`Splash screen failed to load (${code}): ${description}`));
    });
    void currentSplash.loadFile(path.join(sourceDir, "splash.html")).catch(reject);
  });
}

async function dismissSplashWindow() {
  const currentSplash = splashWindow;
  if (!currentSplash || currentSplash.isDestroyed()) return;
  const remaining = Math.max(0, SPLASH_MIN_DURATION_MS - (Date.now() - splashShownAt));
  if (remaining) {
    await new Promise((resolve) => setTimeout(resolve, remaining));
  }
  if (currentSplash.isDestroyed()) return;
  await currentSplash.webContents
    .executeJavaScript("document.documentElement.classList.add('is-leaving')")
    .catch(() => undefined);
  await new Promise((resolve) => setTimeout(resolve, SPLASH_FADE_DURATION_MS));
  if (!currentSplash.isDestroyed()) currentSplash.close();
}

function closeSplashWindow() {
  if (splashWindow && !splashWindow.isDestroyed()) splashWindow.destroy();
  splashWindow = null;
}

async function createMainWindow({ showWhenReady = true } = {}) {
  const state = loadWindowState();
  mainWindow = new BrowserWindow({
    title: PRODUCT_NAME,
    show: false,
    width: state.width,
    height: state.height,
    ...(Number.isFinite(state.x) && Number.isFinite(state.y) ? { x: state.x, y: state.y } : {}),
    minWidth: 1100,
    minHeight: 700,
    backgroundColor: "#090f1b",
    icon: app.isPackaged ? process.execPath : path.join(desktopDir, "build", "icon.png"),
    webPreferences: {
      preload: path.join(sourceDir, "preload.cjs"),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      devTools: !app.isPackaged,
      additionalArguments: [
        `--vsb-api-base=${backendUrl}`,
        `--vsb-app-version=${app.getVersion()}`,
        `--vsb-packaged=${app.isPackaged}`,
        `--vsb-safe-mode=${Boolean(safeModeReason)}`,
        `--vsb-launch-started=${launchStartedAt}`,
      ],
    },
  });
  if (state.maximized) mainWindow.maximize();
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url === "about:blank") {
      return {
        action: "allow",
        overrideBrowserWindowOptions: {
          autoHideMenuBar: true,
          webPreferences: { nodeIntegration: false, contextIsolation: true, sandbox: true },
        },
      };
    }
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(backendUrl)) event.preventDefault();
  });
  mainWindow.on("close", (event) => {
    saveWindowState();
    if (shutdownComplete || shuttingDown) return;
    // Keep the renderer alive briefly so it can flush local activity state,
    // then let the central shutdown path stop both bundled services.
    event.preventDefault();
    mainWindow?.hide();
    app.quit();
  });
  mainWindow.on("closed", () => { mainWindow = null; });
  mainWindow.on("unresponsive", async () => {
    await recordRuntimeIncident({
      component: "renderer",
      incident_type: "unresponsive",
      outcome: "observed",
      reason: "The renderer did not respond for the Electron unresponsive threshold.",
      recovery_attempted: false,
      recovery_succeeded: false,
    });
    const answer = await dialog.showMessageBox(mainWindow, {
      type: "warning",
      title: `${PRODUCT_NAME} is not responding`,
      message: "The interface has stopped responding.",
      detail: "Waiting preserves the current process. Reloading may discard unsaved workspace state and never retries a database mutation.",
      buttons: ["Wait", "Reload safely", "Open diagnostics"],
      defaultId: 0,
      cancelId: 0,
      noLink: true,
    });
    if (answer.response === 1 && mainWindow && !mainWindow.isDestroyed()) mainWindow.reload();
    if (answer.response === 2) await shell.openPath(logsDir);
  });
  if (showWhenReady) mainWindow.once("ready-to-show", () => mainWindow?.show());
  await mainWindow.loadURL(initialUiUrl());
}

function setupReliabilityHandlers() {
  app.on("render-process-gone", (_event, webContents, details) => {
    if (!mainWindow || mainWindow.isDestroyed() || webContents.id !== mainWindow.webContents.id) return;
    if (details.reason === "clean-exit") return;
    const now = Date.now();
    rendererRecreations = recentTimestamps(rendererRecreations, 5 * 60_000, now);
    rendererRecreations.push(now);
    runtimeLedger.rendererCrashes = recentTimestamps(runtimeLedger.rendererCrashes, 5 * 60_000, now);
    runtimeLedger.rendererCrashes.push(now);
    writeJsonAtomic(runtimeLedgerPath, runtimeLedger);
    void recordRuntimeIncident({
      component: "renderer",
      incident_type: "crash",
      outcome: rendererRecreations.length <= 2 ? "observed" : "safe_mode",
      reason: details.reason || "renderer process gone",
      recovery_attempted: rendererRecreations.length <= 2,
      recovery_succeeded: false,
    });
    if (rendererRecreations.length > 2) {
      void enterSafeMode("The renderer failed more than twice within five minutes.");
      return;
    }
    const failedWindow = mainWindow;
    mainWindow = null;
    if (!failedWindow.isDestroyed()) failedWindow.destroy();
    void createMainWindow().then(() => {
      emitRuntimeStatus("healthy", "The interface process was restarted.");
    }).catch((error) => enterSafeMode(`Renderer restoration failed: ${error?.message || error}`));
  });

  app.on("child-process-gone", (_event, details) => {
    if (String(details.type).toLowerCase() !== "gpu") return;
    runtimeLedger.gpuFailureRepeats = Number(runtimeLedger.gpuFailureRepeats || 0) + 1;
    writeJsonAtomic(runtimeLedgerPath, runtimeLedger);
    void recordRuntimeIncident({
      component: "gpu",
      incident_type: "crash",
      outcome: runtimeLedger.gpuFailureRepeats >= 2 ? "safe_mode" : "observed",
      reason: details.reason || "GPU process exited.",
      recovery_attempted: false,
      recovery_succeeded: false,
    });
    if (runtimeLedger.gpuFailureRepeats >= 2) {
      safeModeReason = "The GPU process repeatedly failed. Hardware acceleration will be disabled on the next launch.";
      emitRuntimeStatus("degraded", safeModeReason);
    }
  });

  powerMonitor.on("suspend", () => {
    log("System suspend detected; requesting an activity checkpoint.");
    void requestSafeCheckpoint(5_000);
    emitRuntimeStatus("unknown", "The computer is suspending.");
  });
  powerMonitor.on("resume", () => {
    log("System resume detected; validating local services.");
    emitRuntimeStatus("recovering", "Validating services after resume.");
    void Promise.all([
      probeService("backend", `${backendUrl}/api/health`, backendToken),
      probeService("parser", `${parserUrl}/health`),
    ]).then(() => emitRuntimeStatus("healthy"));
  });
  powerMonitor.on("lock-screen", () => {
    mainWindow?.webContents.send("vsb-runtime-status", runtimeStatusPayload("unknown", "The Windows session is locked."));
  });
}

function deliverDeepLink(url) {
  if (!url) return;
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
    mainWindow.webContents.send("vsb-deep-link", url);
  } else {
    pendingDeepLink = url;
  }
}

const singleInstance = app.requestSingleInstanceLock();
if (!singleInstance) {
  app.quit();
} else {
  app.on("second-instance", (_event, argv) => deliverDeepLink(findDeepLink(argv)));
  app.on("before-quit", (event) => {
    if (shutdownComplete) return;
    event.preventDefault();
    if (shuttingDown) return;
    shuttingDown = true;
    mainWindow?.hide();
    closeSplashWindow();
    if (serviceMonitor) clearInterval(serviceMonitor);
    if (memoryMonitor) clearInterval(memoryMonitor);
    const backupBeforeExit = updateStatus.state === "ready"
      ? createVerifiedPreUpdateBackup()
      : Promise.resolve(true);
    void (async () => {
      const [checkpointResult, backupResult] = await Promise.allSettled([
        requestSafeCheckpoint(1_500),
        backupBeforeExit,
      ]);
      if (checkpointResult.status !== "fulfilled" || checkpointResult.value !== true) {
        log("Renderer checkpoint was unavailable; continuing the user-requested shutdown.");
      }
      if (backupResult.status !== "fulfilled" || backupResult.value !== true) {
        autoUpdater.autoInstallOnAppQuit = false;
      }
      try {
        await stopRuntime();
      } catch (error) {
        log(`Runtime shutdown reported an error: ${error?.message || error}`);
      }
      shutdownComplete = true;
      runtimeLedger.lastLaunchHealthy = true;
      runtimeLedger.lastCleanShutdownAt = Date.now();
      writeJsonAtomic(runtimeLedgerPath, runtimeLedger);
      log("Desktop runtime stopped.");
      await flushLogs();
      app.quit();
    })();
  });
  app.on("window-all-closed", () => app.quit());
  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    registerProtocol();
    log(`Starting ${PRODUCT_NAME} ${app.getVersion()} packaged=${app.isPackaged}.`);
    try {
      await createSplashWindow();
    } catch (error) {
      closeSplashWindow();
      log(`Splash screen was unavailable: ${error?.message || error}`);
    }
    if (!await ensurePrerequisites()) {
      closeSplashWindow();
      shutdownComplete = true;
      app.quit();
      return;
    }
    if (!await startRuntimeWithRecovery()) {
      closeSplashWindow();
      shutdownComplete = true;
      app.quit();
      return;
    }
    setupSessionSecurity();
    setupIpcHandlers();
    await createMainWindow({ showWhenReady: false });
    await dismissSplashWindow();
    mainWindow?.show();
    mainWindow?.focus();
    pruneCrashDumps();
    setupReliabilityHandlers();
    startServiceMonitoring();
    startMemoryMonitoring();
    setupUpdater();
    const healthyTimer = setTimeout(() => {
      if (safeModeReason || backendHealthFailures || parserHealthFailures || recoveryPromise) return;
      runtimeLedger.lastLaunchHealthy = true;
      runtimeLedger.abnormalLaunches = [];
      runtimeLedger.rendererCrashes = [];
      runtimeLedger.criticalMemoryRepeats = 0;
      runtimeLedger.gpuFailureRepeats = 0;
      runtimeLedger.mainRelaunchAttempted = false;
      runtimeLedger.lastHealthyVersion = app.getVersion();
      runtimeLedger.lastHealthyAt = Date.now();
      writeJsonAtomic(runtimeLedgerPath, runtimeLedger);
      emitRuntimeStatus("healthy");
    }, 60_000);
    healthyTimer.unref();
  }).catch(async (error) => {
    closeSplashWindow();
    fatalLog(`Fatal desktop error: ${error?.stack || error}`);
    await dialog.showMessageBox({
      type: "error",
      title: `${PRODUCT_NAME} failed`,
      message: "The desktop application encountered a fatal startup error.",
      detail: `${error?.message || error}\n\nLog: ${logPath}`,
    });
    app.quit();
  });
}

let fatalHandling = false;
function handleFatalRuntimeError(kind, error) {
  if (fatalHandling) return;
  fatalHandling = true;
  const message = sanitizeDiagnosticText(error?.stack || error?.message || error || kind);
  fatalLog(`${kind}: ${message}`);
  runtimeLedger.lastLaunchHealthy = false;
  runtimeLedger.lastFatalError = { kind, at: Date.now(), message: message.slice(0, 240) };
  if (!runtimeLedger.mainRelaunchAttempted) {
    runtimeLedger.mainRelaunchAttempted = true;
    writeJsonAtomic(runtimeLedgerPath, runtimeLedger);
    app.relaunch({ args: process.argv.slice(1) });
  } else {
    writeJsonAtomic(runtimeLedgerPath, runtimeLedger);
  }
  app.exit(1);
}

process.on("uncaughtException", (error) => handleFatalRuntimeError("uncaughtException", error));
process.on("unhandledRejection", (error) => handleFatalRuntimeError("unhandledRejection", error));
