"use client";

import * as React from "react";
import { Activity, AlertCircle, Database, LifeBuoy, Loader2, Moon, Network, Plug, RefreshCw, RotateCcw, Settings2, ShieldAlert, Sparkles, Sun, Unplug } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { SESSION_STORAGE_KEY, useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useCanvasStore } from "@/stores/canvas-store";
import { useSpStore } from "@/stores/sp-store";
import { useSchemaExplorerStore } from "@/stores/schema-explorer-store";
import { useUiStore, type AppTab, type AppTheme } from "@/stores/ui-store";
import { isFeatureVisible, useFeatureStore } from "@/stores/feature-store";
import { api, ApiError, getExplorerWorkspaceId } from "@/lib/api";
import { cn } from "@/lib/utils";
import AppTelemetry from "@/components/app-center/app-telemetry";
import BackgroundTaskIndicator from "@/components/app-center/background-task-indicator";
import GlobalCommandPalette from "@/components/global-command-palette";
import { enqueue, flushObservability, observabilitySessionId, recordActivity } from "@/lib/observability";
import { activeCriticalOperations } from "@/lib/operation-guard";
import {
  cancelWorkspaceDatabaseSwitch,
  prepareWorkspaceDatabaseSwitch,
  type WorkspaceDatabaseSwitchMode,
} from "@/lib/workspace-switch";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

const ConnectionTab = React.lazy(() => import("@/components/connection/connection-tab"));
const BuilderTab = React.lazy(() => import("@/components/builder/builder-tab"));
const SpTab = React.lazy(() => import("@/components/sp/sp-tab"));
const SpViewerTab = React.lazy(() => import("@/components/sp-viewer/sp-viewer-tab"));
const SpProfilerTab = React.lazy(() => import("@/components/sp-profiler/sp-profiler-tab"));
const SpBuilderTab = React.lazy(() => import("@/components/sp-builder/sp-builder-tab"));
const InsightsTab = React.lazy(() => import("@/components/intelligence/insights-tab"));
const AiAssistantTab = React.lazy(() => import("@/components/ai-assistant/ai-assistant-tab"));
const FeatureSettingsTab = React.lazy(() => import("@/components/settings/feature-settings-tab"));
const AppCenterTab = React.lazy(() => import("@/components/app-center/app-center-tab"));
const loadSchemaExplorerTab = () => import("@/components/schema-explorer/schema-explorer-tab");
const SchemaExplorerTab = React.lazy(loadSchemaExplorerTab);
const schemaExplorerEnabled = process.env.NEXT_PUBLIC_SCHEMA_EXPLORER_ENABLED === "true";

function TabFallback() {
  return (
    <div className="flex h-full items-center justify-center gap-2 bg-background text-sm text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin text-primary" />
      Opening workspace...
    </div>
  );
}

export default function AppShell() {
  const { tab, theme, setTab: setRawTab, setTheme } = useUiStore();
  const {
    sessionId,
    server,
    database,
    databases,
    sessionHydrated,
    needsResume,
    setSession,
    setDatabases,
    setDatabase,
    hydrateSession,
    clearSession,
  } = useConnectionStore();
  const setSchema = useSchemaStore((s) => s.setSchema);
  const loadSchema = useSchemaStore((s) => s.loadSchema);
  const clearCanvas = useCanvasStore((s) => s.clearCanvas);
  const resetSp = useSpStore((s) => s.reset);
  const resetExplorer = useSchemaExplorerStore((s) => s.reset);
  const features = useFeatureStore((state) => state.features);
  const featuresLoaded = useFeatureStore((state) => state.loaded);
  const loadFeatures = useFeatureStore((state) => state.load);
  const applyFeatures = useFeatureStore((state) => state.apply);
  const resetFeatures = useFeatureStore((state) => state.reset);
  const isTabEnabled = useFeatureStore((state) => state.isTabEnabled);
  const warmedExplorerSession = React.useRef<string | null>(null);
  const featureSession = React.useRef<string | null>(null);
  const deepLinkApplied = React.useRef(false);
  const databaseRequest = React.useRef(0);
  const [databaseSwitching, setDatabaseSwitching] = React.useState(false);
  const [databaseRefreshing, setDatabaseRefreshing] = React.useState(false);
  const [databaseError, setDatabaseError] = React.useState<string | null>(null);
  const [runtimeStatus, setRuntimeStatus] = React.useState<Record<string, unknown> | null>(null);
  const [databaseSwitchRequest, setDatabaseSwitchRequest] = React.useState<string | null>(null);
  const wasRecovering = React.useRef(false);
  const safeMode = Boolean(
    (typeof window !== "undefined" && window.vsbDesktop?.isSafeMode)
    || runtimeStatus?.safeMode
  );

  const connected = Boolean(sessionId);
  const setTab = React.useCallback((nextTab: AppTab) => {
    if (safeMode && !["connection", "builder", "app-center", "feature-settings"].includes(nextTab)) {
      setRawTab("app-center");
      return;
    }
    setRawTab((safeMode && nextTab === "builder") || isTabEnabled(nextTab)
      ? nextTab
      : "feature-settings");
  }, [isTabEnabled, safeMode, setRawTab]);
  const enabled = React.useCallback(
    (featureKey: string) => features.some(
      (feature) => (
        isFeatureVisible(feature.key)
        && feature.key === featureKey
        && feature.enabled
        && feature.available
      )
    ),
    [features]
  );

  React.useEffect(() => {
    hydrateSession();
    const syncAcrossTabs = (event: StorageEvent) => {
      if (event.key !== SESSION_STORAGE_KEY) return;
      warmedExplorerSession.current = null;
      setSchema(null);
      clearCanvas();
      resetSp();
      resetExplorer();
      if (event.newValue === null) clearSession();
      else hydrateSession();
    };
    window.addEventListener("storage", syncAcrossTabs);
    return () => window.removeEventListener("storage", syncAcrossTabs);
  }, [clearCanvas, clearSession, hydrateSession, resetExplorer, resetSp, setSchema]);

  React.useEffect(() => {
    const desktop = window.vsbDesktop;
    if (!desktop) return;
    void desktop.getRuntimeStatus?.().then(setRuntimeStatus).catch(() => undefined);
    const unsubscribeStatus = desktop.onRuntimeStatus?.((status) => {
      setRuntimeStatus(status);
      const memory = status.memory as { totalBytes?: number } | undefined;
      const metrics = status.metrics as { cpuPercent?: number } | undefined;
      if (typeof memory?.totalBytes === "number") {
        enqueue({
          kind: "performance",
          metric: "working_set_bytes",
          client_session_id: observabilitySessionId(),
          component: "desktop_host",
          value: memory.totalBytes,
          unit: "bytes",
          outcome: "observed",
        });
      }
      if (typeof metrics?.cpuPercent === "number") {
        enqueue({
          kind: "performance",
          metric: "cpu_percent",
          client_session_id: observabilitySessionId(),
          component: "desktop_host",
          value: metrics.cpuPercent,
          unit: "percent",
          outcome: "observed",
        });
      }
      const state = String(status.status || "unknown");
      if (state === "recovering") wasRecovering.current = true;
      if (state === "healthy" && wasRecovering.current) {
        wasRecovering.current = false;
        recordActivity("runtime_component_restarted", {
          workspace: "app",
          outcome: "success",
          recovered: true,
        });
        hydrateSession();
      }
    });
    const unsubscribePressure = desktop.onResourcePressure?.((pressure) => {
      if (pressure.level === "soft" && useUiStore.getState().tab !== "builder") {
        useCanvasStore.getState().setResults(null);
      }
      if (pressure.level === "critical") {
        void flushObservability();
        window.dispatchEvent(new Event("vsb:critical-memory"));
      }
    });
    const unsubscribeShutdown = desktop.onShutdownReadyRequest?.(async () => {
      if (activeCriticalOperations().length > 0) return false;
      recordActivity("app_session_ended", {
        workspace: "app",
        surface: "desktop",
        app_version: desktop.appVersion,
      });
      await flushObservability();
      return true;
    });
    return () => {
      unsubscribeStatus?.();
      unsubscribePressure?.();
      unsubscribeShutdown?.();
    };
  }, [hydrateSession]);

  React.useEffect(() => {
    if (!sessionHydrated || !needsResume || !sessionId) return;
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let delay = 1_000;

    const resume = async () => {
      try {
        const result = await api.resumeSession(sessionId);
        if (cancelled || useConnectionStore.getState().sessionId !== sessionId) return;
        setSession({
          sessionId,
          server: result.server ?? server ?? "SQL Server",
          database: result.database ?? database ?? "",
          environment: result.environment ?? "unclassified",
          databases: result.databases,
          contextGeneration: result.context_generation,
        });
        if (result.user && result.features?.length) {
          applyFeatures({ user: result.user, features: result.features });
        }
        // Restore the ordinary builder schema in the background. Explorer data is
        // separately warmed by its existing permission-scoped cache flow.
        void loadSchema(sessionId).catch(() => undefined);
      } catch (error) {
        if (cancelled || useConnectionStore.getState().sessionId !== sessionId) return;
        if (error instanceof ApiError && error.status === 401) {
          clearSession();
          warmedExplorerSession.current = null;
          setSchema(null);
          clearCanvas();
          resetSp();
          resetExplorer();
          setTab("connection");
          return;
        }
        // Backend restarts and temporary SQL/network outages should not log the
        // user out. Keep the durable session and retry quietly with capped backoff.
        retryTimer = setTimeout(() => void resume(), delay);
        delay = Math.min(delay * 2, 15_000);
      }
    };

    void resume();
    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [
    clearCanvas,
    clearSession,
    database,
    needsResume,
    loadSchema,
    resetExplorer,
    resetSp,
    server,
    sessionHydrated,
    sessionId,
    applyFeatures,
    setSchema,
    setSession,
    setTab,
  ]);

  React.useEffect(() => {
    if (featureSession.current !== sessionId) {
      featureSession.current = sessionId;
      resetFeatures();
    }
    if (!sessionId || needsResume) return;
    void loadFeatures(sessionId).catch(() => undefined);
  }, [loadFeatures, needsResume, resetFeatures, sessionId]);

  React.useEffect(() => {
    if (!(safeMode && tab === "builder") && !isTabEnabled(tab)) {
      setRawTab("feature-settings");
    }
    if (safeMode && !["connection", "builder", "app-center", "feature-settings"].includes(tab)) {
      setRawTab("app-center");
    }
  }, [features, isTabEnabled, safeMode, setRawTab, tab]);

  React.useEffect(() => {
    try {
      const saved = window.localStorage.getItem("vsb-theme");
      if (saved === "light" || saved === "dark") {
        setTheme(saved);
        return;
      }
    } catch {
      // Theme persistence is optional.
    }
    if (window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
      setTheme("dark");
    }
  }, [setTheme]);

  React.useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.style.colorScheme = theme;
    try {
      window.localStorage.setItem("vsb-theme", theme);
    } catch {
      // Keep the active theme even when persistence is unavailable.
    }
  }, [theme]);

  React.useEffect(() => {
    if (deepLinkApplied.current || !sessionHydrated) return;
    if (sessionId && !featuresLoaded) return;
    const requested = new URLSearchParams(window.location.search).get("tab");
    const known: AppTab[] = [
      "connection", "builder", "sp", "sp-viewer", "sp-profiler", "sp-builder",
      "schema-explorer", "insights", "ai-assistant", "feature-settings", "app-center",
    ];
    if (requested && known.includes(requested as AppTab)) {
      setTab(requested as AppTab);
    }
    deepLinkApplied.current = true;
  }, [featuresLoaded, sessionHydrated, sessionId, setTab]);

  React.useEffect(() => {
    const restoreNavigation = (event: PopStateEvent) => {
      const state = (
        event.state && typeof event.state === "object"
          ? event.state
          : {}
      ) as { vsbTab?: AppTab; vsbFocusId?: string };
      const requested = state.vsbTab
        ?? new URLSearchParams(window.location.search).get("tab");
      const known: AppTab[] = [
        "connection", "builder", "sp", "sp-viewer", "sp-profiler", "sp-builder",
        "schema-explorer", "insights", "ai-assistant",
        "feature-settings", "app-center",
      ];
      if (requested && known.includes(requested as AppTab)) {
        setTab(requested as AppTab);
      }
      window.dispatchEvent(new Event("vsb:location-change"));
      const focusId = state.vsbFocusId;
      if (focusId) {
        window.setTimeout(() => {
          document.getElementById(focusId)?.focus();
        }, 0);
      }
    };
    window.addEventListener("popstate", restoreNavigation);
    return () => window.removeEventListener("popstate", restoreNavigation);
  }, [setTab]);

  React.useEffect(() => {
    const unsubscribe = window.vsbDesktop?.onDeepLink((rawUrl) => {
      try {
        const incoming = new URL(rawUrl);
        if (incoming.protocol !== "visual-sql-builder:") return;
        const nextUrl = new URL(window.location.href);
        nextUrl.search = incoming.search;
        window.history.replaceState({}, "", nextUrl);
        window.dispatchEvent(new Event("vsb:location-change"));
        const requested = incoming.searchParams.get("tab") as AppTab | null;
        if (requested) {
          setTab(requested);
        }
      } catch {
        // Invalid external deep links never alter the active workspace.
      }
    });
    return unsubscribe;
  }, [setTab]);

  React.useEffect(() => {
    if (safeMode || !schemaExplorerEnabled || !enabled("schema_explorer") || !sessionId || !database || needsResume) return;
    const databaseSessionKey = `${sessionId}:${database}`;
    if (warmedExplorerSession.current === databaseSessionKey) return;
    warmedExplorerSession.current = databaseSessionKey;
    resetExplorer();
    let cancelled = false;

    const warm = () => {
      if (cancelled) return;
      // Heavy graph code and catalogue work begin only after browser idle time.
      void loadSchemaExplorerTab();
      const workspaceId = getExplorerWorkspaceId();
      void api.explorerContext(sessionId, workspaceId, database ?? undefined)
      .then(async (context) => {
        if (cancelled || useConnectionStore.getState().sessionId !== sessionId) return;
        const explorer = useSchemaExplorerStore.getState();
        explorer.setContext(context);
        explorer.setWarnings(context.warnings);
        if (context.cache.snapshot_id) {
          void api.explorerSearch(sessionId, workspaceId, {
            q: "", kinds: ["table", "view", "column"], mode: "partial", limit: 50, database: context.database,
          }).then((response) => {
            if (!cancelled && useConnectionStore.getState().sessionId === sessionId
                && useSchemaExplorerStore.getState().context?.cache.snapshot_id === context.cache.snapshot_id) {
              useSchemaExplorerStore.getState().setResults(response.items, response.total, response.next_cursor);
            }
          }).catch(() => undefined);
        }
        if (!context.cache.snapshot_id || context.cache.stale) {
          await api.explorerRefresh(sessionId, workspaceId, context.database, false);
        }
      })
      .catch(() => {
        // The tab owns user-facing errors. Pre-warming is deliberately best effort.
      });
    };
    const idleWindow = window as Window & {
      requestIdleCallback?: (callback: () => void, options?: { timeout: number }) => number;
      cancelIdleCallback?: (id: number) => void;
    };
    const idleId = idleWindow.requestIdleCallback?.(warm, { timeout: 5_000 });
    const fallback = idleId === undefined ? window.setTimeout(warm, 3_000) : undefined;

    return () => {
      cancelled = true;
      if (idleId !== undefined) idleWindow.cancelIdleCallback?.(idleId);
      if (fallback !== undefined) window.clearTimeout(fallback);
    };
  }, [database, enabled, needsResume, resetExplorer, safeMode, sessionId]);

  const resetDatabaseWorkspace = React.useCallback(() => {
    warmedExplorerSession.current = null;
    setSchema(null);
    clearCanvas();
    resetSp();
    resetExplorer();
  }, [clearCanvas, resetExplorer, resetSp, setSchema]);

  async function handleDatabaseRefresh() {
    if (!sessionId || databaseSwitching) return;
    const requestId = ++databaseRequest.current;
    setDatabaseRefreshing(true);
    setDatabaseError(null);
    try {
      const result = await api.listDatabases(sessionId);
      if (requestId !== databaseRequest.current
          || useConnectionStore.getState().sessionId !== sessionId) return;
      if (result.database !== useConnectionStore.getState().database) {
        resetDatabaseWorkspace();
        setDatabase(result.database, result.databases, result.context_generation);
        try {
          await loadSchema(sessionId, { force: true });
        } catch (error) {
          if (requestId === databaseRequest.current) {
            setDatabaseError(
              `Database context changed to ${result.database}, but its schema could not be loaded: `
              + (error instanceof Error ? error.message : "Unknown error")
            );
          }
        }
      } else {
        setDatabases(result.databases);
      }
    } catch (error) {
      if (requestId !== databaseRequest.current) return;
      setDatabaseError(error instanceof Error ? error.message : "Could not refresh databases.");
    } finally {
      if (requestId === databaseRequest.current) setDatabaseRefreshing(false);
    }
  }

  async function performDatabaseChange(
    nextDatabase: string,
    workspaceMode?: WorkspaceDatabaseSwitchMode
  ) {
    if (!sessionId || !nextDatabase || nextDatabase === database || databaseSwitching) return;
    const canvas = useCanvasStore.getState();
    const hasDatabaseWork = canvas.nodes.length > 0 || canvas.draftSql.trim().length > 0;
    const dailyWorkspace = enabled("daily_workspace_v3");
    if (dailyWorkspace && hasDatabaseWork && workspaceMode === undefined) {
      setDatabaseSwitchRequest(nextDatabase);
      return;
    }
    if (!dailyWorkspace && hasDatabaseWork && !window.confirm(
      `Switch from ${database ?? "the current database"} to ${nextDatabase}? `
      + "The current Query Builder canvas, SQL, and results will be cleared."
    )) return;
    if (dailyWorkspace && workspaceMode) {
      const prepared = await prepareWorkspaceDatabaseSwitch(
        workspaceMode,
        nextDatabase,
        useWorkspaceIndexStore.getState().activeId,
      );
      if (!prepared) {
        setDatabaseError("The active workspace could not be saved, so the database switch was cancelled.");
        return;
      }
    }

    const requestId = ++databaseRequest.current;
    setDatabaseSwitching(true);
    setDatabaseError(null);
    try {
      const result = await api.switchDatabase(sessionId, nextDatabase);
      if (requestId !== databaseRequest.current
          || useConnectionStore.getState().sessionId !== sessionId) return;

      resetDatabaseWorkspace();
      setDatabase(result.database, result.databases, result.context_generation);
      try {
        await loadSchema(sessionId, { force: true });
      } catch (error) {
        if (requestId === databaseRequest.current) {
          setDatabaseError(
            `Switched to ${result.database}, but its schema could not be loaded: `
            + (error instanceof Error ? error.message : "Unknown error")
          );
        }
      }
    } catch (error) {
      cancelWorkspaceDatabaseSwitch();
      if (requestId !== databaseRequest.current) return;
      setDatabaseError(error instanceof Error ? error.message : "Database switch failed.");
    } finally {
      if (requestId === databaseRequest.current) setDatabaseSwitching(false);
    }
  }

  async function handleDatabaseChange(nextDatabase: string) {
    await performDatabaseChange(nextDatabase);
  }

  async function handleDisconnect() {
    if (!sessionId) return;
    try {
      await api.disconnect(sessionId);
    } catch {
      // session may already be gone server-side; clear locally regardless
    }
    clearSession();
    databaseRequest.current += 1;
    resetDatabaseWorkspace();
    setTab("connection");
  }

  return (
    <div className="flex h-screen flex-col bg-background text-foreground">
      <AppTelemetry />
      <Dialog open={Boolean(databaseSwitchRequest)} onOpenChange={(open) => {
        if (!open) setDatabaseSwitchRequest(null);
      }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Switch database safely</DialogTitle>
            <p className="text-sm text-muted-foreground">
              The active workspace will be autosaved first. Choose what should happen to its tab after switching from {database ?? "the current database"} to {databaseSwitchRequest}.
            </p>
          </DialogHeader>
          <div className="grid gap-2">
            <Button variant="outline" className="h-auto justify-start p-3 text-left" onClick={() => {
              const target = databaseSwitchRequest;
              setDatabaseSwitchRequest(null);
              if (target) void performDatabaseChange(target, "keep");
            }}>
              <span><strong className="block">Keep unavailable</strong><span className="text-xs text-muted-foreground">Retain the old database tab and open/create a target-database workspace.</span></span>
            </Button>
            <Button variant="outline" className="h-auto justify-start p-3 text-left" onClick={() => {
              const target = databaseSwitchRequest;
              setDatabaseSwitchRequest(null);
              if (target) void performDatabaseChange(target, "rebind");
            }}>
              <span><strong className="block">Create rebound copy</strong><span className="text-xs text-muted-foreground">Keep the original and create a non-running target-database copy after validation preview.</span></span>
            </Button>
            <Button variant="outline" className="h-auto justify-start p-3 text-left" onClick={() => {
              const target = databaseSwitchRequest;
              setDatabaseSwitchRequest(null);
              if (target) void performDatabaseChange(target, "close");
            }}>
              <span><strong className="block">Close old tab</strong><span className="text-xs text-muted-foreground">Autosave and close the old database tab without deleting its recoverable backend workspace.</span></span>
            </Button>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setDatabaseSwitchRequest(null)}>Cancel</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <header className="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 border-b px-3 py-1.5 sm:px-4">
        <div className="flex items-center gap-2">
          <Network className="h-5 w-5 text-primary" />
          <span className="text-sm font-semibold tracking-tight">
            Visual SQL Builder
          </span>
        </div>
        <div className="flex min-w-0 flex-wrap items-center justify-end gap-2 sm:gap-3">
          <BackgroundTaskIndicator onClick={() => setTab("app-center")} />
          <GlobalCommandPalette />
          <div className="hidden sm:block"><ThemeToggle value={theme} onChange={setTheme} /></div>
          {connected ? (
            <>
              <Badge variant="success" className="hidden max-w-44 gap-1.5 truncate md:inline-flex" title={server ?? undefined}>
                {needsResume ? <Loader2 className="h-3 w-3 animate-spin" /> : <Database className="h-3 w-3" />}
                {needsResume ? "Reconnecting..." : server}
              </Badge>
              {needsResume && (
                <Button
                  variant="outline"
                  size="sm"
                  className="h-8"
                  onClick={hydrateSession}
                >
                  Retry
                </Button>
              )}
              <div className="flex min-w-44 max-w-64 flex-1 items-center gap-1 sm:w-56">
                <Select
                  aria-label="Global database"
                  title="Changes the active database across every workspace"
                  searchPlaceholder="Search databases..."
                  value={database ?? ""}
                  onChange={(event) => void handleDatabaseChange(event.target.value)}
                  disabled={needsResume || databaseSwitching || databases.length === 0}
                  loading={databaseSwitching}
                  className="h-8 bg-card text-xs"
                >
                  {databases.map((item) => <option key={item} value={item}>{item}</option>)}
                </Select>
                <Button
                  variant="outline"
                  size="icon"
                  className="h-8 w-8 shrink-0"
                  onClick={() => void handleDatabaseRefresh()}
                  disabled={needsResume || databaseSwitching || databaseRefreshing}
                  aria-label="Refresh database list"
                  title="Refresh accessible databases"
                >
                  <RefreshCw className={cn("h-3.5 w-3.5", databaseRefreshing && "animate-spin")} />
                </Button>
              </div>
              {databaseError && (
                <Badge variant="destructive" className="max-w-64 gap-1 truncate" title={databaseError}>
                  <AlertCircle className="h-3 w-3 shrink-0" />
                  {databaseError}
                </Badge>
              )}
              <Button
                variant="outline"
                size="sm"
                onClick={handleDisconnect}
                className="h-8 gap-1.5 px-2 sm:px-3"
              >
                <Unplug className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Disconnect</span>
              </Button>
            </>
          ) : (
            <Badge variant="secondary" className="gap-1.5">
              <Plug className="h-3 w-3" />
              Not connected
            </Badge>
          )}
        </div>
      </header>
      {safeMode && (
        <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-100">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span className="min-w-52 flex-1">
            <strong>Safe Mode.</strong> {String(runtimeStatus?.reason || "A reliability threshold was reached.")}
          </span>
          <Button variant="outline" size="sm" className="h-7" onClick={() => void window.vsbDesktop?.restartNormally?.()}>
            <RotateCcw className="h-3.5 w-3.5" /> Restart normally
          </Button>
          <Button variant="outline" size="sm" className="h-7" onClick={() => setTab("app-center")}>
            <LifeBuoy className="h-3.5 w-3.5" /> App Center
          </Button>
          <Button variant="ghost" size="sm" className="h-7" onClick={() => void window.vsbDesktop?.openLogs?.()}>
            Open logs
          </Button>
        </div>
      )}

      <Tabs
        value={tab}
        onValueChange={(v) => setTab(v as AppTab)}
        className="min-h-0 flex-1"
      >
        <div className="flex shrink-0 items-center border-b px-4 py-2">
          <TabsList className="max-w-full overflow-x-auto">
            <TabsTrigger value="connection">Connection</TabsTrigger>
            {(safeMode || enabled("query_builder")) && <TabsTrigger value="builder">Query Builder</TabsTrigger>}
            {!safeMode && enabled("sp_diagram") && <TabsTrigger value="sp">SP Diagram</TabsTrigger>}
            {!safeMode && enabled("sp_viewer") && <TabsTrigger value="sp-viewer">SP Viewer</TabsTrigger>}
            {!safeMode && enabled("sp_profiler") && <TabsTrigger value="sp-profiler">SP Profiler</TabsTrigger>}
            {!safeMode && enabled("sp_builder") && <TabsTrigger value="sp-builder">SP Builder</TabsTrigger>}
            {!safeMode && schemaExplorerEnabled && enabled("schema_explorer") && <TabsTrigger value="schema-explorer">Schema Explorer</TabsTrigger>}
            {!safeMode && enabled("insights") && <TabsTrigger value="insights">Insights</TabsTrigger>}
            {!safeMode && enabled("ai_assistant") && <TabsTrigger value="ai-assistant" className="gap-1.5"><Sparkles className="h-3.5 w-3.5" /> AI Assistant</TabsTrigger>}
            <TabsTrigger value="app-center" className="gap-1.5"><Activity className="h-3.5 w-3.5" /> App Center</TabsTrigger>
            <TabsTrigger value="feature-settings" className="gap-1.5"><Settings2 className="h-3.5 w-3.5" /> Feature Settings</TabsTrigger>
          </TabsList>
        </div>

        <TabsContent value="connection" className="h-full overflow-auto">
          <React.Suspense fallback={<TabFallback />}>
            <ConnectionTab onConnected={() => setTab("builder")} />
          </React.Suspense>
        </TabsContent>
        {(safeMode || enabled("query_builder")) && <TabsContent value="builder" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <BuilderTab key={`${sessionId}:${database}`} safeMode={safeMode} />
          </React.Suspense>
        </TabsContent>}
        {!safeMode && enabled("sp_diagram") && <TabsContent value="sp" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <SpTab key={`${sessionId}:${database}`} />
          </React.Suspense>
        </TabsContent>}
        {!safeMode && enabled("sp_viewer") && <TabsContent value="sp-viewer" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <SpViewerTab key={`${sessionId}:${database}`} />
          </React.Suspense>
        </TabsContent>}
        {!safeMode && enabled("sp_profiler") && <TabsContent value="sp-profiler" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <SpProfilerTab key={`${sessionId}:${database}`} />
          </React.Suspense>
        </TabsContent>}
        {!safeMode && enabled("sp_builder") && <TabsContent value="sp-builder" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <SpBuilderTab key={`${sessionId}:${database}`} />
          </React.Suspense>
        </TabsContent>}
        {!safeMode && schemaExplorerEnabled && enabled("schema_explorer") && (
          <TabsContent value="schema-explorer" className="h-full overflow-hidden">
            <React.Suspense fallback={<TabFallback />}>
              <SchemaExplorerTab key={`${sessionId}:${database}`} />
            </React.Suspense>
          </TabsContent>
        )}
        {!safeMode && enabled("insights") && <TabsContent value="insights" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <InsightsTab key={`${sessionId}:${database}`} />
          </React.Suspense>
        </TabsContent>}
        {!safeMode && enabled("ai_assistant") && <TabsContent value="ai-assistant" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <AiAssistantTab key={`${sessionId}:${database}`} />
          </React.Suspense>
        </TabsContent>}
        <TabsContent value="app-center" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <AppCenterTab />
          </React.Suspense>
        </TabsContent>
        <TabsContent value="feature-settings" className="h-full overflow-hidden">
          <React.Suspense fallback={<TabFallback />}>
            <FeatureSettingsTab />
          </React.Suspense>
        </TabsContent>
      </Tabs>
    </div>
  );
}

function ThemeToggle({
  value,
  onChange,
}: {
  value: AppTheme;
  onChange: (theme: AppTheme) => void;
}) {
  return (
    <div className="flex h-8 items-center rounded-md border bg-card p-0.5">
      <button
        type="button"
        onClick={() => onChange("light")}
        className={cn(
          "flex h-6 items-center gap-1 rounded px-2 text-xs font-medium transition-colors",
          value === "light"
            ? "bg-primary text-primary-foreground"
            : "text-muted-foreground hover:bg-accent hover:text-foreground"
        )}
        title="Light mode"
      >
        <Sun className="h-3.5 w-3.5" />
        Light
      </button>
      <button
        type="button"
        onClick={() => onChange("dark")}
        className={cn(
          "flex h-6 items-center gap-1 rounded px-2 text-xs font-medium transition-colors",
          value === "dark"
            ? "bg-primary text-primary-foreground"
            : "text-muted-foreground hover:bg-accent hover:text-foreground"
        )}
        title="Dark mode"
      >
        <Moon className="h-3.5 w-3.5" />
        Dark
      </button>
    </div>
  );
}
