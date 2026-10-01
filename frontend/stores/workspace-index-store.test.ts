import { beforeEach, describe, expect, it } from "vitest";
import type { WorkspaceSummary } from "@/lib/types";
import {
  MAX_ACTIVE_TABS,
  useWorkspaceIndexStore,
  WORKSPACE_INDEX_STORAGE_KEY,
} from "@/stores/workspace-index-store";

function workspace(index: number): WorkspaceSummary {
  return {
    id: `opaque-${index}`,
    name: `Sensitive query ${index}`,
    revision: 2,
    source_hash: "0".repeat(64),
    state: "clean",
    pinned: false,
    display_order: index,
    context_generation: 3,
    binding: {
      installation_id: "installation",
      principal_key: "principal",
      server_key: "server-key",
      database_key: "database-key",
      server_name: "private-server",
      database_name: "private-database",
      environment: "test",
    },
    created_at: "2026-07-30T00:00:00Z",
    updated_at: "2026-07-30T00:00:00Z",
    last_opened_at: "2026-07-30T00:00:00Z",
  };
}

describe("workspace index store", () => {
  beforeEach(() => {
    localStorage.clear();
    useWorkspaceIndexStore.getState().reset();
  });

  it("persists only opaque ids, revisions, active id, and order", () => {
    useWorkspaceIndexStore.getState().initialize([workspace(1), workspace(2)]);
    useWorkspaceIndexStore.getState().open("opaque-2");
    const raw = localStorage.getItem(WORKSPACE_INDEX_STORAGE_KEY) ?? "";
    const parsed = JSON.parse(raw);
    expect(parsed).toEqual({
      version: 1,
      active_id: "opaque-2",
      open: [
        { id: "opaque-1", revision: 2 },
        { id: "opaque-2", revision: 2 },
      ],
    });
    expect(raw).not.toContain("Sensitive query");
    expect(raw).not.toContain("private-server");
    expect(raw).not.toContain("private-database");
    expect(raw).not.toContain("SELECT");
  });

  it("enforces the active tab ceiling with an actionable error", () => {
    const items = Array.from(
      { length: MAX_ACTIVE_TABS + 1 },
      (_, index) => workspace(index)
    );
    localStorage.setItem(
      WORKSPACE_INDEX_STORAGE_KEY,
      JSON.stringify({
        version: 1,
        active_id: "opaque-0",
        open: items.slice(0, MAX_ACTIVE_TABS).map((item) => ({
          id: item.id,
          revision: item.revision,
        })),
      })
    );
    useWorkspaceIndexStore.getState().initialize(items);
    expect(useWorkspaceIndexStore.getState().open(`opaque-${MAX_ACTIVE_TABS}`)).toBe(false);
    expect(useWorkspaceIndexStore.getState().error).toContain("100-tab limit");
  });

  it("keeps 100-tab activation within the local interaction budget", () => {
    const items = Array.from(
      { length: MAX_ACTIVE_TABS },
      (_, index) => workspace(index)
    );
    useWorkspaceIndexStore.getState().initialize(items);
    for (const item of items) {
      expect(useWorkspaceIndexStore.getState().open(item.id)).toBe(true);
    }

    const samples = items.map((item) => {
      const started = performance.now();
      useWorkspaceIndexStore.getState().activate(item.id);
      return performance.now() - started;
    }).sort((left, right) => left - right);
    const p95 = samples[Math.floor(samples.length * 0.95)];
    const persisted = localStorage.getItem(WORKSPACE_INDEX_STORAGE_KEY) ?? "";

    expect(p95).toBeLessThan(100);
    expect(persisted.length).toBeLessThan(20_000);
    expect(persisted).not.toContain("Sensitive query");
  });
});
