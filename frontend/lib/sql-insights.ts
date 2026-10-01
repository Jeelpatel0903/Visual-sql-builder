import type {
  CanvasJoin,
  CanvasNode,
  CanvasState,
  ColumnInfo,
  ForeignKeyInfo,
  RelationshipInfo,
  RunQueryResponse,
  SchemaResponse,
  SpFlowResponse,
  TableInfo,
} from "@/lib/types";

export type InsightSeverity = "info" | "warning" | "danger";

export interface InsightIssue {
  severity: InsightSeverity;
  title: string;
  detail: string;
}

export interface JoinSuggestion {
  id: string;
  source_node: string;
  source_column: string;
  target_node: string;
  target_column: string;
  join_type: "INNER" | "LEFT" | "RIGHT" | "FULL";
  confidence: "verified" | "strong" | "review";
  score: number;
  evidence: "database_foreign_key" | "key_name_match";
  explanation: string;
  alternatives: Array<"INNER" | "LEFT">;
  can_apply: boolean;
  ambiguous: boolean;
  reason: string;
  source_table: string;
  target_table: string;
  source_role?: "PK" | "FK";
  target_role?: "PK" | "FK";
  condition: string;
  predicates: Array<{ source_column: string; target_column: string; operator: "=" }>;
}

function fkMatchesNode(fkSchema: string, fkTable: string, node: CanvasNode) {
  return (
    fkSchema.toLowerCase() === node.schema.toLowerCase() &&
    fkTable.toLowerCase() === node.table.toLowerCase()
  );
}

function connected(joins: CanvasJoin[], start: string, target: string) {
  const queue = [start];
  const seen = new Set(queue);
  while (queue.length) {
    const current = queue.shift()!;
    if (current === target) return true;
    for (const join of joins) {
      const next = join.source_node === current
        ? join.target_node
        : join.target_node === current ? join.source_node : null;
      if (next && !seen.has(next)) {
        seen.add(next);
        queue.push(next);
      }
    }
  }
  return false;
}

function groupedRelationships(schema: SchemaResponse | null): RelationshipInfo[] {
  if (schema?.relationships?.length) return schema.relationships;
  const groups = new Map<string, RelationshipInfo>();
  for (const fk of schema?.foreign_keys ?? []) {
    const key = [fk.name, fk.from_schema, fk.from_table, fk.to_schema, fk.to_table]
      .map((part) => part.toLocaleLowerCase()).join("|");
    const current = groups.get(key) ?? {
      id: `${fk.from_schema}.${fk.from_table}.${fk.name}`,
      name: fk.name,
      from_schema: fk.from_schema,
      from_table: fk.from_table,
      to_schema: fk.to_schema,
      to_table: fk.to_table,
      column_mappings: [],
      source_nullable: false,
      source_unique: false,
      target_unique: true,
      trusted: true,
      cardinality: "many_to_one" as const,
      evidence: "database_foreign_key" as const,
    };
    current.column_mappings.push({
      ordinal: current.column_mappings.length + 1,
      from_column: fk.from_column,
      to_column: fk.to_column,
    });
    groups.set(key, current);
  }
  return Array.from(groups.values());
}

function normalize(value: string) {
  return value.replace(/[^a-z0-9]/gi, "").toLocaleLowerCase();
}

function singular(value: string) {
  const normalized = normalize(value);
  if (normalized.endsWith("ies") && normalized.length > 3) return `${normalized.slice(0, -3)}y`;
  if (normalized.endsWith("ses") && normalized.length > 3) return normalized.slice(0, -2);
  if (normalized.endsWith("s") && !normalized.endsWith("ss")) return normalized.slice(0, -1);
  return normalized;
}

function compatibleTypes(left: ColumnInfo, right: ColumnInfo) {
  if (left.data_type.toLocaleLowerCase() !== right.data_type.toLocaleLowerCase()) return false;
  if (
    left.max_length != null && right.max_length != null &&
    left.max_length !== right.max_length
  ) return false;
  if (
    left.numeric_precision != null && right.numeric_precision != null &&
    left.numeric_precision !== right.numeric_precision
  ) return false;
  if (
    left.numeric_scale != null && right.numeric_scale != null &&
    left.numeric_scale !== right.numeric_scale
  ) return false;
  return true;
}

function qualified(node: CanvasNode) {
  return `${node.schema}.${node.table}`;
}

interface HeuristicCandidate {
  child: CanvasNode;
  parent: CanvasNode;
  childColumn: ColumnInfo;
  parentColumn: ColumnInfo;
  score: number;
  reason: string;
}

function heuristicCandidates(
  left: CanvasNode,
  right: CanvasNode,
  tableMeta: Record<string, TableInfo>
): HeuristicCandidate[] {
  const output: HeuristicCandidate[] = [];
  const directions: Array<[CanvasNode, CanvasNode]> = [[left, right], [right, left]];
  for (const [child, parent] of directions) {
    const childColumns = tableMeta[child.id]?.columns ?? [];
    const parentColumns = tableMeta[parent.id]?.columns ?? [];
    for (const parentColumn of parentColumns) {
      if (!parentColumn.is_primary_key && !parentColumn.is_unique) continue;
      for (const childColumn of childColumns) {
        if (!compatibleTypes(childColumn, parentColumn)) continue;
        const childName = normalize(childColumn.name);
        const parentName = normalize(parentColumn.name);
        const tableKeyName = `${singular(parent.table)}${parentName}`;
        if (childName === tableKeyName && childName !== "id") {
          output.push({ child, parent, childColumn, parentColumn, score: 86, reason: "The foreign-key style column name matches this table key." });
        } else if (childName === parentName && childName !== "id") {
          output.push({ child, parent, childColumn, parentColumn, score: 74, reason: "A non-generic key name and SQL type match." });
        }
      }
    }
  }
  return output.sort((a, b) => b.score - a.score);
}

export function suggestJoins(
  schema: SchemaResponse | null,
  nodes: CanvasNode[],
  tableMeta: Record<string, TableInfo>,
  joins: CanvasJoin[]
): JoinSuggestion[] {
  const suggestions: JoinSuggestion[] = [];
  if (nodes.length < 2) return suggestions;
  const relationships = groupedRelationships(schema);
  const connectedNodes = new Set(joins.flatMap((join) => [join.source_node, join.target_node]));

  for (let i = 0; i < nodes.length; i += 1) {
    for (let j = i + 1; j < nodes.length; j += 1) {
      const left = nodes[i];
      const right = nodes[j];
      if (connected(joins, left.id, right.id)) continue;

      const anchor = connectedNodes.has(right.id) && !connectedNodes.has(left.id) ? right : left;
      const other = anchor.id === left.id ? right : left;

      const relationship = relationships.find(
        (item) =>
          (fkMatchesNode(item.from_schema, item.from_table, left) &&
            fkMatchesNode(item.to_schema, item.to_table, right)) ||
          (fkMatchesNode(item.from_schema, item.from_table, right) &&
            fkMatchesNode(item.to_schema, item.to_table, left))
      );

      if (relationship) {
        const anchorIsChild = fkMatchesNode(relationship.from_schema, relationship.from_table, anchor);
        const joinType = anchorIsChild && !relationship.source_nullable && relationship.trusted
          ? "INNER" as const
          : "LEFT" as const;
        const mappings = relationship.column_mappings
          .slice().sort((a, b) => a.ordinal - b.ordinal)
          .map((mapping) => ({
            source_column: anchorIsChild ? mapping.from_column : mapping.to_column,
            target_column: anchorIsChild ? mapping.to_column : mapping.from_column,
            operator: "=" as const,
          }));
        const condition = mappings.map((mapping) =>
          `${qualified(anchor)}.${mapping.source_column} = ${qualified(other)}.${mapping.target_column}`
        ).join(" AND ");
        const explanation = anchorIsChild
          ? joinType === "LEFT"
            ? `Keep every ${anchor.table} row; its relationship key allows NULL or is not trusted.`
            : `Every ${anchor.table} relationship key is required and verified by the database.`
          : `Keep every ${anchor.table} row because a matching ${other.table} row may not exist.`;
        suggestions.push({
          id: relationship.id,
          source_node: anchor.id,
          source_column: mappings[0].source_column,
          target_node: other.id,
          target_column: mappings[0].target_column,
          predicates: mappings,
          join_type: joinType,
          confidence: relationship.trusted ? "verified" : "review",
          score: relationship.trusted ? 100 : 82,
          evidence: "database_foreign_key",
          explanation,
          alternatives: joinType === "INNER" ? ["INNER", "LEFT"] : ["LEFT", "INNER"],
          can_apply: relationship.trusted,
          ambiguous: false,
          reason: `Database relationship ${relationship.name}`,
          source_table: qualified(anchor),
          target_table: qualified(other),
          source_role: anchorIsChild ? "FK" : "PK",
          target_role: anchorIsChild ? "PK" : "FK",
          condition,
        });
        continue;
      }

      const candidates = heuristicCandidates(left, right, tableMeta);
      const candidate = candidates[0];
      if (candidate) {
        const tied = candidates.filter((item) => item.score === candidate.score).length > 1;
        const anchorIsChild = candidate.child.id === anchor.id;
        const sourceColumn = anchorIsChild ? candidate.childColumn : candidate.parentColumn;
        const targetColumn = anchorIsChild ? candidate.parentColumn : candidate.childColumn;
        const joinType = anchorIsChild && !candidate.childColumn.is_nullable ? "INNER" as const : "LEFT" as const;
        suggestions.push({
          id: `inferred:${anchor.id}:${sourceColumn.name}:${other.id}:${targetColumn.name}`,
          source_node: anchor.id,
          source_column: sourceColumn.name,
          target_node: other.id,
          target_column: targetColumn.name,
          predicates: [{ source_column: sourceColumn.name, target_column: targetColumn.name, operator: "=" }],
          join_type: joinType,
          confidence: tied || candidate.score < 80 ? "review" : "strong",
          score: candidate.score,
          evidence: "key_name_match",
          explanation: tied
            ? "More than one key has the same evidence. Review the columns before applying a join."
            : `${candidate.reason} ${joinType === "LEFT" ? `Keep every ${anchor.table} row because the relationship may be missing.` : "The key is required."}`,
          alternatives: joinType === "INNER" ? ["INNER", "LEFT"] : ["LEFT", "INNER"],
          can_apply: !tied && candidate.score >= 80,
          ambiguous: tied,
          reason: candidate.reason,
          source_table: qualified(anchor),
          target_table: qualified(other),
          source_role: anchorIsChild ? "FK" : "PK",
          target_role: anchorIsChild ? "PK" : "FK",
          condition: `${qualified(anchor)}.${sourceColumn.name} = ${qualified(other)}.${targetColumn.name}`,
        });
      }
    }
  }

  return suggestions.sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
}

export function explainCanvas(canvas: CanvasState, schema?: SchemaResponse | null): string[] {
  if (canvas.nodes.length === 0) return ["No tables are on the canvas yet."];
  const lines: string[] = [];
  const tableNames = canvas.nodes.map((node) => `${node.schema}.${node.table}`);
  lines.push(`Reads data from ${tableNames.join(", ")}.`);
  if (canvas.joins.length > 0) {
    lines.push(`Combines tables using ${canvas.joins.length} join(s).`);
  }
  if (canvas.filters.length > 0) {
    lines.push(`Applies ${canvas.filters.length} filter condition(s).`);
  }
  if (canvas.group_by.length > 0) {
    lines.push(`Groups rows by ${canvas.group_by.length} column(s).`);
  }
  if (canvas.order_by.length > 0) {
    lines.push(`Sorts the final result by ${canvas.order_by.length} column(s).`);
  }
  if (canvas.columns.length > 0) {
    lines.push(`Returns ${canvas.columns.length} selected output column(s).`);
  } else {
    lines.push("Returns all columns because no output columns are selected.");
  }
  if (canvas.top) {
    lines.push(`Limits output to TOP ${canvas.top} row(s).`);
  }
  if (schema) {
    const fkCount = schema.foreign_keys.filter((fk) =>
      canvas.nodes.some(
        (node) =>
          fkMatchesNode(fk.from_schema, fk.from_table, node) ||
          fkMatchesNode(fk.to_schema, fk.to_table, node)
      )
    ).length;
    if (fkCount > 0) lines.push(`${fkCount} database relationship(s) touch these tables.`);
  }
  return lines;
}

export function analyzeSqlRisk(
  sql: string,
  canvas: CanvasState,
  warnings: string[] = [],
  results?: RunQueryResponse | null
): InsightIssue[] {
  const text = sql.trim().toLowerCase();
  const issues: InsightIssue[] = [];

  for (const warning of warnings) {
    issues.push({ severity: "warning", title: "Builder warning", detail: warning });
  }

  if (!text) {
    issues.push({ severity: "info", title: "No SQL yet", detail: "Build a query to see risk checks." });
    return issues;
  }

  if (/\b(delete|update|insert|merge|truncate|drop|alter)\b/i.test(sql)) {
    issues.push({
      severity: "danger",
      title: "Write operation detected",
      detail: "Execution safety mode should block this unless explicitly reviewed.",
    });
  }

  if (/\bexec(?:ute)?\b/i.test(sql)) {
    issues.push({
      severity: "danger",
      title: "Stored procedure execution",
      detail: "Procedure bodies can change data. Run only after reviewing parameters and source.",
    });
  }

  if (canvas.nodes.length > 1 && canvas.joins.length === 0) {
    issues.push({
      severity: "warning",
      title: "Multiple tables without joins",
      detail: "This can create a large Cartesian result.",
    });
  }

  if (/\bcross\s+join\b/i.test(sql)) {
    issues.push({
      severity: "warning",
      title: "CROSS JOIN detected",
      detail: "Confirm this is intentional; it can multiply rows quickly.",
    });
  }

  if (!/\bwhere\b/i.test(sql) && canvas.nodes.length > 0) {
    issues.push({
      severity: "warning",
      title: "No WHERE filter",
      detail: "Large tables may scan many rows. Add filters or TOP for preview work.",
    });
  }

  if (!/\btop\s+\(?\d+/i.test(sql) && !/\boffset\b/i.test(sql)) {
    issues.push({
      severity: "info",
      title: "No row limit",
      detail: "Consider TOP while exploring data.",
    });
  }

  if (results?.truncated) {
    issues.push({
      severity: "info",
      title: "Result truncated",
      detail: "The backend stopped after the configured row limit.",
    });
  }

  if (issues.length === 0) {
    issues.push({
      severity: "info",
      title: "No major risk detected",
      detail: "The current SQL looks read-only and constrained.",
    });
  }
  return issues;
}

export function performanceInsights(
  canvas: CanvasState,
  sql: string,
  results?: RunQueryResponse | null
): string[] {
  const notes: string[] = [];
  if (canvas.joins.length >= 4) {
    notes.push("Many joins can be expensive. Check indexes on join columns.");
  }
  if (canvas.filters.length === 0) {
    notes.push("No filters are applied. Add date/status filters for faster previews.");
  }
  if (canvas.order_by.length > 0 && !canvas.top) {
    notes.push("ORDER BY without TOP can sort a large result set.");
  }
  if (/\blike\s+'%/i.test(sql)) {
    notes.push("Leading wildcard LIKE can prevent index seeks.");
  }
  if (results) {
    notes.push(`Last run returned ${results.row_count} row(s) in ${results.elapsed_ms} ms.`);
  }
  return notes.length ? notes : ["No obvious performance concern from the current builder state."];
}

export function dependencySummary(
  schema: SchemaResponse | null,
  selectedName: string | null
): { incoming: ForeignKeyInfo[]; outgoing: ForeignKeyInfo[] } {
  if (!schema || !selectedName) return { incoming: [], outgoing: [] };
  const [schemaName, ...tableParts] = selectedName.split(".");
  const tableName = tableParts.join(".");
  return {
    incoming: schema.foreign_keys.filter(
      (fk) =>
        fk.to_schema.toLowerCase() === schemaName.toLowerCase() &&
        fk.to_table.toLowerCase() === tableName.toLowerCase()
    ),
    outgoing: schema.foreign_keys.filter(
      (fk) =>
        fk.from_schema.toLowerCase() === schemaName.toLowerCase() &&
        fk.from_table.toLowerCase() === tableName.toLowerCase()
    ),
  };
}

export function generateDocumentation(
  title: string,
  kind: string,
  flow?: SpFlowResponse | null,
  source?: string | null
): string {
  const lines = [`# ${title}`, "", `Type: ${kind}`, ""];
  if (flow) {
    const tables = Array.from(new Set(flow.nodes.flatMap((node) => node.tables))).filter(Boolean);
    lines.push(`Steps: ${flow.nodes.length}`);
    lines.push(`Parameters: ${flow.params.length || 0}`);
    lines.push(`Tables touched: ${tables.length ? tables.join(", ") : "None detected"}`);
    lines.push("");
    lines.push("## Flow");
    for (const node of flow.nodes) {
      lines.push(`- ${node.label}${node.detail ? ` (${node.detail.slice(0, 120)})` : ""}`);
    }
  }
  if (source) {
    lines.push("");
    lines.push("## Source Summary");
    lines.push(`Source length: ${source.length} characters`);
    if (/\bif\b/i.test(source)) lines.push("- Contains conditional logic.");
    if (/\bwhile\b/i.test(source)) lines.push("- Contains loop logic.");
    if (/\b#\w+/.test(source)) lines.push("- Uses temporary tables.");
  }
  return lines.join("\n");
}
