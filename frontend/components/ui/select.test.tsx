import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Select } from "./select";

const defaultResizeObserver = globalThis.ResizeObserver;

function installMeasuredResizeObserver() {
  class MeasuredResizeObserver {
    constructor(private readonly callback: ResizeObserverCallback) {}

    observe(target: Element) {
      const contentRect = target.getBoundingClientRect();
      this.callback(
        [{
          target,
          contentRect,
          borderBoxSize: [{
            inlineSize: contentRect.width,
            blockSize: contentRect.height,
          }],
        } as unknown as ResizeObserverEntry],
        this as unknown as ResizeObserver
      );
    }

    unobserve() {}

    disconnect() {}
  }

  globalThis.ResizeObserver = MeasuredResizeObserver as unknown as typeof ResizeObserver;
}

function mockSelectViewport() {
  const originalRect = HTMLElement.prototype.getBoundingClientRect;
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function measuredRect(this: HTMLElement) {
    if (this.dataset.testid === "select-options-scroll") {
      return {
        x: 0,
        y: 0,
        width: 220,
        height: 256,
        top: 0,
        right: 220,
        bottom: 256,
        left: 0,
        toJSON: () => ({}),
      } as DOMRect;
    }
    return originalRect.call(this);
  });
  installMeasuredResizeObserver();
}

function Fixture() {
  const [value, setValue] = React.useState("orders");
  return (
    <Select value={value} onChange={(event) => setValue(event.target.value)} aria-label="Choose table">
      <option value="orders">Orders</option>
      <option value="customers">Cústomers</option>
      <option value="archive" disabled>Archive</option>
    </Select>
  );
}

afterEach(() => {
  cleanup();
  globalThis.ResizeObserver = defaultResizeObserver;
  vi.restoreAllMocks();
});

describe("Searchable Select", () => {
  it("filters accent-insensitively and commits a selected option", async () => {
    mockSelectViewport();
    const user = userEvent.setup();
    render(<Fixture />);

    await user.click(screen.getByRole("combobox", { name: "Choose table" }));
    const search = screen.getByPlaceholderText("Search options…");
    await user.type(search, "customers");
    await user.click(screen.getByRole("option", { name: "Cústomers" }));

    expect(screen.getByRole("combobox", { name: "Choose table" })).toHaveTextContent("Cústomers");
  });

  it("supports keyboard search and selection", async () => {
    mockSelectViewport();
    const user = userEvent.setup();
    render(<Fixture />);
    const trigger = screen.getByRole("combobox", { name: "Choose table" });

    trigger.focus();
    await user.keyboard("c");
    await user.keyboard("{Enter}");

    expect(trigger).toHaveTextContent("Cústomers");
  });

  it("keeps a large option list virtualized and can select its final option", async () => {
    mockSelectViewport();
    const user = userEvent.setup();
    const options = Array.from({ length: 5_000 }, (_, index) => (
      <option key={index} value={`table-${index}`}>
        Table {index}
      </option>
    ));

    render(
      <Select defaultValue="table-0" aria-label="Choose large table">
        {options}
      </Select>
    );

    const trigger = screen.getByRole("combobox", { name: "Choose large table" });
    await user.click(trigger);

    expect(screen.getAllByRole("option").length).toBeLessThan(30);

    await user.type(screen.getByPlaceholderText("Search options…"), "Table 4999");
    await user.click(await screen.findByRole("option", { name: "Table 4999" }));

    expect(trigger).toHaveTextContent("Table 4999");
  });
});
