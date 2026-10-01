import { beforeEach, describe, expect, it } from "vitest";
import type { FeatureDefinition } from "@/lib/types";
import { useFeatureStore } from "./feature-store";
import { useUiStore } from "./ui-store";

const feature = (
  key: FeatureDefinition["key"],
  tab: FeatureDefinition["tab"],
  enabled: boolean,
  available = true
): FeatureDefinition => ({
  key,
  tab,
  label: key,
  enabled,
  default_enabled: enabled,
  available,
  unavailable_reason: available ? null : "Deployment policy",
});

describe("feature access state", () => {
  beforeEach(() => {
    useFeatureStore.setState({
      user: null,
      features: [
        feature("query_builder", "builder", true),
        feature("sp_diagram", "sp", true),
        feature("sp_viewer", "sp-viewer", true),
        feature("sp_builder", "sp-builder", false),
        feature("schema_explorer", "schema-explorer", false),
        feature("insights", "insights", false),
      ],
      loaded: false,
      loading: false,
      saving: false,
      error: null,
    });
    useUiStore.setState({ tab: "connection" });
  });

  it("keeps system tabs available and applies the expected feature defaults", () => {
    const state = useFeatureStore.getState();

    expect(state.isTabEnabled("connection")).toBe(true);
    expect(state.isTabEnabled("feature-settings")).toBe(true);
    expect(state.isTabEnabled("builder")).toBe(true);
    expect(state.isTabEnabled("sp")).toBe(true);
    expect(state.isTabEnabled("sp-viewer")).toBe(true);
    expect(state.isTabEnabled("sp-builder")).toBe(false);
    expect(state.isTabEnabled("schema-explorer")).toBe(false);
    expect(state.isTabEnabled("insights")).toBe(false);
  });

  it("guards direct tab state and falls back when a feature becomes disabled", () => {
    useUiStore.getState().setTab("builder");
    expect(useUiStore.getState().tab).toBe("builder");

    useFeatureStore.getState().apply({
      user: {
        key: "principal",
        display_name: "DOMAIN\\analyst",
        database_user: "dbo",
        server: "sql01",
      },
      features: [
        feature("query_builder", "builder", false),
        feature("sp_diagram", "sp", true),
      ],
    });
    useUiStore.getState().setTab("builder");

    expect(useUiStore.getState().tab).toBe("feature-settings");
  });

  it("never treats a deployment-unavailable feature as enabled", () => {
    useFeatureStore.getState().apply({
      user: {
        key: "principal",
        display_name: "analyst",
        database_user: "analyst",
        server: "sql01",
      },
      features: [feature("schema_explorer", "schema-explorer", true, false)],
    });

    expect(useFeatureStore.getState().isTabEnabled("schema-explorer")).toBe(false);
  });

  it("does not let the Phase 1 workspace API capability own navigation", () => {
    useFeatureStore.getState().apply({
      user: {
        key: "principal",
        display_name: "analyst",
        database_user: "analyst",
        server: "sql01",
      },
      features: [
        feature("query_builder", "builder", false),
        feature("daily_workspace_v3", "builder", true),
      ],
    });

    expect(useFeatureStore.getState().isTabEnabled("builder")).toBe(false);
  });

  it("does not let the Phase 1 result descriptor capability own navigation", () => {
    useFeatureStore.getState().apply({
      user: {
        key: "principal",
        display_name: "analyst",
        database_user: "analyst",
        server: "sql01",
      },
      features: [
        feature("query_builder", "builder", false),
        feature("result_workbench", "builder", true),
      ],
    });

    expect(useFeatureStore.getState().isTabEnabled("builder")).toBe(false);
  });

  it("does not let the Phase 1 parameter discovery capability own navigation", () => {
    useFeatureStore.getState().apply({
      user: {
        key: "principal",
        display_name: "analyst",
        database_user: "analyst",
        server: "sql01",
      },
      features: [
        feature("query_builder", "builder", false),
        feature("query_parameters", "builder", true),
      ],
    });

    expect(useFeatureStore.getState().isTabEnabled("builder")).toBe(false);
  });

  it("does not let the static accuracy capability own navigation", () => {
    useFeatureStore.getState().apply({
      user: {
        key: "principal",
        display_name: "analyst",
        database_user: "analyst",
        server: "sql01",
      },
      features: [
        feature("query_builder", "builder", false),
        feature("query_accuracy_gate", "builder", true),
      ],
    });

    expect(useFeatureStore.getState().isTabEnabled("builder")).toBe(false);
  });

  it("does not let the static performance capability own navigation", () => {
    useFeatureStore.getState().apply({
      user: {
        key: "principal",
        display_name: "analyst",
        database_user: "analyst",
        server: "sql01",
      },
      features: [
        feature("query_builder", "builder", false),
        feature("query_performance_lab", "builder", true),
      ],
    });

    expect(useFeatureStore.getState().isTabEnabled("builder")).toBe(false);
  });

  it("exposes enabled retained modules in settings and direct tab access", () => {
    useFeatureStore.getState().apply({
      user: {
        key: "principal",
        display_name: "analyst",
        database_user: "analyst",
        server: "sql01",
      },
      features: [
        feature("query_builder", "builder", true),
        feature("sp_profiler", "sp-profiler", true),
      ],
    });

    expect(
      useFeatureStore.getState().features.some((item) => item.key === "sp_profiler")
    ).toBe(true);
    expect(useFeatureStore.getState().isTabEnabled("sp-profiler")).toBe(true);

    useUiStore.getState().setTab("sp-profiler");
    expect(useUiStore.getState().tab).toBe("sp-profiler");
  });
});
