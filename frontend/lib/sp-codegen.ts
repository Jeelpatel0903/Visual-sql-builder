import type { SpBlock, SpProcedure } from "@/components/sp-builder/blocks/block-types";

function value(block: SpBlock, key: string, fallback = ""): string {
  const raw = block.props[key];
  if (raw === null || raw === undefined) return fallback;
  return String(raw);
}

function lines(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.trimEnd())
    .filter((line) => line.length > 0);
}

function indent(text: string, level = 1): string {
  const pad = "    ".repeat(level);
  return lines(text)
    .map((line) => `${pad}${line}`)
    .join("\n");
}

function ensureAt(name: string) {
  const clean = name.trim();
  if (!clean) return "@Value";
  return clean.startsWith("@") ? clean : `@${clean}`;
}

function paramLine(block: SpBlock): string {
  const name = ensureAt(value(block, "name", "@Param"));
  const type = value(block, "dataType", "INT");
  const defaultValue = value(block, "defaultValue");
  const output = block.kind === "output_param" ? " OUTPUT" : "";
  return `${name} ${type}${defaultValue ? ` = ${defaultValue}` : ""}${output}`;
}

function declareLine(block: SpBlock): string {
  if (block.kind === "table_var") {
    return `DECLARE ${ensureAt(value(block, "name", "@Rows"))} TABLE (\n${indent(value(block, "columns", "Id INT"), 1)}\n);`;
  }
  return `DECLARE ${ensureAt(value(block, "name", "@value"))} ${value(block, "dataType", "INT")}${
    value(block, "defaultValue") ? ` = ${value(block, "defaultValue")}` : ""
  };`;
}

function emitSelect(block: SpBlock): string {
  const top = value(block, "top");
  const columns = value(block, "columns", "*");
  const from = value(block, "from", "dbo.TableName");
  const alias = value(block, "alias");
  const joins = value(block, "joins");
  const where = value(block, "where");
  const groupBy = value(block, "groupBy");
  const having = value(block, "having");
  const orderBy = value(block, "orderBy");

  const out = [`SELECT${top ? ` TOP (${top})` : ""}`];
  out.push(indent(columns.split(",").map((part) => part.trim()).join(",\n"), 1));
  out.push(`FROM ${from}${alias ? ` AS ${alias}` : ""}`);
  if (joins) out.push(joins);
  if (where) out.push(`WHERE ${where}`);
  if (groupBy) out.push(`GROUP BY ${groupBy}`);
  if (having) out.push(`HAVING ${having}`);
  if (orderBy) out.push(`ORDER BY ${orderBy}`);
  return `${out.join("\n")};`;
}

function emitChildren(blocks: SpBlock[] | undefined, level: number): string {
  const body = (blocks ?? []).map((child) => emitBlock(child, level)).filter(Boolean);
  return body.length ? body.join("\n") : `${"    ".repeat(level)}-- add nested blocks here`;
}

export function emitBlock(block: SpBlock, level = 1): string {
  const pad = "    ".repeat(level);
  switch (block.kind) {
    case "input_param":
    case "output_param":
    case "local_var":
    case "table_var":
    case "real_table":
      return "";
    case "temp_table":
      return `${pad}CREATE TABLE ${value(block, "name", "#Temp")} (\n${indent(value(block, "columns", "Id INT"), level + 1)}\n${pad});`;
    case "cte":
      return `${pad}WITH ${value(block, "name", "cte_Source")} AS (\n${indent(value(block, "query", "SELECT 1"), level + 1)}\n${pad})`;
    case "subquery":
      return `${pad}-- Subquery ${value(block, "alias", "sq")}:\n${indent(value(block, "query", "SELECT 1"), level)}`;
    case "select":
      return indent(emitSelect(block), level);
    case "insert": {
      const columns = value(block, "columns");
      return `${pad}INSERT INTO ${value(block, "target", "dbo.TableName")}${columns ? ` (${columns})` : ""}\n${indent(value(block, "valuesSql", "VALUES (NULL)"), level)};`;
    }
    case "update":
      return `${pad}UPDATE ${value(block, "target", "dbo.TableName")}\n${pad}SET ${value(block, "setClause", "Column1 = @Value")}${
        value(block, "where") ? `\n${pad}WHERE ${value(block, "where")}` : ""
      };`;
    case "delete":
      return `${pad}DELETE FROM ${value(block, "target", "dbo.TableName")}${
        value(block, "where") ? `\n${pad}WHERE ${value(block, "where")}` : ""
      };`;
    case "merge":
      return `${pad}MERGE ${value(block, "target", "dbo.Target")} AS Target\n${pad}USING ${value(block, "source", "dbo.Source")} AS Source\n${pad}ON ${value(block, "on", "Target.Id = Source.Id")}\n${indent(value(block, "body", "-- WHEN MATCHED THEN ..."), level)};`;
    case "join":
      return `${pad}${value(block, "joinType", "INNER")} JOIN ${value(block, "tableName", "dbo.OtherTable")}${
        value(block, "alias") ? ` AS ${value(block, "alias")}` : ""
      } ON ${value(block, "on", "1 = 1")}`;
    case "where":
      return `${pad}WHERE ${value(block, "condition", "1 = 1")}`;
    case "group_by":
      return `${pad}GROUP BY ${value(block, "columns", "Column1")}`;
    case "having":
      return `${pad}HAVING ${value(block, "condition", "COUNT(*) > 0")}`;
    case "order_by":
      return `${pad}ORDER BY ${value(block, "columns", "CreatedOn DESC")}`;
    case "case_when":
      return `${pad}${value(block, "expression", "CASE WHEN 1 = 1 THEN 1 ELSE 0 END")}`;
    case "if_else": {
      const thenSql = value(block, "thenSql");
      const elseSql = value(block, "elseSql");
      const thenBody = (block.children?.length ?? 0) > 0 ? emitChildren(block.children, level + 1) : indent(thenSql || "-- then statements", level + 1);
      const elseBody = (block.elseChildren?.length ?? 0) > 0 ? emitChildren(block.elseChildren, level + 1) : indent(elseSql || "-- else statements", level + 1);
      return `${pad}IF ${value(block, "condition", "1 = 1")}\n${pad}BEGIN\n${thenBody}\n${pad}END\n${pad}ELSE\n${pad}BEGIN\n${elseBody}\n${pad}END`;
    }
    case "while": {
      const body = (block.children?.length ?? 0) > 0 ? emitChildren(block.children, level + 1) : indent(value(block, "bodySql", "-- loop body"), level + 1);
      return `${pad}WHILE ${value(block, "condition", "1 = 1")}\n${pad}BEGIN\n${body}\n${pad}END`;
    }
    case "return":
      return `${pad}RETURN${value(block, "value") ? ` ${value(block, "value")}` : ""};`;
    case "goto_label":
      return `${value(block, "name", "ExitLabel")}:`;
    case "goto":
      return `${pad}GOTO ${value(block, "label", "ExitLabel")};`;
    case "break":
      return `${pad}BREAK;`;
    case "continue":
      return `${pad}CONTINUE;`;
    case "try_catch": {
      const tryBody = (block.children?.length ?? 0) > 0 ? emitChildren(block.children, level + 1) : indent(value(block, "trySql", "-- risky statements"), level + 1);
      const catchBody = (block.elseChildren?.length ?? 0) > 0 ? emitChildren(block.elseChildren, level + 1) : indent(value(block, "catchSql", "THROW;"), level + 1);
      return `${pad}BEGIN TRY\n${tryBody}\n${pad}END TRY\n${pad}BEGIN CATCH\n${catchBody}\n${pad}END CATCH;`;
    }
    case "raiserror":
      return `${pad}RAISERROR('${value(block, "message", "Error").replace(/'/g, "''")}', ${value(block, "severity", "16")}, ${value(block, "state", "1")});`;
    case "throw":
      return value(block, "errorNumber")
        ? `${pad}THROW ${value(block, "errorNumber", "50001")}, ${value(block, "message", "'Error'")}, ${value(block, "state", "1")};`
        : `${pad}THROW;`;
    case "begin_tran":
      return `${pad}BEGIN TRANSACTION${value(block, "name") ? ` ${value(block, "name")}` : ""};`;
    case "commit":
      return `${pad}COMMIT${value(block, "name") ? ` TRANSACTION ${value(block, "name")}` : ""};`;
    case "rollback":
      return `${pad}ROLLBACK${value(block, "name") ? ` TRANSACTION ${value(block, "name")}` : ""};`;
    case "savepoint":
      return `${pad}SAVE TRANSACTION ${value(block, "name", "BeforeStep")};`;
    case "exec_sp":
      return `${pad}EXEC ${value(block, "procedureName", "dbo.usp_DoWork")}${value(block, "params") ? ` ${value(block, "params")}` : ""};`;
    case "dynamic_sql":
      return `${pad}DECLARE ${ensureAt(value(block, "variableName", "@sql"))} NVARCHAR(MAX) = N'${value(block, "sqlText", "SELECT 1").replace(/'/g, "''")}';\n${pad}EXEC sys.sp_executesql ${ensureAt(value(block, "variableName", "@sql"))}${value(block, "params") ? `, ${value(block, "params")}` : ""};`;
    case "function_call":
      return `${pad}SELECT ${value(block, "expression", "dbo.fn_Name(@Value)")};`;
    case "print":
      return `${pad}PRINT '${value(block, "message", "Step complete").replace(/'/g, "''")}';`;
    case "temp_index":
      return `${pad}CREATE INDEX ${value(block, "name", "IX_Temp_Id")} ON ${value(block, "tableName", "#Temp")} (${value(block, "columns", "Id")});`;
    case "audit":
      return `${pad}-- Audit values\n${pad}-- CreatedBy / ModifiedBy = ${value(block, "userParam", "@UserId")}, timestamp = ${value(block, "dateExpression", "SYSUTCDATETIME()")}`;
    default:
      return `${pad}-- Unsupported block`;
  }
}

function collectBlocks(blocks: SpBlock[]): SpBlock[] {
  return blocks.flatMap((block) => [
    block,
    ...collectBlocks(block.children ?? []),
    ...collectBlocks(block.elseChildren ?? []),
  ]);
}

export function generateProcedureSql(procedure: SpProcedure): string {
  const allBlocks = collectBlocks(procedure.blocks);
  const params = allBlocks.filter((block) => block.kind === "input_param" || block.kind === "output_param");
  const declarations = allBlocks.filter((block) => block.kind === "local_var" || block.kind === "table_var");
  const bodyBlocks = procedure.blocks.filter(
    (block) => !["input_param", "output_param", "local_var", "table_var", "real_table"].includes(block.kind)
  );

  const procName = `[${procedure.schema.replace(/]/g, "]]")}].[${procedure.name.replace(/]/g, "]]")}]`;
  const header = params.length
    ? `CREATE OR ALTER PROCEDURE ${procName}\n${params.map((block, index) => `    ${paramLine(block)}${index < params.length - 1 ? "," : ""}`).join("\n")}`
    : `CREATE OR ALTER PROCEDURE ${procName}`;

  const declareSql = declarations.map((block) => indent(declareLine(block), 1)).join("\n");
  const bodySql = bodyBlocks.map((block) => emitBlock(block, 1)).filter(Boolean).join("\n\n");

  return `${header}\nAS\nBEGIN\n    SET NOCOUNT ON;${declareSql ? `\n\n${declareSql}` : ""}${bodySql ? `\n\n${bodySql}` : ""}\nEND;\n`;
}
