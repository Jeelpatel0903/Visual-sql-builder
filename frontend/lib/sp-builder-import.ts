import {
  createSpBlock,
  type SpBlock,
  type SpProcedure,
} from "@/components/sp-builder/blocks/block-types";
import type { SpFlowNode, SpFlowResponse } from "@/lib/types";

function splitObjectName(name: string): Pick<SpProcedure, "schema" | "name"> {
  const clean = name.replace(/[\[\]]/g, "");
  const [schema, ...rest] = clean.split(".");
  if (rest.length === 0) return { schema: "dbo", name: schema || "usp_Imported" };
  return { schema: schema || "dbo", name: rest.join(".") || "usp_Imported" };
}

function block(kind: SpBlock["kind"], label: string, props: SpBlock["props"]): SpBlock {
  const base = createSpBlock(kind);
  return {
    ...base,
    label,
    props: { ...base.props, ...props },
  };
}

function firstTable(node: SpFlowNode) {
  return node.tables[0]?.startsWith("#") ? node.tables[0] : node.tables[0] ?? "dbo.TableName";
}

function mapNode(node: SpFlowNode): SpBlock | null {
  const table = firstTable(node);
  switch (node.type) {
    case "source":
    case "select":
    case "output":
      return block("select", node.label, {
        columns: node.type === "output" && node.detail ? node.detail : "*",
        from: table,
        joins: node.detail && node.detail.toUpperCase().includes("JOIN") ? node.detail : "",
        where: "",
      });
    case "filter":
      return block("where", node.label, { condition: node.detail || "1 = 1" });
    case "join":
      return block("join", node.label, {
        tableName: table,
        on: node.detail.replace(/^.*\bON\b/i, "").trim() || "1 = 1",
      });
    case "aggregate":
      return block("group_by", node.label, { columns: node.detail || "Column1" });
    case "sort":
      return block("order_by", node.label, { columns: node.detail || "Column1 ASC" });
    case "temp_table":
      return block("temp_table", node.label, {
        name: table.startsWith("#") ? table : "#Temp",
        columns: node.detail.includes("(") ? node.detail.slice(node.detail.indexOf("(") + 1).replace(/\)\s*$/, "") : "Id INT",
      });
    case "cte":
      return block("cte", node.label, {
        name: node.label.replace(/^.*?:\s*/, "").replace(/[^\w]/g, "_") || "cte_Source",
        query: node.detail || "SELECT 1",
      });
    case "insert":
      return block("insert", node.label, { target: table, valuesSql: node.detail || "SELECT ..." });
    case "update":
      return block("update", node.label, { target: table, setClause: node.detail || "Column1 = Column1", where: "" });
    case "delete":
      return block("delete", node.label, { target: table, where: node.detail.replace(/^.*\bWHERE\b/i, "").trim() });
    case "merge":
      return block("merge", node.label, { target: table, body: node.detail || "-- MERGE body" });
    case "decision":
      return block("if_else", node.label, { condition: node.detail || "1 = 1" });
    case "loop":
      return block("while", node.label, { condition: node.detail || "1 = 1" });
    case "try":
      return block("try_catch", node.label, { trySql: "-- imported TRY body", catchSql: "THROW;" });
    case "catch":
      return block("print", node.label, { message: "CATCH block imported. Review original source." });
    case "exec":
      return block("exec_sp", node.label, {
        procedureName: node.detail.replace(/^EXEC(?:UTE)?\s+/i, "").split(/\s+/)[0] || "dbo.usp_DoWork",
        params: node.detail.replace(/^EXEC(?:UTE)?\s+[\[\]\w.]+/i, "").trim(),
      });
    case "message":
      return block("print", node.label, { message: node.detail || node.label });
    case "transaction":
      if (/rollback/i.test(node.label + " " + node.detail)) return block("rollback", node.label, {});
      if (/commit/i.test(node.label + " " + node.detail)) return block("commit", node.label, {});
      return block("begin_tran", node.label, {});
    default:
      return null;
  }
}

export function procedureFromFlow(name: string, flow: SpFlowResponse): SpProcedure {
  const meta = splitObjectName(name || flow.name);
  const params = flow.params.map((param) =>
    block(param.is_output ? "output_param" : "input_param", param.name, {
      name: param.name,
      dataType: param.data_type,
      defaultValue: param.default ?? "",
    })
  );
  const mapped = flow.nodes
    .filter((node) => !["start", "end", "params"].includes(node.type))
    .map(mapNode)
    .filter(Boolean) as SpBlock[];

  return {
    ...meta,
    blocks: [...params, ...mapped],
  };
}
