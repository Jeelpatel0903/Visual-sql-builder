const { contextBridge, ipcRenderer } = require("electron");

function argumentValue(prefix) {
  const value = process.argv.find((argument) => argument.startsWith(prefix));
  return value ? value.slice(prefix.length) : "";
}

const apiBaseUrl = argumentValue("--vsb-api-base=");
const appVersion = argumentValue("--vsb-app-version=");
const isPackaged = argumentValue("--vsb-packaged=") === "true";
const isSafeMode = argumentValue("--vsb-safe-mode=") === "true";
const launchStartedAt = Number(argumentValue("--vsb-launch-started=")) || 0;

contextBridge.exposeInMainWorld("vsbDesktop", Object.freeze({
  apiBaseUrl,
  appVersion,
  isPackaged,
  isSafeMode,
  launchStartedAt,
  onDeepLink(listener) {
    if (typeof listener !== "function") return () => undefined;
    const handler = (_event, url) => {
      if (typeof url === "string") listener(url);
    };
    ipcRenderer.on("vsb-deep-link", handler);
    return () => ipcRenderer.removeListener("vsb-deep-link", handler);
  },
  getSecureSession() {
    return ipcRenderer.invoke("vsb:get-secure-session");
  },
  setSecureSession(value) {
    return ipcRenderer.invoke("vsb:set-secure-session", value);
  },
  getRuntimeStatus() {
    return ipcRenderer.invoke("vsb:get-runtime-status");
  },
  onRuntimeStatus(listener) {
    if (typeof listener !== "function") return () => undefined;
    const handler = (_event, status) => {
      if (status && typeof status === "object") listener(status);
    };
    ipcRenderer.on("vsb-runtime-status", handler);
    return () => ipcRenderer.removeListener("vsb-runtime-status", handler);
  },
  onResourcePressure(listener) {
    if (typeof listener !== "function") return () => undefined;
    const handler = (_event, status) => {
      if (status && typeof status === "object") listener(status);
    };
    ipcRenderer.on("vsb-resource-pressure", handler);
    return () => ipcRenderer.removeListener("vsb-resource-pressure", handler);
  },
  onShutdownReadyRequest(listener) {
    if (typeof listener !== "function") return () => undefined;
    const handler = async (_event, acknowledgementChannel) => {
      if (typeof acknowledgementChannel !== "string" || !acknowledgementChannel.startsWith("vsb:shutdown-ready:")) return;
      try {
        const ready = await listener();
        if (ready === false) return;
        ipcRenderer.send(acknowledgementChannel);
      } catch {
        // The main process times out and leaves the update/restart pending.
      }
    };
    ipcRenderer.on("vsb-shutdown-ready-request", handler);
    return () => ipcRenderer.removeListener("vsb-shutdown-ready-request", handler);
  },
  restartNormally() {
    return ipcRenderer.invoke("vsb:restart-normal");
  },
  restartSafeMode() {
    return ipcRenderer.invoke("vsb:restart-safe-mode");
  },
  checkForUpdates() {
    return ipcRenderer.invoke("vsb:check-for-updates");
  },
  installUpdate() {
    return ipcRenderer.invoke("vsb:install-update");
  },
  openUpdateDownload() {
    return ipcRenderer.invoke("vsb:open-update-download");
  },
  getUpdateStatus() {
    return ipcRenderer.invoke("vsb:get-update-status");
  },
  onUpdateStatus(listener) {
    if (typeof listener !== "function") return () => undefined;
    const handler = (_event, status) => {
      if (status && typeof status === "object") listener(status);
    };
    ipcRenderer.on("vsb-update-status", handler);
    return () => ipcRenderer.removeListener("vsb-update-status", handler);
  },
  openLogs() {
    return ipcRenderer.invoke("vsb:open-logs");
  },
  clearCaches() {
    return ipcRenderer.invoke("vsb:clear-caches");
  },
  createSupportBundle(includeCrashDumps = false) {
    return ipcRenderer.invoke("vsb:create-support-bundle", includeCrashDumps === true);
  },
  previewSupportBundle(includeCrashDumps = false) {
    return ipcRenderer.invoke("vsb:preview-support-bundle", includeCrashDumps === true);
  },
}));
