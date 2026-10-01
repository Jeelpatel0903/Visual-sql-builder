import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useSpBuilderStore } from "@/stores/sp-builder-store";
import SpBuilderTab from "./sp-builder-tab";

vi.mock("./block-palette", () => ({ default: () => null }));
vi.mock("./sp-canvas", () => ({ default: () => null }));
vi.mock("./block-config-panel", () => ({ default: () => null }));
vi.mock("./sql-preview-panel", () => ({ default: () => null }));

beforeEach(() => {
  vi.restoreAllMocks();
  useConnectionStore.setState({ sessionId: "one", database: "Sales" });
  useSchemaStore.setState({ schema: { database: "Sales", tables: [], foreign_keys: [], procedures: [
    { schema: "dbo", name: "usp_GetRows", created: null, modified: null },
  ] } });
});
afterEach(cleanup);

it("does not import a source response from the previous database", async () => {
  let resolve!: (value: Awaited<ReturnType<typeof api.getSpSource>>) => void;
  const source = vi.spyOn(api, "getSpSource").mockReturnValue(new Promise((r) => { resolve = r; }));
  const parse = vi.spyOn(api, "parseSp");
  render(<SpBuilderTab />);
  const original = useSpBuilderStore.getState().procedure;
  fireEvent.click(screen.getByRole("button", { name: /Import SP/ }));
  expect(source).toHaveBeenCalledTimes(1);
  act(() => useConnectionStore.setState({ database: "Other" }));
  expect(source.mock.calls[0][2]?.aborted).toBe(true);
  await act(async () => { resolve({ schema: "dbo", name: "usp_GetRows", definition: "SELECT 1" }); });
  expect(parse).not.toHaveBeenCalled();
  expect(useSpBuilderStore.getState().procedure).toBe(original);
});
