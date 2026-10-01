"use client";

import { create } from "zustand";
import { api } from "@/lib/api";
import type {
  FeatureDefinition,
  FeatureKey,
  FeaturePreferencesResponse,
  UserIdentity,
} from "@/lib/types";
import type { AppTab } from "@/stores/ui-store";

const roadmapFeaturesDefaultEnabled =
  process.env.NEXT_PUBLIC_ROADMAP_FEATURES_DEFAULT_ENABLED === "true";

const defaults: FeatureDefinition[] = [
  { key: "query_builder", label: "Query Builder", tab: "builder", enabled: true, default_enabled: true, available: true },
  { key: "sp_diagram", label: "SP Diagram", tab: "sp", enabled: true, default_enabled: true, available: true },
  { key: "sp_viewer", label: "SP Viewer", tab: "sp-viewer", enabled: true, default_enabled: true, available: true },
  { key: "sp_builder", label: "SP Builder", tab: "sp-builder", enabled: false, default_enabled: false, available: true },
  {
    key: "schema_explorer",
    label: "Schema Explorer",
    tab: "schema-explorer",
    enabled: false,
    default_enabled: false,
    available: process.env.NEXT_PUBLIC_SCHEMA_EXPLORER_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_SCHEMA_EXPLORER_ENABLED === "true"
      ? null : "Schema Explorer is disabled by deployment policy.",
  },
  { key: "insights", label: "Insights", tab: "insights", enabled: false, default_enabled: false, available: true },
  {
    key: "ai_assistant",
    label: "AI Assistant",
    tab: "ai-assistant",
    enabled: false,
    default_enabled: false,
    available: process.env.NEXT_PUBLIC_AI_ASSISTANT_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_AI_ASSISTANT_ENABLED === "true"
      ? null : "AI Assistant is disabled by deployment policy.",
  },
  {
    key: "sp_profiler",
    label: "Stored Procedure Profiler",
    tab: "sp-profiler",
    enabled: true,
    default_enabled: true,
    available: process.env.NEXT_PUBLIC_SP_PROFILER_ENABLED !== "false",
    unavailable_reason: process.env.NEXT_PUBLIC_SP_PROFILER_ENABLED === "false"
      ? "Stored Procedure Profiler is disabled by deployment policy." : null,
  },
  {
    key: "daily_workspace_v3",
    label: "Daily Workspace V3",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_DAILY_WORKSPACE_V3_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_DAILY_WORKSPACE_V3_ENABLED === "true"
      ? null : "Daily Workspace V3 is disabled by deployment policy.",
  },
  {
    key: "result_workbench",
    label: "Result Workbench",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_RESULT_WORKBENCH_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_RESULT_WORKBENCH_ENABLED === "true"
      ? null : "Result Workbench is disabled by deployment policy.",
  },
  {
    key: "query_parameters",
    label: "Typed Query Parameters",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_QUERY_PARAMETERS_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_QUERY_PARAMETERS_ENABLED === "true"
      ? null : "Typed Query Parameters are disabled by deployment policy.",
  },
  {
    key: "query_accuracy_gate",
    label: "Query Accuracy Gate",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_QUERY_ACCURACY_GATE_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_QUERY_ACCURACY_GATE_ENABLED === "true"
      ? null : "Query Accuracy Gate is disabled by deployment policy.",
  },
  {
    key: "query_performance_lab",
    label: "Query Performance Lab",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_QUERY_PERFORMANCE_LAB_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_QUERY_PERFORMANCE_LAB_ENABLED === "true"
      ? null : "Query Performance Lab is disabled by deployment policy.",
  },
  {
    key: "query_history_v2",
    label: "Semantic Query History",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_QUERY_HISTORY_V2_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_QUERY_HISTORY_V2_ENABLED === "true"
      ? null : "Semantic Query History is disabled by deployment policy.",
  },
  {
    key: "query_automation",
    label: "Read-only Query Automation",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_QUERY_AUTOMATION_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_QUERY_AUTOMATION_ENABLED === "true"
      ? null : "Read-only Query Automation is disabled by deployment policy.",
  },
  {
    key: "global_navigation",
    label: "Global Navigation",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_GLOBAL_NAVIGATION_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_GLOBAL_NAVIGATION_ENABLED === "true"
      ? null : "Global Navigation is disabled by deployment policy.",
  },
  {
    key: "team_query_library",
    label: "Team Query Library",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_TEAM_QUERY_LIBRARY_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_TEAM_QUERY_LIBRARY_ENABLED === "true"
      ? null : "Team Query Library is disabled by deployment policy.",
  },
  {
    key: "complex_visual_sql",
    label: "Complex Visual SQL",
    tab: "builder",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_COMPLEX_VISUAL_SQL_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_COMPLEX_VISUAL_SQL_ENABLED === "true"
      ? null : "Complex Visual SQL is disabled by deployment policy.",
  },
  {
    key: "sp_regression_testing",
    label: "SP Regression Testing",
    tab: "sp-profiler",
    enabled: roadmapFeaturesDefaultEnabled,
    default_enabled: roadmapFeaturesDefaultEnabled,
    available: process.env.NEXT_PUBLIC_SP_REGRESSION_TESTING_ENABLED === "true",
    unavailable_reason: process.env.NEXT_PUBLIC_SP_REGRESSION_TESTING_ENABLED === "true"
      ? null : "SP Regression Testing is disabled by deployment policy.",
  },
];

const HIDDEN_FEATURE_KEYS: ReadonlySet<FeatureKey> = new Set();

export function isFeatureVisible(featureKey: string, available = true): boolean {
  if (
    featureKey === "daily_workspace_v3"
    || featureKey === "result_workbench"
    || featureKey === "query_parameters"
    || featureKey === "query_accuracy_gate"
    || featureKey === "query_performance_lab"
    || featureKey === "query_history_v2"
    || featureKey === "query_automation"
    || featureKey === "global_navigation"
    || featureKey === "team_query_library"
    || featureKey === "complex_visual_sql"
    || featureKey === "sp_regression_testing"
  ) {
    return available;
  }
  return !HIDDEN_FEATURE_KEYS.has(featureKey as FeatureKey);
}

function controlsNavigation(featureKey: FeatureKey): boolean {
  // Phase 1 exposes only additive roadmap API capabilities. Query Builder
  // remains the sole owner of its tab until each UI runtime is integrated.
  return ![
    "daily_workspace_v3",
    "result_workbench",
    "query_parameters",
    "query_accuracy_gate",
    "query_performance_lab",
    "query_history_v2",
    "query_automation",
    "global_navigation",
    "team_query_library",
    "complex_visual_sql",
    "sp_regression_testing",
  ].includes(featureKey);
}

function visibleFeatures(features: FeatureDefinition[]): FeatureDefinition[] {
  return features.filter(
    (feature) => isFeatureVisible(feature.key, feature.available)
  );
}

interface FeatureState {
  user: UserIdentity | null;
  features: FeatureDefinition[];
  loaded: boolean;
  loading: boolean;
  saving: boolean;
  error: string | null;
  apply: (response: Pick<FeaturePreferencesResponse, "user" | "features">) => void;
  reset: () => void;
  load: (sessionId: string) => Promise<void>;
  save: (sessionId: string, preferences: Partial<Record<FeatureKey, boolean>>) => Promise<void>;
  isTabEnabled: (tab: AppTab) => boolean;
}

export const useFeatureStore = create<FeatureState>((set, get) => ({
  user: null,
  features: visibleFeatures(defaults).map((feature) => ({ ...feature })),
  loaded: false,
  loading: false,
  saving: false,
  error: null,
  apply: (response) => set((state) => ({
    user: response?.user ?? state.user,
    features: Array.isArray(response?.features)
      ? visibleFeatures(response.features)
      : state.features,
    loaded: true,
    error: null,
  })),
  reset: () => set({
    user: null,
    features: visibleFeatures(defaults).map((feature) => ({ ...feature })),
    loaded: false,
    loading: false,
    saving: false,
    error: null,
  }),
  load: async (sessionId) => {
    set({ loading: true, error: null });
    try {
      get().apply(await api.featurePreferences(sessionId));
    } catch (error) {
      set({ error: error instanceof Error ? error.message : "Feature settings could not be loaded." });
      throw error;
    } finally {
      set({ loading: false });
    }
  },
  save: async (sessionId, preferences) => {
    set({ saving: true, error: null });
    try {
      get().apply(await api.updateFeaturePreferences(sessionId, preferences));
    } catch (error) {
      set({ error: error instanceof Error ? error.message : "Feature settings could not be saved." });
      throw error;
    } finally {
      set({ saving: false });
    }
  },
  isTabEnabled: (tab) => {
    if (tab === "connection" || tab === "feature-settings" || tab === "app-center") return true;
    return get().features.some(
      (feature) => (
        isFeatureVisible(feature.key, feature.available)
        && controlsNavigation(feature.key)
        && feature.tab === tab
        && feature.enabled
        && feature.available
      )
    );
  },
}));

export function enabledFeatureTabs(features: FeatureDefinition[]): AppTab[] {
  return features
    .filter((feature) => (
      isFeatureVisible(feature.key, feature.available)
      && controlsNavigation(feature.key)
      && feature.enabled
      && feature.available
    ))
    .map((feature) => feature.tab as AppTab);
}
