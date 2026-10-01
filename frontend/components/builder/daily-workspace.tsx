"use client";

import * as React from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  Copy,
  Database,
  FilePlus2,
  FolderOpen,
  Loader2,
  Pin,
  PinOff,
  Save,
  X,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  WorkspaceDetail,
  WorkspacePayloadV1,
  WorkspaceSummary,
} from "@/lib/types";
import {
  currentWorkspacePayload,
  emptyWorkspacePayload,
  newIdempotencyKey,
  sha256Hex,
  workspaceMutationFingerprint,
} from "@/lib/workspace-runtime";
import {
  hydrateCanvasWorkspace,
  useCanvasStore,
} from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useFeatureStore } from "@/stores/feature-store";
import { useParameterStore } from "@/stores/parameter-store";
import {
  MAX_ACTIVE_TABS,
  useWorkspaceIndexStore,
} from "@/stores/workspace-index-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import {
  consumeWorkspaceDatabaseSwitch,
  peekWorkspaceDatabaseSwitch,
  registerWorkspaceFlush,
} from "@/lib/workspace-switch";

interface DailyWorkspaceContextValue {
  enabled: boolean;
  busy: boolean;
  active: WorkspaceSummary | null;
  dirty: boolean;
  conflict: ApiError | null;
  createBlank: () => Promise<void>;
  duplicateActive: () => Promise<void>;
  activate: (workspaceId: string) => Promise<void>;
  requestClose: (workspaceId: string) => void;
  closeMode: (mode: "save" | "recoverable" | "discard") => Promise<void>;
  saveExplicit: () => Promise<boolean>;
  renameActive: () => Promise<void>;
  togglePin: () => Promise<void>;
  reloadActive: () => Promise<void>;
  openBothAfterConflict: () => Promise<void>;
  copyActiveSql: () => Promise<void>;
  rebind: (workspaceId: string) => Promise<void>;
  recoveryOpen: boolean;
  setRecoveryOpen: (open: boolean) => void;
  closeCandidate: WorkspaceSummary | null;
}

const DailyWorkspaceContext = React.createContext<DailyWorkspaceContextValue | null>(null);

export function useDailyWorkspace() {
  const value = React.useContext(DailyWorkspaceContext);
  if (!value) {
    throw new Error("Daily Workspace context is unavailable.");
  }
  return value;
}

function featureEnabled() {
  return useFeatureStore.getState().features.some(
    (feature) => (
      feature.key === "daily_workspace_v3"
      && feature.enabled
      && feature.available
    )
  );
}

function sameDatabase(workspace: WorkspaceSummary, database: string | null) {
  return Boolean(
    database
    && workspace.binding.database_name.localeCompare(
      database,
      undefined,
      { sensitivity: "accent" }
    ) === 0
  );
}

export function DailyWorkspaceProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const enabled = useFeatureStore((state) => state.features.some(
    (feature) => (
      feature.key === "daily_workspace_v3"
      && feature.enabled
      && feature.available
    )
  ));
  const sessionId = useConnectionStore((state) => state.sessionId);
  const database = useConnectionStore((state) => state.database);
  const workspaces = useWorkspaceIndexStore((state) => state.workspaces);
  const activeId = useWorkspaceIndexStore((state) => state.activeId);
  const saveStates = useWorkspaceIndexStore((state) => state.saveStates);
  const workspaceIndexHydrated = useWorkspaceIndexStore(
    (state) => state.hydrated
  );
  const workspaceIndexLoading = useWorkspaceIndexStore(
    (state) => state.loading
  );
  const active = workspaces.find(
    (workspace) => workspace.id === activeId
  ) ?? null;
  const [busy, setBusy] = React.useState(false);
  const [conflict, setConflict] = React.useState<ApiError | null>(null);
  const [recoveryOpen, setRecoveryOpen] = React.useState(false);
  const [closeCandidate, setCloseCandidate] = React.useState<WorkspaceSummary | null>(null);
  const dirtyRef = React.useRef(false);
  const hydratingRef = React.useRef(false);
  const savePromiseRef = React.useRef<Promise<boolean> | null>(null);
  const debounceRef = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  const activeIdRef = React.useRef<string | null>(null);
  const mountedRef = React.useRef(true);

  React.useEffect(() => {
    activeIdRef.current = activeId;
  }, [activeId]);

  const markClean = React.useCallback((workspaceId: string) => {
    if (activeIdRef.current === workspaceId) dirtyRef.current = false;
    useWorkspaceIndexStore.getState().setSaveState(workspaceId, "clean");
  }, []);

  const hydrate = React.useCallback((
    detail: WorkspaceDetail,
    requireApply = true
  ) => {
    hydratingRef.current = true;
    try {
      hydrateCanvasWorkspace(
        detail.payload.sql,
        detail.payload.consistency_mode,
        detail.payload.canvas.state,
        detail.payload.canvas.positions,
        { requireApply }
      );
      useParameterStore.getState().replaceDefinitions(
        detail.payload.parameter_definitions ?? []
      );
      useParameterStore.getState().setProfileReference(
        detail.payload.active_parameter_profile_id ?? null
      );
      dirtyRef.current = false;
      const store = useWorkspaceIndexStore.getState();
      store.upsert(detail);
      store.open(detail.id);
      store.activate(detail.id);
      store.setSaveState(detail.id, detail.state);
      setConflict(null);
    } finally {
      queueMicrotask(() => {
        hydratingRef.current = false;
      });
    }
  }, []);

  const loadWorkspace = React.useCallback(async (
    workspaceId: string,
    options: { requireApply?: boolean } = {}
  ) => {
    if (!sessionId) return;
    const summary = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === workspaceId
    );
    if (summary && !sameDatabase(summary, database)) {
      useWorkspaceIndexStore.getState().setSaveState(
        workspaceId, "unavailable"
      );
      useWorkspaceIndexStore.getState().setError(
        `${summary.name} is bound to ${summary.binding.database_name}. Rebind a copy before opening it in ${database ?? "the current database"}.`
      );
      return;
    }
    setBusy(true);
    try {
      const detail = await api.getWorkspace(sessionId, workspaceId);
      if (!mountedRef.current || useConnectionStore.getState().sessionId !== sessionId) return;
      hydrate(detail, options.requireApply !== false);
    } catch (error) {
      useWorkspaceIndexStore.getState().setError(
        error instanceof Error ? error.message : "Workspace could not be opened."
      );
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }, [database, hydrate, sessionId]);

  const createFromPayload = React.useCallback(async (
    payload: WorkspacePayloadV1,
    name: string
  ): Promise<WorkspaceDetail | null> => {
    if (!sessionId) return null;
    setBusy(true);
    try {
      const sourceHash = await sha256Hex(payload.sql);
      const created = await api.createWorkspace(
        sessionId,
        newIdempotencyKey("workspace-create"),
        {
          name,
          display_order: useWorkspaceIndexStore.getState().openIds.length,
          context_generation: useConnectionStore.getState().contextGeneration,
          source_hash: sourceHash,
          payload,
        }
      );
      hydrate(created, Boolean(payload.sql));
      return created;
    } catch (error) {
      useWorkspaceIndexStore.getState().setError(
        error instanceof Error ? error.message : "Workspace could not be created."
      );
      return null;
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }, [hydrate, sessionId]);

  const initialize = React.useCallback(async () => {
    if (!enabled || !sessionId || !database) {
      useWorkspaceIndexStore.getState().reset();
      return;
    }
    const store = useWorkspaceIndexStore.getState();
    store.setLoading(true);
    store.setError(null);
    try {
      let workspaces = await api.listWorkspaces(sessionId);
      if (
        useConnectionStore.getState().sessionId !== sessionId
        || useConnectionStore.getState().database !== database
      ) return;
      let matching = workspaces.filter((workspace) => sameDatabase(workspace, database));
      const switchIntent = peekWorkspaceDatabaseSwitch(database);
      if (matching.length === 0 && switchIntent?.mode !== "rebind") {
        const payload = emptyWorkspacePayload();
        const created = await api.createWorkspace(
          sessionId,
          newIdempotencyKey("workspace-initialize"),
          {
            name: "Query 1",
            display_order: 0,
            context_generation: useConnectionStore.getState().contextGeneration,
            source_hash: await sha256Hex(""),
            payload,
          }
        );
        workspaces = [...workspaces, created];
        matching = [created];
      }
      store.initialize(workspaces);
      if (matching.length === 0) return;
      const persistedActive = useWorkspaceIndexStore.getState().activeId;
      const target = matching.find((item) => item.id === persistedActive)
        ?? matching[0];
      useWorkspaceIndexStore.getState().open(target.id);
      await loadWorkspace(target.id);
    } catch (error) {
      store.setError(
        error instanceof Error ? error.message : "Workspaces could not be loaded."
      );
      store.setLoading(false);
    }
  }, [database, enabled, loadWorkspace, sessionId]);

  React.useEffect(() => {
    mountedRef.current = true;
    void initialize();
    return () => {
      mountedRef.current = false;
    };
  }, [initialize]);

  const save = React.useCallback(async (
    reason: "autosave" | "explicit"
  ): Promise<boolean> => {
    if (!enabled || !sessionId) return false;
    if (savePromiseRef.current) {
      await savePromiseRef.current;
      if (reason === "autosave" && !dirtyRef.current) return true;
    }
    const workspaceId = activeIdRef.current;
    const summary = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === workspaceId
    );
    if (!workspaceId || !summary || !sameDatabase(summary, useConnectionStore.getState().database)) {
      return false;
    }
    const payload = currentWorkspacePayload();
    const capturedFingerprint = workspaceMutationFingerprint();
    const operation = (async () => {
      useWorkspaceIndexStore.getState().setSaveState(workspaceId, "saving");
      try {
        const sourceHash = await sha256Hex(payload.sql);
        const latest = useWorkspaceIndexStore.getState().workspaces.find(
          (item) => item.id === workspaceId
        );
        if (!latest) return false;
        const common = {
          expected_revision: latest.revision,
          context_generation: useConnectionStore.getState().contextGeneration,
          source_hash: sourceHash,
          payload,
        };
        const result = reason === "explicit"
          ? await api.updateWorkspace(
              sessionId,
              workspaceId,
              newIdempotencyKey("workspace-save"),
              {
                ...common,
                name: latest.name,
                pinned: latest.pinned,
                display_order: latest.display_order,
              }
            )
          : await api.checkpointWorkspace(
              sessionId,
              workspaceId,
              newIdempotencyKey("workspace-checkpoint"),
              common
            );
        useWorkspaceIndexStore.getState().upsert(result);
        const unchanged = (
          activeIdRef.current === workspaceId
          && workspaceMutationFingerprint() === capturedFingerprint
        );
        if (unchanged) {
          markClean(workspaceId);
        } else {
          dirtyRef.current = true;
          useWorkspaceIndexStore.getState().setSaveState(workspaceId, "dirty");
        }
        setConflict(null);
        return true;
      } catch (error) {
        const apiError = error instanceof ApiError ? error : null;
        if (
          apiError?.code === "STALE_ARTIFACT_REVISION"
          || apiError?.status === 409
        ) {
          setConflict(apiError);
          useWorkspaceIndexStore.getState().setSaveState(workspaceId, "conflict");
        } else {
          useWorkspaceIndexStore.getState().setSaveState(workspaceId, "not_saved");
          useWorkspaceIndexStore.getState().setError(
            error instanceof Error ? error.message : "Workspace was not saved."
          );
        }
        dirtyRef.current = true;
        return false;
      }
    })();
    savePromiseRef.current = operation;
    try {
      return await operation;
    } finally {
      if (savePromiseRef.current === operation) savePromiseRef.current = null;
    }
  }, [enabled, markClean, sessionId]);

  React.useEffect(() => {
    if (!enabled || !activeId) return;
    let previousFingerprint = workspaceMutationFingerprint();
    const changed = () => {
      if (hydratingRef.current || activeIdRef.current !== activeId) return;
      const nextFingerprint = workspaceMutationFingerprint();
      if (nextFingerprint === previousFingerprint) return;
      previousFingerprint = nextFingerprint;
      dirtyRef.current = true;
      useWorkspaceIndexStore.getState().setSaveState(activeId, "dirty");
      if (debounceRef.current) clearTimeout(debounceRef.current);
      debounceRef.current = setTimeout(() => {
        if (dirtyRef.current) void save("autosave");
      }, 2_000);
    };
    const unsubscribeCanvas = useCanvasStore.subscribe(changed);
    const unsubscribeParameters = useParameterStore.subscribe(changed);
    const interval = setInterval(() => {
      if (dirtyRef.current) void save("autosave");
    }, 30_000);
    return () => {
      unsubscribeCanvas();
      unsubscribeParameters();
      clearInterval(interval);
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [activeId, enabled, save]);

  React.useEffect(() => {
    if (!enabled) return;
    const warn = (event: BeforeUnloadEvent) => {
      if (!dirtyRef.current) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [enabled]);

  const activate = React.useCallback(async (workspaceId: string) => {
    if (workspaceId === activeIdRef.current) return;
    if (dirtyRef.current && !(await save("autosave"))) return;
    await loadWorkspace(workspaceId);
  }, [loadWorkspace, save]);

  const createBlank = React.useCallback(async () => {
    const count = useWorkspaceIndexStore.getState().workspaces.length + 1;
    await createFromPayload(emptyWorkspacePayload(), `Query ${count}`);
  }, [createFromPayload]);

  const duplicateActive = React.useCallback(async () => {
    const current = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === activeIdRef.current
    );
    if (!current) return;
    await createFromPayload(
      currentWorkspacePayload(),
      `${current.name} copy`
    );
  }, [createFromPayload]);

  const saveExplicit = React.useCallback(
    () => save("explicit"),
    [save]
  );

  React.useEffect(() => {
    if (!enabled) {
      registerWorkspaceFlush(null);
      return;
    }
    registerWorkspaceFlush(async () => (
      !dirtyRef.current || await save("autosave")
    ));
    return () => registerWorkspaceFlush(null);
  }, [enabled, save]);

  const requestClose = React.useCallback((workspaceId: string) => {
    const workspace = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === workspaceId
    );
    if (!workspace) return;
    const dirty = (
      workspaceId === activeIdRef.current
      && dirtyRef.current
    ) || ["dirty", "not_saved", "conflict"].includes(
      useWorkspaceIndexStore.getState().saveStates[workspaceId] ?? ""
    );
    if (dirty) {
      setCloseCandidate(workspace);
      return;
    }
    useWorkspaceIndexStore.getState().close(workspaceId);
  }, []);

  const closeMode = React.useCallback(async (
    mode: "save" | "recoverable" | "discard"
  ) => {
    const candidate = closeCandidate;
    if (!candidate) return;
    if (candidate.id !== activeIdRef.current) {
      useWorkspaceIndexStore.getState().close(candidate.id);
      setCloseCandidate(null);
      return;
    }
    if (mode === "save" && !(await save("explicit"))) return;
    if (mode === "recoverable" && !(await save("autosave"))) return;
    useWorkspaceIndexStore.getState().close(candidate.id);
    dirtyRef.current = false;
    setCloseCandidate(null);
    const nextId = useWorkspaceIndexStore.getState().activeId;
    if (nextId) await loadWorkspace(nextId);
    else await createBlank();
  }, [closeCandidate, createBlank, loadWorkspace, save]);

  const updateMetadata = React.useCallback(async (
    patch: { name?: string; pinned?: boolean }
  ) => {
    const current = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === activeIdRef.current
    );
    if (!current || !sessionId) return;
    const payload = currentWorkspacePayload();
    try {
      setBusy(true);
      const result = await api.updateWorkspace(
        sessionId,
        current.id,
        newIdempotencyKey("workspace-metadata"),
        {
          expected_revision: current.revision,
          context_generation: useConnectionStore.getState().contextGeneration,
          source_hash: await sha256Hex(payload.sql),
          name: patch.name ?? current.name,
          pinned: patch.pinned ?? current.pinned,
          display_order: current.display_order,
          payload,
        }
      );
      useWorkspaceIndexStore.getState().upsert(result);
      markClean(current.id);
    } catch (error) {
      useWorkspaceIndexStore.getState().setError(
        error instanceof Error ? error.message : "Workspace metadata could not be saved."
      );
    } finally {
      setBusy(false);
    }
  }, [markClean, sessionId]);

  const renameActive = React.useCallback(async () => {
    const current = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === activeIdRef.current
    );
    if (!current) return;
    const name = window.prompt("Workspace name", current.name)?.trim();
    if (!name || name === current.name) return;
    await updateMetadata({ name });
  }, [updateMetadata]);

  const togglePin = React.useCallback(async () => {
    const current = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === activeIdRef.current
    );
    if (current) await updateMetadata({ pinned: !current.pinned });
  }, [updateMetadata]);

  const reloadActive = React.useCallback(async () => {
    if (activeIdRef.current) await loadWorkspace(activeIdRef.current);
  }, [loadWorkspace]);

  const openBothAfterConflict = React.useCallback(async () => {
    const current = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === activeIdRef.current
    );
    if (!current) return;
    await createFromPayload(
      currentWorkspacePayload(),
      `${current.name} local conflict`
    );
    setConflict(null);
  }, [createFromPayload]);

  const copyActiveSql = React.useCallback(async () => {
    try {
      await navigator.clipboard.writeText(
        useCanvasStore.getState().draftSql
      );
    } catch {
      useWorkspaceIndexStore.getState().setError("Clipboard access was denied. Select and copy the SQL manually.");
    }
  }, []);

  const rebind = React.useCallback(async (
    workspaceId: string,
    alreadyConfirmed = false
  ) => {
    if (!sessionId) return;
    const summary = useWorkspaceIndexStore.getState().workspaces.find(
      (item) => item.id === workspaceId
    );
    if (!summary) return;
    setBusy(true);
    try {
      const request = {
        expected_revision: summary.revision,
        context_generation: useConnectionStore.getState().contextGeneration,
      };
      const preview = await api.previewWorkspaceRebind(
        sessionId, workspaceId, request
      );
      const diagnostic = preview.validation?.diagnostics.find(
        (item) => item.blocking
      );
      const proceed = alreadyConfirmed || window.confirm(
        preview.status === "blocked"
          ? `Create a rebound copy for ${database}? Validation is blocked: ${diagnostic?.message ?? "unresolved database binding"}. The copy cannot Run until fixed and applied.`
          : `Create a non-running copy of ${summary.name} bound to ${database}?`
      );
      if (!proceed) return;
      const result = await api.rebindWorkspace(
        sessionId,
        workspaceId,
        newIdempotencyKey("workspace-rebind"),
        request
      );
      hydrate(result.workspace, true);
      setRecoveryOpen(false);
    } catch (error) {
      useWorkspaceIndexStore.getState().setError(
        error instanceof Error ? error.message : "Workspace could not be rebound."
      );
    } finally {
      setBusy(false);
    }
  }, [database, hydrate, sessionId]);

  React.useEffect(() => {
    if (
      !enabled
      || !database
      || workspaceIndexLoading
      || !workspaceIndexHydrated
    ) return;
    const intent = consumeWorkspaceDatabaseSwitch(database);
    if (!intent?.sourceWorkspaceId) return;
    if (intent.mode === "close") {
      useWorkspaceIndexStore.getState().close(intent.sourceWorkspaceId);
    } else if (intent.mode === "rebind") {
      void rebind(intent.sourceWorkspaceId, true);
    }
  }, [
    database,
    enabled,
    rebind,
    workspaceIndexHydrated,
    workspaceIndexLoading,
  ]);

  React.useEffect(() => {
    const openWorkspace = (event: Event) => {
      const workspaceId = (
        event as CustomEvent<{ workspaceId?: string }>
      ).detail?.workspaceId;
      if (workspaceId) void loadWorkspace(workspaceId);
    };
    window.addEventListener("vsb:open-workspace", openWorkspace);
    return () => window.removeEventListener(
      "vsb:open-workspace", openWorkspace
    );
  }, [loadWorkspace]);

  const value = React.useMemo<DailyWorkspaceContextValue>(() => ({
    enabled,
    busy,
    active,
    dirty: Boolean(
      active && ["dirty", "not_saved", "conflict"].includes(
        saveStates[active.id] ?? ""
      )
    ),
    conflict,
    createBlank,
    duplicateActive,
    activate,
    requestClose,
    closeMode,
    saveExplicit,
    renameActive,
    togglePin,
    reloadActive,
    openBothAfterConflict,
    copyActiveSql,
    rebind,
    recoveryOpen,
    setRecoveryOpen,
    closeCandidate,
  }), [
    activate,
    active,
    busy,
    closeCandidate,
    closeMode,
    conflict,
    copyActiveSql,
    createBlank,
    duplicateActive,
    enabled,
    saveStates,
    openBothAfterConflict,
    rebind,
    recoveryOpen,
    reloadActive,
    renameActive,
    requestClose,
    saveExplicit,
    togglePin,
  ]);

  return (
    <DailyWorkspaceContext.Provider value={value}>
      {children}
    </DailyWorkspaceContext.Provider>
  );
}

function stateLabel(state: string) {
  return state.replaceAll("_", " ");
}

function environmentClass(environment: string) {
  if (environment === "production") {
    return "border-red-500/50 bg-red-500/10 text-red-950 dark:text-red-100";
  }
  if (environment === "staging") {
    return "border-amber-500/50 bg-amber-500/10 text-amber-950 dark:text-amber-100";
  }
  if (environment === "test" || environment === "development") {
    return "border-sky-500/50 bg-sky-500/10 text-sky-950 dark:text-sky-100";
  }
  return "border-amber-500/50 bg-amber-500/10 text-amber-950 dark:text-amber-100";
}

export function DailyWorkspaceChrome() {
  const runtime = useDailyWorkspace();
  const index = useWorkspaceIndexStore();
  const connection = useConnectionStore();
  const user = useFeatureStore((state) => state.user);
  if (!runtime.enabled) return null;

  const open = index.openIds
    .map((id) => index.workspaces.find((workspace) => workspace.id === id))
    .filter((workspace): workspace is WorkspaceSummary => Boolean(workspace));
  const retained = index.workspaces.filter(
    (workspace) => !index.openIds.includes(workspace.id)
  );

  return (
    <>
      <div className={cn(
        "flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-1 text-[11px]",
        environmentClass(connection.environment)
      )} role="status" aria-label="Current database environment and binding">
        <span className="font-semibold uppercase">
          {connection.environment === "unclassified"
            ? "Unclassified environment"
            : connection.environment}
        </span>
        <span className="flex items-center gap-1">
          <Database className="h-3 w-3" />
          {connection.server ?? "No server"} / {connection.database ?? "No database"}
        </span>
        <span>{user?.display_name ?? "SQL principal"}</span>
        <span className="ml-auto">
          Context {connection.contextGeneration}
          {connection.environment === "unclassified" && " · classify this connection before governed operations"}
        </span>
      </div>

      <div className="flex shrink-0 items-center border-b border-border bg-card/60">
        <div
          className="flex min-w-0 flex-1 overflow-x-auto"
          role="toolbar"
          aria-label="Query workspaces"
        >
          {open.map((workspace, position) => {
            const state = index.saveStates[workspace.id] ?? workspace.state;
            const selected = workspace.id === index.activeId;
            return (
              <div
                key={workspace.id}
                className={cn(
                  "group flex shrink-0 items-center border-r border-border",
                  selected ? "bg-background" : "bg-card/20"
                )}
              >
                <button
                  type="button"
                  aria-pressed={selected}
                  onClick={() => void runtime.activate(workspace.id)}
                  title={`${workspace.name} — ${workspace.binding.server_name} / ${workspace.binding.database_name}; ${stateLabel(state)}`}
                  className="flex max-w-52 items-center gap-1.5 px-2 py-1.5 text-[11px]"
                >
                  {workspace.pinned && <Pin className="h-3 w-3 shrink-0" />}
                  <span className="truncate">{workspace.name}</span>
                  <span className={cn(
                    "h-1.5 w-1.5 shrink-0 rounded-full",
                    state === "conflict" || state === "not_saved"
                      ? "bg-red-400"
                      : state === "dirty" || state === "recoverable"
                        ? "bg-amber-400"
                        : state === "saving"
                          ? "animate-pulse bg-sky-400"
                          : "bg-emerald-400"
                  )} aria-label={stateLabel(state)} />
                </button>
                <button
                  type="button"
                  onClick={() => runtime.requestClose(workspace.id)}
                  className="mr-1 inline-flex h-6 w-6 items-center justify-center rounded text-muted-foreground opacity-60 hover:bg-accent hover:text-foreground group-hover:opacity-100"
                  aria-label={`Close ${workspace.name}`}
                >
                  <X className="h-3 w-3" />
                </button>
                {selected && (
                  <>
                    <button
                      type="button"
                      disabled={position === 0}
                      onClick={() => index.reorder(workspace.id, -1)}
                      className="sr-only"
                    >
                      Move tab left
                    </button>
                    <button
                      type="button"
                      disabled={position === open.length - 1}
                      onClick={() => index.reorder(workspace.id, 1)}
                      className="sr-only"
                    >
                      Move tab right
                    </button>
                  </>
                )}
              </div>
            );
          })}
        </div>
        <div className="flex shrink-0 items-center gap-0.5 px-1">
          <Button
            variant="ghost"
            size="sm"
            className="h-7 gap-1 px-2 text-[11px]"
            onClick={() => void runtime.createBlank()}
            disabled={runtime.busy || open.length >= MAX_ACTIVE_TABS}
            title={`New query tab (${open.length}/${MAX_ACTIVE_TABS})`}
          >
            <FilePlus2 className="h-3.5 w-3.5" /> New
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="h-7 gap-1 px-2 text-[11px]"
            onClick={() => runtime.setRecoveryOpen(true)}
          >
            <FolderOpen className="h-3.5 w-3.5" /> Workspaces
          </Button>
          {runtime.busy && <Loader2 className="mx-1 h-3.5 w-3.5 animate-spin" />}
        </div>
      </div>

      {runtime.active && (
        <div className="flex shrink-0 flex-wrap items-center gap-1 border-b border-border bg-background/70 px-2 py-1">
          <Button variant="ghost" size="sm" className="h-6 px-2 text-[10px]" onClick={() => void runtime.saveExplicit()}>
            <Save className="mr-1 h-3 w-3" /> Save
          </Button>
          <Button variant="ghost" size="sm" className="h-6 px-2 text-[10px]" onClick={() => void runtime.renameActive()}>
            Rename
          </Button>
          <Button variant="ghost" size="sm" className="h-6 px-2 text-[10px]" onClick={() => void runtime.duplicateActive()}>
            <Copy className="mr-1 h-3 w-3" /> Duplicate
          </Button>
          <Button variant="ghost" size="sm" className="h-6 px-2 text-[10px]" onClick={() => void runtime.togglePin()}>
            {runtime.active.pinned ? <PinOff className="mr-1 h-3 w-3" /> : <Pin className="mr-1 h-3 w-3" />}
            {runtime.active.pinned ? "Unpin" : "Pin"}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-[10px]"
            disabled={index.openIds.indexOf(runtime.active.id) === 0}
            onClick={() => index.reorder(runtime.active!.id, -1)}
            aria-label={`Move ${runtime.active.name} left`}
          >
            <ArrowLeft className="h-3 w-3" />
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-[10px]"
            disabled={index.openIds.indexOf(runtime.active.id) === index.openIds.length - 1}
            onClick={() => index.reorder(runtime.active!.id, 1)}
            aria-label={`Move ${runtime.active.name} right`}
          >
            <ArrowRight className="h-3 w-3" />
          </Button>
          <span className="ml-auto text-[10px] text-muted-foreground">
            Revision {runtime.active.revision} · {stateLabel(index.saveStates[runtime.active.id] ?? runtime.active.state)}
          </span>
        </div>
      )}

      {index.error && (
        <div className="flex shrink-0 items-center gap-2 border-b border-red-500/30 bg-red-500/10 px-3 py-1.5 text-[11px] text-red-200" role="alert">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span className="min-w-0 flex-1">{index.error}</span>
          <button type="button" onClick={() => index.setError(null)} aria-label="Dismiss workspace error"><X className="h-3 w-3" /></button>
        </div>
      )}

      {runtime.conflict && (
        <div className="flex shrink-0 flex-wrap items-center gap-1 border-b border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-100" role="alert">
          <AlertTriangle className="h-3.5 w-3.5" />
          <span className="mr-2">A newer revision exists. Neither side was overwritten.</span>
          <Button size="sm" variant="outline" className="h-6 text-[10px]" onClick={() => void runtime.reloadActive()}>Open latest</Button>
          <Button size="sm" variant="outline" className="h-6 text-[10px]" onClick={() => void runtime.openBothAfterConflict()}>Open both</Button>
          <Button size="sm" variant="outline" className="h-6 text-[10px]" onClick={() => void runtime.copyActiveSql()}>Copy SQL</Button>
          <Button size="sm" variant="ghost" className="h-6 text-[10px]" onClick={() => void runtime.reloadActive()}>Discard local</Button>
        </div>
      )}

      <Dialog open={runtime.recoveryOpen} onOpenChange={runtime.setRecoveryOpen}>
        <DialogContent className="max-h-[80vh] max-w-3xl overflow-hidden">
          <DialogHeader>
            <DialogTitle>Workspace and recovery center</DialogTitle>
            <p className="text-sm text-muted-foreground">
              Reopen acknowledged encrypted revisions. Nothing is run, validated, formatted, or sent to AI automatically.
            </p>
          </DialogHeader>
          <div className="max-h-[55vh] space-y-2 overflow-auto">
            {retained.map((workspace) => {
              const currentBinding = sameDatabase(workspace, connection.database);
              return (
                <div key={workspace.id} className="flex items-center gap-3 rounded-md border border-border p-3">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{workspace.name}</p>
                    <p className="text-[11px] text-muted-foreground">
                      {workspace.binding.server_name} / {workspace.binding.database_name} · revision {workspace.revision} · {new Date(workspace.updated_at).toLocaleString()}
                    </p>
                    <div className="mt-1 flex gap-1">
                      <Badge variant="outline" className="text-[9px]">{stateLabel(workspace.state)}</Badge>
                      <Badge variant="outline" className="text-[9px]">{workspace.binding.environment}</Badge>
                    </div>
                  </div>
                  {currentBinding ? (
                    <Button size="sm" onClick={() => { index.open(workspace.id); void runtime.activate(workspace.id); runtime.setRecoveryOpen(false); }}>
                      Open
                    </Button>
                  ) : (
                    <Button size="sm" variant="outline" onClick={() => void runtime.rebind(workspace.id)}>
                      Rebind copy
                    </Button>
                  )}
                </div>
              );
            })}
            {retained.length === 0 && (
              <p className="py-10 text-center text-sm text-muted-foreground">Every retained workspace is already open.</p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => runtime.setRecoveryOpen(false)}>Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={Boolean(runtime.closeCandidate)} onOpenChange={(open) => !open && runtime.closeMode("discard")}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Close dirty workspace?</DialogTitle>
            <p className="text-sm text-muted-foreground">
              Choose how to handle {runtime.closeCandidate?.name}. No option executes its SQL.
            </p>
          </DialogHeader>
          <DialogFooter className="flex-wrap">
            <Button variant="ghost" onClick={() => void runtime.closeMode("discard")}>Discard local</Button>
            <Button variant="outline" onClick={() => void runtime.closeMode("recoverable")}>Keep recoverable</Button>
            <Button onClick={() => void runtime.closeMode("save")}><Check className="mr-1 h-4 w-4" /> Save and close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

export function useDailyWorkspaceEnabled() {
  return useFeatureStore((state) => state.loaded && featureEnabled());
}
