import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { executeCurrentCanvasQuery } from "@/lib/query-execution";
import { useCanvasStore } from "@/stores/canvas-store";

describe("query execution paging", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useCanvasStore.getState().clearCanvas();
    useCanvasStore.getState().setSql(
      "SELECT [UserAuthProvider].[Id] FROM [AuthSharp].[UserAuthProvider];"
    );
  });

  it("treats a completed zero-row query as success without requesting a missing page", async () => {
    vi.spyOn(api, "validateQueryDocument").mockResolvedValue({
      analyzer_version: "test",
      success: true,
      source_hash: "a".repeat(64),
      diagnostics: [],
      status: "verified",
      server_validated: true,
      server_major_version: 16,
      compatibility_level: 160,
      output_columns: [{
        ordinal: 0,
        name: "Id",
        data_type: "int",
        is_nullable: false,
        source_schema: "AuthSharp",
        source_table: "UserAuthProvider",
        source_column: "Id",
      }],
    });
    vi.spyOn(api, "createQueryRun").mockResolvedValue({
      id: "run-empty",
      status: "completed",
      columns: ["Id"],
      row_count: 0,
      page_count: 0,
      truncated: false,
      truncation_reason: null,
      elapsed_ms: 2.1,
      error_code: "",
      message: "Query completed.",
      created_at: "2026-07-27T12:00:00Z",
      updated_at: "2026-07-27T12:00:00Z",
      expires_at: "2026-07-27T12:05:00Z",
    });
    const pageRequest = vi.spyOn(api, "queryRunPage");

    await expect(executeCurrentCanvasQuery("session-one")).resolves.toBe(true);

    expect(pageRequest).not.toHaveBeenCalled();
    expect(useCanvasStore.getState().results).toMatchObject({
      success: true,
      columns: ["Id"],
      rows: [],
      row_count: 0,
      message: "Query completed.",
    });
  });
});
