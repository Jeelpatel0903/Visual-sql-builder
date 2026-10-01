"use client";

import { create } from "zustand";
import type { WorkspaceDetail, WorkspaceState, WorkspaceSummary } from "@/lib/types";

const STORAGE_KEY = "vsb-workspace-index-v1";
const MAX_ACTIVE_TABS = 100;

export type WorkspaceSaveState =
  | WorkspaceState
  | "not_saved";

interface PersistedWorkspaceIndex {
  version: 1;
  active_id: string | null;
  open: Array<{ id: string; revision: number }>;
}

interface WorkspaceIndexState {
  workspaces: WorkspaceSummary[];
  openIds: string[];
  activeId: string | null;
  saveStates: Record<string, WorkspaceSaveState>;
  hydrated: boolean;
  loading: boolean;
  error: string | null;
  initialize: (workspaces: WorkspaceSummary[]) => void;
  setLoading: (loading: boolean) => void;
  setError: (error: string | null) => void;
  upsert: (workspace: WorkspaceSummary | WorkspaceDetail) => void;
  remove: (workspaceId: string) => void;
  open: (workspaceId: string) => boolean;
  close: (workspaceId: string) => void;
  activate: (workspaceId: string) => void;
  reorder: (workspaceId: string, direction: -1 | 1) => void;
  setSaveState: (workspaceId: string, state: WorkspaceSaveState) => void;
  reset: () => void;
}

function readIndex(): PersistedWorkspaceIndex | null {
  if (typeof window === "undefined") return null;
  try {
    const parsed = JSON.parse(
      window.localStorage.getItem(STORAGE_KEY) ?? "null"
    ) as Partial<PersistedWorkspaceIndex> | null;
    if (
      !parsed
      || parsed.version !== 1
      || !Array.isArray(parsed.open)
      || parsed.open.some(
        (item) => (
          !item
          || typeof item.id !== "string"
          || typeof item.revision !== "number"
        )
      )
      || (
        parsed.active_id !== null
        && typeof parsed.active_id !== "string"
      )
    ) {
      return null;
    }
    return {
      version: 1,
      active_id: parsed.active_id ?? null,
      open: parsed.open.slice(0, MAX_ACTIVE_TABS),
    };
  } catch {
    return null;
  }
}

function persist(
  workspaces: WorkspaceSummary[],
  openIds: string[],
  activeId: string | null
) {
  if (typeof window === "undefined") return;
  const revisions = new Map(
    workspaces.map((workspace) => [workspace.id, workspace.revision])
  );
  const payload: PersistedWorkspaceIndex = {
    version: 1,
    active_id: activeId,
    open: openIds
      .slice(0, MAX_ACTIVE_TABS)
      .map((id) => ({ id, revision: revisions.get(id) ?? 0 })),
  };
  try {
    // This payload intentionally contains only opaque IDs, revisions, and
    // order. SQL, names, snippets, bindings, and editor content never enter
    // browser persistence.
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // Backend persistence remains authoritative when browser storage is denied.
  }
}

function sorted(workspaces: WorkspaceSummary[]): WorkspaceSummary[] {
  return [...workspaces].sort(
    (left, right) => (
      Number(right.pinned) - Number(left.pinned)
      || left.display_order - right.display_order
      || Date.parse(right.updated_at) - Date.parse(left.updated_at)
    )
  );
}

export const useWorkspaceIndexStore = create<WorkspaceIndexState>((set, get) => ({
  workspaces: [],
  openIds: [],
  activeId: null,
  saveStates: {},
  hydrated: false,
  loading: false,
  error: null,
  initialize: (workspaces) => {
    const available = new Set(workspaces.map((workspace) => workspace.id));
    const persisted = readIndex();
    const persistedOpen = (persisted?.open ?? [])
      .map((item) => item.id)
      .filter((id) => available.has(id));
    const fallback = sorted(workspaces).slice(0, 1).map((item) => item.id);
    const openIds = (persistedOpen.length ? persistedOpen : fallback)
      .slice(0, MAX_ACTIVE_TABS);
    const activeId = (
      persisted?.active_id && openIds.includes(persisted.active_id)
        ? persisted.active_id
        : openIds[0] ?? null
    );
    const saveStates = Object.fromEntries(
      workspaces.map((workspace) => [workspace.id, workspace.state])
    );
    persist(workspaces, openIds, activeId);
    set({
      workspaces: sorted(workspaces),
      openIds,
      activeId,
      saveStates,
      hydrated: true,
      loading: false,
      error: null,
    });
  },
  setLoading: (loading) => set({ loading }),
  setError: (error) => set({ error }),
  upsert: (workspace) => set((state) => {
    const exists = state.workspaces.some((item) => item.id === workspace.id);
    const workspaces = sorted(
      exists
        ? state.workspaces.map((item) => (
            item.id === workspace.id ? { ...item, ...workspace } : item
          ))
        : [...state.workspaces, workspace]
    );
    const openIds = exists || state.openIds.length >= MAX_ACTIVE_TABS
      ? state.openIds
      : [...state.openIds, workspace.id];
    const activeId = state.activeId ?? workspace.id;
    persist(workspaces, openIds, activeId);
    return {
      workspaces,
      openIds,
      activeId,
      saveStates: {
        ...state.saveStates,
        [workspace.id]: workspace.state,
      },
    };
  }),
  remove: (workspaceId) => set((state) => {
    const workspaces = state.workspaces.filter(
      (workspace) => workspace.id !== workspaceId
    );
    const openIds = state.openIds.filter((id) => id !== workspaceId);
    const activeId = state.activeId === workspaceId
      ? openIds[0] ?? null
      : state.activeId;
    const saveStates = { ...state.saveStates };
    delete saveStates[workspaceId];
    persist(workspaces, openIds, activeId);
    return { workspaces, openIds, activeId, saveStates };
  }),
  open: (workspaceId) => {
    const state = get();
    if (!state.workspaces.some((item) => item.id === workspaceId)) return false;
    if (
      !state.openIds.includes(workspaceId)
      && state.openIds.length >= MAX_ACTIVE_TABS
    ) {
      set({
        error: `The ${MAX_ACTIVE_TABS}-tab limit is reached. Close a tab before reopening another workspace.`,
      });
      return false;
    }
    const openIds = state.openIds.includes(workspaceId)
      ? state.openIds
      : [...state.openIds, workspaceId];
    persist(state.workspaces, openIds, workspaceId);
    set({ openIds, activeId: workspaceId, error: null });
    return true;
  },
  close: (workspaceId) => set((state) => {
    const index = state.openIds.indexOf(workspaceId);
    const openIds = state.openIds.filter((id) => id !== workspaceId);
    const activeId = state.activeId === workspaceId
      ? openIds[Math.min(Math.max(index, 0), openIds.length - 1)] ?? null
      : state.activeId;
    persist(state.workspaces, openIds, activeId);
    return { openIds, activeId };
  }),
  activate: (workspaceId) => {
    if (!get().openIds.includes(workspaceId)) return;
    persist(get().workspaces, get().openIds, workspaceId);
    set({ activeId: workspaceId, error: null });
  },
  reorder: (workspaceId, direction) => set((state) => {
    const index = state.openIds.indexOf(workspaceId);
    const target = index + direction;
    if (index < 0 || target < 0 || target >= state.openIds.length) return {};
    const openIds = [...state.openIds];
    [openIds[index], openIds[target]] = [openIds[target], openIds[index]];
    persist(state.workspaces, openIds, state.activeId);
    return { openIds };
  }),
  setSaveState: (workspaceId, saveState) => set((state) => ({
    saveStates: { ...state.saveStates, [workspaceId]: saveState },
  })),
  reset: () => set({
    workspaces: [],
    openIds: [],
    activeId: null,
    saveStates: {},
    hydrated: false,
    loading: false,
    error: null,
  }),
}));

export { MAX_ACTIVE_TABS, STORAGE_KEY as WORKSPACE_INDEX_STORAGE_KEY };
