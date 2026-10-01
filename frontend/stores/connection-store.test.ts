import { beforeEach, describe, expect, it, vi } from "vitest";
import { SESSION_STORAGE_KEY, useConnectionStore } from "./connection-store";

describe("connection session persistence", () => {
  beforeEach(() => {
    window.vsbDesktop = undefined;
    window.localStorage.clear();
    useConnectionStore.setState({
      sessionId: null,
      server: null,
      database: null,
      databases: [],
      sessionHydrated: false,
      needsResume: false,
    });
  });

  it("stores only resumable session display state and hydrates it", () => {
    useConnectionStore.getState().setSession({
      sessionId: "opaque-session-id",
      server: "sql-server",
      database: "Payroll",
      environment: "production",
    });

    const persisted = window.localStorage.getItem(SESSION_STORAGE_KEY);
    expect(persisted).toContain("opaque-session-id");
    expect(persisted).not.toContain("password");

    useConnectionStore.setState({
      sessionId: null,
      server: null,
      database: null,
      databases: [],
      sessionHydrated: false,
      needsResume: false,
    });
    useConnectionStore.getState().hydrateSession();

    expect(useConnectionStore.getState()).toMatchObject({
      sessionId: "opaque-session-id",
      server: "sql-server",
      database: "Payroll",
      environment: "production",
      sessionHydrated: true,
      needsResume: true,
    });
  });

  it("removes the browser token only on explicit clear", () => {
    useConnectionStore.getState().setSession({
      sessionId: "opaque-session-id",
      server: "sql-server",
      database: "Payroll",
    });
    useConnectionStore.getState().clearSession();

    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
    expect(useConnectionStore.getState().sessionId).toBeNull();
    expect(useConnectionStore.getState().databases).toEqual([]);
  });

  it("keeps an accessible, de-duplicated global database list", () => {
    useConnectionStore.getState().setSession({
      sessionId: "opaque-session-id",
      server: "sql-server",
      database: "Payroll",
      databases: ["Reporting", "payroll", "master", "Reporting"],
    });

    expect(useConnectionStore.getState().databases).toEqual(["master", "payroll", "Reporting"]);
  });

  it("persists a successful database context change without changing the session", () => {
    useConnectionStore.getState().setSession({
      sessionId: "opaque-session-id",
      server: "sql-server",
      database: "Payroll",
      databases: ["Payroll", "Reporting"],
    });
    useConnectionStore.getState().setDatabase("Reporting", ["Payroll", "Reporting"]);

    expect(useConnectionStore.getState()).toMatchObject({
      sessionId: "opaque-session-id",
      database: "Reporting",
      databases: ["Payroll", "Reporting"],
    });
    expect(JSON.parse(window.localStorage.getItem(SESSION_STORAGE_KEY) ?? "{}")).toMatchObject({
      sessionId: "opaque-session-id",
      database: "Reporting",
    });
  });

  it("does not let stale desktop hydration overwrite a newly connected session", async () => {
    let resolveSaved: (
      value: { sessionId: string; server: string; database: string } | null
    ) => void = () => undefined;
    const savedSession = new Promise<{ sessionId: string; server: string; database: string } | null>(
      (resolve) => { resolveSaved = resolve; }
    );
    window.vsbDesktop = {
      apiBaseUrl: "http://localhost:8000",
      appVersion: "test",
      isPackaged: true,
      isSafeMode: false,
      launchStartedAt: 0,
      onDeepLink: () => () => undefined,
      getSecureSession: () => savedSession,
      setSecureSession: vi.fn(async () => true),
    };

    useConnectionStore.getState().hydrateSession();
    useConnectionStore.getState().setSession({
      sessionId: "new-live-session",
      server: "new-server",
      database: "NewDatabase",
    });
    resolveSaved({
      sessionId: "stale-session",
      server: "old-server",
      database: "OldDatabase",
    });
    await savedSession;
    await Promise.resolve();

    expect(useConnectionStore.getState()).toMatchObject({
      sessionId: "new-live-session",
      server: "new-server",
      database: "NewDatabase",
      needsResume: false,
    });
  });
});
