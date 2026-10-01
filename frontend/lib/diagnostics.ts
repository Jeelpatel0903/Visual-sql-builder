import type { QueryDocumentDiagnostic } from "./types";

export interface GroupedQueryDiagnostic {
  diagnostic: QueryDocumentDiagnostic;
  lines: number[];
  occurrences: number;
}

export function groupQueryDiagnostics(
  diagnostics: QueryDocumentDiagnostic[]
): GroupedQueryDiagnostic[] {
  const grouped = new Map<string, GroupedQueryDiagnostic>();
  for (const diagnostic of diagnostics) {
    const key = [
      diagnostic.code,
      diagnostic.severity,
      diagnostic.blocking ? "blocking" : "non-blocking",
      diagnostic.message,
      diagnostic.remediation ?? "",
    ].join("\u0000");
    const existing = grouped.get(key);
    const line = diagnostic.span?.start_line;
    if (existing) {
      existing.occurrences += 1;
      if (line && !existing.lines.includes(line)) existing.lines.push(line);
      continue;
    }
    grouped.set(key, {
      diagnostic,
      lines: line ? [line] : [],
      occurrences: 1,
    });
  }
  return [...grouped.values()].map((item) => ({
    ...item,
    lines: item.lines.sort((left, right) => left - right),
  }));
}

export function diagnosticLocation(lines: number[], occurrences: number): string {
  if (lines.length === 1) return `line ${lines[0]}`;
  if (lines.length > 1) return `lines ${lines.join(", ")}`;
  return occurrences > 1 ? `${occurrences} occurrences` : "";
}
