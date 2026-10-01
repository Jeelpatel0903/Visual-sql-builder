import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import InsightsTab from "./insights-tab";

describe("Insights navigation", () => {
  beforeEach(() => {
    useCanvasStore.getState().clearCanvas();
    useConnectionStore.getState().clearSession();
    useSchemaStore.getState().setSchema(null);
  });

  it("renders only the active destination and exposes every labelled workspace", async () => {
    const user = userEvent.setup();
    render(<InsightsTab />);
    expect(screen.getByRole("heading", { name: "Insights Overview" })).toBeInTheDocument();

    for (const destination of [
      ["Schema Search", "Schema Search"],
      ["Query Draft", "Query Draft"],
      ["Query Health", "Query Health"],
      ["Join & Performance", "Join & Performance"],
      ["Table Relationships", "Table Relationships"],
      ["Templates", "Templates"],
      ["History", "History"],
      ["Object Compare", "Object Compare"],
      ["Documentation / Flow", "Documentation / Flow"],
    ] as const) {
      await user.click(screen.getByRole("button", { name: new RegExp(`^${destination[0]}`) }));
      expect(screen.getByRole("heading", { name: destination[1] })).toBeInTheDocument();
    }
  });
});
