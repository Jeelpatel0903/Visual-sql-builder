import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { useConnectionStore } from "@/stores/connection-store";
import AiAssistantTab from "./ai-assistant-tab";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("discards conversation search responses from a disconnected session", async () => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { value: vi.fn(), configurable: true });
  let resolve!: (value: Awaited<ReturnType<typeof api.aiConversations>>) => void;
  useConnectionStore.setState({ sessionId: "old", database: "Sales" });
  vi.spyOn(api, "aiProviderProfiles").mockResolvedValue([]);
  vi.spyOn(api, "aiContextPreview").mockReturnValue(new Promise(() => {}));
  const conversations = vi.spyOn(api, "aiConversations").mockReturnValue(new Promise((done) => { resolve = done; }));
  render(<AiAssistantTab />);
  act(() => useConnectionStore.setState({ sessionId: null }));
  expect(conversations.mock.calls[0][2]?.aborted).toBe(true);
  await act(async () => { resolve([{ id: "old-conversation", server: "old", database: "Sales", title: "Obsolete conversation", created_at: "", updated_at: "", message_count: 0 }]); });
  expect(screen.queryByText("Obsolete conversation")).not.toBeInTheDocument();
});
