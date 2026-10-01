import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useCanvasStore } from "@/stores/canvas-store";
import QueryOptionsPanel from "./query-options-panel";

const defaultResizeObserver = globalThis.ResizeObserver;

function installMeasuredViewport() {
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function measuredHeight(this: HTMLElement) {
    if (this.dataset.testid === "selected-columns-scroll") return 560;
    return 176;
  });
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(function measuredWidth(this: HTMLElement) {
    return this.dataset.testid === "selected-columns-scroll"
      ? 900
      : 900;
  });
  const originalRect = HTMLElement.prototype.getBoundingClientRect;
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function measuredRect(this: HTMLElement) {
    if (this.dataset.testid === "selected-columns-scroll") {
      return {
        x: 0,
        y: 0,
        width: 900,
        height: 560,
        top: 0,
        right: 900,
        bottom: 560,
        left: 0,
        toJSON: () => ({}),
      } as DOMRect;
    }
    return originalRect.call(this);
  });

  class MeasuredViewportResizeObserver {
    constructor(private readonly callback: ResizeObserverCallback) {}

    observe(target: Element) {
      if (!(target instanceof HTMLElement) || target.dataset.testid !== "selected-columns-scroll") return;
      const contentRect = target.getBoundingClientRect();
      this.callback(
        [{ target, contentRect } as unknown as ResizeObserverEntry],
        this as unknown as ResizeObserver
      );
    }

    unobserve() {}

    disconnect() {}
  }

  globalThis.ResizeObserver = MeasuredViewportResizeObserver as unknown as typeof ResizeObserver;
}

describe("QueryOptionsPanel performance", () => {
  beforeEach(() => {
    useCanvasStore.getState().clearCanvas();
  });

  afterEach(() => {
    cleanup();
    useCanvasStore.getState().clearCanvas();
    globalThis.ResizeObserver = defaultResizeObserver;
    vi.restoreAllMocks();
  });

  it("keeps a 4,096-column projection list bounded to the visible viewport", () => {
    installMeasuredViewport();
    const columnInfo = Array.from({ length: 4_096 }, (_, index) => ({
      name: `Column${index}`,
      data_type: "int",
      is_nullable: false,
      is_primary_key: index === 0,
      is_identity: index === 0,
    }));
    const columns = columnInfo.map((column, index) => ({
      node_id: "wide-table",
      column: column.name,
      projection_id: `projection-${index}`,
    }));

    useCanvasStore.setState({
      nodes: [{
        id: "wide-table",
        type: "table",
        schema: "dbo",
        table: "WideTable",
      }],
      tableMeta: {
        "wide-table": {
          schema: "dbo",
          name: "WideTable",
          type: "table",
          columns: columnInfo,
        },
      },
      columns,
    });

    render(<QueryOptionsPanel />);

    expect(screen.getByText("4096")).toBeInTheDocument();
    expect(screen.getAllByTestId("selected-column-card").length).toBeLessThan(20);
    expect(screen.getByText("WideTable.Column0")).toBeInTheDocument();
  });
});
