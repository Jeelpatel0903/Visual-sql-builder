"use client";

import { create } from "zustand";
import { api } from "@/lib/api";
import type { CatalogueContext, CatalogueTableDetails, SchemaResponse, TableInfo } from "@/lib/types";

interface SchemaState {
  schema: SchemaResponse | null;
  schemaSessionId: string | null;
  loading: boolean;
  error: string | null;
  catalogue: CatalogueContext | null;
  tableTotal: number;
  tableNextCursor: number | null;
  procedureTotal: number;
  procedureNextCursor: number | null;
  loadingMore: boolean;
  setSchema: (schema: SchemaResponse | null) => void;
  setLoading: (loading: boolean) => void;
  setError: (error: string | null) => void;
  loadSchema: (sessionId: string, options?: { force?: boolean }) => Promise<SchemaResponse>;
  loadMoreCatalogue: (sessionId: string) => Promise<void>;
  ensureTableDetails: (sessionId: string, table: TableInfo) => Promise<TableInfo>;
}

let inFlight: { sessionId: string; controller: AbortController; promise: Promise<SchemaResponse> } | null = null;
const detailRequests = new Map<string, Promise<CatalogueTableDetails>>();

function canonicalTable(table: TableInfo) {
  return `${table.schema}.${table.name}`.toLocaleLowerCase();
}

export const useSchemaStore = create<SchemaState>((set, get) => ({
  schema: null,
  schemaSessionId: null,
  loading: false,
  error: null,
  catalogue: null,
  tableTotal: 0,
  tableNextCursor: null,
  procedureTotal: 0,
  procedureNextCursor: null,
  loadingMore: false,
  setSchema: (schema) => {
    if (!schema) {
      inFlight?.controller.abort();
      inFlight = null;
    }
    set({
      schema,
      schemaSessionId: schema ? get().schemaSessionId : null,
      error: null,
      ...(!schema ? {
        catalogue: null,
        tableTotal: 0,
        tableNextCursor: null,
        procedureTotal: 0,
        procedureNextCursor: null,
      } : {}),
    });
  },
  setLoading: (loading) => set({ loading }),
  setError: (error) => set({ error }),
  loadSchema: async (sessionId, options = {}) => {
    const current = get();
    if (!options.force && current.schema && current.schemaSessionId === sessionId) return current.schema;
    if (!options.force && inFlight?.sessionId === sessionId) return inFlight.promise;
    inFlight?.controller.abort();
    const controller = new AbortController();
    set({ loading: true, error: null });
    const promise = api.catalogueContext(sessionId, controller.signal).then(async (catalogue) => {
      if (!catalogue.large_database) {
        const schema = await api.getSchema(sessionId, controller.signal);
        return { schema, catalogue, tableTotal: schema.tables.length, tableNextCursor: null, procedureTotal: schema.procedures.length, procedureNextCursor: null };
      }
      const [tables, procedures] = await Promise.all([
        api.catalogueTables(sessionId, "", 0, catalogue.page_size, controller.signal),
        api.catalogueProcedures(sessionId, "", 0, catalogue.page_size, controller.signal),
      ]);
      return {
        schema: {
          database: catalogue.database,
          tables: tables.items,
          foreign_keys: [],
          relationships: [],
          procedures: procedures.items,
        },
        catalogue,
        tableTotal: tables.total_count,
        tableNextCursor: tables.next_cursor,
        procedureTotal: procedures.total_count,
        procedureNextCursor: procedures.next_cursor,
      };
    }).then(({ schema, catalogue, tableTotal, tableNextCursor, procedureTotal, procedureNextCursor }) => {
      if (!controller.signal.aborted && inFlight?.promise === promise) {
        set({
          schema,
          schemaSessionId: sessionId,
          catalogue,
          tableTotal,
          tableNextCursor,
          procedureTotal,
          procedureNextCursor,
          error: null,
        });
      }
      return schema;
    }).catch((error: unknown) => {
      if (!controller.signal.aborted && inFlight?.promise === promise) {
        set({ error: error instanceof Error ? error.message : "Failed to load schema." });
      }
      throw error;
    }).finally(() => {
      if (inFlight?.promise === promise) {
        inFlight = null;
        set({ loading: false });
      }
    });
    inFlight = { sessionId, controller, promise };
    return promise;
  },
  loadMoreCatalogue: async (sessionId) => {
    const current = get();
    if (!current.schema || !current.catalogue?.large_database || current.loadingMore) return;
    set({ loadingMore: true, error: null });
    try {
      const [tables, procedures] = await Promise.all([
        current.tableNextCursor == null
          ? null
          : api.catalogueTables(sessionId, "", current.tableNextCursor, current.catalogue.page_size),
        current.procedureNextCursor == null
          ? null
          : api.catalogueProcedures(sessionId, "", current.procedureNextCursor, current.catalogue.page_size),
      ]);
      const latest = get().schema;
      if (!latest || get().schemaSessionId !== sessionId) return;
      const tableMap = new Map(latest.tables.map((table) => [canonicalTable(table), table]));
      for (const table of tables?.items ?? []) tableMap.set(canonicalTable(table), table);
      const procedureMap = new Map(latest.procedures.map((procedure) => [`${procedure.schema}.${procedure.name}`.toLocaleLowerCase(), procedure]));
      for (const procedure of procedures?.items ?? []) procedureMap.set(`${procedure.schema}.${procedure.name}`.toLocaleLowerCase(), procedure);
      set({
        schema: {
          ...latest,
          tables: [...tableMap.values()],
          procedures: [...procedureMap.values()],
        },
        tableNextCursor: tables ? tables.next_cursor : current.tableNextCursor,
        procedureNextCursor: procedures ? procedures.next_cursor : current.procedureNextCursor,
      });
    } catch (error) {
      set({ error: error instanceof Error ? error.message : "Could not load more catalogue objects." });
    } finally {
      set({ loadingMore: false });
    }
  },
  ensureTableDetails: async (sessionId, table) => {
    const existing = get().schema?.tables.find((item) => canonicalTable(item) === canonicalTable(table));
    if (existing?.columns.length) return existing;
    const key = `${sessionId}:${canonicalTable(table)}`;
    let request = detailRequests.get(key);
    if (!request) {
      request = api.catalogueTable(sessionId, table.schema, table.name);
      detailRequests.set(key, request);
    }
    try {
      const details = await request;
      const current = get().schema;
      if (!current || get().schemaSessionId !== sessionId) return details.table;
      const relationships = new Map((current.relationships ?? []).map((item) => [item.id, item]));
      for (const relationship of details.relationships) relationships.set(relationship.id, relationship);
      const foreignKeys = new Map(current.foreign_keys.map((item) => [
        `${item.from_schema}.${item.from_table}.${item.name}.${item.from_column}`.toLocaleLowerCase(),
        item,
      ]));
      for (const foreignKey of details.foreign_keys) {
        foreignKeys.set(`${foreignKey.from_schema}.${foreignKey.from_table}.${foreignKey.name}.${foreignKey.from_column}`.toLocaleLowerCase(), foreignKey);
      }
      set({
        schema: {
          ...current,
          tables: current.tables.map((item) => canonicalTable(item) === canonicalTable(details.table) ? details.table : item),
          relationships: [...relationships.values()],
          foreign_keys: [...foreignKeys.values()],
        },
      });
      return details.table;
    } finally {
      detailRequests.delete(key);
    }
  },
}));
