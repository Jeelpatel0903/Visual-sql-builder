import {
  AlertTriangle,
  ArrowDownAZ,
  Braces,
  Calculator,
  Database,
  FileCode2,
  Filter,
  Flag,
  GitBranch,
  GitMerge,
  Hash,
  ListFilter,
  ListPlus,
  LockKeyhole,
  MessageSquare,
  PlayCircle,
  Repeat,
  RotateCcw,
  Save,
  Search,
  ShieldAlert,
  Table2,
  Tags,
  Terminal,
  Trash2,
  Undo2,
  Variable,
} from "lucide-react";
import type * as React from "react";

export type SpBlockKind =
  | "input_param"
  | "output_param"
  | "local_var"
  | "table_var"
  | "real_table"
  | "temp_table"
  | "cte"
  | "subquery"
  | "select"
  | "insert"
  | "update"
  | "delete"
  | "merge"
  | "join"
  | "where"
  | "group_by"
  | "having"
  | "order_by"
  | "case_when"
  | "if_else"
  | "while"
  | "return"
  | "goto_label"
  | "goto"
  | "break"
  | "continue"
  | "try_catch"
  | "raiserror"
  | "throw"
  | "begin_tran"
  | "commit"
  | "rollback"
  | "savepoint"
  | "exec_sp"
  | "dynamic_sql"
  | "function_call"
  | "print"
  | "temp_index"
  | "audit";

export interface SpBlock {
  id: string;
  kind: SpBlockKind;
  label: string;
  props: Record<string, string | number | boolean | null>;
  children?: SpBlock[];
  elseChildren?: SpBlock[];
}

export interface SpProcedure {
  schema: string;
  name: string;
  blocks: SpBlock[];
}

export interface BlockDefinition {
  kind: SpBlockKind;
  title: string;
  category: string;
  description: string;
  icon: React.ElementType;
  accent: string;
  defaults: Record<string, string | number | boolean | null>;
}

export const SP_BUILDER_DRAG_MIME = "application/x-vsb-sp-builder-block";

export const BLOCK_DEFINITIONS: BlockDefinition[] = [
  {
    kind: "input_param",
    title: "@InputParam",
    category: "Parameters & Variables",
    description: "Procedure input parameter",
    icon: Variable,
    accent: "text-sky-400",
    defaults: { name: "@InputParam", dataType: "INT", defaultValue: "" },
  },
  {
    kind: "output_param",
    title: "@OutputParam",
    category: "Parameters & Variables",
    description: "OUTPUT parameter",
    icon: Variable,
    accent: "text-cyan-400",
    defaults: { name: "@OutputParam", dataType: "INT", defaultValue: "" },
  },
  {
    kind: "local_var",
    title: "@LocalVar",
    category: "Parameters & Variables",
    description: "DECLARE local variable",
    icon: Hash,
    accent: "text-indigo-400",
    defaults: { name: "@value", dataType: "INT", defaultValue: "0" },
  },
  {
    kind: "table_var",
    title: "@TableVar",
    category: "Parameters & Variables",
    description: "DECLARE table variable",
    icon: Table2,
    accent: "text-violet-400",
    defaults: { name: "@Rows", columns: "Id INT NOT NULL" },
  },
  {
    kind: "real_table",
    title: "Real Table",
    category: "Data Sources",
    description: "Reference schema.TableName",
    icon: Database,
    accent: "text-emerald-400",
    defaults: { tableName: "dbo.TableName", alias: "t" },
  },
  {
    kind: "temp_table",
    title: "#TempTable",
    category: "Data Sources",
    description: "CREATE TABLE #tmp",
    icon: Table2,
    accent: "text-purple-400",
    defaults: { name: "#Temp", columns: "Id INT NOT NULL" },
  },
  {
    kind: "cte",
    title: "CTE",
    category: "Data Sources",
    description: "WITH cte AS (...)",
    icon: Braces,
    accent: "text-teal-400",
    defaults: { name: "cte_Source", query: "SELECT *\nFROM dbo.TableName" },
  },
  {
    kind: "subquery",
    title: "Subquery",
    category: "Data Sources",
    description: "Inline SELECT source",
    icon: FileCode2,
    accent: "text-slate-300",
    defaults: { alias: "sq", query: "SELECT *\nFROM dbo.TableName" },
  },
  {
    kind: "select",
    title: "SELECT",
    category: "DML Operations",
    description: "Read rows with columns, joins, filters",
    icon: Search,
    accent: "text-blue-400",
    defaults: {
      top: "",
      columns: "*",
      from: "dbo.TableName",
      alias: "t",
      joins: "",
      where: "",
      groupBy: "",
      having: "",
      orderBy: "",
    },
  },
  {
    kind: "insert",
    title: "INSERT",
    category: "DML Operations",
    description: "INSERT INTO table",
    icon: ListPlus,
    accent: "text-green-400",
    defaults: { target: "dbo.TableName", columns: "Column1", valuesSql: "VALUES (NULL)" },
  },
  {
    kind: "update",
    title: "UPDATE",
    category: "DML Operations",
    description: "UPDATE SET WHERE",
    icon: Save,
    accent: "text-amber-400",
    defaults: { target: "dbo.TableName", setClause: "Column1 = @Value", where: "" },
  },
  {
    kind: "delete",
    title: "DELETE",
    category: "DML Operations",
    description: "DELETE FROM WHERE",
    icon: Trash2,
    accent: "text-red-400",
    defaults: { target: "dbo.TableName", where: "" },
  },
  {
    kind: "merge",
    title: "MERGE",
    category: "DML Operations",
    description: "UPSERT matched/not matched rows",
    icon: GitMerge,
    accent: "text-teal-400",
    defaults: { target: "dbo.Target", source: "dbo.Source", on: "Target.Id = Source.Id", body: "-- WHEN MATCHED THEN ..." },
  },
  {
    kind: "join",
    title: "JOIN",
    category: "Query Modifiers",
    description: "INNER/LEFT/RIGHT/FULL join fragment",
    icon: GitMerge,
    accent: "text-emerald-400",
    defaults: { joinType: "INNER", tableName: "dbo.OtherTable", alias: "o", on: "o.Id = t.OtherId" },
  },
  {
    kind: "where",
    title: "WHERE Filter",
    category: "Query Modifiers",
    description: "Reusable filter condition",
    icon: Filter,
    accent: "text-amber-400",
    defaults: { condition: "IsActive = 1" },
  },
  {
    kind: "group_by",
    title: "GROUP BY",
    category: "Query Modifiers",
    description: "Aggregate grouping",
    icon: ListFilter,
    accent: "text-fuchsia-400",
    defaults: { columns: "DepartmentId" },
  },
  {
    kind: "having",
    title: "HAVING",
    category: "Query Modifiers",
    description: "Post-aggregate filter",
    icon: Filter,
    accent: "text-orange-400",
    defaults: { condition: "COUNT(*) > 0" },
  },
  {
    kind: "order_by",
    title: "ORDER BY",
    category: "Query Modifiers",
    description: "Sort final rows",
    icon: ArrowDownAZ,
    accent: "text-slate-300",
    defaults: { columns: "CreatedOn DESC" },
  },
  {
    kind: "case_when",
    title: "CASE WHEN",
    category: "Query Modifiers",
    description: "Inline conditional value",
    icon: GitBranch,
    accent: "text-yellow-400",
    defaults: { expression: "CASE WHEN IsActive = 1 THEN 'Active' ELSE 'Inactive' END" },
  },
  {
    kind: "if_else",
    title: "IF / ELSE",
    category: "Control Flow",
    description: "Boolean branch",
    icon: GitBranch,
    accent: "text-yellow-400",
    defaults: { condition: "@Count > 0", thenSql: "-- then statements", elseSql: "-- else statements" },
  },
  {
    kind: "while",
    title: "WHILE",
    category: "Control Flow",
    description: "Loop body",
    icon: Repeat,
    accent: "text-orange-400",
    defaults: { condition: "@i < 10", bodySql: "SET @i = @i + 1;" },
  },
  {
    kind: "return",
    title: "RETURN",
    category: "Control Flow",
    description: "Exit procedure",
    icon: Flag,
    accent: "text-rose-400",
    defaults: { value: "" },
  },
  {
    kind: "goto_label",
    title: "Label",
    category: "Control Flow",
    description: "GOTO target label",
    icon: Tags,
    accent: "text-slate-300",
    defaults: { name: "ExitLabel" },
  },
  {
    kind: "goto",
    title: "GOTO",
    category: "Control Flow",
    description: "Jump to label",
    icon: Undo2,
    accent: "text-slate-300",
    defaults: { label: "ExitLabel" },
  },
  {
    kind: "break",
    title: "BREAK",
    category: "Control Flow",
    description: "Exit loop",
    icon: RotateCcw,
    accent: "text-slate-300",
    defaults: {},
  },
  {
    kind: "continue",
    title: "CONTINUE",
    category: "Control Flow",
    description: "Continue loop",
    icon: PlayCircle,
    accent: "text-slate-300",
    defaults: {},
  },
  {
    kind: "try_catch",
    title: "TRY / CATCH",
    category: "Error Handling",
    description: "Wrap risky statements",
    icon: ShieldAlert,
    accent: "text-red-300",
    defaults: { trySql: "-- risky statements", catchSql: "THROW;" },
  },
  {
    kind: "raiserror",
    title: "RAISERROR",
    category: "Error Handling",
    description: "Custom error and severity",
    icon: AlertTriangle,
    accent: "text-red-400",
    defaults: { message: "No rows matched.", severity: 16, state: 1 },
  },
  {
    kind: "throw",
    title: "THROW",
    category: "Error Handling",
    description: "Throw or re-throw",
    icon: AlertTriangle,
    accent: "text-red-400",
    defaults: { errorNumber: "50001", message: "@errorMsg", state: "1" },
  },
  {
    kind: "begin_tran",
    title: "BEGIN TRAN",
    category: "Transactions",
    description: "Start transaction",
    icon: LockKeyhole,
    accent: "text-orange-400",
    defaults: { name: "" },
  },
  {
    kind: "commit",
    title: "COMMIT",
    category: "Transactions",
    description: "Persist changes",
    icon: Save,
    accent: "text-green-400",
    defaults: { name: "" },
  },
  {
    kind: "rollback",
    title: "ROLLBACK",
    category: "Transactions",
    description: "Undo changes",
    icon: RotateCcw,
    accent: "text-red-400",
    defaults: { name: "" },
  },
  {
    kind: "savepoint",
    title: "SAVEPOINT",
    category: "Transactions",
    description: "SAVE TRANSACTION",
    icon: Flag,
    accent: "text-yellow-400",
    defaults: { name: "BeforeStep" },
  },
  {
    kind: "exec_sp",
    title: "EXEC SP",
    category: "Utilities",
    description: "Nested procedure call",
    icon: Terminal,
    accent: "text-pink-400",
    defaults: { procedureName: "dbo.usp_DoWork", params: "@Id = @Id" },
  },
  {
    kind: "dynamic_sql",
    title: "Dynamic SQL",
    category: "Utilities",
    description: "sp_executesql with @sql",
    icon: FileCode2,
    accent: "text-violet-400",
    defaults: { variableName: "@sql", sqlText: "SELECT 1", params: "" },
  },
  {
    kind: "function_call",
    title: "Function Call",
    category: "Utilities",
    description: "Scalar or table-valued UDF",
    icon: Calculator,
    accent: "text-cyan-400",
    defaults: { expression: "dbo.fn_Name(@Value)" },
  },
  {
    kind: "print",
    title: "PRINT / Log",
    category: "Utilities",
    description: "Debug or audit message",
    icon: MessageSquare,
    accent: "text-slate-300",
    defaults: { message: "Step complete" },
  },
  {
    kind: "temp_index",
    title: "Index on #Temp",
    category: "Utilities",
    description: "CREATE INDEX on temp table",
    icon: Hash,
    accent: "text-purple-400",
    defaults: { name: "IX_Temp_Id", tableName: "#Temp", columns: "Id" },
  },
  {
    kind: "audit",
    title: "Audit Block",
    category: "Utilities",
    description: "CreatedBy / ModifiedBy assignment",
    icon: Tags,
    accent: "text-emerald-400",
    defaults: { userParam: "@UserId", dateExpression: "SYSUTCDATETIME()" },
  },
];

export const BLOCK_BY_KIND = Object.fromEntries(
  BLOCK_DEFINITIONS.map((definition) => [definition.kind, definition])
) as Record<SpBlockKind, BlockDefinition>;

export const BLOCK_CATEGORIES = Array.from(
  new Set(BLOCK_DEFINITIONS.map((definition) => definition.category))
);

export function createSpBlock(kind: SpBlockKind): SpBlock {
  const definition = BLOCK_BY_KIND[kind];
  return {
    id: crypto.randomUUID(),
    kind,
    label: definition.title,
    props: { ...definition.defaults },
    children: ["if_else", "while", "try_catch"].includes(kind) ? [] : undefined,
    elseChildren: ["if_else", "try_catch"].includes(kind) ? [] : undefined,
  };
}

export function defaultSpProcedure(): SpProcedure {
  return {
    schema: "dbo",
    name: "usp_NewProcedure",
    blocks: [
      createSpBlock("input_param"),
      createSpBlock("select"),
    ],
  };
}
