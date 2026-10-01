import { describe, expect, it } from "vitest";
import {
  calculateLoadedColumn,
  chartLoadedResult,
  pivotLoadedResult,
  resultCoverageLabel,
  serializeLoadedResult,
  transformLoadedResult,
} from "@/lib/result-workbench";
import type { ResultDescriptor, RunQueryResponse } from "@/lib/types";

const result: RunQueryResponse = {
  success: true,
  message: "",
  columns: ["Name", "Name", ""],
  rows: [
    ["=cmd", "bravo", "10.20"],
    [null, "Alpha", "2.30"],
    ["other", "charlie", null],
  ],
  row_count: 3,
  truncated: true,
  truncation_reason: "row_limit",
  elapsed_ms: 1,
};

describe("loaded Result Workbench", () => {
  it("filters and sorts by ordinal without mutating source rows", () => {
    const view = transformLoadedResult(
      result,
      [{ ordinal: 1, operator: "contains", value: "a" }],
      [{ ordinal: 1, direction: "asc" }],
    );
    expect(view.rows.map((row) => row[1])).toEqual(["Alpha", "bravo", "charlie"]);
    expect(result.rows.map((row) => row[1])).toEqual(["bravo", "Alpha", "charlie"]);
    expect(view.limitation).toContain("collation");
  });

  it("uses exact decimal arithmetic for loaded calculations", () => {
    const aggregate = calculateLoadedColumn(result.rows, 2);
    expect(aggregate.sum).toBe("12.50");
    expect(aggregate.average).toBe("6.25");
    expect(aggregate.nullCount).toBe(1);
  });

  it("preserves duplicate columns by ordinal and neutralizes formulas", () => {
    const csv = serializeLoadedResult(result, result.rows, [0, 1, 2], "csv");
    expect(csv).toContain("'=cmd");
    const json = JSON.parse(
      serializeLoadedResult(result, result.rows, [0, 1, 2], "json")
    );
    expect(json[0]).toEqual({
      "0:Name": "=cmd",
      "1:Name": "bravo",
      "2:": "10.20",
    });
  });

  it("escapes untrusted HTML values", () => {
    const html = serializeLoadedResult(
      { ...result, rows: [["<script>alert(1)</script>", "", ""]] },
      [["<script>alert(1)</script>", "", ""]],
      [0],
      "html",
    );
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
  });

  it("only labels descriptor-proven complete coverage as exact", () => {
    const descriptor = {
      coverage: {
        evidence_status: "observed_exact",
        total_known: true,
        total_rows: 3,
      },
    } as ResultDescriptor;
    expect(resultCoverageLabel({ ...result, truncated: false }, descriptor)).toBe(
      "Exact loaded result: all 3 rows"
    );
    expect(resultCoverageLabel(result)).toContain("total is unknown");
  });

  it("builds bounded loaded pivots without changing source rows", () => {
    const rows = [
      ["North", "Open", "10.20"],
      ["North", "Closed", "2.30"],
      ["South", "Open", "1.50"],
    ];
    const pivot = pivotLoadedResult(rows, 0, 1, 2, "sum");
    expect(pivot.blockedReason).toBeNull();
    expect(pivot.columns).toEqual(["Row", "Closed", "Open"]);
    expect(pivot.rows).toEqual([
      ["North", "2.30", "10.20"],
      ["South", null, "1.50"],
    ]);
    expect(rows[0]).toEqual(["North", "Open", "10.20"]);
    expect(pivot.limitation).toContain("loaded rows only");
  });

  it("requires explicit numeric chart aggregation and caps categories", () => {
    const chart = chartLoadedResult(
      [["North", 2], ["North", 3], ["South", 1]],
      0,
      1,
      "sum",
    );
    expect(chart.blockedReason).toBeNull();
    expect(chart.points).toEqual([
      { category: "North", value: 5 },
      { category: "South", value: 1 },
    ]);
    const tooMany = chartLoadedResult(
      Array.from({ length: 101 }, (_, index) => [`C${index}`, 1]),
      0,
      1,
      "count",
    );
    expect(tooMany.blockedReason).toContain("100 categories");
  });
});
