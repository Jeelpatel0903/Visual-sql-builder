import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import GlobalCommandPalette from "@/components/global-command-palette";
import { api } from "@/lib/api";
import type { FeatureDefinition, SavedQuerySummary } from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useFeatureStore } from "@/stores/feature-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useUiStore } from "@/stores/ui-store";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";

const globalNavigation: FeatureDefinition = {
  key: "global_navigation",
  label: "Global Navigation",
  tab: "builder",
  enabled: true,
  default_enabled: false,
  available: true,
};

function saved(name: string): SavedQuerySummary {
  return {
    id: "saved-1",
    name,
    database: "Sales",
    source_hash: "a".repeat(64),
    consistency_mode: "exact",
    revision: 1,
    created_at: "2026-07-30T00:00:00Z",
    updated_at: "2026-07-30T00:00:00Z",
  };
}

describe("global command palette safety", () => {
  afterEach(cleanup);

  beforeEach(() => {
    localStorage.clear();
    window.history.replaceState({}, "", "/");
    useWorkspaceIndexStore.getState().reset();
    useSchemaStore.setState({
      schema: null,
      schemaSessionId: null,
      loading: false,
      error: null,
    });
    useFeatureStore.setState({
      features: [globalNavigation],
      loaded: true,
      loading: false,
      saving: false,
      error: null,
    });
    useConnectionStore.setState({
      sessionId: "session",
      server: "sql",
      database: "Sales",
      environment: "test",
      contextGeneration: 1,
      databases: ["Sales", "Analytics"],
      sessionHydrated: true,
      needsResume: false,
    });
  });

  it("renders nothing when deployment or principal capability is disabled", () => {
    useFeatureStore.setState({
      features: [{ ...globalNavigation, enabled: false }],
    });
    render(<GlobalCommandPalette />);
    expect(
      screen.queryByRole("button", { name: "Open global command palette" })
    ).not.toBeInTheDocument();
  });

  it("defers large local catalog results until the user searches", async () => {
    vi.spyOn(api, "listSavedQueries").mockResolvedValue([]);
    useSchemaStore.setState({
      schema: {
        database: "Sales",
        tables: Array.from({ length: 5_000 }, (_, index) => ({
          schema: "sales",
          name: `Orders_${index.toString().padStart(5, "0")}`,
          type: "table" as const,
          columns: [{
            name: "OrderId",
            data_type: "bigint",
            is_nullable: false,
            is_primary_key: true,
            is_identity: true,
          }],
        })),
        foreign_keys: [],
        relationships: [],
        procedures: [],
      },
      schemaSessionId: "session",
    });

    render(<GlobalCommandPalette />);
    fireEvent.click(
      screen.getByRole("button", { name: "Open global command palette" })
    );
    expect(
      screen.queryByRole("option", { name: /sales\.Orders_04999/i })
    ).not.toBeInTheDocument();

    fireEvent.change(
      screen.getByPlaceholderText(
        "Search actions, workspaces, objects, or columns"
      ),
      { target: { value: "orders_04999" } }
    );
    expect(
      await screen.findByRole("option", { name: /sales\.Orders_04999/i })
    ).toBeInTheDocument();
  });

  it("discards federated results returned after database generation changes", async () => {
    let resolveFirst!: (value: SavedQuerySummary[]) => void;
    const first = new Promise<SavedQuerySummary[]>((resolve) => {
      resolveFirst = resolve;
    });
    vi.spyOn(api, "listSavedQueries")
      .mockReturnValueOnce(first)
      .mockResolvedValueOnce([]);

    render(<GlobalCommandPalette />);
    fireEvent.click(
      screen.getByRole("button", { name: "Open global command palette" })
    );
    fireEvent.change(
      screen.getByPlaceholderText(
        "Search actions, workspaces, objects, or columns"
      ),
      { target: { value: "revenue" } }
    );
    await waitFor(() => {
      expect(api.listSavedQueries).toHaveBeenCalledTimes(1);
    });

    act(() => {
      useConnectionStore.setState({
        database: "Analytics",
        contextGeneration: 2,
      });
    });
    await waitFor(() => {
      expect(api.listSavedQueries).toHaveBeenCalledTimes(2);
    });
    await act(async () => {
      resolveFirst([saved("Stale revenue secret")]);
      await first;
    });

    expect(screen.queryByText("Stale revenue secret")).not.toBeInTheDocument();
  });

  it("aborts the prior catalog request within the next query change", async () => {
    useFeatureStore.setState({
      features: [
        globalNavigation,
        {
          key: "schema_explorer",
          label: "Schema Explorer",
          tab: "schema-explorer",
          enabled: true,
          default_enabled: false,
          available: true,
        },
      ],
    });
    const signals: AbortSignal[] = [];
    vi.spyOn(api, "explorerSearch").mockImplementation(
      (_session, _workspace, _query, signal) => {
        if (signal) signals.push(signal);
        return new Promise(() => {});
      }
    );

    render(<GlobalCommandPalette />);
    fireEvent.click(
      screen.getByRole("button", { name: "Open global command palette" })
    );
    const search = screen.getByPlaceholderText(
      "Search actions, workspaces, objects, or columns"
    );
    fireEvent.change(search, { target: { value: "ord" } });
    await waitFor(() => expect(signals).toHaveLength(1));
    expect(signals[0].aborted).toBe(false);

    fireEvent.change(search, { target: { value: "orders" } });
    expect(signals[0].aborted).toBe(true);
    await waitFor(() => expect(signals).toHaveLength(2));
  });

  it("requires an explicit choice when cursor resolution is ambiguous", async () => {
    useFeatureStore.setState({
      features: [
        globalNavigation,
        {
          key: "schema_explorer",
          label: "Schema Explorer",
          tab: "schema-explorer",
          enabled: true,
          default_enabled: false,
          available: true,
        },
      ],
    });
    useUiStore.setState({ tab: "connection" });
    vi.spyOn(api, "parseQueryDocument").mockResolvedValue({
      success: true,
      source_hash: "b".repeat(64),
      analyzer_version: "test",
      diagnostics: [],
      document: {
        source_hash: "b".repeat(64),
        statement_type: "SELECT",
        read_only: true,
        lossless: true,
        supports_visual_projection_edits: false,
        nodes: [{
          id: "node",
          kind: "table",
          database: "Sales",
          schema: "dbo",
          table: "Orders",
          alias: "o",
          span: {
            start_line: 1,
            start_column: 15,
            end_line: 1,
            end_column: 25,
            start_offset: 14,
            length: 10,
          },
        }],
        projections: [],
        joins: [],
        clauses: [],
        parameters: [],
        performance_signals: [],
      },
    } as never);
    vi.spyOn(api, "explorerSearch").mockResolvedValue({
      items: [
        {
          id: "object-one",
          qualified_name: "dbo.Orders",
          kind: "table",
          database: "Sales",
          highlights: ["exact"],
        },
        {
          id: "object-two",
          qualified_name: "archive.Orders",
          kind: "table",
          database: "Sales",
          highlights: ["name"],
        },
      ],
      total: 2,
      partial: false,
      warnings: [],
      cache: {
        snapshot_id: "snapshot",
        fresh: true,
        stale: false,
      },
      permissions: { metadata_read: true },
    } as never);

    render(<GlobalCommandPalette />);
    act(() => {
      window.dispatchEvent(new CustomEvent("vsb:editor-context", {
        detail: {
          cursor: 18,
          sql: "SELECT * FROM dbo.Orders",
          dirty: false,
          consistencyMode: "exact",
        },
      }));
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Open global command palette" })
    );
    fireEvent.click(
      screen.getByRole("option", { name: /Go to definition at cursor/i })
    );

    expect(
      await screen.findByText(/2 candidates resolved; choose explicitly/i)
    ).toBeInTheDocument();
    expect(useUiStore.getState().tab).toBe("connection");
    expect(new URL(window.location.href).searchParams.has("object")).toBe(false);

    fireEvent.click(
      screen.getByRole("option", { name: /dbo\.Orders/i })
    );
    expect(new URL(window.location.href).searchParams.get("object")).toBe(
      "object-one"
    );
  });

  it("names the modal, traps keyboard focus, and restores the opener", async () => {
    render(<GlobalCommandPalette />);
    const opener = screen.getByRole("button", {
      name: "Open global command palette",
    });
    opener.focus();
    fireEvent.click(opener);

    expect(
      screen.getByRole("dialog", { name: "Global navigation" })
    ).toBeInTheDocument();
    const search = screen.getByPlaceholderText(
      "Search actions, workspaces, objects, or columns"
    );
    await waitFor(() => expect(search).toHaveFocus());

    const options = screen.getAllByRole("option").filter(
      (option) => option.getAttribute("aria-disabled") !== "true"
    );
    const last = options[options.length - 1];
    last.focus();
    fireEvent.keyDown(window, { key: "Tab" });
    expect(search).toHaveFocus();
    fireEvent.keyDown(window, { key: "Tab", shiftKey: true });
    expect(last).toHaveFocus();

    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(opener).toHaveFocus());
    expect(
      screen.queryByRole("dialog", { name: "Global navigation" })
    ).not.toBeInTheDocument();
  });
});
