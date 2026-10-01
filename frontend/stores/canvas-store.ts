"use client";

import { create } from "zustand";
import type {
  CanvasJoin,
  CanvasNode,
  CanvasState,
  FilterCondition,
  GroupByItem,
  OrderByItem,
  QueryDocumentDiagnostic,
  QueryDocumentResponse,
  QueryDocumentV2,
  QueryDocumentValidateResponse,
  ReadConsistency,
  SavedQuery,
  RunQueryResponse,
  SelectedColumn,
  TableInfo,
} from "@/lib/types";

export interface NodePosition {
  x: number;
  y: number;
}

export interface PendingJoinEndpoint {
  nodeId: string;
  column: string;
  table: string;
}

export interface PendingDocumentEdit {
  id: string;
  type: "add_projection" | "add_projections" | "remove_projection" | "remove_projections";
  nodeId: string;
  column?: string;
  columns?: string[];
  projectionId?: string | null;
  projectionIds?: string[];
}

export interface WorkspaceCanvasSnapshot {
  canvas: CanvasState;
  table_meta: Record<string, TableInfo>;
  document: QueryDocumentV2 | null;
  was_unapplied: boolean;
}

interface CanvasStoreState {
  nodes: CanvasNode[];
  positions: Record<string, NodePosition>;
  joins: CanvasJoin[];
  pendingJoin: PendingJoinEndpoint | null;
  columns: SelectedColumn[];
  filters: FilterCondition[];
  groupBy: GroupByItem[];
  orderBy: OrderByItem[];
  distinct: boolean;
  top: number | null;
  // table metadata cache so node UI can show columns
  tableMeta: Record<string, TableInfo>;
  // generated sql + results
  sql: string;
  draftSql: string;
  sqlDirty: boolean;
  warnings: string[];
  document: QueryDocumentV2 | null;
  documentDiagnostics: QueryDocumentDiagnostic[];
  consistencyMode: ReadConsistency;
  applying: boolean;
  validating: boolean;
  validation: QueryDocumentValidateResponse | null;
  pendingDocumentEdit: PendingDocumentEdit | null;
  activeSavedQuery: Pick<SavedQuery, "id" | "name" | "revision"> | null;
  generating: boolean;
  results: RunQueryResponse | null;
  resultsStale: boolean;
  running: boolean;
  runError: string | null;

  addTableNode: (table: TableInfo, position: NodePosition) => string;
  addTableNodes: (tables: TableInfo[]) => { added: string[]; skipped: string[] };
  removeNode: (nodeId: string) => void;
  moveNode: (nodeId: string, position: NodePosition) => void;
  addJoin: (join: Omit<CanvasJoin, "id">) => void;
  updateJoin: (id: string, patch: Partial<CanvasJoin>) => void;
  removeJoin: (id: string) => void;
  setPendingJoin: (endpoint: PendingJoinEndpoint | null) => void;
  toggleColumn: (nodeId: string, column: string) => void;
  selectAllColumns: (nodeId: string, columns: string[]) => void;
  deselectAllColumns: (nodeId: string, columns: string[]) => void;
  setColumnAggregate: (nodeId: string, column: string, aggregate: SelectedColumn["aggregate"]) => void;
  setColumnFunc: (
    nodeId: string,
    column: string,
    func: string | null,
    funcArgs?: string | null
  ) => void;
  setColumnFuncArgs: (nodeId: string, column: string, funcArgs: string | null) => void;
  setColumnAlias: (nodeId: string, column: string, alias: string | null) => void;
  addFilter: (filter: FilterCondition) => void;
  updateFilter: (index: number, patch: Partial<FilterCondition>) => void;
  removeFilter: (index: number) => void;
  addOrderBy: (item: OrderByItem) => void;
  updateOrderBy: (index: number, patch: Partial<OrderByItem>) => void;
  removeOrderBy: (index: number) => void;
  addGroupBy: (item: GroupByItem) => void;
  updateGroupBy: (index: number, patch: Partial<GroupByItem>) => void;
  removeGroupBy: (index: number) => void;
  setDistinct: (distinct: boolean) => void;
  setTop: (top: number | null) => void;
  setSql: (sql: string, warnings?: string[]) => void;
  setDraftSql: (sql: string) => void;
  stageExternalSqlDraft: (sql: string) => void;
  setConsistencyMode: (mode: ReadConsistency) => void;
  setApplying: (applying: boolean) => void;
  setValidating: (validating: boolean) => void;
  setValidation: (validation: QueryDocumentValidateResponse | null) => void;
  setDocumentDiagnostics: (diagnostics: QueryDocumentDiagnostic[]) => void;
  clearPendingDocumentEdit: () => void;
  setActiveSavedQuery: (query: Pick<SavedQuery, "id" | "name" | "revision"> | null) => void;
  setGenerating: (generating: boolean) => void;
  setResults: (results: RunQueryResponse | null) => void;
  setResultsStale: (stale: boolean) => void;
  setRunning: (running: boolean) => void;
  setRunError: (error: string | null) => void;
  loadCanvas: (
    canvas: CanvasState,
    tableMeta?: Record<string, TableInfo>,
    positions?: Record<string, NodePosition>
  ) => void;
  loadQueryDocument: (
    source: string,
    response: QueryDocumentResponse,
    canvas: CanvasState,
    tableMeta: Record<string, TableInfo>,
    positions: Record<string, NodePosition>
  ) => void;
  clearCanvas: () => void;
  toCanvasState: () => CanvasState;
}

let nodeCounter = 0;
let joinCounter = 0;

function syncCounters(canvas: CanvasState) {
  for (const node of canvas.nodes) {
    const match = node.id.match(/^n(\d+)/);
    if (match) nodeCounter = Math.max(nodeCounter, Number(match[1]));
  }
  for (const join of canvas.joins) {
    const match = join.id.match(/^j(\d+)/);
    if (match) joinCounter = Math.max(joinCounter, Number(match[1]));
  }
}

function normalizeCanvas(canvas: CanvasState): CanvasState {
  return {
    ...canvas,
    joins: canvas.joins.map((join) => ({
      ...join,
      predicates: join.predicates?.length
        ? join.predicates
        : [{ source_column: join.source_column, target_column: join.target_column, operator: "=" as const }],
    })),
  };
}

export const useCanvasStore = create<CanvasStoreState>((set, get) => ({
  nodes: [],
  positions: {},
  joins: [],
  pendingJoin: null,
  columns: [],
  filters: [],
  groupBy: [],
  orderBy: [],
  distinct: false,
  top: null,
  tableMeta: {},
  sql: "",
  draftSql: "",
  sqlDirty: false,
  warnings: [],
  document: null,
  documentDiagnostics: [],
  consistencyMode: "client_nolock",
  applying: false,
  validating: false,
  validation: null,
  pendingDocumentEdit: null,
  activeSavedQuery: null,
  generating: false,
  results: null,
  resultsStale: false,
  running: false,
  runError: null,

  addTableNode: (table, position) => {
    if (get().document) {
      set({ runError: "Apply table/source changes in SQL mode for imported queries." });
      return "";
    }
    const id = `n${++nodeCounter}_${table.name}`;
    set((s) => ({
      nodes: [
        ...s.nodes,
        { id, type: "table", schema: table.schema, table: table.name, alias: null },
      ],
      positions: { ...s.positions, [id]: position },
      tableMeta: { ...s.tableMeta, [id]: table },
    }));
    return id;
  },

  addTableNodes: (tables) => {
    const state = get();
    if (state.document) {
      set({ runError: "Apply table/source changes in SQL mode for imported queries." });
      return { added: [], skipped: tables.map((table) => `${table.schema}.${table.name}`) };
    }
    const existing = new Set(
      state.nodes
        .filter((node) => node.type === "table")
        .map((node) => `${node.schema}.${node.table}`.toLocaleLowerCase())
    );
    const unique: TableInfo[] = [];
    const skipped: string[] = [];
    for (const table of tables) {
      const key = `${table.schema}.${table.name}`.toLocaleLowerCase();
      if (existing.has(key)) {
        skipped.push(`${table.schema}.${table.name}`);
        continue;
      }
      existing.add(key);
      unique.push(table);
    }
    if (unique.length === 0) return { added: [], skipped };

    const currentPositions = Object.values(state.positions);
    const startX = currentPositions.length > 0
      ? Math.max(...currentPositions.map((position) => position.x)) + 360
      : 80;
    const startY = currentPositions.length > 0
      ? Math.min(...currentPositions.map((position) => position.y))
      : 80;
    const columns = Math.max(1, Math.min(3, Math.ceil(Math.sqrt(unique.length))));
    const added: string[] = [];
    const newNodes: CanvasNode[] = [];
    const positions = { ...state.positions };
    const tableMeta = { ...state.tableMeta };
    unique.forEach((table, index) => {
      const id = `n${++nodeCounter}_${table.name}`;
      added.push(id);
      newNodes.push({ id, type: "table", schema: table.schema, table: table.name, alias: null });
      positions[id] = {
        x: startX + (index % columns) * 360,
        y: startY + Math.floor(index / columns) * 480,
      };
      tableMeta[id] = table;
    });
    set({
      nodes: [...state.nodes, ...newNodes],
      positions,
      tableMeta,
      runError: skipped.length > 0
        ? `${skipped.length} table${skipped.length === 1 ? " was" : "s were"} already on the canvas and skipped.`
        : null,
    });
    return { added, skipped };
  },

  removeNode: (nodeId) =>
    set((s) => {
      if (s.document) {
        return { runError: "Removing imported sources is source-locked. Edit the SQL and Apply again." };
      }
      const positions = { ...s.positions };
      delete positions[nodeId];
      const tableMeta = { ...s.tableMeta };
      delete tableMeta[nodeId];
      return {
        nodes: s.nodes.filter((n) => n.id !== nodeId),
        positions,
        tableMeta,
        joins: s.joins.filter(
          (j) => j.source_node !== nodeId && j.target_node !== nodeId
        ),
        columns: s.columns.filter((c) => c.node_id !== nodeId),
        filters: s.filters.filter((f) => f.node_id !== nodeId),
        groupBy: s.groupBy.filter((g) => g.node_id !== nodeId),
        orderBy: s.orderBy.filter((o) => o.node_id !== nodeId),
        pendingJoin: s.pendingJoin?.nodeId === nodeId ? null : s.pendingJoin,
      };
    }),

  moveNode: (nodeId, position) =>
    set((s) => ({ positions: { ...s.positions, [nodeId]: position } })),

  addJoin: (join) =>
    set((s) => {
      if (s.document) {
        return { runError: "Join edits for imported SQL must be made in SQL mode." };
      }
      const duplicate = s.joins.some(
        (j) =>
          (j.source_node === join.source_node &&
            j.target_node === join.target_node &&
            j.source_column === join.source_column &&
            j.target_column === join.target_column) ||
          (j.source_node === join.target_node &&
            j.target_node === join.source_node &&
            j.source_column === join.target_column &&
            j.target_column === join.source_column)
      );
      if (duplicate) return { pendingJoin: null };
      return {
        joins: [...s.joins, {
          ...join,
          predicates: join.predicates?.length
            ? join.predicates
            : [{ source_column: join.source_column, target_column: join.target_column, operator: "=" }],
          id: `j${++joinCounter}`,
        }],
        pendingJoin: null,
      };
    }),

  updateJoin: (id, patch) =>
    set((s) => s.document
      ? { runError: "Join edits for imported SQL must be made in SQL mode." }
      : { joins: s.joins.map((j) => (j.id === id ? { ...j, ...patch } : j)) }),

  removeJoin: (id) =>
    set((s) => s.document
      ? { runError: "Join edits for imported SQL must be made in SQL mode." }
      : { joins: s.joins.filter((j) => j.id !== id) }),

  setPendingJoin: (pendingJoin) => set({ pendingJoin }),

  toggleColumn: (nodeId, column) =>
    set((s) => {
      const exists = s.columns.some(
        (c) => c.node_id === nodeId && c.column === column
      );
      if (s.document) {
        if (exists) {
          const selected = s.columns.find(
            (item) => item.node_id === nodeId && item.column === column
          );
          if (selected?.source_locked || !selected?.projection_id) {
            return {
              runError: "This expression is source-locked. Remove it in SQL mode and Apply again.",
            };
          }
          return {
            pendingDocumentEdit: {
              id: crypto.randomUUID(),
              type: "remove_projection",
              nodeId,
              column,
              projectionId: selected.projection_id,
            },
            runError: null,
          };
        }
        return {
          pendingDocumentEdit: {
            id: crypto.randomUUID(),
            type: "add_projection",
            nodeId,
            column,
          },
          runError: null,
        };
      }
      return {
        columns: exists
          ? s.columns.filter((c) => !(c.node_id === nodeId && c.column === column))
          : [
              ...s.columns,
              { node_id: nodeId, column, alias: null, aggregate: null, func: null, func_args: null },
            ],
      };
    }),

  selectAllColumns: (nodeId, requestedColumns) =>
    set((s) => {
      const unique = Array.from(new Set(requestedColumns.filter(Boolean)));
      const selected = new Set(
        s.columns
          .filter((item) => item.node_id === nodeId)
          .map((item) => item.column.toLocaleLowerCase())
      );
      const missing = unique.filter((column) => !selected.has(column.toLocaleLowerCase()));
      if (missing.length === 0) return {};
      if (s.pendingDocumentEdit) {
        return { runError: "Wait for the current SQL edit to finish before selecting more columns." };
      }
      if (s.document) {
        const documentNode = s.document.nodes.find((item) => item.id === nodeId);
        const qualifier = (documentNode?.alias || documentNode?.table || "").toLocaleLowerCase();
        const coveredByWildcard = s.document.projections.some((projection) => {
          if (!projection.is_wildcard) return false;
          const expression = projection.expression.replace(/[\[\]\s]/g, "").toLocaleLowerCase();
          return expression === "*" || expression === `${qualifier}.*`;
        });
        if (coveredByWildcard) return {};
        return {
          pendingDocumentEdit: {
            id: crypto.randomUUID(),
            type: "add_projections",
            nodeId,
            columns: missing,
          },
          runError: null,
        };
      }
      return {
        columns: [
          ...s.columns,
          ...missing.map((column) => ({
            node_id: nodeId,
            column,
            alias: null,
            aggregate: null,
            func: null,
            func_args: null,
          })),
        ],
        runError: null,
      };
    }),

  deselectAllColumns: (nodeId, requestedColumns) =>
    set((s) => {
      const requested = new Set(requestedColumns.map((column) => column.toLocaleLowerCase()));
      const removable = s.columns.filter(
        (item) =>
          item.node_id === nodeId &&
          requested.has(item.column.toLocaleLowerCase()) &&
          !item.source_locked
      );
      if (s.pendingDocumentEdit) {
        return { runError: "Wait for the current SQL edit to finish before deselecting columns." };
      }
      if (s.document) {
        const projectionIds = new Set(removable
          .map((item) => item.projection_id)
          .filter((id): id is string => Boolean(id)));
        const documentNode = s.document.nodes.find((item) => item.id === nodeId);
        const qualifier = (documentNode?.alias || documentNode?.table || "").toLocaleLowerCase();
        for (const projection of s.document.projections) {
          if (!projection.is_wildcard) continue;
          const expression = projection.expression.replace(/[\[\]\s]/g, "").toLocaleLowerCase();
          if (expression === "*" || expression === `${qualifier}.*`) projectionIds.add(projection.id);
        }
        if (projectionIds.size === 0) return {};
        if (Array.from(projectionIds).filter((id) => removable.some((item) => item.projection_id === id)).length !== removable.length) {
          return { runError: "One or more expressions are source-locked. Edit them in SQL mode." };
        }
        return {
          pendingDocumentEdit: {
            id: crypto.randomUUID(),
            type: "remove_projections",
            nodeId,
            projectionIds: Array.from(projectionIds),
          },
          runError: null,
        };
      }
      if (removable.length === 0) return {};
      return {
        columns: s.columns.filter(
          (item) =>
            item.node_id !== nodeId ||
            !requested.has(item.column.toLocaleLowerCase()) ||
            item.source_locked
        ),
        runError: null,
      };
    }),

  setColumnAggregate: (nodeId, column, aggregate) =>
    set((s) => s.document
      ? { runError: "Expression edits for imported SQL must be made in SQL mode." }
      : { columns: s.columns.map((c) =>
          c.node_id === nodeId && c.column === column ? { ...c, aggregate } : c
        ) }),

  setColumnFunc: (nodeId, column, func, funcArgs = null) =>
    set((s) => s.document
      ? { runError: "Expression edits for imported SQL must be made in SQL mode." }
      : { columns: s.columns.map((c) =>
          c.node_id === nodeId && c.column === column
            ? { ...c, func, func_args: funcArgs }
            : c
        ) }),

  setColumnFuncArgs: (nodeId, column, funcArgs) =>
    set((s) => s.document
      ? { runError: "Expression edits for imported SQL must be made in SQL mode." }
      : { columns: s.columns.map((c) =>
          c.node_id === nodeId && c.column === column
            ? { ...c, func_args: funcArgs }
            : c
        ) }),

  setColumnAlias: (nodeId, column, alias) =>
    set((s) => s.document
      ? { runError: "Alias edits for imported SQL must be made in SQL mode." }
      : { columns: s.columns.map((c) =>
          c.node_id === nodeId && c.column === column ? { ...c, alias } : c
        ) }),

  addFilter: (filter) => set((s) => s.document
    ? { runError: "Filter edits for imported SQL must be made in SQL mode." }
    : { filters: [...s.filters, filter] }),

  updateFilter: (index, patch) =>
    set((s) => s.document
      ? { runError: "Filter edits for imported SQL must be made in SQL mode." }
      : { filters: s.filters.map((f, i) => (i === index ? { ...f, ...patch } : f)) }),

  removeFilter: (index) =>
    set((s) => s.document
      ? { runError: "Filter edits for imported SQL must be made in SQL mode." }
      : { filters: s.filters.filter((_, i) => i !== index) }),

  addOrderBy: (item) => set((s) => s.document
    ? { runError: "Sort edits for imported SQL must be made in SQL mode." }
    : { orderBy: [...s.orderBy, item] }),
  updateOrderBy: (index, patch) =>
    set((s) => s.document
      ? { runError: "Sort edits for imported SQL must be made in SQL mode." }
      : { orderBy: s.orderBy.map((o, i) => (i === index ? { ...o, ...patch } : o)) }),
  removeOrderBy: (index) =>
    set((s) => s.document
      ? { runError: "Sort edits for imported SQL must be made in SQL mode." }
      : { orderBy: s.orderBy.filter((_, i) => i !== index) }),

  addGroupBy: (item) => set((s) => s.document
    ? { runError: "Grouping edits for imported SQL must be made in SQL mode." }
    : { groupBy: [...s.groupBy, item] }),
  updateGroupBy: (index, patch) =>
    set((s) => s.document
      ? { runError: "Grouping edits for imported SQL must be made in SQL mode." }
      : { groupBy: s.groupBy.map((g, i) => (i === index ? { ...g, ...patch } : g)) }),
  removeGroupBy: (index) =>
    set((s) => s.document
      ? { runError: "Grouping edits for imported SQL must be made in SQL mode." }
      : { groupBy: s.groupBy.filter((_, i) => i !== index) }),

  setDistinct: (distinct) => set((s) => s.document
    ? { runError: "DISTINCT edits for imported SQL must be made in SQL mode." }
    : { distinct }),
  setTop: (top) => set((s) => s.document
    ? { runError: "TOP edits for imported SQL must be made in SQL mode." }
    : { top }),
  setSql: (sql, warnings = []) => set((s) => ({
    sql,
    warnings,
    draftSql: s.sqlDirty ? s.draftSql : sql,
  })),
  setDraftSql: (draftSql) => set((s) => ({
    draftSql,
    sqlDirty: draftSql !== s.sql,
    validation: null,
  })),
  stageExternalSqlDraft: (draftSql) => set({
    draftSql,
    sqlDirty: true,
    validation: null,
    documentDiagnostics: [],
    resultsStale: true,
    runError: null,
  }),
  setConsistencyMode: (consistencyMode) => set({
    consistencyMode,
    validation: null,
  }),
  setApplying: (applying) => set({ applying }),
  setValidating: (validating) => set({ validating }),
  setValidation: (validation) => set({ validation }),
  setDocumentDiagnostics: (documentDiagnostics) => set({ documentDiagnostics }),
  clearPendingDocumentEdit: () => set({ pendingDocumentEdit: null }),
  setActiveSavedQuery: (activeSavedQuery) => set({ activeSavedQuery }),
  setGenerating: (generating) => set({ generating }),
  setResults: (results) => set({ results, resultsStale: false }),
  setResultsStale: (resultsStale) => set({ resultsStale }),
  setRunning: (running) => set({ running }),
  setRunError: (runError) => set({ runError }),

  loadCanvas: (canvas, tableMeta = {}, positions = {}) => {
    const normalizedCanvas = normalizeCanvas(canvas);
    syncCounters(normalizedCanvas);
    const fallbackPositions = Object.fromEntries(
      normalizedCanvas.nodes.map((node, index) => [
        node.id,
        positions[node.id] ?? {
          x: 80 + (index % 3) * 320,
          y: 80 + Math.floor(index / 3) * 260,
        },
      ])
    );
    set({
      nodes: normalizedCanvas.nodes,
      joins: normalizedCanvas.joins,
      columns: normalizedCanvas.columns,
      filters: normalizedCanvas.filters,
      groupBy: normalizedCanvas.group_by,
      orderBy: normalizedCanvas.order_by,
      distinct: normalizedCanvas.distinct,
      top: normalizedCanvas.top ?? null,
      positions: fallbackPositions,
      tableMeta,
      pendingJoin: null,
      results: null,
      resultsStale: false,
      runError: null,
      document: null,
      documentDiagnostics: [],
      validation: null,
      pendingDocumentEdit: null,
      activeSavedQuery: null,
    });
  },

  loadQueryDocument: (source, response, canvas, tableMeta, positions) => {
    if (!response.document) return;
    syncCounters(canvas);
    set({
      nodes: canvas.nodes,
      joins: canvas.joins,
      columns: canvas.columns,
      filters: canvas.filters,
      groupBy: canvas.group_by,
      orderBy: canvas.order_by,
      distinct: canvas.distinct,
      top: canvas.top ?? null,
      positions,
      tableMeta,
      pendingJoin: null,
      sql: source,
      draftSql: source,
      sqlDirty: false,
      warnings: [],
      document: response.document,
      documentDiagnostics: response.diagnostics,
      validation: null,
      results: null,
      resultsStale: false,
      runError: null,
      pendingDocumentEdit: null,
      generating: false,
    });
  },

  clearCanvas: () =>
    set({
      nodes: [],
      positions: {},
      joins: [],
      pendingJoin: null,
      columns: [],
      filters: [],
      groupBy: [],
      orderBy: [],
      distinct: false,
      top: null,
      tableMeta: {},
      sql: "",
      draftSql: "",
      sqlDirty: false,
      warnings: [],
      document: null,
      documentDiagnostics: [],
      applying: false,
      validating: false,
      generating: false,
      running: false,
      validation: null,
      pendingDocumentEdit: null,
      activeSavedQuery: null,
      results: null,
      resultsStale: false,
      runError: null,
    }),

  toCanvasState: () => {
    const s = get();
    return {
      nodes: s.nodes,
      joins: s.joins,
      columns: s.columns,
      filters: s.filters,
      group_by: s.groupBy,
      order_by: s.orderBy,
      distinct: s.distinct,
      top: s.top,
    };
  },
}));

export function serializeCanvasWorkspace(): {
  state: WorkspaceCanvasSnapshot;
  positions: Record<string, NodePosition>;
} {
  const state = useCanvasStore.getState();
  return {
    state: {
      canvas: state.toCanvasState(),
      table_meta: state.tableMeta,
      document: state.document,
      was_unapplied: state.sqlDirty,
    },
    positions: state.positions,
  };
}

function isCanvasState(value: unknown): value is CanvasState {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Record<string, unknown>;
  return (
    Array.isArray(candidate.nodes)
    && Array.isArray(candidate.joins)
    && Array.isArray(candidate.columns)
    && Array.isArray(candidate.filters)
    && Array.isArray(candidate.group_by)
    && Array.isArray(candidate.order_by)
    && typeof candidate.distinct === "boolean"
  );
}

export function hydrateCanvasWorkspace(
  source: string,
  consistencyMode: ReadConsistency,
  rawState: Record<string, unknown>,
  rawPositions: Record<string, unknown>,
  options: { requireApply?: boolean } = {}
): void {
  const snapshot = rawState as Partial<WorkspaceCanvasSnapshot>;
  const canvas = isCanvasState(snapshot.canvas)
    ? snapshot.canvas
    : {
        nodes: [],
        joins: [],
        columns: [],
        filters: [],
        group_by: [],
        order_by: [],
        distinct: false,
        top: null,
      };
  const positions = Object.fromEntries(
    Object.entries(rawPositions).filter(
      (entry): entry is [string, NodePosition] => {
        const value = entry[1] as Partial<NodePosition> | null;
        return Boolean(
          value
          && typeof value.x === "number"
          && Number.isFinite(value.x)
          && typeof value.y === "number"
          && Number.isFinite(value.y)
        );
      }
    )
  );
  const tableMeta = (
    snapshot.table_meta && typeof snapshot.table_meta === "object"
      ? snapshot.table_meta
      : {}
  ) as Record<string, TableInfo>;
  useCanvasStore.getState().loadCanvas(canvas, tableMeta, positions);
  const requireApply = options.requireApply !== false && Boolean(source);
  useCanvasStore.setState({
    sql: requireApply ? "" : source,
    draftSql: source,
    sqlDirty: requireApply,
    consistencyMode,
    document: null,
    documentDiagnostics: [],
    validation: null,
    results: null,
    resultsStale: false,
    runError: requireApply
      ? "Recovered SQL is staged as an unapplied draft. Apply and validate it before Run."
      : null,
  });
}
