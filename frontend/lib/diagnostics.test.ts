import { describe, expect, it } from "vitest";
import { diagnosticLocation, groupQueryDiagnostics } from "./diagnostics";

const span = (line: number) => ({
  start_line: line,
  start_column: 1,
  end_line: line,
  end_column: 5,
  start_offset: line * 10,
  length: 4,
});

describe("query diagnostic grouping", () => {
  it("shows repeated dynamic SQL warnings once while retaining every location", () => {
    const grouped = groupQueryDiagnostics([
      { code: "DYNAMIC_SQL", severity: "warning", blocking: false, message: "Runtime SQL is unresolved.", remediation: "Use a literal.", span: span(16) },
      { code: "DYNAMIC_SQL", severity: "warning", blocking: false, message: "Runtime SQL is unresolved.", remediation: "Use a literal.", span: span(178) },
    ]);
    expect(grouped).toHaveLength(1);
    expect(grouped[0].lines).toEqual([16, 178]);
    expect(diagnosticLocation(grouped[0].lines, grouped[0].occurrences)).toBe("lines 16, 178");
  });
});
