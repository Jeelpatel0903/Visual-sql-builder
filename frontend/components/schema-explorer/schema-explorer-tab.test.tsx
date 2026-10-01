import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useSchemaExplorerStore } from "@/stores/schema-explorer-store";
import type { ExplorerContext, ExplorerGraph, ExplorerObjectDetail, ExplorerSearchResponse } from "@/lib/types";

const mocks = vi.hoisted(() => ({
  context: vi.fn(), search: vi.fn(), object: vi.fn(), graph: vi.fn(),
  layouts: vi.fn(), artifacts: vi.fn(), diagnostics: vi.fn(), history: vi.fn(), changes: vi.fn(),
  telemetry: vi.fn(), upsert: vi.fn(),
  refresh: vi.fn(), job: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error { status = 500; code?: string; correlationId?: string; },
  getExplorerWorkspaceId: () => "workspace-test",
  api: {
    explorerContext: mocks.context,
    explorerSearch: mocks.search,
    explorerObject: mocks.object,
    explorerGraph: mocks.graph,
    explorerLayouts: mocks.layouts,
    explorerArtifacts: mocks.artifacts,
    explorerDiagnostics: mocks.diagnostics,
    explorerHistory: mocks.history,
    explorerChanges: mocks.changes,
    explorerTelemetry: mocks.telemetry,
    upsertExplorerArtifact: mocks.upsert,
    explorerRefresh: mocks.refresh,
    explorerJob: mocks.job,
  },
}));

vi.mock("@/components/ui/resizable", () => ({
  ResizablePanelGroup: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  ResizablePanel: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  ResizableHandle: () => <div />,
}));

vi.mock("./schema-graph", () => ({
  SchemaGraph: React.forwardRef(function MockGraph(props: { graph?: ExplorerGraph | null }, ref: React.ForwardedRef<unknown>) {
    React.useImperativeHandle(ref, () => ({ fit: () => undefined, autoLayout: () => undefined, getLayoutState: () => ({}), applyLayoutState: () => undefined, exportGraph: async () => undefined }));
    return <div aria-label="Mock schema graph">Graph nodes: {props.graph?.nodes.length ?? 0}</div>;
  }),
}));

import SchemaExplorerTab from "./schema-explorer-tab";

const context: ExplorerContext = {
  provider: "sqlserver", server: "server", database: "Sales", databases: ["Sales"], indexed_databases: ["Sales"], schemas: ["dbo"],
  capabilities: { provider: "sqlserver", engine_version: "16", metadata_read: true, view_definition: true, performance_metadata: true, sensitivity_classification: true, profiling: false, sample_values: false, partitions: true, dependencies: true, missing_index_hints: true, usage_statistics: true, cross_database: false, unsupported: [] },
  permissions: { metadata_read: true, profiling: false, sample_values: false, performance: true, export: true, annotate: true, share: true },
  cache: { snapshot_id: "snapshot", created_at: "2026-01-01T00:00:00Z", age_seconds: 1, fresh: true, stale: false, item_count: 10 },
  warnings: [], limits: { graph_nodes: 500, graph_edges: 1500, max_depth: 5 },
};

const searchResponse: ExplorerSearchResponse = {
  items: [{ id: "column", kind: "column", name: "CustomerId", qualified_name: "Sales.dbo.Orders.CustomerId", database: "Sales", schema: "dbo", parent_id: "orders", parent_name: "Sales.dbo.Orders", data_type: "int", score: 1, highlights: ["CustomerId"], flags: ["FK"] }],
  total: 1, partial: false, warnings: [], cache: context.cache, permissions: context.permissions,
};

const detail: ExplorerObjectDetail = {
  id: "orders", native_id: 1, kind: "table", database: "Sales", schema: "dbo", name: "Orders", qualified_name: "Sales.dbo.Orders",
  columns: [], constraints: [], indexes: [], relationships: [], dependencies: [], triggers: [], warnings: [], raw_metadata: {},
  capabilities: context.capabilities, permissions: context.permissions, snapshot_id: "snapshot",
};

const graph: ExplorerGraph = {
  root_id: "orders", snapshot_id: "snapshot", depth: 1, partial: false, warnings: [], cache: context.cache, permissions: context.permissions,
  nodes: [{ id: "orders", kind: "table", database: "Sales", schema: "dbo", name: "Orders", qualified_name: "Sales.dbo.Orders", columns: [], column_count: 0, warning_count: 0, depth: 0 }], edges: [],
};

describe("Database Schema Explorer tab", () => {
  afterEach(cleanup);
  beforeEach(() => {
    window.history.replaceState({}, "", "/");
    Object.values(mocks).forEach((mockFn) => mockFn.mockReset());
    useConnectionStore.setState({ sessionId: "session", server: "server", database: "Sales" });
    useSchemaExplorerStore.getState().reset();
    useSchemaStore.getState().setSchema(null);
    mocks.context.mockResolvedValue(context);
    mocks.search.mockResolvedValue(searchResponse);
    mocks.object.mockResolvedValue(detail);
    mocks.graph.mockResolvedValue(graph);
    mocks.layouts.mockResolvedValue([]);
    mocks.artifacts.mockResolvedValue([]);
    mocks.diagnostics.mockResolvedValue({ items: [], limitations: [] });
    mocks.history.mockResolvedValue({ items: [], scope: "scope" });
    mocks.changes.mockResolvedValue({ items: [], scope: "scope" });
    mocks.telemetry.mockResolvedValue(undefined);
    mocks.upsert.mockResolvedValue({});
    const completedJob = { id: "refresh", kind: "refresh", status: "completed", progress: 100, message: "Ready", created_at: "2026-01-01", updated_at: "2026-01-01" };
    mocks.refresh.mockResolvedValue(completedJob);
    mocks.job.mockResolvedValue(completedJob);
  });

  it("initializes once, debounces search, and opens a column's parent graph", async () => {
    const user = userEvent.setup();
    render(<SchemaExplorerTab />);
    const input = await screen.findByRole("textbox", { name: "Search database metadata" });
    await waitFor(() => expect(mocks.context).toHaveBeenCalledTimes(1));
    await user.type(input, "CustomerId");
    await waitFor(() => expect(mocks.search).toHaveBeenLastCalledWith(
      "session", "workspace-test", expect.objectContaining({ q: "CustomerId" }), expect.any(AbortSignal)
    ));
    await user.click(await screen.findByRole("option", { name: /CustomerId/ }));
    await waitFor(() => expect(mocks.object).toHaveBeenCalledWith("session", "workspace-test", "column", "Sales", expect.any(AbortSignal)));
    expect(mocks.graph).toHaveBeenCalledWith("session", "workspace-test", "orders", expect.objectContaining({ depth: 0, includeDependencies: false }), expect.any(AbortSignal));
    expect(await screen.findByText("Graph nodes: 1")).toBeInTheDocument();
  });

  it("ignores pending object metadata after unmount", async () => {
    let resolve!: (value: ExplorerObjectDetail) => void;
    mocks.object.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    const view = render(<SchemaExplorerTab />);
    await userEvent.click(await screen.findByRole("option", { name: /CustomerId/ }));
    await waitFor(() => expect(mocks.object).toHaveBeenCalledTimes(1));
    view.unmount();
    expect(mocks.object.mock.calls[0][4].aborted).toBe(true);
    await act(async () => { resolve(detail); });
    expect(useSchemaExplorerStore.getState().detail).toBeNull();
  });

  it("shows an interactive quick catalogue without waiting for the first advanced snapshot", async () => {
    const quickContext = { ...context, cache: { snapshot_id: null, fresh: false, stale: false, item_count: 0 } };
    mocks.context.mockResolvedValue(quickContext);
    useSchemaStore.getState().setSchema({
      database: "Sales",
      tables: [
        { schema: "dbo", name: "Orders", type: "table", columns: [{ name: "OrderId", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true }] },
        { schema: "dbo", name: "Customers", type: "table", columns: [{ name: "CustomerId", data_type: "int", is_nullable: false, is_primary_key: true, is_identity: true }] },
      ],
      foreign_keys: [{ name: "FK_Orders_Customers", from_schema: "dbo", from_table: "Orders", from_column: "OrderId", to_schema: "dbo", to_table: "Customers", to_column: "CustomerId" }],
      procedures: [],
    });
    const user = userEvent.setup();
    render(<SchemaExplorerTab />);
    expect(await screen.findByText("Fast preview is ready")).toBeInTheDocument();
    await user.click(await screen.findByRole("option", { name: /Orders/ }));
    expect(await screen.findByText("Graph nodes: 2")).toBeInTheDocument();
    expect(screen.getByText(/basic columns and foreign keys are usable now/i)).toBeInTheDocument();
  });
});
