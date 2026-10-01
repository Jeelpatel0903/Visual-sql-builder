"use client";

import * as React from "react";
import {
  AlertTriangle,
  ChevronRight,
  Database,
  LayoutDashboard,
  Loader2,
  PanelBottom,
  PanelLeft,
  PanelRight,
  RefreshCw,
  Save,
  Share2,
  Link2Off,
  Trash2,
  Unplug,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable";
import { api, ApiError, getExplorerWorkspaceId } from "@/lib/api";
import type {
  ExplorerArtifact,
  ExplorerContext,
  ExplorerGraph,
  ExplorerGraphEdge,
  ExplorerLayout,
  ExplorerObjectDetail,
  ExplorerSearchResult,
  SchemaResponse,
  TableInfo,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useSchemaExplorerStore } from "@/stores/schema-explorer-store";
import { useShallow } from "zustand/react/shallow";
import { cn } from "@/lib/utils";
import { recordActivity } from "@/lib/observability";
import { SchemaGraph, type SchemaGraphHandle } from "./schema-graph";
import {
  ExplorerDetailPanel,
  ExplorerSearchPanel,
  ExplorerSecondaryPanel,
} from "./explorer-panels";

function sleep(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function saveBlob(blob: Blob, filename: string) {
  try {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    anchor.click();
    URL.revokeObjectURL(url);
  } catch {
    // Export failures are reported by the surrounding workspace when available.
  }
}

const QUICK_PREFIX = "quick-catalogue:";

function quickTableId(table: Pick<TableInfo, "schema" | "name">) {
  return `${QUICK_PREFIX}table:${table.schema}.${table.name}`;
}

function quickColumns(table: TableInfo) {
  return table.columns.map((column, index) => ({
    id: `${quickTableId(table)}:column:${column.name}`,
    object_id: quickTableId(table),
    name: column.name,
    ordinal: index + 1,
    data_type: column.data_type,
    max_length: column.max_length,
    nullable: column.is_nullable,
    identity: column.is_identity,
    computed: false,
    primary_key: column.is_primary_key,
    foreign_key: false,
    unique: column.is_primary_key,
    sensitive: false,
    constraint_names: [],
    index_names: [],
  }));
}

function quickPreview(schema: SchemaResponse, context: ExplorerContext, selected: TableInfo): {
  detail: ExplorerObjectDetail;
  graph: ExplorerGraph;
} {
  const tableMap = new Map(schema.tables.map((table) => [`${table.schema}.${table.name}`.toLowerCase(), table]));
  const selectedKey = `${selected.schema}.${selected.name}`.toLowerCase();
  const grouped = new Map<string, typeof schema.foreign_keys>();
  schema.foreign_keys.forEach((foreignKey) => {
    const from = `${foreignKey.from_schema}.${foreignKey.from_table}`.toLowerCase();
    const to = `${foreignKey.to_schema}.${foreignKey.to_table}`.toLowerCase();
    if (from !== selectedKey && to !== selectedKey) return;
    const key = `${foreignKey.name}:${from}:${to}`;
    grouped.set(key, [...(grouped.get(key) ?? []), foreignKey]);
  });
  const related = new Map<string, TableInfo>([[selectedKey, selected]]);
  grouped.forEach((mappings) => {
    const first = mappings[0];
    const from = tableMap.get(`${first.from_schema}.${first.from_table}`.toLowerCase());
    const to = tableMap.get(`${first.to_schema}.${first.to_table}`.toLowerCase());
    if (from) related.set(`${from.schema}.${from.name}`.toLowerCase(), from);
    if (to) related.set(`${to.schema}.${to.name}`.toLowerCase(), to);
  });
  const relationships = [...grouped.entries()].map(([key, mappings]) => {
    const first = mappings[0];
    const source = tableMap.get(`${first.from_schema}.${first.from_table}`.toLowerCase());
    const target = tableMap.get(`${first.to_schema}.${first.to_table}`.toLowerCase());
    return {
      id: `${QUICK_PREFIX}relationship:${key}`,
      name: first.name,
      source_id: source ? quickTableId(source) : `${QUICK_PREFIX}missing:${first.from_schema}.${first.from_table}`,
      target_id: target ? quickTableId(target) : `${QUICK_PREFIX}missing:${first.to_schema}.${first.to_table}`,
      source_name: `${context.database}.${first.from_schema}.${first.from_table}`,
      target_name: `${context.database}.${first.to_schema}.${first.to_table}`,
      column_mappings: mappings.map((mapping, index) => ({
        ordinal: index + 1,
        source_column: mapping.from_column,
        target_column: mapping.to_column,
      })),
      cardinality: "many-to-one",
      delete_action: "Cataloguing",
      update_action: "Cataloguing",
      derived: false,
      evidence: "quick-catalogue",
    };
  });
  const cache = { ...context.cache, snapshot_id: "quick-catalogue", fresh: false, stale: true };
  const nodes = [...related.values()].slice(0, 13).map((table) => ({
    id: quickTableId(table),
    kind: table.type,
    database: context.database,
    schema: table.schema,
    name: table.name,
    qualified_name: `${context.database}.${table.schema}.${table.name}`,
    columns: quickColumns(table).slice(0, 20),
    column_count: table.columns.length,
    row_count: null,
    warning_count: 0,
    depth: table === selected ? 0 : 1,
  }));
  const visibleNodeIds = new Set(nodes.map((node) => node.id));
  const edges = relationships.filter((relationship) => visibleNodeIds.has(relationship.source_id) && visibleNodeIds.has(relationship.target_id)).map((relationship) => ({
    id: relationship.id,
    kind: "relationship",
    source: relationship.source_id,
    target: relationship.target_id,
    label: relationship.name,
    column_mappings: relationship.column_mappings,
    cardinality: relationship.cardinality,
    depth: 1,
    derived: false,
    evidence: "quick-catalogue",
    delete_action: relationship.delete_action,
    update_action: relationship.update_action,
  }));
  const columns = quickColumns(selected).map((column) => ({
    ...column,
    foreign_key: schema.foreign_keys.some((foreignKey) => foreignKey.from_schema === selected.schema && foreignKey.from_table === selected.name && foreignKey.from_column === column.name),
  }));
  return {
    detail: {
      id: quickTableId(selected), native_id: -1, kind: selected.type,
      database: context.database, schema: selected.schema, name: selected.name,
      qualified_name: `${context.database}.${selected.schema}.${selected.name}`,
      columns, constraints: [], indexes: [], relationships, dependencies: [], triggers: [],
      warnings: [{ code: "QUICK_CATALOGUE", severity: "info", evidence: "current connection schema", message: "Fast preview shown while advanced metadata finishes indexing." }],
      raw_metadata: { preview: true }, capabilities: context.capabilities,
      permissions: context.permissions, snapshot_id: "quick-catalogue",
    },
    graph: {
      root_id: quickTableId(selected), nodes, edges, snapshot_id: "quick-catalogue",
      depth: 1, partial: false, warnings: ["Fast preview: advanced metadata is still indexing."],
      cache, permissions: context.permissions,
    },
  };
}

class ExplorerErrorBoundary extends React.Component<{ children: React.ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (this.state.error) {
      return <div className="flex h-full items-center justify-center bg-background p-6"><div className="max-w-lg rounded-lg border border-destructive/40 bg-destructive/10 p-5 text-sm text-foreground"><h2 className="font-semibold text-destructive">The Schema Explorer view could not be rendered.</h2><p className="mt-2 text-muted-foreground">{this.state.error.message}</p><Button className="mt-4" variant="outline" onClick={() => this.setState({ error: null })}>Try rendering again</Button></div></div>;
    }
    return this.props.children;
  }
}

function SchemaExplorerContent() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const connectedDatabase = useConnectionStore((state) => state.database);
  const connectedSchema = useSchemaStore((state) => state.schema);
  const graphRef = React.useRef<SchemaGraphHandle>(null);
  const searchAbort = React.useRef<AbortController | null>(null);
  const searchRequest = React.useRef(0);
  const detailAbort = React.useRef<AbortController | null>(null);
  const graphAbort = React.useRef<AbortController | null>(null);
  const pendingLayout = React.useRef<ExplorerLayout | null>(null);
  const consumedDeepLink = React.useRef("");
  const resolvedQuickSelection = React.useRef("");
  const telemetryQueue = React.useRef<Array<Record<string, unknown>>>([]);
  const initializing = React.useRef(false);
  const componentActive = React.useRef(true);
  const [workspaceId] = React.useState(() => getExplorerWorkspaceId());
  const [layoutName, setLayoutName] = React.useState("");
  const [activeLayoutId, setActiveLayoutId] = React.useState("");
  const [breadcrumbs, setBreadcrumbs] = React.useState<Array<{ id: string; name: string }>>([]);
  const [leftOpen, setLeftOpen] = React.useState(true);
  const [rightOpen, setRightOpen] = React.useState(true);
  const [bottomOpen, setBottomOpen] = React.useState(true);
  const [busyMessage, setBusyMessage] = React.useState("");
  const [deepLinkRevision, setDeepLinkRevision] = React.useState(0);
  const analysisLoaded = React.useRef({ diagnostics: "", history: "" });

  React.useEffect(() => {
    const refreshDeepLink = () => setDeepLinkRevision((value) => value + 1);
    window.addEventListener("vsb:location-change", refreshDeepLink);
    return () => window.removeEventListener("vsb:location-change", refreshDeepLink);
  }, []);

  const snapshot = useSchemaExplorerStore();
  const state = useSchemaExplorerStore(useShallow((store) => ({
    setContext: store.setContext,
    setDatabase: store.setDatabase,
    setQuery: store.setQuery,
    setSearchMode: store.setSearchMode,
    setKinds: store.setKinds,
    setSchemas: store.setSchemas,
    setResults: store.setResults,
    selectResult: store.selectResult,
    toggleSelectedId: store.toggleSelectedId,
    setSelectedIds: store.setSelectedIds,
    setDetail: store.setDetail,
    setGraph: store.setGraph,
    mergeGraph: store.mergeGraph,
    setSelectedEdge: store.setSelectedEdge,
    setDetailTab: store.setDetailTab,
    setDepth: store.setDepth,
    setDirection: store.setDirection,
    setLoading: store.setLoading,
    setError: store.setError,
    setWarnings: store.setWarnings,
    setActiveJob: store.setActiveJob,
    setLayouts: store.setLayouts,
    setArtifacts: store.setArtifacts,
    setDiagnostics: store.setDiagnostics,
    setHistory: store.setHistory,
    setChanges: store.setChanges,
    setComparison: store.setComparison,
    setProfile: store.setProfile,
    setGeneratedSql: store.setGeneratedSql,
  })));
  const {
    context, database, query, searchMode, kinds, schemas, results, resultTotal,
    nextCursor, selectedResult, selectedIds, detail, graph, selectedEdge, detailTab,
    depth, direction, loadingContext, loadingSearch,
    loadingDetail, loadingGraph, error, warnings, activeJob, layouts, artifacts,
    diagnostics, history, changes, comparison, profile, generatedSql,
  } = snapshot;

  const quickCatalogue = React.useMemo(() => {
    if (context?.cache.snapshot_id || !connectedSchema || !context || database === "*" || connectedSchema.database !== context.database) return null;
    const needle = query.trim().toLowerCase();
    const kindFilter = new Set(kinds);
    const schemaFilter = new Set(schemas);
    const items: ExplorerSearchResult[] = [];
    let total = 0;
    const add = (item: ExplorerSearchResult) => {
      total += 1;
      if (items.length < 100) items.push(item);
    };
    connectedSchema.tables.forEach((table) => {
      if (schemaFilter.size && !schemaFilter.has(table.schema)) return;
      const tableQualified = `${context.database}.${table.schema}.${table.name}`;
      const tableMatches = !needle || tableQualified.toLowerCase().includes(needle);
      if ((!kindFilter.size || kindFilter.has(table.type)) && tableMatches) {
        add({ id: quickTableId(table), kind: table.type, name: table.name, qualified_name: tableQualified,
          database: context.database, schema: table.schema, score: 1, highlights: [], flags: ["fast preview"] });
      }
      const columnsOnly = kindFilter.size === 1 && kindFilter.has("column");
      if (!needle && !columnsOnly) return;
      if (kindFilter.size && !kindFilter.has("column")) return;
      table.columns.forEach((column) => {
        const qualified = `${tableQualified}.${column.name}`;
        if (needle && !qualified.toLowerCase().includes(needle) && !column.data_type.toLowerCase().includes(needle)) return;
        add({ id: `${quickTableId(table)}:column:${column.name}`, kind: "column", name: column.name,
          qualified_name: qualified, database: context.database, schema: table.schema,
          parent_id: quickTableId(table), parent_name: tableQualified, data_type: column.data_type,
          score: 1, highlights: [], flags: ["fast preview"] });
      });
    });
    return { items, total };
  }, [connectedSchema, context, database, kinds, query, schemas]);

  const visibleResults = quickCatalogue?.items ?? results;
  const visibleResultTotal = quickCatalogue?.total ?? resultTotal;

  const describeError = React.useCallback((cause: unknown, fallback: string) => {
    if (cause instanceof ApiError) {
      const suffix = cause.correlationId ? ` Reference: ${cause.correlationId}.` : "";
      return cause.message + suffix;
    }
    return cause instanceof Error ? cause.message : fallback;
  }, []);

  const flushTelemetry = React.useCallback(async () => {
    if (!sessionId || !workspaceId || telemetryQueue.current.length === 0) return;
    const events = telemetryQueue.current.splice(0, 100);
    try {
      await api.explorerTelemetry(sessionId, workspaceId, events);
    } catch {
      // Telemetry is best-effort and must never block exploration.
    }
  }, [sessionId, workspaceId]);

  const recordTelemetry = React.useCallback((event: Record<string, unknown>) => {
    telemetryQueue.current.push({ ...event, recorded_at: new Date().toISOString() });
    if (telemetryQueue.current.length >= 10) void flushTelemetry();
  }, [flushTelemetry]);

  React.useEffect(() => {
    const interval = window.setInterval(() => void flushTelemetry(), 5_000);
    return () => {
      window.clearInterval(interval);
      void flushTelemetry();
    };
  }, [flushTelemetry]);

  const loadWorkspaceData = React.useCallback(async (targetDatabase: string) => {
    if (!sessionId || !workspaceId) return;
    const settled = await Promise.allSettled([
      api.explorerLayouts(sessionId, workspaceId, targetDatabase),
      api.explorerArtifacts(sessionId, workspaceId, undefined, targetDatabase),
    ]);
    if (settled[0].status === "fulfilled") state.setLayouts(settled[0].value);
    if (settled[1].status === "fulfilled") state.setArtifacts(settled[1].value);
  }, [sessionId, state, workspaceId]);

  const loadDiagnostics = React.useCallback(async (targetDatabase: string, snapshotId: string) => {
    if (!sessionId || !workspaceId || analysisLoaded.current.diagnostics === snapshotId) return;
    analysisLoaded.current.diagnostics = snapshotId;
    try {
      const response = await api.explorerDiagnostics(sessionId, workspaceId, targetDatabase);
      state.setDiagnostics(response.items);
    } catch {
      analysisLoaded.current.diagnostics = "";
    }
  }, [sessionId, state, workspaceId]);

  const loadHistoryData = React.useCallback(async (targetDatabase: string, snapshotId: string) => {
    if (!sessionId || !workspaceId || analysisLoaded.current.history === snapshotId) return;
    analysisLoaded.current.history = snapshotId;
    const settled = await Promise.allSettled([
      api.explorerHistory(sessionId, workspaceId, targetDatabase),
      api.explorerChanges(sessionId, workspaceId, targetDatabase),
    ]);
    if (settled[0].status === "fulfilled") state.setHistory(settled[0].value.items);
    if (settled[1].status === "fulfilled") state.setChanges(settled[1].value.items);
    if (settled.some((item) => item.status === "rejected")) analysisLoaded.current.history = "";
  }, [sessionId, state, workspaceId]);

  const pollJob = React.useCallback(async (jobId: string) => {
    if (!sessionId || !workspaceId) return null;
    for (let attempt = 0; attempt < 300; attempt++) {
      if (!componentActive.current) return null;
      const job = await api.explorerJob(sessionId, workspaceId, jobId);
      state.setActiveJob(job);
      if (["completed", "failed", "cancelled"].includes(job.status)) return job;
      await sleep(document.hidden ? 3_000 : Math.min(2_000, 750 + attempt * 50));
    }
    throw new Error("Explorer job did not finish within the expected time.");
  }, [sessionId, state, workspaceId]);

  const refresh = React.useCallback(async (force = false, targetDatabase?: string) => {
    if (!sessionId || !workspaceId) return;
    const selectedDatabase = targetDatabase || useSchemaExplorerStore.getState().database || connectedDatabase || undefined;
    state.setError(null);
    try {
      const started = await api.explorerRefresh(sessionId, workspaceId, selectedDatabase, force);
      state.setActiveJob(started);
      const finished = await pollJob(started.id);
      if (!componentActive.current) return;
      if (!finished || finished.status !== "completed") throw new Error(finished?.error?.message || finished?.message || "Metadata refresh failed.");
      const updated = await api.explorerContext(sessionId, workspaceId, selectedDatabase);
      state.setContext(updated);
      state.setWarnings(updated.warnings);
      void loadWorkspaceData(updated.database);
    } catch (cause) {
      state.setError(describeError(cause, "Metadata refresh failed."));
    }
  }, [connectedDatabase, describeError, loadWorkspaceData, pollJob, sessionId, state, workspaceId]);

  const loadContext = React.useCallback(async (targetDatabase?: string) => {
    if (!sessionId || !workspaceId || initializing.current) return;
    initializing.current = true;
    state.setLoading("context", true);
    state.setError(null);
    try {
      const loaded = await api.explorerContext(sessionId, workspaceId, targetDatabase);
      state.setContext(loaded);
      state.setWarnings(loaded.warnings);
      if (!loaded.cache.snapshot_id) {
        initializing.current = false;
        void refresh(false, loaded.database);
      } else {
        void loadWorkspaceData(loaded.database);
        if (loaded.cache.stale) void refresh(false, loaded.database);
      }
    } catch (cause) {
      state.setError(describeError(cause, "Could not initialize Schema Explorer."));
    } finally {
      state.setLoading("context", false);
      initializing.current = false;
    }
  }, [describeError, loadWorkspaceData, refresh, sessionId, state, workspaceId]);

  React.useEffect(() => {
    componentActive.current = true;
    if (sessionId && workspaceId) void loadContext(connectedDatabase ?? undefined);
    return () => {
      componentActive.current = false;
      searchAbort.current?.abort();
      detailAbort.current?.abort();
      graphAbort.current?.abort();
    };
  }, [connectedDatabase, loadContext, sessionId, workspaceId]);

  const runSearch = React.useCallback(async (append = false) => {
    const current = useSchemaExplorerStore.getState();
    if (!sessionId || !workspaceId || !current.context?.cache.snapshot_id) return;
    searchAbort.current?.abort();
    const controller = new AbortController();
    searchAbort.current = controller;
    const requestId = ++searchRequest.current;
    const allowedKinds = current.kinds.filter((kind) => ["table", "view", "column"].includes(kind));
    state.setLoading("search", true);
    try {
      const response = await api.explorerSearch(sessionId, workspaceId, {
        q: current.query,
        kinds: allowedKinds.length ? allowedKinds : ["table", "view", "column"],
        schemas: current.schemas,
        mode: current.searchMode,
        cursor: append ? current.nextCursor ?? undefined : undefined,
        limit: 50,
        database: current.database,
      }, controller.signal);
      if (controller.signal.aborted || requestId !== searchRequest.current) return;
      state.setResults(response.items, response.total, response.next_cursor, append);
      state.setWarnings([...current.context.warnings, ...response.warnings]);
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") return;
      if (controller.signal.aborted || requestId !== searchRequest.current) return;
      if (cause instanceof ApiError && cause.code === "SNAPSHOT_REQUIRED") return;
      state.setError(describeError(cause, "Search failed."));
    } finally {
      if (!controller.signal.aborted && requestId === searchRequest.current) state.setLoading("search", false);
    }
  }, [describeError, sessionId, state, workspaceId]);

  React.useEffect(() => {
    const timer = window.setTimeout(() => void runSearch(false), 250);
    return () => window.clearTimeout(timer);
  }, [context?.cache.snapshot_id, database, kinds, query, runSearch, schemas, searchMode]);

  React.useEffect(() => {
    const snapshotId = context?.cache.snapshot_id;
    if (!snapshotId || !context) return;
    if (detailTab === "performance") void loadDiagnostics(context.database, snapshotId);
    if (detailTab === "history") void loadHistoryData(context.database, snapshotId);
  }, [context, detailTab, loadDiagnostics, loadHistoryData]);

  const loadObject = React.useCallback(async (objectId: string, result?: ExplorerSearchResult, reloadGraph = true, databaseOverride?: string) => {
    if (!sessionId || !workspaceId) return;
    detailAbort.current?.abort();
    graphAbort.current?.abort();
    const detailController = new AbortController();
    const graphController = new AbortController();
    detailAbort.current = detailController;
    graphAbort.current = graphController;
    if (result) state.selectResult(result);
    state.setSelectedEdge(null);
    state.setLoading("detail", true);
    if (reloadGraph) state.setLoading("graph", true);
    const rootId = result?.parent_id ?? objectId;
    const requestDatabase = databaseOverride ?? database;
    const isCurrent = () => !detailController.signal.aborted && !graphController.signal.aborted
      && detailAbort.current === detailController && graphAbort.current === graphController
      && useConnectionStore.getState().sessionId === sessionId;
    const started = performance.now();
    try {
      const detailRequest: Promise<ExplorerObjectDetail> = api.explorerObject(
        sessionId, workspaceId, objectId, requestDatabase, detailController.signal
      );
      const graphRequest = reloadGraph
        ? api.explorerGraph(sessionId, workspaceId, rootId, {
            depth: result?.kind === "column" ? 0 : depth,
            direction, includeDependencies: false, database: requestDatabase,
          }, graphController.signal)
        : Promise.resolve(null);
      const [loadedDetail, loadedGraph] = await Promise.all([detailRequest, graphRequest]);
      if (!isCurrent()) return;
      state.setDetail(loadedDetail);
      state.setLoading("detail", false);
      state.setComparison(null);
      const selectedKind = result?.kind ?? (
        loadedDetail.columns.some((column) => column.id === objectId) ? "column" :
        loadedDetail.constraints.some((constraint) => constraint.id === objectId) ? "constraint" :
        loadedDetail.indexes.some((index) => index.id === objectId) ? "index" : undefined
      );
      const selectedTab = selectedKind === "column" ? "columns" :
        selectedKind === "relationship" ? "relationships" :
        selectedKind === "constraint" ? "constraints" :
        selectedKind === "index" ? "indexes" : undefined;
      if (selectedTab) {
        state.setDetailTab(selectedTab);
        setBottomOpen(true);
      }

      if (loadedGraph) {
        state.setGraph(loadedGraph as Awaited<ReturnType<typeof api.explorerGraph>>);
        state.setWarnings([...useSchemaExplorerStore.getState().warnings, ...(loadedGraph as Awaited<ReturnType<typeof api.explorerGraph>>).warnings]);
        window.setTimeout(() => {
          if (isCurrent() && pendingLayout.current) {
            graphRef.current?.applyLayoutState(pendingLayout.current.state);
            pendingLayout.current = null;
          }
        }, 100);
      }
      setBreadcrumbs((current) => {
        const next = [...current.filter((item) => item.id !== loadedDetail.id), { id: loadedDetail.id, name: loadedDetail.name }];
        return next.slice(-6);
      });
      const url = new URL(window.location.href);
      url.searchParams.set("tab", "schema-explorer");
      if (!pendingLayout.current) {
        url.searchParams.set("object", loadedDetail.id);
        url.searchParams.delete("layout");
        url.searchParams.delete("share");
      }
      window.history.replaceState({}, "", url);
      const renderedGraph = loadedGraph as Awaited<ReturnType<typeof api.explorerGraph>> | null;
      const browserMemory = (performance as Performance & { memory?: { usedJSHeapSize: number } }).memory;
      recordTelemetry({
        name: "object_graph_loaded",
        duration_ms: performance.now() - started,
        object_kind: loadedDetail.kind,
        node_count: renderedGraph?.nodes.length ?? 0,
        edge_count: renderedGraph?.edges.length ?? 0,
        memory_bytes: browserMemory?.usedJSHeapSize,
      });
      recordActivity("schema_impact_completed", {
        workspace: "schema_explorer",
        outcome: "success",
        object_name: loadedDetail.qualified_name,
        workflow_key: `${loadedDetail.kind}:${loadedDetail.id}`.slice(0, 128),
        duration_ms: performance.now() - started,
      });
      const currentQuery = useSchemaExplorerStore.getState().query.trim();
      if (currentQuery && result) {
        void api.upsertExplorerArtifact(sessionId, workspaceId, { kind: "recent_search", name: currentQuery, target_id: loadedDetail.id, value: { query: currentQuery, result } }, requestDatabase)
          .then(() => api.explorerArtifacts(sessionId, workspaceId, undefined, requestDatabase))
          .then(state.setArtifacts)
          .catch(() => undefined);
      }
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") return;
      if (isCurrent()) state.setError(describeError(cause, "Could not load object metadata."));
    } finally {
      if (isCurrent()) {
        state.setLoading("detail", false);
        state.setLoading("graph", false);
      }
    }
  }, [database, depth, describeError, direction, recordTelemetry, sessionId, state, workspaceId]);

  const openQuickResult = React.useCallback((result: ExplorerSearchResult) => {
    if (!connectedSchema || !context) return;
    const tableId = result.parent_id ?? (result.kind === "table" || result.kind === "view" ? result.id : "");
    const table = connectedSchema.tables.find((candidate) => quickTableId(candidate) === tableId);
    if (!table) {
      state.selectResult(result);
      state.setError("This fast-preview object will open as soon as advanced metadata indexing completes.");
      return;
    }
    const preview = quickPreview(connectedSchema, context, table);
    state.selectResult(result);
    state.setDetail(preview.detail);
    state.setGraph(preview.graph);
    state.setSelectedEdge(null);
    state.setError(null);
    if (result.kind === "column") {
      state.setDetailTab("columns");
      setBottomOpen(true);
    }
  }, [connectedSchema, context, state]);

  const selectSearchResult = React.useCallback((result: ExplorerSearchResult) => {
    if (result.id.startsWith(QUICK_PREFIX)) {
      openQuickResult(result);
      return;
    }
    void (async () => {
      const targetDatabase = database === "*" ? result.database : database;
      if (database === "*" && sessionId && workspaceId) {
        try {
          const loaded = await api.explorerContext(sessionId, workspaceId, targetDatabase);
          state.setContext(loaded);
          void loadWorkspaceData(targetDatabase);
        } catch (cause) {
          state.setError(describeError(cause, "Could not switch to the selected database."));
          return;
        }
      }
      await loadObject(result.id, result, true, targetDatabase);
    })();
  }, [database, describeError, loadObject, loadWorkspaceData, openQuickResult, sessionId, state, workspaceId]);

  React.useEffect(() => {
    if (!sessionId || !workspaceId || !context?.cache.snapshot_id || !selectedResult?.id.startsWith(QUICK_PREFIX)) return;
    const key = `${context.cache.snapshot_id}:${selectedResult.qualified_name}`;
    if (resolvedQuickSelection.current === key) return;
    resolvedQuickSelection.current = key;
    const controller = new AbortController();
    void api.explorerSearch(sessionId, workspaceId, {
      q: selectedResult.name, kinds: [selectedResult.kind], schemas: [selectedResult.schema],
      mode: "exact", limit: 50, database: context.database,
    }, controller.signal).then((response) => {
      const resolved = response.items.find((item) => item.qualified_name.toLowerCase() === selectedResult.qualified_name.toLowerCase());
      if (resolved) void loadObject(resolved.id, resolved, true, context.database);
    }).catch(() => undefined);
    return () => controller.abort();
  }, [context, loadObject, selectedResult, sessionId, workspaceId]);

  const selectGraphObject = React.useCallback((objectId: string) => {
    const model = graph?.nodes.find((node) => node.id === objectId);
    const result: ExplorerSearchResult | undefined = model ? {
      id: model.id, kind: model.kind, name: model.name, qualified_name: model.qualified_name,
      database: model.database, schema: model.schema, score: 1, highlights: [], flags: [],
    } : undefined;
    if (objectId.startsWith(QUICK_PREFIX) && result) openQuickResult(result);
    else void loadObject(objectId, result, false);
  }, [graph?.nodes, loadObject, openQuickResult]);

  const selectGraphColumn = React.useCallback((columnId: string) => {
    if (columnId.startsWith(QUICK_PREFIX)) {
      state.setDetailTab("columns");
      setBottomOpen(true);
      return;
    }
    void loadObject(columnId, undefined, false);
  }, [loadObject, state]);

  const selectGraphEdge = React.useCallback((edge: ExplorerGraphEdge) => {
    state.setSelectedEdge(edge);
    state.setDetail(null);
  }, [state]);

  const expandNode = React.useCallback(async (nodeId: string) => {
    if (!sessionId || !workspaceId) return;
    if (nodeId.startsWith(QUICK_PREFIX)) return;
    const cluster = nodeId.startsWith("cluster|") ? nodeId.split("|") : null;
    const targetId = cluster?.[1] || nodeId;
    const cursor = cluster?.[2] ? Number(cluster[2]) : 0;
    state.setLoading("graph", true);
    try {
      const delta = await api.explorerExpand(sessionId, workspaceId, targetId, { direction, includeDependencies: false, database, cursor });
      if (cluster) {
        const current = useSchemaExplorerStore.getState().graph;
        if (current) {
          state.setGraph({
            ...current,
            nodes: current.nodes.filter((node) => node.id !== nodeId),
            edges: current.edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId),
          });
        }
      }
      state.mergeGraph(delta);
    } catch (cause) {
      state.setError(describeError(cause, "Could not expand this relationship branch."));
    } finally {
      state.setLoading("graph", false);
    }
  }, [database, describeError, direction, sessionId, state, workspaceId]);

  const loadGraphWithOptions = React.useCallback(async (depthOverride?: number) => {
    const root = detail?.id ?? graph?.root_id;
    if (!root || !sessionId || !workspaceId) return;
    state.setLoading("graph", true);
    try {
      state.setGraph(await api.explorerGraph(sessionId, workspaceId, root, { depth: depthOverride ?? depth, direction, includeDependencies: false, database }));
    } catch (cause) {
      state.setError(describeError(cause, "Could not update the graph."));
    } finally { state.setLoading("graph", false); }
  }, [database, depth, describeError, detail?.id, direction, graph?.root_id, sessionId, state, workspaceId]);

  const databaseChanged = React.useCallback((value: string) => {
    state.setDatabase(value);
    setBreadcrumbs([]);
    if (value !== "*") void loadContext(value);
  }, [loadContext, state]);

  const reloadArtifacts = React.useCallback(async () => {
    if (!sessionId || !workspaceId) return;
    state.setArtifacts(await api.explorerArtifacts(sessionId, workspaceId, undefined, database));
  }, [database, sessionId, state, workspaceId]);

  const saveSearch = React.useCallback(async () => {
    if (!sessionId || !workspaceId || !query.trim()) return;
    await api.upsertExplorerArtifact(sessionId, workspaceId, { kind: "saved_search", name: query.trim(), value: { query, searchMode, kinds, schemas } }, database);
    await reloadArtifacts();
  }, [database, kinds, query, reloadArtifacts, schemas, searchMode, sessionId, workspaceId]);

  const artifactSelected = React.useCallback((artifact: ExplorerArtifact) => {
    if (artifact.kind === "saved_search" || artifact.kind === "recent_search") {
      state.setQuery(String(artifact.value.query ?? artifact.name ?? ""));
      if (artifact.value.searchMode) state.setSearchMode(artifact.value.searchMode as "exact" | "prefix" | "partial" | "fuzzy");
      if (Array.isArray(artifact.value.kinds)) {
        const storedKinds = (artifact.value.kinds as string[]).filter((kind) => ["table", "view", "column"].includes(kind));
        state.setKinds(storedKinds.length ? storedKinds : ["table", "view", "column"]);
      }
      if (Array.isArray(artifact.value.schemas)) state.setSchemas(artifact.value.schemas as string[]);
      const stored = artifact.value.result as ExplorerSearchResult | undefined;
      if (stored && ["table", "view", "column"].includes(stored.kind)) selectSearchResult(stored);
      return;
    }
    if (artifact.target_id && ["table", "view"].includes(String(artifact.value.object_kind ?? "table"))) {
      void loadObject(artifact.target_id, undefined, true);
    }
  }, [loadObject, selectSearchResult, state]);

  const deleteArtifact = React.useCallback(async (artifact: ExplorerArtifact) => {
    if (!sessionId || !workspaceId) return;
    await api.deleteExplorerArtifact(sessionId, workspaceId, artifact.id, database);
    await reloadArtifacts();
  }, [database, reloadArtifacts, sessionId, workspaceId]);

  const toggleFavourite = React.useCallback(async () => {
    if (!sessionId || !workspaceId || !detail) return;
    const existing = artifacts.find((item) => item.kind === "favourite" && item.target_id === detail.id);
    if (existing) await api.deleteExplorerArtifact(sessionId, workspaceId, existing.id, database);
    else await api.upsertExplorerArtifact(sessionId, workspaceId, { kind: "favourite", target_id: detail.id, name: detail.qualified_name, value: { object_kind: detail.kind } }, database);
    await reloadArtifacts();
  }, [artifacts, database, detail, reloadArtifacts, sessionId, workspaceId]);

  const saveAnnotation = React.useCallback(async (kind: "note" | "tag", value: string) => {
    if (!sessionId || !workspaceId || !detail) return;
    await api.upsertExplorerArtifact(sessionId, workspaceId, { kind, target_id: detail.id, name: kind === "tag" ? value : "Note", value: kind === "note" ? { text: value } : { label: value } }, database);
    await reloadArtifacts();
  }, [database, detail, reloadArtifacts, sessionId, workspaceId]);

  const compareSelected = React.useCallback(async () => {
    if (!sessionId || !workspaceId || selectedIds.length !== 2) return;
    setBusyMessage("Comparing metadata…");
    try {
      state.setComparison(await api.explorerCompare(sessionId, workspaceId, { kind: "table", left_id: selectedIds[0], right_id: selectedIds[1] }, database));
      state.setDetailTab("overview");
      setBottomOpen(true);
    } catch (cause) { state.setError(describeError(cause, "Comparison failed.")); }
    finally { setBusyMessage(""); }
  }, [database, describeError, selectedIds, sessionId, state, workspaceId]);

  const compareSchemas = React.useCallback(async (left: string, right: string) => {
    if (!sessionId || !workspaceId) return;
    setBusyMessage("Comparing schemas…");
    try {
      state.setComparison(await api.explorerCompare(sessionId, workspaceId, { kind: "schema", left_id: left, right_id: right }, database));
      state.setDetailTab("overview");
      setBottomOpen(true);
    } catch (cause) { state.setError(describeError(cause, "Schema comparison failed.")); }
    finally { setBusyMessage(""); }
  }, [database, describeError, sessionId, state, workspaceId]);

  const profileColumn = React.useCallback(async (columnId: string, samples: boolean) => {
    if (!sessionId || !workspaceId) return;
    state.setProfile(null);
    try {
      const started = await api.explorerProfile(sessionId, workspaceId, columnId, samples, database);
      state.setActiveJob(started);
      const finished = await pollJob(started.id);
      if (!finished || finished.status !== "completed") throw new Error(finished?.error?.message || "Profiling failed.");
      state.setProfile(finished.result ?? null);
    } catch (cause) { state.setError(describeError(cause, "Profiling failed.")); }
  }, [database, describeError, pollJob, sessionId, state, workspaceId]);

  const validateRelationship = React.useCallback(async (relationshipId: string) => {
    if (!sessionId || !workspaceId) return;
    state.setProfile(null);
    state.setDetailTab("profiling");
    setBottomOpen(true);
    try {
      const started = await api.explorerValidateRelationship(sessionId, workspaceId, relationshipId, database);
      state.setActiveJob(started);
      const finished = await pollJob(started.id);
      if (!finished || finished.status !== "completed") throw new Error(finished?.error?.message || "Relationship validation failed.");
      state.setProfile(finished.result ?? null);
    } catch (cause) { state.setError(describeError(cause, "Relationship validation failed.")); }
  }, [database, describeError, pollJob, sessionId, state, workspaceId]);

  const generateSql = React.useCallback(async (kind: "select" | "join" | "path") => {
    if (!sessionId || !workspaceId) return;
    const ids = kind === "select" ? (detail ? [detail.id] : []) : selectedIds;
    if (!ids.length) return;
    try {
      const response = await api.explorerSql(sessionId, workspaceId, { kind, object_ids: ids, max_rows: 1000 }, database);
      state.setGeneratedSql(response.sql);
      state.setDetailTab("sql");
      setBottomOpen(true);
    } catch (cause) { state.setError(describeError(cause, "SQL generation failed.")); }
  }, [database, describeError, detail, selectedIds, sessionId, state, workspaceId]);

  const exportMetadata = React.useCallback(async (format: string) => {
    if (!sessionId || !workspaceId) return;
    const started = performance.now();
    if (format === "pdf" && detail) {
      const { jsPDF } = await import("jspdf");
      const pdf = new jsPDF();
      const lines = [detail.qualified_name, detail.description || "No description", "", ...detail.columns.map((column) => `${column.ordinal}. ${column.name} ${column.data_type}${column.nullable ? " NULL" : " NOT NULL"}${column.primary_key ? " PK" : ""}${column.foreign_key ? " FK" : ""}`)];
      pdf.setFont("courier", "normal");
      pdf.setFontSize(9);
      pdf.text(lines, 12, 15, { maxWidth: 185 });
      pdf.save(`${detail.schema}.${detail.name}-documentation.pdf`);
      recordActivity("schema_export_completed", {
        workspace: "schema_explorer",
        outcome: "success",
        object_name: detail.qualified_name,
        workflow_key: `${format}:${detail.id}`.slice(0, 128),
        duration_ms: performance.now() - started,
      });
      return;
    }
    try {
      const exported = await api.explorerExport(sessionId, workspaceId, format, detail ? [detail.id] : [], database);
      saveBlob(exported.blob, exported.filename);
      recordActivity("schema_export_completed", {
        workspace: "schema_explorer",
        outcome: "success",
        object_name: detail?.qualified_name ?? "",
        workflow_key: `${format}:${detail?.id ?? "selection"}`.slice(0, 128),
        duration_ms: performance.now() - started,
      });
    } catch (cause) { state.setError(describeError(cause, "Export failed.")); }
  }, [database, describeError, detail, sessionId, state, workspaceId]);

  const saveLayout = React.useCallback(async () => {
    if (!sessionId || !workspaceId || !graph || !context) return;
    const stateValue = {
      ...graphRef.current?.getLayoutState(),
      filters: { database, query, searchMode, kinds, schemas, depth, direction, includeDependencies: false },
      selection: { object_ids: selectedIds, active_object_id: detail?.id ?? null },
    };
    const name = layoutName.trim() || `View of ${detail?.name ?? "schema"}`;
    try {
      let saved: ExplorerLayout;
      if (activeLayoutId) saved = await api.updateExplorerLayout(sessionId, workspaceId, activeLayoutId, { name, state: stateValue }, database);
      else saved = await api.createExplorerLayout(sessionId, workspaceId, { name, database_scope: context.database, root_id: graph.root_id, state: stateValue }, database);
      const updated = await api.explorerLayouts(sessionId, workspaceId, database);
      state.setLayouts(updated);
      setActiveLayoutId(saved.id);
      setLayoutName(saved.name);
    } catch (cause) { state.setError(describeError(cause, "Could not save layout.")); }
  }, [activeLayoutId, context, database, depth, describeError, detail?.id, detail?.name, direction, graph, kinds, layoutName, query, schemas, searchMode, selectedIds, sessionId, state, workspaceId]);

  const applyLayout = React.useCallback((layoutId: string) => {
    setActiveLayoutId(layoutId);
    const layout = layouts.find((item) => item.id === layoutId);
    if (!layout) return;
    const url = new URL(window.location.href);
    url.searchParams.set("tab", "schema-explorer");
    url.searchParams.set("layout", layoutId);
    url.searchParams.delete("object");
    url.searchParams.delete("share");
    window.history.replaceState({}, "", url);
    setLayoutName(layout.name);
    const filters = layout.state.filters as Record<string, unknown> | undefined;
    if (filters) {
      if (typeof filters.query === "string") state.setQuery(filters.query);
      if (typeof filters.depth === "number") state.setDepth(filters.depth);
      if (filters.direction === "both" || filters.direction === "inbound" || filters.direction === "outbound") state.setDirection(filters.direction);
    }
    const selection = layout.state.selection as Record<string, unknown> | undefined;
    if (selection && Array.isArray(selection.object_ids)) {
      state.setSelectedIds(selection.object_ids.filter((id): id is string => typeof id === "string"));
    }
    if (layout.root_id) {
      pendingLayout.current = layout;
      void loadObject(layout.root_id, undefined, true);
    } else graphRef.current?.applyLayoutState(layout.state);
  }, [layouts, loadObject, state]);

  const shareLayout = React.useCallback(async () => {
    if (!sessionId || !workspaceId || !activeLayoutId) return;
    try {
      const shared = await api.shareExplorerLayout(sessionId, workspaceId, activeLayoutId, database);
      if (!shared.share_token) return;
      const url = new URL(window.location.href);
      url.searchParams.set("tab", "schema-explorer");
      url.searchParams.set("share", shared.share_token);
      url.searchParams.delete("object");
      url.searchParams.delete("layout");
      const shareUrl = window.vsbDesktop
        ? `visual-sql-builder://open?${url.searchParams.toString()}`
        : url.toString();
      await navigator.clipboard.writeText(shareUrl);
      state.setLayouts(await api.explorerLayouts(sessionId, workspaceId, database));
    } catch (cause) { state.setError(describeError(cause, "Could not share layout.")); }
  }, [activeLayoutId, database, describeError, sessionId, state, workspaceId]);

  const revokeLayout = React.useCallback(async () => {
    if (!sessionId || !workspaceId || !activeLayoutId) return;
    try {
      await api.revokeExplorerLayout(sessionId, workspaceId, activeLayoutId, database);
      state.setLayouts(await api.explorerLayouts(sessionId, workspaceId, database));
    } catch (cause) { state.setError(describeError(cause, "Could not revoke the share link.")); }
  }, [activeLayoutId, database, describeError, sessionId, state, workspaceId]);

  const removeLayout = React.useCallback(async () => {
    if (!sessionId || !workspaceId || !activeLayoutId) return;
    try {
      await api.deleteExplorerLayout(sessionId, workspaceId, activeLayoutId, database);
      setActiveLayoutId("");
      setLayoutName("");
      state.setLayouts(await api.explorerLayouts(sessionId, workspaceId, database));
    } catch (cause) { state.setError(describeError(cause, "Could not delete the saved layout.")); }
  }, [activeLayoutId, database, describeError, sessionId, state, workspaceId]);

  React.useEffect(() => {
    if (!context?.cache.snapshot_id || !sessionId || !workspaceId) return;
    const params = new URLSearchParams(window.location.search);
    const share = params.get("share");
    const object = params.get("object");
    const layoutId = params.get("layout");
    const deepLinkKey = `${context.cache.snapshot_id}:${share ?? ""}:${layoutId ?? ""}:${object ?? ""}`;
    if (consumedDeepLink.current === deepLinkKey) return;
    if (share) {
      consumedDeepLink.current = deepLinkKey;
      void api.sharedExplorerLayout(sessionId, workspaceId, share, database).then((layout) => {
        pendingLayout.current = layout;
        setLayoutName(layout.name);
        if (layout.root_id) void loadObject(layout.root_id, undefined, true);
      }).catch((cause) => state.setError(describeError(cause, "Shared layout could not be opened.")));
    } else if (layoutId) {
      if (!layouts.some((layout) => layout.id === layoutId)) return;
      consumedDeepLink.current = deepLinkKey;
      applyLayout(layoutId);
    } else if (object && object !== detail?.id) {
      consumedDeepLink.current = deepLinkKey;
      void loadObject(object, undefined, true);
    }
  }, [applyLayout, context?.cache.snapshot_id, database, deepLinkRevision, describeError, detail?.id, layouts, loadObject, sessionId, state, workspaceId]);

  React.useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if (event.key === "/" && !(event.target instanceof HTMLInputElement) && !(event.target instanceof HTMLTextAreaElement)) {
        event.preventDefault();
        document.querySelector<HTMLInputElement>("[data-explorer-search]")?.focus();
      }
      if (event.key === "Escape" && document.activeElement === document.querySelector("[data-explorer-search]")) state.setQuery("");
    };
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, [state]);

  if (!sessionId) {
    return <div className="flex h-full items-center justify-center p-6"><div className="max-w-md rounded-lg border bg-card p-6 text-center"><Unplug className="mx-auto h-8 w-8 text-muted-foreground" /><h2 className="mt-3 text-lg font-semibold">Connect to SQL Server</h2><p className="mt-2 text-sm text-muted-foreground">The Database Schema Explorer reads live, permission-filtered metadata from the active connection.</p></div></div>;
  }
  if (!workspaceId || !context) {
    return <div className="flex h-full items-center justify-center gap-2 bg-background text-sm text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin text-primary" />Opening permission-scoped catalogue...</div>;
  }

  return (
    <div className="flex h-full min-h-0 flex-col bg-background" aria-label="Database Schema Explorer">
      <div className="flex min-h-9 shrink-0 flex-wrap items-center gap-1 border-b bg-card/50 px-2 py-1">
        <Button size="sm" variant={leftOpen ? "secondary" : "ghost"} className="h-7 px-2 text-[10px]" onClick={() => setLeftOpen((value) => !value)}><PanelLeft className="mr-1 h-3.5 w-3.5" />Search</Button>
        <Button size="sm" variant={bottomOpen ? "secondary" : "ghost"} className="h-7 px-2 text-[10px]" onClick={() => setBottomOpen((value) => !value)}><PanelBottom className="mr-1 h-3.5 w-3.5" />Metadata</Button>
        <Button size="sm" variant={rightOpen ? "secondary" : "ghost"} className="h-7 px-2 text-[10px]" onClick={() => setRightOpen((value) => !value)}><PanelRight className="mr-1 h-3.5 w-3.5" />Details</Button>
        <span className="mx-1 h-5 border-l" />
        <Select value={String(depth)} onChange={(event) => state.setDepth(Number(event.target.value))} className="h-7 w-20 text-[10px]" aria-label="Relationship depth">{[1,2,3,4,5].map((value) => <option key={value} value={value}>Depth {value}</option>)}</Select>
        <Select value={direction} onChange={(event) => state.setDirection(event.target.value as typeof direction)} className="h-7 w-24 text-[10px]" aria-label="Relationship direction"><option value="both">Both</option><option value="inbound">Inbound</option><option value="outbound">Outbound</option></Select>
        <Button size="sm" variant="outline" className="h-7 px-2 text-[10px]" onClick={() => void loadGraphWithOptions()} disabled={!detail || detail.snapshot_id === "quick-catalogue"}><RefreshCw className="mr-1 h-3 w-3" />Apply</Button>
        <Button size="sm" variant="outline" className="h-7 px-2 text-[10px]" onClick={() => { state.setDepth(5); void loadGraphWithOptions(5); }} disabled={!detail || detail.snapshot_id === "quick-catalogue"}><LayoutDashboard className="mr-1 h-3 w-3" />Expand all</Button>
        <span className="mx-1 h-5 border-l" />
        <Input value={layoutName} onChange={(event) => setLayoutName(event.target.value)} placeholder="Layout name" className="h-7 w-32 text-[10px]" maxLength={120} />
        <Select value={activeLayoutId} onChange={(event) => applyLayout(event.target.value)} className="h-7 w-36 text-[10px]" aria-label="Saved layouts"><option value="">Saved layouts</option>{layouts.map((layout) => <option key={layout.id} value={layout.id}>{layout.name}</option>)}</Select>
        <Button size="sm" variant="outline" className="h-7 px-2 text-[10px]" onClick={() => void saveLayout()} disabled={!graph || graph.snapshot_id === "quick-catalogue"}><Save className="mr-1 h-3 w-3" />Save</Button>
        <Button size="icon" variant="outline" className="h-7 w-7" onClick={() => void shareLayout()} disabled={!activeLayoutId || !context.permissions.share} title="Copy revocable share link"><Share2 className="h-3.5 w-3.5" /></Button>
        <Button size="icon" variant="outline" className="h-7 w-7" onClick={() => void revokeLayout()} disabled={!activeLayoutId || !layouts.find((item) => item.id === activeLayoutId)?.share_token} title="Revoke share link"><Link2Off className="h-3.5 w-3.5" /></Button>
        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => void removeLayout()} disabled={!activeLayoutId} title="Delete saved layout"><Trash2 className="h-3.5 w-3.5 text-muted-foreground" /></Button>
        <div className="ml-auto flex min-w-0 items-center gap-1 text-[10px] text-muted-foreground"><Database className="h-3 w-3" /><span className="max-w-32 truncate">{context.database}</span><span>·</span><span>{!context.cache.snapshot_id ? "indexing advanced metadata" : context.cache.fresh ? "fresh cache" : "refreshing stale cache"}</span>{loadingContext && <Loader2 className="h-3 w-3 animate-spin" />}</div>
      </div>

      {breadcrumbs.length > 0 && <nav className="flex h-7 shrink-0 items-center gap-1 overflow-x-auto border-b px-2 text-[10px]" aria-label="Schema navigation breadcrumbs">{breadcrumbs.map((item, index) => <React.Fragment key={item.id}>{index > 0 && <ChevronRight className="h-3 w-3 shrink-0 text-muted-foreground" />}<button type="button" onClick={() => void loadObject(item.id, undefined, true)} className={cn("shrink-0 hover:text-primary", item.id === detail?.id && "font-semibold text-primary")}>{item.name}</button></React.Fragment>)}</nav>}
      {error && <div className="flex shrink-0 items-center gap-2 border-b border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-foreground"><AlertTriangle className="h-3.5 w-3.5 shrink-0 text-destructive" /><span className="min-w-0 flex-1 break-words">{error}</span><button type="button" onClick={() => state.setError(null)} className="font-medium text-destructive hover:underline">Dismiss</button></div>}
      {warnings.length > 0 && <details className="shrink-0 border-b border-amber-500/40 bg-amber-500/10 px-3 py-1 text-[10px] text-amber-900 dark:text-amber-100"><summary className="cursor-pointer font-medium">{warnings.length} capability/cache notice{warnings.length === 1 ? "" : "s"}</summary><ul className="list-disc pl-5 text-foreground/80">{[...new Set(warnings)].map((warning) => <li key={warning}>{warning}</li>)}</ul></details>}
      {busyMessage && <div className="absolute left-1/2 top-24 z-50 flex -translate-x-1/2 items-center gap-2 rounded border bg-card px-3 py-2 text-xs shadow"><Loader2 className="h-3.5 w-3.5 animate-spin" />{busyMessage}</div>}

      <div className="min-h-0 flex-1">
        <ResizablePanelGroup direction="horizontal" autoSaveId="vsb-schema-explorer-main">
          {leftOpen && <><ResizablePanel defaultSize={20} minSize={14} maxSize={35}><ExplorerSearchPanel
            context={context} database={database} query={query} mode={searchMode} kinds={kinds} schemas={schemas}
            results={visibleResults} total={visibleResultTotal} nextCursor={quickCatalogue ? null : nextCursor} selectedId={selectedResult?.id}
            compareIds={selectedIds} artifacts={artifacts} loading={loadingSearch} activeJob={activeJob}
            quickPreview={Boolean(quickCatalogue)}
            onDatabase={databaseChanged} onQuery={state.setQuery} onMode={state.setSearchMode}
            onKind={(value) => state.setKinds(value === "all" ? ["table", "view", "column"] : [value])}
            onSchema={(value) => state.setSchemas(value === "all" ? [] : [value])}
            onSelect={selectSearchResult} onToggleCompare={state.toggleSelectedId} onCompare={() => void compareSelected()}
            onLoadMore={() => void runSearch(true)} onRefresh={(force) => void refresh(force)} onSaveSearch={() => void saveSearch()}
            onArtifactSelect={artifactSelected} onDeleteArtifact={(artifact) => void deleteArtifact(artifact)}
          /></ResizablePanel><ResizableHandle withHandle /></>}
          <ResizablePanel defaultSize={rightOpen ? (leftOpen ? 57 : 75) : 80} minSize={35}>
            <ResizablePanelGroup direction="vertical" autoSaveId="vsb-schema-explorer-center">
              <ResizablePanel defaultSize={bottomOpen ? 68 : 100} minSize={30}>
                <SchemaGraph ref={graphRef} graph={graph} activeObjectId={detail?.id} activeEdgeId={selectedEdge?.id}
                  activeColumnId={selectedResult?.kind === "column" ? selectedResult.id : null}
                  loading={loadingGraph} onSelectObject={selectGraphObject} onSelectColumn={selectGraphColumn}
                  onSelectEdge={selectGraphEdge} onExpand={expandNode} />
              </ResizablePanel>
              {bottomOpen && <><ResizableHandle withHandle /><ResizablePanel defaultSize={32} minSize={18} maxSize={70}><ExplorerSecondaryPanel
                detail={detail} tab={detailTab} diagnostics={diagnostics} history={history} changes={changes}
                comparison={comparison} profile={profile} generatedSql={generatedSql} selectedIds={selectedIds}
                profilingEnabled={context.permissions.profiling && detail?.snapshot_id !== "quick-catalogue"} samplesEnabled={context.permissions.sample_values && detail?.snapshot_id !== "quick-catalogue"}
                advancedReady={Boolean(context.cache.snapshot_id) && detail?.snapshot_id !== "quick-catalogue"}
                schemas={context.schemas}
                onTab={state.setDetailTab} onProfile={(id, samples) => void profileColumn(id, samples)}
                onGenerateSql={(kind) => void generateSql(kind)}
                onCompareSchemas={(left, right) => void compareSchemas(left, right)}
              /></ResizablePanel></>}
            </ResizablePanelGroup>
          </ResizablePanel>
          {rightOpen && <><ResizableHandle withHandle /><ResizablePanel defaultSize={23} minSize={16} maxSize={38}><ExplorerDetailPanel
            detail={detail} edge={selectedEdge} artifacts={artifacts} loading={loadingDetail}
            onFavourite={() => void toggleFavourite()} onSaveNote={(text) => void saveAnnotation("note", text)}
            onSaveTag={(text) => void saveAnnotation("tag", text)} onExport={(format) => void exportMetadata(format)}
            onValidateRelationship={(id) => void validateRelationship(id)}
            validationEnabled={context.permissions.profiling && detail?.snapshot_id !== "quick-catalogue"}
            quickPreview={detail?.snapshot_id === "quick-catalogue"}
          /></ResizablePanel></>}
        </ResizablePanelGroup>
      </div>
    </div>
  );
}

export default function SchemaExplorerTab() {
  return <ExplorerErrorBoundary><SchemaExplorerContent /></ExplorerErrorBoundary>;
}
