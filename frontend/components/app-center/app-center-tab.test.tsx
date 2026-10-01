import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { useConnectionStore } from "@/stores/connection-store";
import AppCenterTab from "./app-center-tab";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("cancels an old dashboard load and ignores its failure after disconnect", async () => {
  let reject!: (reason: Error) => void;
  useConnectionStore.setState({ sessionId: "old", database: "Sales" });
  const preferences = vi.spyOn(api, "observabilityPreferences").mockReturnValue(new Promise((_resolve, fail) => { reject = fail; }));
  vi.spyOn(api, "productivitySummary").mockReturnValue(new Promise(() => {}));
  vi.spyOn(api, "activity").mockResolvedValue({ items: [], next_cursor: null, from: "", to: "" });
  vi.spyOn(api, "tasks").mockResolvedValue({ items: [] });
  render(<AppCenterTab />);
  act(() => useConnectionStore.setState({ sessionId: null }));
  expect(preferences.mock.calls[0][1]?.aborted).toBe(true);
  await act(async () => { reject(new Error("Old principal dashboard failure")); });
  expect(screen.queryByText("Old principal dashboard failure")).not.toBeInTheDocument();
});
