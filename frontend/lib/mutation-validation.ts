import type {
  DataMutationColumn,
  DataMutationFilter,
} from "@/lib/types";

const INTEGER_TYPES = new Set(["tinyint", "smallint", "int", "bigint"]);
const DECIMAL_TYPES = new Set(["decimal", "numeric", "money", "smallmoney"]);
const FLOAT_TYPES = new Set(["float", "real"]);
const DATE_TYPES = new Set(["date", "datetime", "datetime2", "smalldatetime", "datetimeoffset", "time"]);
const BINARY_TYPES = new Set(["binary", "varbinary", "image"]);
const STRING_TYPES = new Set(["char", "varchar", "nchar", "nvarchar", "text", "ntext"]);

function invalid(column: DataMutationColumn) {
  return `${column.name} is not a valid ${column.data_type} value.`;
}

function isCalendarDate(value: string) {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return false;
  const parsed = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return parsed.getUTCFullYear() === Number(match[1]) &&
    parsed.getUTCMonth() === Number(match[2]) - 1 &&
    parsed.getUTCDate() === Number(match[3]);
}

function isClockTime(value: string) {
  const match = value.match(/^(\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,7})?)?$/);
  return Boolean(
    match &&
    Number(match[1]) <= 23 &&
    Number(match[2]) <= 59 &&
    Number(match[3] ?? 0) <= 59
  );
}

export function validateMutationValue(
  value: unknown,
  column: DataMutationColumn,
  isNull = false
): string | null {
  if (isNull || value === null) {
    return column.is_nullable ? null : `${column.name} does not allow NULL.`;
  }
  const text = String(value);
  const normalizedType = column.data_type.toLocaleLowerCase();
  if (
    STRING_TYPES.has(normalizedType) &&
    column.max_length != null &&
    text.length > column.max_length
  ) {
    return `${column.name} exceeds its maximum length of ${column.max_length}.`;
  }
  if (INTEGER_TYPES.has(normalizedType) && !/^[+-]?\d+$/.test(text.trim())) {
    return invalid(column);
  }
  if (INTEGER_TYPES.has(normalizedType)) {
    const converted = BigInt(text.trim());
    const bounds: Record<string, [bigint, bigint]> = {
      tinyint: [BigInt("0"), BigInt("255")],
      smallint: [BigInt("-32768"), BigInt("32767")],
      int: [BigInt("-2147483648"), BigInt("2147483647")],
      bigint: [
        BigInt("-9223372036854775808"),
        BigInt("9223372036854775807"),
      ],
    };
    if (converted < bounds[normalizedType][0] || converted > bounds[normalizedType][1]) {
      return `${column.name} is outside the range for ${column.data_type}.`;
    }
  }
  if (DECIMAL_TYPES.has(normalizedType)) {
    const match = text.trim().match(/^[+-]?(\d+)(?:\.(\d+))?$/);
    if (!match) return invalid(column);
    const integerDigits = match[1].replace(/^0+(?=\d)/, "").length;
    const fractionDigits = match[2]?.length ?? 0;
    if (column.numeric_scale != null && fractionDigits > column.numeric_scale) {
      return `${column.name} accepts at most ${column.numeric_scale} decimal places.`;
    }
    if (
      column.numeric_precision != null &&
      integerDigits + fractionDigits > column.numeric_precision
    ) {
      return `${column.name} exceeds precision ${column.numeric_precision}.`;
    }
  }
  if (
    FLOAT_TYPES.has(normalizedType) &&
    (text.trim() === "" || !Number.isFinite(Number(text)))
  ) {
    return invalid(column);
  }
  if (
    normalizedType === "bit" &&
    !["0", "1", "true", "false", "yes", "no", "on", "off"].includes(
      text.trim().toLocaleLowerCase()
    )
  ) {
    return invalid(column);
  }
  if (
    normalizedType === "uniqueidentifier" &&
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
      text.trim()
    )
  ) {
    return invalid(column);
  }
  if (DATE_TYPES.has(normalizedType)) {
    const candidate = text.trim();
    const valid = normalizedType === "time"
      ? isClockTime(candidate)
      : normalizedType === "date"
        ? isCalendarDate(candidate)
        : isCalendarDate(candidate.slice(0, 10)) &&
          candidate.includes("T") &&
          !Number.isNaN(Date.parse(candidate));
    if (!valid) return invalid(column);
  }
  if (BINARY_TYPES.has(normalizedType)) {
    const candidate = text.trim().replace(/^0x/i, "");
    if (candidate.length % 2 !== 0 || !/^[0-9a-f]*$/i.test(candidate)) {
      return `${column.name} must be an even-length hexadecimal value.`;
    }
    if (column.max_length != null && candidate.length / 2 > column.max_length) {
      return `${column.name} exceeds its maximum length of ${column.max_length} bytes.`;
    }
  }
  return null;
}

export function validateMutationFilters(
  filters: DataMutationFilter[],
  columns: DataMutationColumn[]
): string | null {
  if (filters.length === 0) {
    return "Add at least one filter. Unrestricted changes are not allowed.";
  }
  const byName = new Map(
    columns.map((column) => [column.name.toLocaleLowerCase(), column])
  );
  for (const filter of filters) {
    const column = byName.get(filter.column.toLocaleLowerCase());
    if (!column) return `${filter.column} is not available on this table.`;
    if (filter.operator === "IS NULL" || filter.operator === "IS NOT NULL") continue;
    const values = filter.operator === "IN" || filter.operator === "NOT IN"
      ? String(filter.value ?? "").split(",").map((value) => value.trim()).filter(Boolean)
      : [filter.value];
    if (values.length === 0 || values.some((value) => value == null || String(value).trim() === "")) {
      return `${filter.operator} on ${filter.column} requires a value.`;
    }
    for (const value of values) {
      const error = validateMutationValue(value, { ...column, is_nullable: false });
      if (error) return error;
    }
    if (filter.operator === "BETWEEN") {
      if (filter.value2 == null || String(filter.value2).trim() === "") {
        return `BETWEEN on ${filter.column} requires two values.`;
      }
      const error = validateMutationValue(
        filter.value2,
        { ...column, is_nullable: false }
      );
      if (error) return error;
    }
  }
  return null;
}
