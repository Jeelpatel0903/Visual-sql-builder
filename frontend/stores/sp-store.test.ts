import { beforeEach, describe, expect, it } from "vitest";
import { useSpStore } from "./sp-store";

describe("SP Diagram selection lifecycle", () => {
  beforeEach(() => useSpStore.getState().reset());

  it("invalidates loading and execution state when another object is selected", () => {
    const store = useSpStore.getState();
    store.setSelectedSp("dbo.usp_GetFirst", "procedure");
    store.setLoading(true);
    store.setExecLoading(true);
    store.setExecResult({
      success: true,
      message: "Old result",
      columns: ["Id"],
      rows: [[1]],
      rowcount: 1,
      messages: [],
    });

    store.setSelectedSp("dbo.usp_GetSecond", "procedure");

    expect(useSpStore.getState()).toMatchObject({
      selectedSp: "dbo.usp_GetSecond",
      source: null,
      flow: null,
      loading: false,
      error: null,
      execLoading: false,
      execResult: null,
    });
  });
});
