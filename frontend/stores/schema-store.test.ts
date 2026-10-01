import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { SchemaResponse } from "@/lib/types";
import { useSchemaStore } from "./schema-store";

const schema: SchemaResponse = { database: "Sales", tables: [], foreign_keys: [], relationships: [], procedures: [] };

describe("schema store loading", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useSchemaStore.getState().setSchema(null);
    vi.spyOn(api, "catalogueContext").mockResolvedValue({
      database: "Sales",
      object_count: 0,
      column_count: 0,
      procedure_count: 0,
      large_database: false,
      catalogue_version: "",
      page_size: 100,
    });
  });

  it("deduplicates concurrent loads for the same session", async () => {
    let resolve!: (value: SchemaResponse) => void;
    const request = new Promise<SchemaResponse>((done) => { resolve = done; });
    const spy = vi.spyOn(api, "getSchema").mockReturnValue(request);

    const first = useSchemaStore.getState().loadSchema("session-1");
    const second = useSchemaStore.getState().loadSchema("session-1");
    resolve(schema);

    await expect(first).resolves.toBe(schema);
    await expect(second).resolves.toBe(schema);
    expect(spy).toHaveBeenCalledTimes(1);
    expect(useSchemaStore.getState()).toMatchObject({ schema, schemaSessionId: "session-1", loading: false });
  });

  it("ignores an aborted stale session response", async () => {
    let resolveOld!: (value: SchemaResponse) => void;
    const oldRequest = new Promise<SchemaResponse>((done) => { resolveOld = done; });
    vi.spyOn(api, "getSchema")
      .mockReturnValueOnce(oldRequest)
      .mockResolvedValueOnce({ ...schema, database: "Current" });

    const stale = useSchemaStore.getState().loadSchema("old").catch(() => undefined);
    await useSchemaStore.getState().loadSchema("current", { force: true });
    resolveOld({ ...schema, database: "Stale" });
    await stale;

    expect(useSchemaStore.getState().schema?.database).toBe("Current");
  });
});
