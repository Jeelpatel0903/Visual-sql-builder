import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cancelWorkspaceDatabaseSwitch,
  consumeWorkspaceDatabaseSwitch,
  peekWorkspaceDatabaseSwitch,
  prepareWorkspaceDatabaseSwitch,
  registerWorkspaceFlush,
} from "./workspace-switch";

describe("workspace database switching", () => {
  afterEach(() => {
    registerWorkspaceFlush(null);
    cancelWorkspaceDatabaseSwitch();
  });

  it("flushes the active workspace before exposing a switch intent", async () => {
    const flush = vi.fn().mockResolvedValue(true);
    registerWorkspaceFlush(flush);

    await expect(
      prepareWorkspaceDatabaseSwitch("rebind", "Warehouse", "workspace-1")
    ).resolves.toBe(true);

    expect(flush).toHaveBeenCalledOnce();
    expect(peekWorkspaceDatabaseSwitch("warehouse")).toMatchObject({
      mode: "rebind",
      sourceWorkspaceId: "workspace-1",
      targetDatabase: "Warehouse",
    });
  });

  it("does not retain an intent when the pre-switch save fails", async () => {
    registerWorkspaceFlush(vi.fn().mockResolvedValue(false));

    await expect(
      prepareWorkspaceDatabaseSwitch("close", "Warehouse", "workspace-1")
    ).resolves.toBe(false);

    expect(peekWorkspaceDatabaseSwitch("Warehouse")).toBeNull();
  });

  it("consumes an intent only for its target database", async () => {
    await prepareWorkspaceDatabaseSwitch("keep", "Warehouse", "workspace-1");

    expect(consumeWorkspaceDatabaseSwitch("Other")).toBeNull();
    expect(consumeWorkspaceDatabaseSwitch("Warehouse")).toMatchObject({
      mode: "keep",
    });
    expect(consumeWorkspaceDatabaseSwitch("Warehouse")).toBeNull();
  });
});
