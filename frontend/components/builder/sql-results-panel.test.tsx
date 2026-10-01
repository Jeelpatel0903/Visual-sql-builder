import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { useCanvasStore } from "@/stores/canvas-store";
import SqlResultsPanel from "./sql-results-panel";

const defaultResizeObserver = globalThis.ResizeObserver;

function installMeasuredResizeObserver() {
  class MeasuredResizeObserver {
    constructor(private readonly callback: ResizeObserverCallback) {}
    observe(target: Element) {
      const rect = target.getBoundingClientRect();
      this.callback([{
        target,
        contentRect: rect,
        borderBoxSize: [{
          inlineSize: rect.width,
          blockSize: rect.height,
        }],
      } as unknown as ResizeObserverEntry], this as unknown as ResizeObserver);
    }
    unobserve() {}
    disconnect() {}
  }
  globalThis.ResizeObserver = MeasuredResizeObserver as unknown as typeof ResizeObserver;
}

describe("SQL generation request ownership", () => {
  beforeEach(() => {
    useCanvasStore.getState().clearCanvas();
    useCanvasStore.getState().loadCanvas({
      nodes: [{ id: "n1", type: "table", schema: "dbo", table: "Orders" }],
      joins: [],
      columns: [{ node_id: "n1", column: "Id" }],
      filters: [], group_by: [], order_by: [], distinct: false, top: null,
    });
  });

  afterEach(() => {
    cleanup();
    globalThis.ResizeObserver = defaultResizeObserver;
    vi.restoreAllMocks();
  });

  it("ignores a stale generation response after a newer request succeeds", async () => {
    let resolveFirst!: (value: { sql: string; warnings: string[] }) => void;
    const first = new Promise<{ sql: string; warnings: string[] }>((resolve) => { resolveFirst = resolve; });
    const generate = vi.spyOn(api, "generateSql")
      .mockReturnValueOnce(first)
      .mockResolvedValueOnce({ sql: "SELECT [Orders].[Id], [Orders].[Name] FROM [dbo].[Orders];", warnings: [] });
    const view = render(<SqlResultsPanel />);
    await waitFor(() => expect(generate).toHaveBeenCalledTimes(1), { timeout: 1500 });

    act(() => useCanvasStore.getState().toggleColumn("n1", "Name"));
    await waitFor(() => expect(generate).toHaveBeenCalledTimes(2), { timeout: 1500 });
    await waitFor(() => expect(useCanvasStore.getState().sql).toContain("[Name]"));
    await act(async () => resolveFirst({ sql: "SELECT stale;", warnings: [] }));

    expect(useCanvasStore.getState().sql).toContain("[Name]");
    expect(useCanvasStore.getState().sql).not.toContain("stale");
    view.unmount();
  });

  it.each([500, 4_096])(
    "keeps all %s result columns while mounting only the horizontal viewport",
    async (columnCount) => {
      installMeasuredResizeObserver();
      const originalRect = HTMLElement.prototype.getBoundingClientRect;
      vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
        if (this.dataset.testid === "sql-results-scroll") {
          return {
            x: 0, y: 0, width: 1024, height: 400,
            top: 0, right: 1024, bottom: 400, left: 0,
            toJSON: () => ({}),
          } as DOMRect;
        }
        return originalRect.call(this);
      });
      vi.spyOn(api, "generateSql").mockResolvedValue({
        sql: "SELECT [Orders].[Id] FROM [dbo].[Orders];",
        warnings: [],
      });
      const columns = Array.from(
        { length: columnCount },
        (_, index) => index < 2 ? "Duplicate" : `Column${String(index + 1).padStart(4, "0")}`
      );
      const row = Array.from({ length: columnCount }, (_, index) => index);
      render(<SqlResultsPanel />);

      act(() => useCanvasStore.getState().setResults({
        success: true,
        message: "Query completed.",
        columns,
        rows: [row],
        row_count: 1,
        truncated: false,
        truncation_reason: null,
        elapsed_ms: 10,
      }));

      expect(await screen.findByText(`${columnCount} columns`)).toBeInTheDocument();
      const table = screen.getByRole("table");
      expect(table).toHaveAttribute("aria-colcount", String(columnCount));
      await waitFor(() => expect(screen.getAllByRole("columnheader").length).toBeGreaterThan(0));
      expect(screen.getAllByRole("columnheader").length).toBeLessThan(20);
      expect(screen.getAllByRole("columnheader", { name: "Duplicate" })).toHaveLength(2);

      const scrollContainer = table.parentElement as HTMLDivElement;
      scrollContainer.scrollLeft = Math.max(0, columnCount * 180 - 1024);
      fireEvent.scroll(scrollContainer);
      await waitFor(() => {
        const lastHeader = screen.getByRole("columnheader", {
          name: `Column${String(columnCount).padStart(4, "0")}`,
        });
        expect(lastHeader).toBeInTheDocument();
        expect(lastHeader).toHaveAttribute("aria-colindex", String(columnCount));
      });
      expect(screen.getAllByRole("columnheader").length).toBeLessThan(20);
    }
  );

  it("explains that wide-result truncation keeps every column", async () => {
    vi.spyOn(api, "generateSql").mockResolvedValue({
      sql: "SELECT [Orders].[Id] FROM [dbo].[Orders];",
      warnings: [],
    });
    const columns = Array.from({ length: 500 }, (_, index) => `Column${index + 1}`);
    render(<SqlResultsPanel />);

    act(() => useCanvasStore.getState().setResults({
      success: true,
      message: "Query completed.",
      columns,
      rows: [],
      row_count: 0,
      truncated: true,
      truncation_reason: "cell_limit",
      elapsed_ms: 5,
    }));

    expect(await screen.findByText("500 columns")).toBeInTheDocument();
    expect(screen.getByText("row count limited; all columns kept")).toHaveAttribute(
      "title",
      expect.stringContaining("All 500 columns were retained")
    );
    expect(screen.getByText("Query returned no rows")).toBeInTheDocument();
  });
});
