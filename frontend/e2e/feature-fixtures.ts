const definitions = [
  ["query_builder", "Query Builder", "builder", true],
  ["sp_diagram", "SP Diagram", "sp", true],
  ["sp_viewer", "SP Viewer", "sp-viewer", true],
  ["sp_builder", "SP Builder", "sp-builder", false],
  ["sp_profiler", "Stored Procedure Profiler", "sp-profiler", true],
  ["schema_explorer", "Schema Explorer", "schema-explorer", false],
  ["insights", "Insights", "insights", false],
  ["daily_workspace_v3", "Daily Workspace V3", "builder", false],
  ["result_workbench", "Result Workbench", "builder", false],
  ["query_parameters", "Typed Query Parameters", "builder", false],
  ["query_accuracy_gate", "Query Accuracy Gate", "builder", false],
  ["query_performance_lab", "Query Performance Lab", "builder", false],
  ["query_history_v2", "Semantic Query History", "builder", false],
  ["query_automation", "Read-only Query Automation", "builder", false],
  ["global_navigation", "Global Navigation", "builder", false],
  ["team_query_library", "Team Query Library", "builder", false],
  ["complex_visual_sql", "Complex Visual SQL", "builder", false],
  ["sp_regression_testing", "SP Regression Testing", "sp-profiler", false],
] as const;

export type FeatureKey = (typeof definitions)[number][0];

export const roadmapFeatureKeys: FeatureKey[] = [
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
];

export function featurePreferences(
  ...additionalEnabled: FeatureKey[]
) {
  const enabled = new Set(additionalEnabled);
  return {
    user: {
      key: "e2e-principal",
      display_name: "e2e-reader",
      database_user: "dbo",
      server: "test-server",
    },
    features: definitions.map(([key, label, tab, defaultEnabled]) => ({
      key,
      label,
      tab,
      default_enabled: defaultEnabled,
      enabled: defaultEnabled || enabled.has(key),
      available: true,
      unavailable_reason: null,
    })),
  };
}
