import type {
  Completion,
  CompletionContext,
  CompletionResult,
} from "@codemirror/autocomplete";
import type {
  SchemaResponse,
  SnippetDetail,
  TableInfo,
} from "@/lib/types";

const KEYWORDS = [
  "SELECT", "FROM", "WHERE", "JOIN", "INNER JOIN", "LEFT JOIN",
  "RIGHT JOIN", "FULL JOIN", "CROSS JOIN", "ON", "AS", "AND", "OR",
  "NOT", "NULL", "IS NULL", "IS NOT NULL", "IN", "EXISTS", "LIKE",
  "BETWEEN", "GROUP BY", "HAVING", "ORDER BY", "ASC", "DESC",
  "DISTINCT", "TOP", "WITH", "UNION", "UNION ALL", "EXCEPT",
  "INTERSECT", "CASE", "WHEN", "THEN", "ELSE", "END", "OFFSET",
  "FETCH NEXT", "ROWS ONLY",
];

const FUNCTIONS: Array<[string, string]> = [
  ["COUNT", "COUNT(expression | *)"],
  ["SUM", "SUM(numeric_expression)"],
  ["AVG", "AVG(numeric_expression)"],
  ["MIN", "MIN(expression)"],
  ["MAX", "MAX(expression)"],
  ["COALESCE", "COALESCE(expression, …)"],
  ["ISNULL", "ISNULL(check_expression, replacement_value)"],
  ["CAST", "CAST(expression AS data_type)"],
  ["CONVERT", "CONVERT(data_type, expression [, style])"],
  ["DATEADD", "DATEADD(datepart, number, date)"],
  ["DATEDIFF", "DATEDIFF(datepart, startdate, enddate)"],
  ["DATEPART", "DATEPART(datepart, date)"],
  ["STRING_AGG", "STRING_AGG(expression, separator)"],
  ["ROW_NUMBER", "ROW_NUMBER() OVER (…)"],
  ["RANK", "RANK() OVER (…)"],
  ["DENSE_RANK", "DENSE_RANK() OVER (…)"],
  ["LAG", "LAG(expression [, offset [, default]]) OVER (…)"],
  ["LEAD", "LEAD(expression [, offset [, default]]) OVER (…)"],
];

function bracket(value: string): string {
  return `[${value.replaceAll("]", "]]")}]`;
}

function normalizedIdentifier(value: string): string {
  return value.replace(/^\[|\]$/g, "").trim().toLocaleLowerCase();
}

function aliasBindings(source: string, tables: TableInfo[]) {
  const tableMap = new Map(
    tables.map((table) => [
      `${table.schema}.${table.name}`.toLocaleLowerCase(),
      table,
    ])
  );
  const bindings = new Map<string, TableInfo>();
  const pattern = /\b(?:FROM|JOIN)\s+((?:\[[^\]]+\]|[\w#]+)\s*\.\s*(?:\[[^\]]+\]|[\w#]+))(?:\s+(?:AS\s+)?(\[[^\]]+\]|[\w#]+))?/giu;
  for (const match of source.matchAll(pattern)) {
    const parts = match[1].split(".").map(normalizedIdentifier);
    const table = tableMap.get(parts.join("."));
    if (!table) continue;
    const alias = normalizedIdentifier(match[2] || parts.at(-1) || "");
    if (alias) bindings.set(alias, table);
  }
  return bindings;
}

function cteNames(source: string): string[] {
  const names = new Set<string>();
  const pattern = /(?:\bWITH|,)\s*(\[[^\]]+\]|[A-Za-z_][\w$#@]*)\s+AS\s*\(/giu;
  for (const match of source.matchAll(pattern)) {
    names.add(match[1].replace(/^\[|\]$/g, ""));
  }
  return [...names].slice(0, 100);
}

function snippetText(snippet: SnippetDetail): string {
  let value = snippet.payload.source;
  for (const placeholder of [...snippet.payload.placeholders].sort(
    (left, right) => left.order - right.order
  )) {
    const replacement = placeholder.default || placeholder.choices[0] || placeholder.name;
    value = value.replaceAll(`\${${placeholder.name}}`, replacement);
  }
  return value.replaceAll(snippet.payload.final_cursor_marker || "$0", "");
}

function columnCompletions(table: TableInfo, detail: string): Completion[] {
  return table.columns.map((column) => ({
    label: column.name,
    displayLabel: column.name,
    type: "property",
    detail: `${column.data_type}${column.is_nullable ? " · nullable" : ""} · ${detail}`,
    apply: bracket(column.name),
    boost: column.is_primary_key ? 20 : 0,
  }));
}

function followsSourceKeyword(source: string, offset: number): boolean {
  const prefix = source.slice(Math.max(0, offset - 80), offset);
  return /\b(?:FROM|JOIN|APPLY)\s+(?:[\w.[\]]*)$/iu.test(prefix);
}

export interface SqlCompletionOptions {
  schema: SchemaResponse | null;
  snippets: SnippetDetail[];
  catalogState: "current catalog" | "quick catalogue" | "stale snapshot" | "unavailable";
  expectedContextGeneration: number;
  getContextGeneration: () => number;
}

export function createSqlCompletionSource(options: SqlCompletionOptions) {
  return async (
    context: CompletionContext
  ): Promise<CompletionResult | null> => {
    const token = context.matchBefore(/(?:\[[^\]]*|[@#\w.]*)$/u);
    if (!token || (token.from === token.to && !context.explicit)) return null;
    const source = context.state.doc.toString();
    const before = source.slice(0, context.pos);
    const qualifierMatch = before.match(/(\[[^\]]+\]|[\w#]+)\.([\w[]*)$/u);
    const schema = options.schema;
    const tables = schema?.tables ?? [];
    const contextStillCurrent = () => (
      options.expectedContextGeneration === options.getContextGeneration()
    );
    if (!contextStillCurrent()) return null;

    let completions: Completion[] = [];
    if (qualifierMatch) {
      const qualifier = normalizedIdentifier(qualifierMatch[1]);
      const bindings = aliasBindings(source, tables);
      const table = bindings.get(qualifier)
        ?? tables.find(
          (item) => item.name.toLocaleLowerCase() === qualifier
        );
      if (table) {
        completions = columnCompletions(table, options.catalogState);
      }
    } else if (followsSourceKeyword(source, token.from)) {
      completions = [
        ...tables.slice(0, 5_000).map((table) => ({
          label: `${table.schema}.${table.name}`,
          displayLabel: `${table.schema}.${table.name}`,
          type: table.type === "view" ? "interface" : "class",
          detail: options.catalogState,
          apply: `${bracket(table.schema)}.${bracket(table.name)}`,
        })),
        ...cteNames(source).map((name) => ({
          label: name,
          type: "type",
          detail: "lexically visible CTE",
          apply: bracket(name),
        })),
      ];
    } else {
      const bindings = aliasBindings(source, tables);
      const ambiguousCounts = new Map<string, number>();
      for (const table of bindings.values()) {
        for (const column of table.columns) {
          const key = column.name.toLocaleLowerCase();
          ambiguousCounts.set(key, (ambiguousCounts.get(key) ?? 0) + 1);
        }
      }
      const columns: Completion[] = [];
      for (const [alias, table] of bindings) {
        for (const column of table.columns) {
          const ambiguous = (ambiguousCounts.get(column.name.toLocaleLowerCase()) ?? 0) > 1;
          columns.push({
            label: ambiguous ? `${alias}.${column.name}` : column.name,
            displayLabel: ambiguous ? `${alias}.${column.name}` : column.name,
            type: "property",
            detail: `${table.schema}.${table.name} · ${column.data_type} · ${options.catalogState}`,
            apply: ambiguous
              ? `${bracket(alias)}.${bracket(column.name)}`
              : bracket(column.name),
            boost: column.is_primary_key ? 15 : 0,
          });
        }
      }
      completions = [
        ...columns.slice(0, 5_000),
        ...KEYWORDS.map((keyword) => ({
          label: keyword,
          type: "keyword",
          detail: "T-SQL keyword",
        })),
        ...FUNCTIONS.map(([name, signature]) => ({
          label: name,
          type: "function",
          detail: signature,
          apply: `${name}()`,
        })),
        ...cteNames(source).map((name) => ({
          label: name,
          type: "type",
          detail: "lexically visible CTE",
          apply: bracket(name),
        })),
        ...options.snippets.map((snippet) => ({
          label: snippet.name,
          type: "text",
          detail: `personal snippet · ${snippet.description}`,
          apply: snippetText(snippet),
          boost: 25,
        })),
      ];
    }
    if (!contextStillCurrent()) return null;
    return {
      from: qualifierMatch
        ? context.pos - qualifierMatch[2].length
        : token.from,
      options: completions.slice(0, 5_000),
      validFor: /^[\w$#@.[\]]*$/u,
    };
  };
}
