"use client";

import { create } from "zustand";
import type {
  ExplorerArtifact,
  ExplorerContext,
  ExplorerGraph,
  ExplorerGraphEdge,
  ExplorerGraphNode,
  ExplorerJob,
  ExplorerLayout,
  ExplorerObjectDetail,
  ExplorerSearchResult,
} from "@/lib/types";

export type ExplorerDetailTab =
  | "overview"
  | "columns"
  | "relationships"
  | "constraints"
  | "indexes"
  | "dependencies"
  | "profiling"
  | "performance"
  | "sql"
  | "raw"
  | "warnings"
  | "history";

interface ExplorerState {
  context: ExplorerContext | null;
  database: string;
  query: string;
  searchMode: "exact" | "prefix" | "partial" | "fuzzy";
  kinds: string[];
  schemas: string[];
  results: ExplorerSearchResult[];
  resultTotal: number;
  nextCursor: string | null;
  selectedResult: ExplorerSearchResult | null;
  selectedIds: string[];
  detail: ExplorerObjectDetail | null;
  graph: ExplorerGraph | null;
  selectedEdge: ExplorerGraphEdge | null;
  detailTab: ExplorerDetailTab;
  depth: number;
  direction: "both" | "inbound" | "outbound";
  includeDependencies: boolean;
  loadingContext: boolean;
  loadingSearch: boolean;
  loadingDetail: boolean;
  loadingGraph: boolean;
  error: string | null;
  warnings: string[];
  activeJob: ExplorerJob | null;
  layouts: ExplorerLayout[];
  artifacts: ExplorerArtifact[];
  diagnostics: Array<Record<string, unknown>>;
  history: Array<Record<string, unknown>>;
  changes: Array<Record<string, unknown>>;
  comparison: Record<string, unknown> | null;
  profile: Record<string, unknown> | null;
  generatedSql: string;
  setContext: (context: ExplorerContext | null) => void;
  setDatabase: (database: string) => void;
  setQuery: (query: string) => void;
  setSearchMode: (mode: ExplorerState["searchMode"]) => void;
  setKinds: (kinds: string[]) => void;
  setSchemas: (schemas: string[]) => void;
  setResults: (items: ExplorerSearchResult[], total: number, nextCursor?: string | null, append?: boolean) => void;
  selectResult: (result: ExplorerSearchResult | null) => void;
  toggleSelectedId: (id: string) => void;
  setSelectedIds: (ids: string[]) => void;
  setDetail: (detail: ExplorerObjectDetail | null) => void;
  setGraph: (graph: ExplorerGraph | null) => void;
  mergeGraph: (graph: ExplorerGraph) => void;
  setSelectedEdge: (edge: ExplorerGraphEdge | null) => void;
  setDetailTab: (tab: ExplorerDetailTab) => void;
  setDepth: (depth: number) => void;
  setDirection: (direction: ExplorerState["direction"]) => void;
  setIncludeDependencies: (include: boolean) => void;
  setLoading: (key: "context" | "search" | "detail" | "graph", value: boolean) => void;
  setError: (error: string | null) => void;
  setWarnings: (warnings: string[]) => void;
  setActiveJob: (job: ExplorerJob | null) => void;
  setLayouts: (layouts: ExplorerLayout[]) => void;
  setArtifacts: (artifacts: ExplorerArtifact[]) => void;
  setDiagnostics: (items: Array<Record<string, unknown>>) => void;
  setHistory: (items: Array<Record<string, unknown>>) => void;
  setChanges: (items: Array<Record<string, unknown>>) => void;
  setComparison: (comparison: Record<string, unknown> | null) => void;
  setProfile: (profile: Record<string, unknown> | null) => void;
  setGeneratedSql: (sql: string) => void;
  reset: () => void;
}

const initial = {
  context: null,
  database: "",
  query: "",
  searchMode: "partial" as const,
  kinds: ["table", "view", "column"] as string[],
  schemas: [] as string[],
  results: [] as ExplorerSearchResult[],
  resultTotal: 0,
  nextCursor: null as string | null,
  selectedResult: null as ExplorerSearchResult | null,
  selectedIds: [] as string[],
  detail: null as ExplorerObjectDetail | null,
  graph: null as ExplorerGraph | null,
  selectedEdge: null as ExplorerGraphEdge | null,
  detailTab: "overview" as ExplorerDetailTab,
  depth: 1,
  direction: "both" as const,
  includeDependencies: false,
  loadingContext: false,
  loadingSearch: false,
  loadingDetail: false,
  loadingGraph: false,
  error: null as string | null,
  warnings: [] as string[],
  activeJob: null as ExplorerJob | null,
  layouts: [] as ExplorerLayout[],
  artifacts: [] as ExplorerArtifact[],
  diagnostics: [] as Array<Record<string, unknown>>,
  history: [] as Array<Record<string, unknown>>,
  changes: [] as Array<Record<string, unknown>>,
  comparison: null as Record<string, unknown> | null,
  profile: null as Record<string, unknown> | null,
  generatedSql: "",
};

function mergeById<T extends { id: string }>(left: T[], right: T[]): T[] {
  const map = new Map(left.map((item) => [item.id, item]));
  right.forEach((item) => map.set(item.id, item));
  return [...map.values()];
}

function uniqueSearchResults(items: ExplorerSearchResult[]): ExplorerSearchResult[] {
  const unique = new Map<string, ExplorerSearchResult>();
  items.forEach((item) => {
    const identity = `${item.database}\u0000${item.kind}\u0000${item.id}\u0000${item.qualified_name}`;
    if (!unique.has(identity)) unique.set(identity, item);
  });
  return [...unique.values()];
}

export const useSchemaExplorerStore = create<ExplorerState>((set) => ({
  ...initial,
  setContext: (context) => set({ context, database: context?.database ?? "" }),
  setDatabase: (database) => set({
    database,
    schemas: [],
    kinds: ["table", "view", "column"],
    results: [],
    resultTotal: 0,
    nextCursor: null,
    selectedResult: null,
    selectedIds: [],
    graph: null,
    detail: null,
    selectedEdge: null,
  }),
  setQuery: (query) => set({ query }),
  setSearchMode: (searchMode) => set({ searchMode }),
  setKinds: (kinds) => set({ kinds }),
  setSchemas: (schemas) => set({ schemas }),
  setResults: (items, resultTotal, nextCursor = null, append = false) =>
    set((state) => ({
      results: append ? uniqueSearchResults([...state.results, ...items]) : uniqueSearchResults(items),
      resultTotal,
      nextCursor,
    })),
  selectResult: (selectedResult) => set({ selectedResult, selectedEdge: null }),
  toggleSelectedId: (id) =>
    set((state) => ({
      selectedIds: state.selectedIds.includes(id)
        ? state.selectedIds.filter((value) => value !== id)
        : state.selectedIds.length >= 20
          ? state.selectedIds
          : [...state.selectedIds, id],
    })),
  setSelectedIds: (ids) => set({ selectedIds: [...new Set(ids)].slice(0, 20) }),
  setDetail: (detail) => set({ detail }),
  setGraph: (graph) => set({ graph }),
  mergeGraph: (graph) =>
    set((state) => {
      if (!state.graph || state.graph.snapshot_id !== graph.snapshot_id) return { graph };
      const nodes: ExplorerGraphNode[] = mergeById(state.graph.nodes, graph.nodes);
      const edges: ExplorerGraphEdge[] = mergeById(state.graph.edges, graph.edges);
      return {
        graph: {
          ...state.graph,
          nodes,
          edges,
          partial: state.graph.partial || graph.partial,
          warnings: [...new Set([...state.graph.warnings, ...graph.warnings])],
        },
      };
    }),
  setSelectedEdge: (selectedEdge) => set({ selectedEdge }),
  setDetailTab: (detailTab) => set({ detailTab }),
  setDepth: (depth) => set({ depth }),
  setDirection: (direction) => set({ direction }),
  setIncludeDependencies: (includeDependencies) => set({ includeDependencies }),
  setLoading: (key, value) => set({
    ...(key === "context" ? { loadingContext: value } : {}),
    ...(key === "search" ? { loadingSearch: value } : {}),
    ...(key === "detail" ? { loadingDetail: value } : {}),
    ...(key === "graph" ? { loadingGraph: value } : {}),
  }),
  setError: (error) => set({ error }),
  setWarnings: (warnings) => set({ warnings }),
  setActiveJob: (activeJob) => set({ activeJob }),
  setLayouts: (layouts) => set({ layouts }),
  setArtifacts: (artifacts) => set({ artifacts }),
  setDiagnostics: (diagnostics) => set({ diagnostics }),
  setHistory: (history) => set({ history }),
  setChanges: (changes) => set({ changes }),
  setComparison: (comparison) => set({ comparison }),
  setProfile: (profile) => set({ profile }),
  setGeneratedSql: (generatedSql) => set({ generatedSql }),
  reset: () => set({ ...initial }),
}));
