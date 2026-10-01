import type { ResultDescriptor, RunQueryResponse } from "@/lib/types";

export const RESULT_TRANSFORM_CELL_LIMIT = 100_000;
export const RESULT_COPY_BYTE_LIMIT = 5 * 1024 * 1024;
export const RESULT_PIVOT_INPUT_LIMIT = 50_000;
export const RESULT_PIVOT_OUTPUT_CELL_LIMIT = 10_000;
export const RESULT_CHART_POINT_LIMIT = 5_000;
export const RESULT_CHART_CATEGORY_LIMIT = 100;

export type ResultFilterOperator =
  | "contains"
  | "equals"
  | "not_equals"
  | "starts_with"
  | "ends_with"
  | "greater_than"
  | "less_than"
  | "is_null"
  | "is_not_null";

export interface ResultFilter {
  ordinal: number;
  operator: ResultFilterOperator;
  value: string;
  caseSensitive?: boolean;
}

export interface ResultSort {
  ordinal: number;
  direction: "asc" | "desc";
}

export interface ResultAggregate {
  count: number;
  distinctCount: number;
  nullCount: number;
  sum: string | null;
  average: string | null;
  min: unknown;
  max: unknown;
  numericError: string | null;
}

export type LoadedExportFormat = "csv" | "tsv" | "json" | "markdown" | "html";

export interface LoadedResultView {
  rows: unknown[][];
  matchedRows: number;
  sourceRows: number;
  truncated: boolean;
  transformBlocked: boolean;
  limitation: string | null;
}

export type LoadedAggregate = "count" | "sum" | "average" | "min" | "max";

export interface LoadedPivot {
  columns: string[];
  rows: Array<Array<string | number | null>>;
  inputRows: number;
  outputCells: number;
  blockedReason: string | null;
  limitation: string;
}

export interface LoadedChartPoint {
  category: string;
  value: number;
}

export interface LoadedChart {
  points: LoadedChartPoint[];
  blockedReason: string | null;
  limitation: string;
}

function display(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (typeof value === "bigint") return value.toString();
  if (value instanceof Date) return value.toISOString();
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function compareValues(left: unknown, right: unknown): number {
  if (left === right) return 0;
  if (left === null || left === undefined) return -1;
  if (right === null || right === undefined) return 1;
  if (typeof left === "number" && typeof right === "number") {
    if (Number.isNaN(left)) return Number.isNaN(right) ? 0 : -1;
    if (Number.isNaN(right)) return 1;
    return left - right;
  }
  if (typeof left === "boolean" && typeof right === "boolean") {
    return Number(left) - Number(right);
  }
  // This intentionally does not claim SQL collation equivalence.
  return display(left).localeCompare(display(right), undefined, {
    numeric: true,
    sensitivity: "variant",
  });
}

function filterMatches(value: unknown, filter: ResultFilter): boolean {
  const isNull = value === null || value === undefined;
  if (filter.operator === "is_null") return isNull;
  if (filter.operator === "is_not_null") return !isNull;
  if (isNull) return false;

  const actual = display(value);
  const expected = filter.value;
  const normalizedActual = filter.caseSensitive ? actual : actual.toLocaleLowerCase();
  const normalizedExpected = filter.caseSensitive ? expected : expected.toLocaleLowerCase();

  switch (filter.operator) {
    case "contains":
      return normalizedActual.includes(normalizedExpected);
    case "equals":
      return normalizedActual === normalizedExpected;
    case "not_equals":
      return normalizedActual !== normalizedExpected;
    case "starts_with":
      return normalizedActual.startsWith(normalizedExpected);
    case "ends_with":
      return normalizedActual.endsWith(normalizedExpected);
    case "greater_than": {
      const left = Number(actual);
      const right = Number(expected);
      return Number.isFinite(left) && Number.isFinite(right)
        ? left > right
        : normalizedActual > normalizedExpected;
    }
    case "less_than": {
      const left = Number(actual);
      const right = Number(expected);
      return Number.isFinite(left) && Number.isFinite(right)
        ? left < right
        : normalizedActual < normalizedExpected;
    }
    default:
      return true;
  }
}

export function transformLoadedResult(
  result: RunQueryResponse,
  filters: ResultFilter[],
  sorts: ResultSort[],
): LoadedResultView {
  const cellCount = result.rows.length * Math.max(1, result.columns.length);
  if (cellCount > RESULT_TRANSFORM_CELL_LIMIT) {
    return {
      rows: result.rows,
      matchedRows: result.rows.length,
      sourceRows: result.rows.length,
      truncated: result.truncated,
      transformBlocked: true,
      limitation: `Loaded transformations are limited to ${RESULT_TRANSFORM_CELL_LIMIT.toLocaleString()} cells.`,
    };
  }

  const validFilters = filters.filter(
    (item) => item.ordinal >= 0 && item.ordinal < result.columns.length
  );
  const validSorts = sorts.filter(
    (item) => item.ordinal >= 0 && item.ordinal < result.columns.length
  );
  const rows = result.rows.filter((row) => (
    validFilters.every((filter) => filterMatches(row[filter.ordinal], filter))
  ));
  if (validSorts.length) {
    rows.sort((left, right) => {
      for (const sort of validSorts) {
        const comparison = compareValues(left[sort.ordinal], right[sort.ordinal]);
        if (comparison !== 0) return sort.direction === "asc" ? comparison : -comparison;
      }
      return 0;
    });
  }
  return {
    rows,
    matchedRows: rows.length,
    sourceRows: result.rows.length,
    truncated: result.truncated,
    transformBlocked: false,
    limitation: (filters.length || sorts.length)
      ? "Loaded sort and filter use client comparison and may differ from SQL Server collation."
      : null,
  };
}

function exactDecimalParts(value: unknown): { integer: bigint; scale: number } | null {
  if (typeof value !== "number" && typeof value !== "string" && typeof value !== "bigint") {
    return null;
  }
  const raw = typeof value === "number"
    ? (Number.isFinite(value) ? String(value) : "")
    : String(value).trim();
  const match = /^([+-]?)(\d+)(?:\.(\d+))?$/.exec(raw);
  if (!match) return null;
  const fraction = match[3] ?? "";
  const sign = match[1] === "-" ? BigInt(-1) : BigInt(1);
  return {
    integer: sign * BigInt(`${match[2]}${fraction}`),
    scale: fraction.length,
  };
}

function scaledDecimal(value: bigint, scale: number): string {
  const negative = value < BigInt(0);
  const absolute = negative ? -value : value;
  const digits = absolute.toString().padStart(scale + 1, "0");
  if (scale === 0) return `${negative ? "-" : ""}${digits}`;
  return `${negative ? "-" : ""}${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
}

export function calculateLoadedColumn(rows: unknown[][], ordinal: number): ResultAggregate {
  const values = rows.map((row) => row[ordinal]);
  const nonNull = values.filter((value) => value !== null && value !== undefined);
  const distinct = new Set(nonNull.map((value) => `${typeof value}:${display(value)}`));
  let scale = 0;
  const numeric = nonNull.map(exactDecimalParts);
  const allNumeric = numeric.every((item) => item !== null);
  if (allNumeric) {
    scale = numeric.reduce((maximum, item) => Math.max(maximum, item?.scale ?? 0), 0);
  }
  const scaled = allNumeric
    ? numeric.map((item) => (
      item?.integer ?? BigInt(0)
    ) * (BigInt(10) ** BigInt(scale - (item?.scale ?? 0))))
    : [];
  const sum = scaled.reduce((total, item) => total + item, BigInt(0));

  let min: unknown = null;
  let max: unknown = null;
  for (const value of nonNull) {
    if (min === null || compareValues(value, min) < 0) min = value;
    if (max === null || compareValues(value, max) > 0) max = value;
  }
  return {
    count: values.length,
    distinctCount: distinct.size,
    nullCount: values.length - nonNull.length,
    sum: allNumeric && nonNull.length ? scaledDecimal(sum, scale) : null,
    average: allNumeric && nonNull.length
      ? scaledDecimal(sum / BigInt(nonNull.length), scale)
      : null,
    min,
    max,
    numericError: allNumeric || nonNull.length === 0
      ? null
      : "Sum and average are unavailable because the loaded values are not exact decimal values.",
  };
}

function aggregateValues(
  values: unknown[],
  aggregate: LoadedAggregate
): string | number | null {
  if (aggregate === "count") return values.length;
  const calculated = calculateLoadedColumn(
    values.map((value) => [value]), 0
  );
  if (aggregate === "sum") return calculated.sum;
  if (aggregate === "average") return calculated.average;
  if (aggregate === "min") return calculated.min === null
    ? null : display(calculated.min);
  return calculated.max === null ? null : display(calculated.max);
}

function typedValueKey(value: unknown): string {
  return `${value === null ? "null" : typeof value}:${display(value)}`;
}

export function pivotLoadedResult(
  rows: unknown[][],
  rowOrdinal: number,
  columnOrdinal: number,
  valueOrdinal: number,
  aggregate: LoadedAggregate,
): LoadedPivot {
  const limitation =
    "Pivot covers loaded rows only and uses client equality/collation, not SQL Server grouping semantics.";
  if (rows.length > RESULT_PIVOT_INPUT_LIMIT) {
    return {
      columns: [],
      rows: [],
      inputRows: rows.length,
      outputCells: 0,
      blockedReason: `Loaded pivot is limited to ${RESULT_PIVOT_INPUT_LIMIT.toLocaleString()} input rows.`,
      limitation,
    };
  }
  const rowLabels = new Map<string, string>();
  const columnLabels = new Map<string, string>();
  for (const row of rows) {
    rowLabels.set(
      typedValueKey(row[rowOrdinal]), display(row[rowOrdinal])
    );
    columnLabels.set(
      typedValueKey(row[columnOrdinal]), display(row[columnOrdinal])
    );
  }
  const rowKeys = [...rowLabels].sort((left, right) => (
    left[1].localeCompare(right[1]) || left[0].localeCompare(right[0])
  ));
  const columnKeys = [...columnLabels].sort((left, right) => (
    left[1].localeCompare(right[1]) || left[0].localeCompare(right[0])
  ));
  const outputCells = rowKeys.length * Math.max(1, columnKeys.length);
  if (outputCells > RESULT_PIVOT_OUTPUT_CELL_LIMIT) {
    return {
      columns: [],
      rows: [],
      inputRows: rows.length,
      outputCells,
      blockedReason: `Loaded pivot would exceed ${RESULT_PIVOT_OUTPUT_CELL_LIMIT.toLocaleString()} output cells.`,
      limitation,
    };
  }
  const buckets = new Map<string, unknown[]>();
  for (const row of rows) {
    const key = JSON.stringify([
      typedValueKey(row[rowOrdinal]),
      typedValueKey(row[columnOrdinal]),
    ]);
    const values = buckets.get(key) ?? [];
    values.push(row[valueOrdinal]);
    buckets.set(key, values);
  }
  return {
    columns: ["Row", ...columnKeys.map((item) => item[1])],
    rows: rowKeys.map(([rowKey, rowLabel]) => [
      rowLabel,
      ...columnKeys.map(([columnKey]) => aggregateValues(
        buckets.get(JSON.stringify([rowKey, columnKey])) ?? [], aggregate
      )),
    ]),
    inputRows: rows.length,
    outputCells,
    blockedReason: null,
    limitation,
  };
}

export function chartLoadedResult(
  rows: unknown[][],
  categoryOrdinal: number,
  valueOrdinal: number,
  aggregate: LoadedAggregate,
): LoadedChart {
  const limitation =
    "Chart is a user-configured summary of loaded rows only; it is not an inferred business insight.";
  if (rows.length > RESULT_CHART_POINT_LIMIT) {
    return {
      points: [],
      blockedReason: `Loaded charts are limited to ${RESULT_CHART_POINT_LIMIT.toLocaleString()} input points before aggregation.`,
      limitation,
    };
  }
  const buckets = new Map<string, { label: string; values: unknown[] }>();
  for (const row of rows) {
    const key = typedValueKey(row[categoryOrdinal]);
    const bucket = buckets.get(key) ?? {
      label: display(row[categoryOrdinal]),
      values: [],
    };
    bucket.values.push(row[valueOrdinal]);
    buckets.set(key, bucket);
  }
  if (buckets.size > RESULT_CHART_CATEGORY_LIMIT) {
    return {
      points: [],
      blockedReason: `Loaded charts are limited to ${RESULT_CHART_CATEGORY_LIMIT} categories.`,
      limitation,
    };
  }
  const points: LoadedChartPoint[] = [];
  for (const bucket of buckets.values()) {
    const aggregated = aggregateValues(bucket.values, aggregate);
    const number = Number(aggregated);
    if (!Number.isFinite(number)) {
      return {
        points: [],
        blockedReason:
          "The selected chart aggregation does not produce finite numeric values.",
        limitation,
      };
    }
    points.push({ category: bucket.label, value: number });
  }
  points.sort((left, right) => left.category.localeCompare(right.category));
  return { points, blockedReason: null, limitation };
}

export function resultCoverageLabel(
  result: RunQueryResponse,
  descriptor?: ResultDescriptor | null,
  visibleRows = result.rows.length,
): string {
  const coverage = descriptor?.coverage;
  if (
    coverage?.evidence_status === "observed_exact"
    && coverage.total_known
    && coverage.total_rows !== null
  ) {
    return visibleRows === coverage.total_rows
      ? `Exact loaded result: all ${coverage.total_rows.toLocaleString()} rows`
      : `Loaded view: ${visibleRows.toLocaleString()} of ${coverage.total_rows.toLocaleString()} exact fetched rows`;
  }
  const reason = result.truncation_reason?.replaceAll("_", " ") ?? "configured limit";
  return `Loaded ${result.rows.length.toLocaleString()} rows; total is unknown${result.truncated ? ` (${reason} reached)` : ""}`;
}

function neutralizeSpreadsheetFormula(value: string): string {
  return /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
}

function delimitedCell(value: unknown, delimiter: string): string {
  const text = neutralizeSpreadsheetFormula(display(value));
  if (text.includes(delimiter) || /["\r\n]/.test(text)) {
    return `"${text.replaceAll('"', '""')}"`;
  }
  return text;
}

function markdownCell(value: unknown): string {
  return display(value).replaceAll("\\", "\\\\").replaceAll("|", "\\|").replaceAll("\n", "<br>");
}

function htmlEscape(value: unknown): string {
  return display(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function serializeLoadedResult(
  result: RunQueryResponse,
  rows: unknown[][],
  ordinals: number[],
  format: LoadedExportFormat,
  includeHeaders = true,
): string {
  const selected = ordinals.filter(
    (ordinal, index) => ordinal >= 0
      && ordinal < result.columns.length
      && ordinals.indexOf(ordinal) === index
  );
  const headers = selected.map((ordinal) => result.columns[ordinal] ?? "");
  const values = rows.map((row) => selected.map((ordinal) => row[ordinal]));

  if (format === "json") {
    // Ordinal keys preserve duplicate/empty display names without overwriting data.
    return JSON.stringify(values.map((row) => Object.fromEntries(
      row.map((value, index) => [
        `${selected[index]}:${headers[index]}`,
        value,
      ])
    )), null, 2);
  }
  if (format === "markdown") {
    const output: string[] = [];
    if (includeHeaders) {
      output.push(`| ${headers.map(markdownCell).join(" | ")} |`);
      output.push(`| ${headers.map(() => "---").join(" | ")} |`);
    }
    output.push(...values.map((row) => `| ${row.map(markdownCell).join(" | ")} |`));
    return output.join("\n");
  }
  if (format === "html") {
    const head = includeHeaders
      ? `<thead><tr>${headers.map((value) => `<th>${htmlEscape(value)}</th>`).join("")}</tr></thead>`
      : "";
    const body = values.map(
      (row) => `<tr>${row.map((value) => `<td>${htmlEscape(value)}</td>`).join("")}</tr>`
    ).join("");
    return `<!doctype html><meta charset="utf-8"><table>${head}<tbody>${body}</tbody></table>`;
  }

  const delimiter = format === "tsv" ? "\t" : ",";
  const output: string[] = [];
  if (includeHeaders) output.push(headers.map((value) => delimitedCell(value, delimiter)).join(delimiter));
  output.push(...values.map((row) => row.map((value) => delimitedCell(value, delimiter)).join(delimiter)));
  return output.join("\r\n");
}

export function loadedExportMime(format: LoadedExportFormat): string {
  if (format === "json") return "application/json;charset=utf-8";
  if (format === "html") return "text/html;charset=utf-8";
  if (format === "csv") return "text/csv;charset=utf-8";
  return "text/plain;charset=utf-8";
}
