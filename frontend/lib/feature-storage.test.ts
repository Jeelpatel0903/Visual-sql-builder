import { afterEach, describe, expect, it, vi } from "vitest";
import { addQueryHistory, clearQueryHistory, loadQueryHistory, saveQueryTemplate } from "./feature-storage";
import { useFeatureStore } from "@/stores/feature-store";

describe("optional browser feature storage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    useFeatureStore.getState().reset();
  });

  it("never turns a successful query history write into an exception", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("denied"); });

    expect(() => addQueryHistory({ sql: "SELECT 1", database: "Sales", row_count: 1, elapsed_ms: 2, warnings: [] })).not.toThrow();
  });

  it("uses safe fallbacks when browser storage reads fail", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new DOMException("denied"); });

    expect(loadQueryHistory()).toEqual([]);
    expect(() => clearQueryHistory()).not.toThrow();
    expect(() => saveQueryTemplate("test", { nodes: [], joins: [], columns: [], filters: [], group_by: [], order_by: [], distinct: false, top: null }, "")).not.toThrow();
  });

  it("preserves legacy browser history when semantic history and automation are disabled", () => {
    addQueryHistory({
      sql: "SELECT 1",
      database: "Sales",
      row_count: 1,
      elapsed_ms: 2,
      warnings: [],
    });
    useFeatureStore.setState({
      features: [
        {
          key: "query_history_v2",
          label: "Semantic Query History",
          tab: "builder",
          enabled: false,
          default_enabled: false,
          available: false,
        },
        {
          key: "query_automation",
          label: "Read-only Query Automation",
          tab: "builder",
          enabled: false,
          default_enabled: false,
          available: false,
        },
      ],
      loaded: true,
    });

    expect(loadQueryHistory()).toMatchObject([
      { sql: "SELECT 1", database: "Sales" },
    ]);
  });
});
