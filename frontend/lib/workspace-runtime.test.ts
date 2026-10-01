import { beforeEach, describe, expect, it } from "vitest";
import {
  currentWorkspacePayload,
  emptyWorkspacePayload,
} from "@/lib/workspace-runtime";
import {
  hydrateCanvasWorkspace,
  useCanvasStore,
} from "@/stores/canvas-store";
import { useParameterStore } from "@/stores/parameter-store";

describe("workspace runtime serialization", () => {
  beforeEach(() => {
    useCanvasStore.getState().clearCanvas();
    useParameterStore.getState().reset();
  });

  it("never serializes result rows, validation, or transient evidence", () => {
    useCanvasStore.setState({
      sql: "SELECT 1;",
      draftSql: "SELECT 1;",
      sqlDirty: false,
      results: {
        success: true,
        message: "",
        columns: ["Secret"],
        rows: [["never persist"]],
        row_count: 1,
        truncated: false,
        truncation_reason: null,
        elapsed_ms: 1,
      },
      runError: "transient",
    });
    const payload = currentWorkspacePayload();
    const encoded = JSON.stringify(payload);
    expect(payload.sql).toBe("SELECT 1;");
    expect(encoded).not.toContain("never persist");
    expect(encoded).not.toContain("transient");
  });

  it("persists profile identity and definitions but never profile values", () => {
    useParameterStore.getState().replaceDefinitions([{
      id: "secret",
      name: "@Secret",
      type: { sql_name: "nvarchar", length: 100 },
      nullable: false,
      required: true,
      sensitive: true,
      description: "",
      is_list: false,
      definition_revision: 1,
    }]);
    useParameterStore.getState().selectProfile(
      "profile-1",
      3,
      { secret: { state: "value", value: "never-in-workspace" } }
    );

    const payload = currentWorkspacePayload();
    const encoded = JSON.stringify(payload);
    expect(payload.active_parameter_profile_id).toBe("profile-1");
    expect(payload.parameter_definitions).toHaveLength(1);
    expect(encoded).not.toContain("never-in-workspace");
  });

  it("hydrates recovery as an unapplied non-running draft", () => {
    const payload = emptyWorkspacePayload();
    payload.sql = "SELECT * FROM dbo.Orders;";
    hydrateCanvasWorkspace(
      payload.sql,
      "exact",
      payload.canvas.state,
      payload.canvas.positions
    );
    const state = useCanvasStore.getState();
    expect(state.draftSql).toBe(payload.sql);
    expect(state.sqlDirty).toBe(true);
    expect(state.sql).toBe("");
    expect(state.validation).toBeNull();
    expect(state.results).toBeNull();
    expect(state.runError).toContain("Apply and validate");
  });
});
