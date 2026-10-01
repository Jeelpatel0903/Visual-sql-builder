import { describe, expect, it } from "vitest";

import type { SpViewerAnalysis } from "@/lib/types";
import { buildSpViewerHtml } from "@/lib/sp-viewer-export";

function fixture(): SpViewerAnalysis {
  return {
    analyzer_version: "sp-viewer-v2.0+scriptdom-test",
    analyzed_at: "2026-07-15T12:00:00Z",
    elapsed_ms: 10,
    status: "partial",
    safety: "Static analysis only; the selected procedure was not executed.",
    object: {
      database: "TestDb",
      schema: "dbo",
      name: "usp_Report",
      kind: "procedure",
      object_id: 42,
      modified_at: null,
      definition_hash: "abcdef0123456789",
      source_mode: "live",
      server_major_version: 16,
    },
    coverage: {
      result_sets: 1,
      output_columns: 1,
      joins: 0,
      verified_result_sets: 0,
      resolved_result_sets: 0,
      unresolved_result_sets: 1,
      verified_columns: 0,
      resolved_columns: 0,
      unresolved_columns: 1,
      verified_joins: 0,
      resolved_joins: 0,
      unresolved_joins: 0,
    },
    cache: { hit: false, key: "test", ttl_seconds: 300 },
    diagnostics: [
      {
        code: "DYNAMIC_SQL",
        severity: "warning",
        scope: "result-1",
        message: "Runtime-dependent SQL remains unresolved.",
        remediation: "Use static SQL.",
      },
    ],
    result_sets: [
      {
        id: "result-1",
        ordinal: 1,
        title: "Result Set 1",
        path: "Always",
        statement: "SELECT 1",
        output_columns: [
          {
            id: "column-1",
            ordinal: 1,
            output_name: "</script><script>alert(1)</script>",
            data_type: "int",
            is_nullable: false,
            expression: "1",
            kind: "unknown",
            evidence: "unresolved",
            source_columns: [],
            source_tables: [],
            formula_summary: "Unresolved",
            unresolved_tokens: ["dynamic"],
          },
        ],
        table_refs: [],
        joins: [],
        filters: [],
        group_by: [],
        having: [],
        order_by: [],
        evidence: "unresolved",
        diagnostics: [],
      },
    ],
  };
}

describe("SP Viewer standalone export", () => {
  it("escapes database content and keeps metadata, diagnostics, and filters", () => {
    const html = buildSpViewerHtml(fixture());

    expect(html).not.toContain("</script><script>alert(1)</script>");
    expect(html).toContain("&lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).toContain("sp-viewer-v2.0+scriptdom-test");
    expect(html).toContain("DYNAMIC_SQL");
    expect(html).toContain("column-search");
    expect(html).toContain("evidence-filter");
  });
});
