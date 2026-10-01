"use client";

import { create } from "zustand";
import type { ConnectionEnvironment, ConnectionProfile } from "@/lib/types";

interface ConnectionState {
  profiles: ConnectionProfile[];
  sessionId: string | null;
  server: string | null;
  database: string | null;
  environment: ConnectionEnvironment;
  contextGeneration: number;
  databases: string[];
  sessionHydrated: boolean;
  needsResume: boolean;
  setProfiles: (profiles: ConnectionProfile[]) => void;
  setSession: (s: { sessionId: string; server: string; database: string; environment?: ConnectionEnvironment; databases?: string[]; contextGeneration?: number }) => void;
  setDatabases: (databases: string[]) => void;
  setDatabase: (database: string, databases?: string[], contextGeneration?: number) => void;
  hydrateSession: () => void;
  markResumed: () => void;
  clearSession: () => void;
}

const SESSION_STORAGE_KEY = "vsb-database-session";
let hydrationRequest = 0;

function normalizedDatabases(databases: string[], current?: string | null) {
  const unique = new Map<string, string>();
  for (const database of current ? [current, ...databases] : databases) {
    const value = database.trim();
    if (value) unique.set(value.toLocaleLowerCase(), value);
  }
  return [...unique.values()].sort((left, right) => left.localeCompare(right));
}

function persistSession(value: { sessionId: string; server: string; database: string; environment?: ConnectionEnvironment; contextGeneration?: number } | null) {
  if (typeof window === "undefined") return;
  if (window.vsbDesktop?.setSecureSession) {
    void window.vsbDesktop.setSecureSession(value);
    try {
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
    } catch {}
    return;
  }
  try {
    if (value) {
      // Only the opaque bearer id and display labels live in the browser. Credentials
      // remain encrypted in backend SQLite and never enter localStorage.
      window.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(value));
    } else {
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
    }
  } catch {
    // A private/locked-down browser can deny storage. Keep the live session usable.
  }
}

export const useConnectionStore = create<ConnectionState>((set) => ({
  profiles: [],
  sessionId: null,
  server: null,
  database: null,
  environment: "unclassified",
  contextGeneration: 1,
  databases: [],
  sessionHydrated: false,
  needsResume: false,
  setProfiles: (profiles) => set({ profiles }),
  setSession: ({ sessionId, server, database, environment = "unclassified", databases = [], contextGeneration = 1 }) => {
    // Invalidate an older asynchronous desktop hydration. Without this guard,
    // getSecureSession() can resolve after a successful connection and replace
    // the new live session with stale persisted state.
    hydrationRequest += 1;
    persistSession({ sessionId, server, database, environment, contextGeneration });
    set({
      sessionId,
      server,
      database,
      environment,
      contextGeneration,
      databases: normalizedDatabases(databases, database),
      sessionHydrated: true,
      needsResume: false,
    });
  },
  setDatabases: (databases) => set((state) => ({
    databases: normalizedDatabases(databases, state.database),
  })),
  setDatabase: (database, databases = [], contextGeneration) => set((state) => {
    if (!state.sessionId || !state.server) return state;
    hydrationRequest += 1;
    const nextGeneration = contextGeneration ?? state.contextGeneration + 1;
    persistSession({ sessionId: state.sessionId, server: state.server, database, environment: state.environment, contextGeneration: nextGeneration });
    return {
      database,
      contextGeneration: nextGeneration,
      databases: normalizedDatabases(databases.length ? databases : state.databases, database),
      needsResume: false,
    };
  }),
  hydrateSession: () => {
    if (typeof window === "undefined") return;
    const requestId = ++hydrationRequest;
    if (window.vsbDesktop?.getSecureSession) {
      void window.vsbDesktop.getSecureSession().then((saved) => {
        if (requestId !== hydrationRequest) return;
        if (!saved) {
          // One-time migration for older desktop builds that kept the opaque
          // resume id in renderer storage. DPAPI becomes the authority.
          try {
            const legacy = window.localStorage.getItem(SESSION_STORAGE_KEY);
            if (legacy) {
              const parsed = JSON.parse(legacy) as Record<string, unknown>;
              if (
                typeof parsed.sessionId === "string"
                && typeof parsed.server === "string"
                && typeof parsed.database === "string"
              ) {
                const migrated = {
                  sessionId: parsed.sessionId,
                  server: parsed.server,
                  database: parsed.database,
                  environment: (
                    ["development", "test", "staging", "production"].includes(String(parsed.environment))
                      ? parsed.environment
                      : "unclassified"
                  ) as ConnectionEnvironment,
                  contextGeneration: (
                    typeof parsed.contextGeneration === "number"
                      ? Math.max(1, Math.floor(parsed.contextGeneration))
                      : 1
                  ),
                };
                void window.vsbDesktop?.setSecureSession?.(migrated);
                window.localStorage.removeItem(SESSION_STORAGE_KEY);
                set({
                  ...migrated,
                  databases: normalizedDatabases([], migrated.database),
                  sessionHydrated: true,
                  needsResume: true,
                });
                return;
              }
            }
          } catch {
            // Invalid legacy storage is discarded below.
          }
          set({
            sessionId: null,
            server: null,
            database: null,
            environment: "unclassified",
            contextGeneration: 1,
            databases: [],
            sessionHydrated: true,
            needsResume: false,
          });
          return;
        }
        set({
          sessionId: saved.sessionId,
          server: saved.server,
          database: saved.database,
          environment: (
            ["development", "test", "staging", "production"].includes(String((saved as { environment?: unknown }).environment))
              ? (saved as { environment: ConnectionEnvironment }).environment
              : "unclassified"
          ),
          contextGeneration: (
            typeof (saved as { contextGeneration?: unknown }).contextGeneration === "number"
              ? Math.max(1, Math.floor((saved as { contextGeneration: number }).contextGeneration))
              : 1
          ),
          databases: normalizedDatabases([], saved.database),
          sessionHydrated: true,
          needsResume: true,
        });
      }).catch(() => {
        if (requestId !== hydrationRequest) return;
        set({ sessionId: null, server: null, database: null, environment: "unclassified", contextGeneration: 1, databases: [], sessionHydrated: true, needsResume: false });
      });
      return;
    }
    let raw: string | null = null;
    try {
      raw = window.localStorage.getItem(SESSION_STORAGE_KEY);
    } catch {
      set({ sessionId: null, server: null, database: null, environment: "unclassified", contextGeneration: 1, databases: [], sessionHydrated: true, needsResume: false });
      return;
    }
    if (!raw) {
      set({
        sessionId: null,
        server: null,
        database: null,
        environment: "unclassified",
        contextGeneration: 1,
        databases: [],
        sessionHydrated: true,
        needsResume: false,
      });
      return;
    }
    try {
      const saved = JSON.parse(raw) as Record<string, unknown>;
      if (typeof saved.sessionId !== "string" || typeof saved.server !== "string"
          || typeof saved.database !== "string") {
        throw new Error("Invalid persisted session");
      }
      set({
        sessionId: saved.sessionId,
        server: saved.server,
        database: saved.database,
        environment: (
          ["development", "test", "staging", "production"].includes(String(saved.environment))
            ? saved.environment
            : "unclassified"
        ) as ConnectionEnvironment,
        contextGeneration: (
          typeof saved.contextGeneration === "number"
            ? Math.max(1, Math.floor(saved.contextGeneration))
            : 1
        ),
        databases: normalizedDatabases([], saved.database),
        sessionHydrated: true,
        needsResume: true,
      });
    } catch {
      persistSession(null);
      set({ sessionId: null, server: null, database: null, environment: "unclassified", contextGeneration: 1, databases: [], sessionHydrated: true, needsResume: false });
    }
  },
  markResumed: () => set({ needsResume: false }),
  clearSession: () => {
    hydrationRequest += 1;
    persistSession(null);
    set({ sessionId: null, server: null, database: null, environment: "unclassified", contextGeneration: 1, databases: [], sessionHydrated: true, needsResume: false });
  },
}));

export { SESSION_STORAGE_KEY };
