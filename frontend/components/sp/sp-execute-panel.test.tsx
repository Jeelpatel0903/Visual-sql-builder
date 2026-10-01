import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { useConnectionStore } from "@/stores/connection-store";
import { useSpStore } from "@/stores/sp-store";
import SpExecutePanel from "./sp-execute-panel";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

describe("stored procedure execution ownership", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    useConnectionStore.setState({
      sessionId: "session-one",
      server: "sql01",
      database: "Sales",
      databases: ["Sales"],
      sessionHydrated: true,
      needsResume: false,
    });
    useSpStore.getState().reset();
    useSpStore.getState().setSelectedSp("dbo.usp_GetFirst", "procedure");
  });

  afterEach(() => cleanup());

  it("preserves values across equivalent metadata and resets changed defaults", () => {
    const params = [{ name: "@Id", data_type: "int", default: "1", is_output: false }];
    const view = render(<SpExecutePanel params={params} spName="dbo.usp_GetFirst" />);
    fireEvent.change(screen.getByLabelText("Value for @Id"), { target: { value: "42" } });
    view.rerender(<SpExecutePanel params={params.map((p) => ({ ...p }))} spName="dbo.usp_GetFirst" />);
    expect(screen.getByLabelText("Value for @Id")).toHaveValue(42);
    view.rerender(<SpExecutePanel params={[{ ...params[0], default: "3" }]} spName="dbo.usp_GetFirst" />);
    expect(screen.getByLabelText("Value for @Id")).toHaveValue(3);
    view.rerender(<SpExecutePanel params={[{ ...params[0], is_output: true }]} spName="dbo.usp_GetFirst" />);
    expect(screen.queryByLabelText("Value for @Id")).not.toBeInTheDocument();
  });

  it("aborts waiting and prevents the old completion from clearing a newer run", async () => {
    const first = deferred<Awaited<ReturnType<typeof api.executeSp>>>();
    const second = deferred<Awaited<ReturnType<typeof api.executeSp>>>();
    const run = vi.spyOn(api, "executeSp").mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    render(<SpExecutePanel params={[]} spName="dbo.usp_GetFirst" />);
    const button = screen.getByRole("button", { name: "Run Procedure" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(run).toHaveBeenCalledTimes(1);
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Stop waiting" }));
    expect(run.mock.calls[0][1]?.aborted).toBe(true);
    expect(screen.getByText(/database operation may still be running/)).toBeInTheDocument();
    fireEvent.click(button);
    await act(async () => { first.reject(new Error("Old failure")); });
    expect(useSpStore.getState().execLoading).toBe(true);
    expect(screen.queryByText("Old failure")).not.toBeInTheDocument();
    await act(async () => { second.resolve({ success: true, message: "Current result", columns: [], rows: [], rowcount: 0, messages: [] }); });
    expect(screen.getByText("Current result")).toBeInTheDocument();
    expect(button).toBeEnabled();
  });

  it.each(["database", "sessionId"] as const)("cancels a run when %s changes even for the same procedure", async (field) => {
    const pending = deferred<Awaited<ReturnType<typeof api.executeSp>>>();
    const run = vi.spyOn(api, "executeSp").mockReturnValue(pending.promise);
    render(<SpExecutePanel params={[]} spName="dbo.usp_GetFirst" />);
    fireEvent.click(screen.getByRole("button", { name: "Run Procedure" }));
    act(() => useConnectionStore.setState({ [field]: "different" }));
    expect(run.mock.calls[0][1]?.aborted).toBe(true);
    await act(async () => { pending.resolve({ success: true, message: "Wrong database", columns: [], rows: [], rowcount: 0, messages: [] }); });
    expect(useSpStore.getState().execResult).toBeNull();
    expect(useSpStore.getState().execLoading).toBe(false);
  });

  it("aborts on unmount and renders bounded results with duplicate column names", async () => {
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) { return this.tagName === "TR" ? 36 : 288; });
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(600);
    const result = { success: true, message: "Done", columns: ["Id", "Id"], rows: Array.from({ length: 2000 }, (_, i) => [i, null]), rowcount: 2000, messages: [], truncated: true };
    vi.spyOn(api, "executeSp").mockResolvedValue(result);
    const view = render(<SpExecutePanel params={[]} spName="dbo.usp_GetFirst" />);
    fireEvent.click(screen.getByRole("button", { name: "Run Procedure" }));
    await screen.findByText("Done");
    expect(screen.getAllByRole("columnheader", { name: "Id" })).toHaveLength(2);
    expect(screen.getByText(/Results truncated/)).toBeInTheDocument();
    expect(screen.getAllByRole("row").length).toBeLessThan(50);
    expect(screen.getAllByText("NULL").length).toBeGreaterThan(0);
    const pending = deferred<Awaited<ReturnType<typeof api.executeSp>>>();
    const run = vi.spyOn(api, "executeSp").mockReturnValue(pending.promise);
    fireEvent.click(screen.getByRole("button", { name: "Run Procedure" }));
    const signal = run.mock.calls.at(-1)?.[1];
    view.unmount();
    expect(signal?.aborted).toBe(true);
    expect(useSpStore.getState().execLoading).toBe(false);
  });

  it("shows an API failure inside the run panel instead of throwing globally", async () => {
    vi.spyOn(api, "executeSp").mockRejectedValue(
      new Error("SQL Server closed the execution request.")
    );
    render(<SpExecutePanel params={[]} spName="dbo.usp_GetFirst" />);

    fireEvent.click(screen.getByRole("button", { name: "Run Procedure" }));

    expect(
      await screen.findByText("SQL Server closed the execution request.")
    ).toBeInTheDocument();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    await waitFor(() => expect(useSpStore.getState().execLoading).toBe(false));
  });

  it("does not apply a completed execution result to a newly selected SP", async () => {
    const firstRun = deferred<Awaited<ReturnType<typeof api.executeSp>>>();
    vi.spyOn(api, "executeSp").mockReturnValue(firstRun.promise);
    const view = render(
      <SpExecutePanel params={[]} spName="dbo.usp_GetFirst" />
    );

    fireEvent.click(screen.getByRole("button", { name: "Run Procedure" }));
    expect(useSpStore.getState().execLoading).toBe(true);

    act(() => {
      useSpStore.getState().setSelectedSp("dbo.usp_GetSecond", "procedure");
      view.rerender(
        <SpExecutePanel params={[]} spName="dbo.usp_GetSecond" />
      );
    });
    await act(async () => {
      firstRun.resolve({
        success: true,
        message: "Old procedure result",
        columns: ["Id"],
        rows: [[1]],
        rowcount: 1,
        messages: [],
      });
      await firstRun.promise;
    });

    expect(useSpStore.getState().execResult).toBeNull();
    expect(useSpStore.getState().execLoading).toBe(false);
    expect(screen.queryByText("Old procedure result")).not.toBeInTheDocument();
  });
});
