import type {
  CanvasNodeType,
  CanvasState,
  ColumnInfo,
  QueryDocumentV2,
  SchemaResponse,
  TableInfo,
} from "./types";

const VISUAL_JOIN_TYPES = new Set(["INNER", "LEFT", "RIGHT", "FULL"]);
const VISUAL_NODE_TYPES = new Set<CanvasNodeType>([
  "table",
  "cte",
  "temp_table",
  "subquery",
]);

function sameName(a: string, b: string) {
  return a.localeCompare(b, undefined, { sensitivity: "accent" }) === 0;
}

function fallbackColumn(name: string): ColumnInfo {
  return {
    name,
    data_type: "unknown",
    is_nullable: true,
    is_primary_key: false,
    is_identity: false,
  };
}

export function documentToCanvas(
  document: QueryDocumentV2,
  schema: SchemaResponse | null
): {
  canvas: CanvasState;
  tableMeta: Record<string, TableInfo>;
  positions: Record<string, { x: number; y: number }>;
} {
  const nodes = document.nodes.map((node) => ({
    id: node.id,
    type: VISUAL_NODE_TYPES.has(node.type as CanvasNodeType)
      ? (node.type as CanvasNodeType)
      : "table" as const,
    schema: node.schema,
    table: node.table,
    alias: node.alias ?? null,
  }));

  const tableMeta: Record<string, TableInfo> = {};
  for (const node of document.nodes) {
    const live = schema?.tables.find(
      (table) => sameName(table.schema, node.schema) && sameName(table.name, node.table)
    );
    if (live) {
      tableMeta[node.id] = live;
      continue;
    }
    const names = new Set<string>();
    for (const projection of document.projections) {
      if (projection.source_node_id === node.id && projection.source_column && projection.source_column !== "*") {
        names.add(projection.source_column);
      }
    }
    for (const join of document.joins) {
      if (join.source_node === node.id && join.source_column) names.add(join.source_column);
      if (join.target_node === node.id && join.target_column) names.add(join.target_column);
    }
    tableMeta[node.id] = {
      schema: node.schema,
      name: node.table,
      type: "table",
      columns: Array.from(names).map(fallbackColumn),
    };
  }

  const columns = document.projections.flatMap((projection) => {
    if (!projection.source_node_id || !projection.source_column || projection.source_column === "*") {
      return [];
    }
    const directPattern = new RegExp(
      `(?:^|\\.)\\[?${projection.source_column.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\]?$`,
      "i"
    );
    return [{
      node_id: projection.source_node_id,
      column: projection.source_column,
      alias: projection.alias ?? null,
      aggregate: null,
      func: null,
      func_args: null,
      expression: projection.expression,
      projection_id: projection.id,
      source_locked: !directPattern.test(projection.expression.trim()),
    }];
  });

  const joins = document.joins.flatMap((join) => {
    if (!VISUAL_JOIN_TYPES.has(join.join_type)) return [];
    const verifiedPredicates = join.predicates === undefined
      ? join.source_column && join.target_column
        ? [{ source_column: join.source_column, target_column: join.target_column, operator: "=" as const }]
        : []
      : join.predicates;
    const fallback = verifiedPredicates.length === 0;
    return [{
      id: join.id,
      source_node: join.source_node,
      target_node: join.target_node,
      source_column: fallback ? "__node__" : verifiedPredicates[0].source_column,
      target_column: fallback ? "__node__" : verifiedPredicates[0].target_column,
      predicates: fallback
        ? [{ source_column: "__node__", target_column: "__node__", operator: "=" as const }]
        : verifiedPredicates,
      join_type: join.join_type as "INNER" | "LEFT" | "RIGHT" | "FULL",
      condition: join.condition,
      source_locked: true,
    }];
  });

  const positions = Object.fromEntries(
    nodes.map((node, index) => [
      node.id,
      {
        x: 80 + (index % 3) * 330,
        y: 80 + Math.floor(index / 3) * 270,
      },
    ])
  );

  return {
    canvas: {
      nodes,
      joins,
      columns,
      filters: [],
      group_by: [],
      order_by: [],
      distinct: false,
      top: null,
    },
    tableMeta,
    positions,
  };
}
