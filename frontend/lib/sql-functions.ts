// Catalog of T-SQL functions exposed in the UI.
// Mirrors the whitelist in backend/services/query_builder_service.py.

import type { Aggregate } from "./types";

export interface SqlFunctionDef {
  name: string;
  /** Human hint shown next to the args input. */
  argsHint?: string;
  /** Whether the function requires extra args beyond the column. */
  needsArgs?: boolean;
  /** Suggested default args pre-filled when selected. */
  defaultArgs?: string;
}

export interface SqlFunctionCategory {
  label: string;
  functions: SqlFunctionDef[];
}

export const SQL_FUNCTION_CATEGORIES: SqlFunctionCategory[] = [
  {
    label: "String",
    functions: [
      { name: "UPPER" },
      { name: "LOWER" },
      { name: "TRIM" },
      { name: "LTRIM" },
      { name: "RTRIM" },
      { name: "LEN" },
      { name: "DATALENGTH" },
      { name: "REVERSE" },
      { name: "LEFT", needsArgs: true, argsHint: "length", defaultArgs: "10" },
      { name: "RIGHT", needsArgs: true, argsHint: "length", defaultArgs: "10" },
      { name: "SUBSTRING", needsArgs: true, argsHint: "start, length", defaultArgs: "1, 10" },
      { name: "REPLACE", needsArgs: true, argsHint: "'find', 'replace'", defaultArgs: "'a', 'b'" },
      { name: "REPLICATE", needsArgs: true, argsHint: "count", defaultArgs: "2" },
      { name: "CHARINDEX", needsArgs: true, argsHint: "'search'", defaultArgs: "'x'" },
      { name: "PATINDEX", needsArgs: true, argsHint: "'%pattern%'", defaultArgs: "'%x%'" },
      { name: "CONCAT", argsHint: "extra values" },
      { name: "CONCAT_WS", needsArgs: true, argsHint: "'sep', more...", defaultArgs: "'-'" },
      { name: "STUFF", needsArgs: true, argsHint: "start, length, 'insert'", defaultArgs: "1, 0, ''" },
      { name: "TRANSLATE", needsArgs: true, argsHint: "'chars', 'replacements'", defaultArgs: "'ab', 'cd'" },
      { name: "QUOTENAME" },
      { name: "STR", argsHint: "length, decimals" },
      { name: "FORMAT", needsArgs: true, argsHint: "'format'", defaultArgs: "'N2'" },
      { name: "ASCII" },
      { name: "CHAR" },
      { name: "UNICODE" },
      { name: "NCHAR" },
      { name: "SPACE" },
      { name: "SOUNDEX" },
      { name: "DIFFERENCE", needsArgs: true, argsHint: "'compare'", defaultArgs: "''" },
      { name: "STRING_ESCAPE", needsArgs: true, argsHint: "'json'", defaultArgs: "'json'" },
    ],
  },
  {
    label: "Numeric / Math",
    functions: [
      { name: "ABS" },
      { name: "CEILING" },
      { name: "FLOOR" },
      { name: "ROUND", needsArgs: true, argsHint: "decimals", defaultArgs: "2" },
      { name: "SIGN" },
      { name: "SQRT" },
      { name: "SQUARE" },
      { name: "POWER", needsArgs: true, argsHint: "exponent", defaultArgs: "2" },
      { name: "EXP" },
      { name: "LOG", argsHint: "base (optional)" },
      { name: "LOG10" },
      { name: "DEGREES" },
      { name: "RADIANS" },
      { name: "SIN" },
      { name: "COS" },
      { name: "TAN" },
      { name: "ASIN" },
      { name: "ACOS" },
      { name: "ATAN" },
      { name: "ATN2", needsArgs: true, argsHint: "y value", defaultArgs: "1" },
      { name: "COT" },
    ],
  },
  {
    label: "Date & Time",
    functions: [
      { name: "DAY" },
      { name: "MONTH" },
      { name: "YEAR" },
      { name: "DATEPART", needsArgs: true, argsHint: "datepart (year, month...)", defaultArgs: "year" },
      { name: "DATENAME", needsArgs: true, argsHint: "datepart", defaultArgs: "month" },
      { name: "DATEADD", needsArgs: true, argsHint: "datepart, number", defaultArgs: "day, 1" },
      { name: "DATEDIFF", needsArgs: true, argsHint: "datepart, startdate", defaultArgs: "day, GETDATE()" },
      { name: "DATETRUNC", needsArgs: true, argsHint: "datepart", defaultArgs: "month" },
      { name: "EOMONTH", argsHint: "months to add (optional)" },
      { name: "ISDATE" },
    ],
  },
  {
    label: "Conversion",
    functions: [
      { name: "CAST", needsArgs: true, argsHint: "target type", defaultArgs: "VARCHAR(50)" },
      { name: "TRY_CAST", needsArgs: true, argsHint: "target type", defaultArgs: "VARCHAR(50)" },
      { name: "CONVERT", needsArgs: true, argsHint: "target type", defaultArgs: "VARCHAR(50)" },
      { name: "TRY_CONVERT", needsArgs: true, argsHint: "target type", defaultArgs: "VARCHAR(50)" },
    ],
  },
  {
    label: "NULL Handling",
    functions: [
      { name: "ISNULL", needsArgs: true, argsHint: "replacement value", defaultArgs: "''" },
      { name: "COALESCE", needsArgs: true, argsHint: "fallback values", defaultArgs: "''" },
      { name: "NULLIF", needsArgs: true, argsHint: "compare value", defaultArgs: "''" },
      { name: "IIF", needsArgs: true, argsHint: "true value, false value", defaultArgs: "1, 0" },
      { name: "CHOOSE", needsArgs: true, argsHint: "value1, value2...", defaultArgs: "'a', 'b'" },
    ],
  },
  {
    label: "System / Misc",
    functions: [
      { name: "ISNUMERIC" },
      { name: "CHECKSUM" },
      { name: "HASHBYTES", needsArgs: true, argsHint: "'SHA2_256'", defaultArgs: "'SHA2_256'" },
    ],
  },
];

/** Flat lookup by name. */
export const SQL_FUNCTION_MAP: Map<string, SqlFunctionDef> = new Map(
  SQL_FUNCTION_CATEGORIES.flatMap((c) => c.functions.map((f) => [f.name, f]))
);

export const AGGREGATE_OPTIONS: { value: Aggregate; label: string }[] = [
  { value: "COUNT", label: "COUNT" },
  { value: "COUNT_BIG", label: "COUNT_BIG" },
  { value: "SUM", label: "SUM" },
  { value: "AVG", label: "AVG" },
  { value: "MIN", label: "MIN" },
  { value: "MAX", label: "MAX" },
  { value: "STDEV", label: "STDEV" },
  { value: "STDEVP", label: "STDEVP" },
  { value: "VAR", label: "VAR" },
  { value: "VARP", label: "VARP" },
];
