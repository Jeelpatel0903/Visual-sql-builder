import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SpFlowResponse, SpSourceResponse } from "@/lib/types";
import { api } from "@/lib/api";
import { useConnectionStore } from "@/stores/connection-store";
import { useSpStore } from "@/stores/sp-store";
import SpTab from "./sp-tab";

vi.mock("@uiw/react-codemirror", () => ({
  default: () => <div data-testid="source-editor" />,
}));

vi.mock("@/components/sp/sp-sidebar", () => ({
  default: () => <div data-testid="sp-sidebar" />,
}));

vi.mock("@/components/sp/sp-diagram", () => ({
  default: ({
    flow,
    objectName,
  }: {
    flow: SpFlowResponse;
    objectName: string;
  }) => <div data-testid="sp-diagram">{objectName}:{flow.name}</div>,
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((resolvePromise) => {
    resolve = resolvePromise;
  });
  return { promise, resolve };
}

function flow(name: string): SpFlowResponse {
  return {
    name,
    params: [],
    nodes: [{
      id: `${name}-start`,
      type: "start",
      label: name,
      detail: "",
      tables: [],
    }],
    edges: [],
  };
}

describe("SP Diagram request ownership", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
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

  it("keeps the real Run panel safe while another procedure is loading", async () => {
    const secondSource = deferred<SpSourceResponse>();
    vi.spyOn(api, "getSpSource").mockImplementation((_session, name) =>
      name === "dbo.usp_GetSecond" ? secondSource.promise
        : Promise.resolve({ schema: "dbo", name, definition: "SELECT 1;" })
    );
    vi.spyOn(api, "parseSp").mockImplementation(({ name }) => Promise.resolve(flow(name!)));
    render(<SpTab />);
    await screen.findByTestId("sp-diagram");
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(screen.getByRole("button", { name: "Run Procedure" })).toBeEnabled();
    act(() => useSpStore.getState().setSelectedSp("dbo.usp_GetSecond"));
    expect(screen.queryByText("SP Diagram could not render this object")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run Procedure" })).not.toBeInTheDocument();
    await act(async () => {
      secondSource.resolve({ schema: "dbo", name: "dbo.usp_GetSecond", definition: "SELECT 2;" });
    });
    expect(await screen.findByRole("button", { name: "Run Procedure" })).toBeEnabled();
  });

  it("ignores the first source response after another SP is selected", async () => {
    const firstSource = deferred<SpSourceResponse>();
    vi.spyOn(api, "getSpSource").mockImplementation((_session, name) => {
      if (name === "dbo.usp_GetFirst") return firstSource.promise;
      return Promise.resolve({ schema: "dbo", name, definition: "SELECT 2;" });
    });
    const parse = vi.spyOn(api, "parseSp").mockImplementation(({ name }) =>
      Promise.resolve(flow(name ?? "unknown"))
    );
    render(<SpTab />);
    await waitFor(() =>
      expect(api.getSpSource).toHaveBeenCalledWith(
        "session-one",
        "dbo.usp_GetFirst",
        expect.any(AbortSignal)
      )
    );

    act(() => {
      useSpStore.getState().setSelectedSp("dbo.usp_GetSecond", "procedure");
    });
    expect(
      await screen.findByText("dbo.usp_GetSecond:dbo.usp_GetSecond")
    ).toBeInTheDocument();

    await act(async () => {
      firstSource.resolve({
        schema: "dbo",
        name: "dbo.usp_GetFirst",
        definition: "SELECT 1;",
      });
      await firstSource.promise;
    });

    expect(screen.getByTestId("sp-diagram")).toHaveTextContent(
      "dbo.usp_GetSecond:dbo.usp_GetSecond"
    );
    expect(parse).toHaveBeenCalledTimes(1);
    expect(parse).toHaveBeenCalledWith(
      { name: "dbo.usp_GetSecond", source: "SELECT 2;" },
      expect.any(AbortSignal)
    );
  });

  it("ignores a stale parse across A-B-A switching and keeps the latest loader", async () => {
    const staleParse = deferred<SpFlowResponse>();
    const latestParse = deferred<SpFlowResponse>();
    vi.spyOn(api, "getSpSource").mockImplementation((_session, name) =>
      Promise.resolve({ schema: "dbo", name, definition: "SELECT 1" })
    );
    const parse = vi.spyOn(api, "parseSp")
      .mockReturnValueOnce(staleParse.promise)
      .mockResolvedValueOnce(flow("dbo.usp_GetSecond"))
      .mockReturnValueOnce(latestParse.promise);
    render(<SpTab />);
    await waitFor(() => expect(parse).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    act(() => useSpStore.getState().setSelectedSp("dbo.usp_GetSecond"));
    await screen.findByRole("button", { name: "Run Procedure" });
    act(() => useSpStore.getState().setSelectedSp("dbo.usp_GetFirst"));
    await waitFor(() => expect(parse).toHaveBeenCalledTimes(3));
    expect(parse.mock.calls[0][1]?.aborted).toBe(true);
    await act(async () => { staleParse.resolve(flow("obsolete")); });
    expect(useSpStore.getState().flow).toBeNull();
    expect(useSpStore.getState().loading).toBe(true);
    expect(screen.getByRole("status")).toHaveTextContent("Loading procedure parameters");
    await act(async () => { latestParse.resolve(flow("dbo.usp_GetFirst")); });
    expect(await screen.findByRole("button", { name: "Run Procedure" })).toBeEnabled();
  });

  it("keeps execution unavailable after metadata failure and supports explicit retry", async () => {
    vi.spyOn(api, "getSpSource").mockRejectedValueOnce(new Error("Metadata unavailable"))
      .mockResolvedValue({ schema: "dbo", name: "usp_GetFirst", definition: "SELECT 1" });
    vi.spyOn(api, "parseSp").mockResolvedValue(flow("dbo.usp_GetFirst"));
    render(<SpTab />);
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await screen.findByRole("alert");
    expect(screen.queryByRole("button", { name: "Run Procedure" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry loading procedure" }));
    expect(await screen.findByRole("button", { name: "Run Procedure" })).toBeEnabled();
  });
});
