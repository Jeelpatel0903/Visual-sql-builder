import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { SpViewerAnalysis } from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useSpStore } from "@/stores/sp-store";

const mocks = vi.hoisted(() => ({
  analyze: vi.fn(),
  getSource: vi.fn(),
}));

vi.mock("@/lib/api", () => {
  class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  }
  return {
    ApiError,
    api: {
      analyzeSpViewer: mocks.analyze,
      getSpSource: mocks.getSource,
      getViewSource: mocks.getSource,
    },
  };
});

vi.mock("@/components/sp/sp-sidebar", () => ({ default: () => <aside>Object list</aside> }));
vi.mock("@/components/ui/scroll-area", () => ({
  ScrollArea: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("@/components/ui/resizable", () => ({
  ResizablePanelGroup: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  ResizablePanel: React.forwardRef<HTMLDivElement, { children: React.ReactNode }>(
    function MockResizablePanel({ children }, ref) {
      return <div ref={ref}>{children}</div>;
    }
  ),
  ResizableHandle: () => <div />,
}));

import SpViewerTab from "./sp-viewer-tab";
import { ApiError } from "@/lib/api";

function analysisFixture(): SpViewerAnalysis {
  return {
    analyzer_version: "sp-viewer-v2.0+scriptdom-test",
    analyzed_at: "2026-07-15T12:00:00Z",
    elapsed_ms: 42,
    status: "partial",
    safety: "Static analysis only; the selected procedure was not executed.",
    object: {
      database: "SalesDb",
      schema: "dbo",
      name: "usp_Report",
      kind: "procedure",
      object_id: 42,
      modified_at: "2026-07-15T11:00:00Z",
      definition_hash: "9c24f6c46a025d8f4718422805bff66d2f7a80d3bc85def6d223aebb8af4a4cb",
      source_mode: "live",
      server_major_version: 16,
    },
    coverage: {
      result_sets: 1,
      output_columns: 2,
      joins: 1,
      verified_result_sets: 0,
      resolved_result_sets: 0,
      unresolved_result_sets: 1,
      verified_columns: 1,
      resolved_columns: 0,
      unresolved_columns: 1,
      verified_joins: 0,
      resolved_joins: 1,
      unresolved_joins: 0,
    },
    cache: { hit: false, key: "cache", ttl_seconds: 300 },
    diagnostics: [
      {
        code: "DYNAMIC_SQL",
        severity: "warning",
        scope: "object",
        message: "Dynamic SQL may return runtime-dependent columns.",
        remediation: "Use a literal statement or keep the result unresolved.",
      },
    ],
    result_sets: [
      {
        id: "result-1",
        ordinal: 1,
        title: "Result Set 1",
        path: "Always",
        statement: "SELECT o.Id AS OrderId, c.Name AS CustomerName FROM dbo.Orders o JOIN dbo.Customers c ON c.Id = o.CustomerId",
        evidence: "unresolved",
        diagnostics: [],
        filters: [],
        group_by: [],
        having: [],
        order_by: [],
        table_refs: [
          { id: "orders", database: "SalesDb", schema: "dbo", table: "Orders", alias: "o", kind: "table", evidence: "database_verified" },
          { id: "customers", database: "SalesDb", schema: "dbo", table: "Customers", alias: "c", kind: "table", evidence: "database_verified" },
        ],
        joins: [
          {
            id: "join-1",
            scope_id: "scope-1",
            join_type: "INNER JOIN",
            left_source: "dbo.Orders",
            right_source: "dbo.Customers",
            right_alias: "c",
            condition: "c.Id = o.CustomerId",
            evidence: "statically_resolved",
            predicate_columns: [],
          },
        ],
        output_columns: [
          {
            id: "order-id",
            ordinal: 1,
            output_name: "OrderId",
            data_type: "int",
            is_nullable: false,
            expression: "o.Id",
            kind: "direct",
            evidence: "database_verified",
            formula_summary: "Direct column from Orders",
            unresolved_tokens: [],
            source_tables: ["Orders"],
            source_columns: [
              { database: "SalesDb", schema: "dbo", table: "Orders", alias: "o", column: "Id", raw: "o.Id", evidence: "database_verified" },
            ],
          },
          {
            id: "customer-name",
            ordinal: 2,
            output_name: "CustomerName",
            expression: "c.Name",
            kind: "unknown",
            evidence: "unresolved",
            formula_summary: "Source could not be proven",
            unresolved_tokens: ["c.Name"],
            source_tables: ["Customers"],
            source_columns: [
              { database: "SalesDb", schema: "dbo", table: "Customers", alias: "c", column: "Name", raw: "c.Name", evidence: "database_verified" },
            ],
          },
        ],
      },
    ],
  };
}

describe("SP Viewer v2", () => {
  afterEach(() => cleanup());

  beforeEach(() => {
    mocks.analyze.mockReset().mockResolvedValue(analysisFixture());
    mocks.getSource.mockReset().mockResolvedValue({
      schema: "dbo",
      name: "usp_Report",
      definition: "CREATE PROCEDURE dbo.usp_Report AS SELECT 1",
    });
    useConnectionStore.setState({ sessionId: "session", server: "server", database: "SalesDb" });
    useSpStore.getState().reset();
    useSpStore.getState().setSelectedSp("dbo.usp_Report", "procedure");
  });

  it("searches all output metadata, supports keyboard focus, and distinguishes no matches", async () => {
    const user = userEvent.setup();
    render(<SpViewerTab />);

    const search = await screen.findByRole("textbox", { name: "Search output columns" });
    await waitFor(() => expect(mocks.analyze).toHaveBeenCalledTimes(1));
    expect(screen.getByText("Static analysis only; the selected procedure was not executed.")).toBeInTheDocument();

    await user.type(search, "customers.name");
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.queryByText("OrderId")).not.toBeInTheDocument();
    expect(screen.getByText("CustomerName")).toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "does-not-exist");
    expect(screen.getByText("No columns match the current search and filters.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(search).toHaveValue("");
    search.blur();
    await user.keyboard("/");
    expect(search).toHaveFocus();
  });

  it("pages wide output metadata instead of mounting every column row", async () => {
    const analysis = analysisFixture();
    const template = analysis.result_sets[0].output_columns[0];
    analysis.result_sets[0].output_columns = Array.from({ length: 250 }, (_, index) => ({
      ...template,
      id: `wide-column-${index}`,
      ordinal: index + 1,
      output_name: `Output${String(index + 1).padStart(3, "0")}`,
      expression: `source.Column${index + 1}`,
      formula_summary: `Direct column ${index + 1}`,
    }));
    mocks.analyze.mockResolvedValueOnce(analysis);

    render(<SpViewerTab />);

    await screen.findByRole("textbox", { name: "Search output columns" });
    expect(screen.getByText("Output001")).toBeInTheDocument();
    expect(screen.queryByText("Output101")).not.toBeInTheDocument();
    expect(screen.getByText("Page 1 of 3")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(screen.getByText("Output101")).toBeInTheDocument();
    expect(screen.queryByText("Output001")).not.toBeInTheDocument();
    expect(screen.getByText("Page 2 of 3")).toBeInTheDocument();
  });

  it("loads source before analysis so one session is not queried in parallel", async () => {
    let releaseSource: ((value: { schema: string; name: string; definition: string }) => void) | undefined;
    mocks.getSource.mockReturnValueOnce(new Promise((resolve) => { releaseSource = resolve; }));
    render(<SpViewerTab />);

    await waitFor(() => expect(mocks.getSource).toHaveBeenCalledTimes(1));
    expect(mocks.analyze).not.toHaveBeenCalled();
    releaseSource?.({
      schema: "dbo",
      name: "usp_Report",
      definition: "CREATE PROCEDURE dbo.usp_Report AS SELECT 1",
    });
    await waitFor(() => expect(mocks.analyze).toHaveBeenCalledTimes(1));
  });

  it("does not retry an obsolete conflict after disconnect", async () => {
    let reject!: (reason: Error) => void;
    mocks.analyze.mockReturnValueOnce(new Promise((_resolve, fail) => { reject = fail; }));
    render(<SpViewerTab />);
    await waitFor(() => expect(mocks.analyze).toHaveBeenCalledTimes(1));
    act(() => useConnectionStore.setState({ sessionId: null }));
    await act(async () => { reject(new ApiError(409, "Stale conflict")); });
    expect(mocks.getSource).toHaveBeenCalledTimes(1);
    expect(mocks.analyze).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Stale conflict")).not.toBeInTheDocument();
    expect(useSpStore.getState().source).toBeNull();
  });

  it("filters by evidence without upgrading unresolved facts", async () => {
    const user = userEvent.setup();
    render(<SpViewerTab />);

    await screen.findByRole("textbox", { name: "Search output columns" });
    await user.click(screen.getByRole("combobox", { name: "Filter evidence" }));
    await user.click(screen.getByRole("option", { name: "Unresolved" }));

    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.getByText("CustomerName")).toBeVisible();
    expect(screen.queryByText("OrderId")).not.toBeInTheDocument();
    expect(screen.getAllByText("Unresolved").length).toBeGreaterThan(0);
  });

  it("opens diagnostics by default and lets the user collapse them", async () => {
    const user = userEvent.setup();
    render(<SpViewerTab />);

    const collapse = await screen.findByRole("button", { name: "Collapse diagnostics" });
    expect(screen.getByText("What needs review?")).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Filter diagnostics" })).toBeVisible();
    await user.click(collapse);
    expect(screen.getByRole("button", { name: "Expand diagnostics" })).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Filter diagnostics" })).not.toBeInTheDocument();
  });

  it("shows a permission-specific error without stale analysis", async () => {
    mocks.analyze.mockRejectedValueOnce(
      new ApiError(403, "VIEW DEFINITION permission is required.")
    );
    render(<SpViewerTab />);

    expect(
      await screen.findByText("Metadata permission is required")
    ).toBeInTheDocument();
    expect(
      screen.getByText("VIEW DEFINITION permission is required.")
    ).toBeInTheDocument();
    expect(screen.queryByText("Output columns")).not.toBeInTheDocument();
  });

  it("refreshes once when separately loaded live source does not match the analyzed hash", async () => {
    mocks.getSource
      .mockResolvedValueOnce({
        schema: "dbo",
        name: "usp_Report",
        definition: "CREATE PROCEDURE dbo.usp_Report AS SELECT 2",
      })
      .mockResolvedValue({
        schema: "dbo",
        name: "usp_Report",
        definition: "CREATE PROCEDURE dbo.usp_Report AS SELECT 1",
      });
    render(<SpViewerTab />);

    await screen.findByRole("textbox", { name: "Search output columns" });
    await waitFor(() => expect(mocks.analyze).toHaveBeenCalledTimes(2));
    expect(mocks.analyze.mock.calls[1][0].force_refresh).toBe(true);
    expect(useSpStore.getState().source).toBe(
      "CREATE PROCEDURE dbo.usp_Report AS SELECT 1"
    );
  });
});
