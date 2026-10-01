"use client";

import * as React from "react";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  BLOCK_BY_KIND,
  BLOCK_DEFINITIONS,
  type SpBlock,
  type SpBlockKind,
} from "@/components/sp-builder/blocks/block-types";
import type { SpValidationIssue } from "@/components/sp-builder/validation/sp-validator";
import { cn } from "@/lib/utils";
import { useSchemaStore } from "@/stores/schema-store";
import { useSpBuilderStore } from "@/stores/sp-builder-store";

const MULTILINE_FIELDS = new Set([
  "columns",
  "query",
  "joins",
  "where",
  "groupBy",
  "having",
  "orderBy",
  "valuesSql",
  "setClause",
  "body",
  "thenSql",
  "elseSql",
  "bodySql",
  "trySql",
  "catchSql",
  "sqlText",
  "params",
]);

const SELECT_FIELDS = new Set(["joinType"]);
const TABLE_FIELDS = new Set(["from", "target", "tableName", "source"]);
const FIELD_LABELS: Record<string, string> = {
  dataType: "Data type",
  defaultValue: "Default",
  tableName: "Table name",
  valuesSql: "Values / SELECT SQL",
  setClause: "SET clause",
  groupBy: "GROUP BY",
  orderBy: "ORDER BY",
  thenSql: "THEN SQL",
  elseSql: "ELSE SQL",
  bodySql: "Body SQL",
  trySql: "TRY SQL",
  catchSql: "CATCH SQL",
  errorNumber: "Error number",
  procedureName: "Procedure name",
  variableName: "Variable name",
  sqlText: "SQL text",
  dateExpression: "Date expression",
  userParam: "User parameter",
};

function findBlock(blocks: SpBlock[], id: string | null): SpBlock | null {
  if (!id) return null;
  for (const block of blocks) {
    if (block.id === id) return block;
    const child = findBlock(block.children ?? [], id);
    if (child) return child;
    const elseChild = findBlock(block.elseChildren ?? [], id);
    if (elseChild) return elseChild;
  }
  return null;
}

function fieldLabel(key: string) {
  return FIELD_LABELS[key] ?? key.replace(/([A-Z])/g, " $1").replace(/^./, (char) => char.toUpperCase());
}

function valueAsString(value: string | number | boolean | null | undefined) {
  return value == null ? "" : String(value);
}

export default function BlockConfigPanel({ issues }: { issues: SpValidationIssue[] }) {
  const schema = useSchemaStore((state) => state.schema);
  const procedure = useSpBuilderStore((state) => state.procedure);
  const selectedBlockId = useSpBuilderStore((state) => state.selectedBlockId);
  const setProcedureMeta = useSpBuilderStore((state) => state.setProcedureMeta);
  const updateBlockLabel = useSpBuilderStore((state) => state.updateBlockLabel);
  const updateBlockProps = useSpBuilderStore((state) => state.updateBlockProps);
  const removeBlock = useSpBuilderStore((state) => state.removeBlock);
  const moveBlock = useSpBuilderStore((state) => state.moveBlock);
  const addBlock = useSpBuilderStore((state) => state.addBlock);
  const insertBlock = useSpBuilderStore((state) => state.insertBlock);
  const [insertKind, setInsertKind] = React.useState<SpBlockKind>("select");

  const block = React.useMemo(
    () => findBlock(procedure.blocks, selectedBlockId),
    [procedure.blocks, selectedBlockId]
  );
  const blockIssues = React.useMemo(
    () => issues.filter((issue) => issue.blockId === selectedBlockId),
    [issues, selectedBlockId]
  );
  const tableOptions = React.useMemo(
    () => (schema?.tables ?? []).map((table) => `${table.schema}.${table.name}`),
    [schema?.tables]
  );

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="space-y-2 border-b border-border p-3">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Procedure
        </p>
        <div className="grid grid-cols-[88px_1fr] gap-2">
          <Input
            value={procedure.schema}
            onChange={(event) => setProcedureMeta({ schema: event.target.value })}
            className="h-8 text-xs"
            placeholder="dbo"
          />
          <Input
            value={procedure.name}
            onChange={(event) => setProcedureMeta({ name: event.target.value })}
            className="h-8 text-xs"
            placeholder="usp_Name"
          />
        </div>
      </div>

      {!block ? (
        <div className="flex flex-1 items-center justify-center p-6 text-center text-sm text-muted-foreground">
          Select a block on the canvas to configure it.
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto p-3">
          <div className="mb-3 flex items-start gap-2">
            {(() => {
              const definition = BLOCK_BY_KIND[block.kind];
              const Icon = definition.icon;
              return <Icon className={cn("mt-1 h-4 w-4 shrink-0", definition.accent)} />;
            })()}
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Block Config
              </p>
              <p className="truncate text-sm font-medium">{BLOCK_BY_KIND[block.kind].title}</p>
            </div>
          </div>

          {blockIssues.length > 0 && (
            <div className="mb-3 space-y-1">
              {blockIssues.map((issue) => (
                <div
                  key={`${issue.title}-${issue.message}`}
                  className={cn(
                    "rounded border px-2 py-1.5 text-xs",
                    issue.severity === "error"
                      ? "border-red-800 bg-red-950/30 text-red-200"
                      : "border-amber-800 bg-amber-950/30 text-amber-200"
                  )}
                >
                  <span className="font-semibold">{issue.title}: </span>
                  {issue.message}
                </div>
              ))}
            </div>
          )}

          <div className="space-y-3">
            <label className="space-y-1">
              <span className="text-[10px] font-semibold uppercase text-muted-foreground">
                Label
              </span>
              <Input
                value={block.label}
                onChange={(event) => updateBlockLabel(block.id, event.target.value)}
                className="h-8 text-sm"
              />
            </label>

            {Object.entries(block.props).map(([key, raw]) => (
              <label key={key} className="space-y-1">
                <span className="text-[10px] font-semibold uppercase text-muted-foreground">
                  {fieldLabel(key)}
                </span>
                {SELECT_FIELDS.has(key) ? (
                  <Select
                    value={valueAsString(raw)}
                    onChange={(event) => updateBlockProps(block.id, { [key]: event.target.value })}
                    className="h-8 text-sm"
                  >
                    {["INNER", "LEFT", "RIGHT", "FULL"].map((option) => (
                      <option key={option} value={option}>
                        {option}
                      </option>
                    ))}
                  </Select>
                ) : TABLE_FIELDS.has(key) && tableOptions.length > 0 ? (
                  <Select
                    value={valueAsString(raw)}
                    onChange={(event) => updateBlockProps(block.id, { [key]: event.target.value })}
                    className="h-8 text-sm"
                    aria-label={fieldLabel(key)}
                  >
                    {valueAsString(raw) && !tableOptions.includes(valueAsString(raw)) && (
                      <option value={valueAsString(raw)}>{valueAsString(raw)}</option>
                    )}
                    {tableOptions.map((table) => (
                      <option key={table} value={table}>{table}</option>
                    ))}
                  </Select>
                ) : MULTILINE_FIELDS.has(key) || valueAsString(raw).includes("\n") ? (
                  <Textarea
                    value={valueAsString(raw)}
                    onChange={(event) => updateBlockProps(block.id, { [key]: event.target.value })}
                    className="min-h-20 font-mono text-xs"
                  />
                ) : (
                  <Input
                    value={valueAsString(raw)}
                    onChange={(event) => updateBlockProps(block.id, { [key]: event.target.value })}
                    className="h-8 text-sm"
                  />
                )}
              </label>
            ))}
          </div>

          <div className="mt-4 rounded-md border border-border bg-card/40 p-2">
            <p className="mb-2 text-[10px] font-semibold uppercase text-muted-foreground">
              Insert near selected block
            </p>
            <div className="grid grid-cols-[1fr_auto_auto] gap-2">
              <Select
                value={insertKind}
                onChange={(event) => setInsertKind(event.target.value as SpBlockKind)}
                className="h-8 text-xs"
              >
                {BLOCK_DEFINITIONS.map((definition) => (
                  <option key={definition.kind} value={definition.kind}>
                    {definition.title}
                  </option>
                ))}
              </Select>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 gap-1 text-xs"
                onClick={() => insertBlock(insertKind, block.id, "before")}
              >
                <Plus className="h-3.5 w-3.5" />
                Before
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 gap-1 text-xs"
                onClick={() => insertBlock(insertKind, block.id, "after")}
              >
                <Plus className="h-3.5 w-3.5" />
                After
              </Button>
            </div>
          </div>

          {["if_else", "while", "try_catch"].includes(block.kind) && (
            <div className="mt-4 rounded-md border border-border bg-card/40 p-2">
              <p className="mb-2 text-[10px] font-semibold uppercase text-muted-foreground">
                Nested blocks
              </p>
              <div className="flex flex-wrap gap-2">
                {(["select", "update", "print", "raiserror"] as SpBlockKind[]).map((kind) => (
                  <Button
                    key={kind}
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 gap-1 text-xs"
                    onClick={() => addBlock(kind, block.id, "children")}
                  >
                    <Plus className="h-3 w-3" />
                    {BLOCK_BY_KIND[kind].title}
                  </Button>
                ))}
                {block.elseChildren && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 gap-1 text-xs"
                    onClick={() => addBlock("print", block.id, "elseChildren")}
                  >
                    <Plus className="h-3 w-3" />
                    CATCH/ELSE print
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {block && (
        <div className="flex shrink-0 items-center gap-2 border-t border-border p-3">
          <Button
            size="sm"
            variant="outline"
            className="h-8 gap-1.5 text-xs"
            onClick={() => moveBlock(block.id, -1)}
          >
            <ArrowUp className="h-3.5 w-3.5" />
            Up
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-8 gap-1.5 text-xs"
            onClick={() => moveBlock(block.id, 1)}
          >
            <ArrowDown className="h-3.5 w-3.5" />
            Down
          </Button>
          <Button
            size="sm"
            variant="destructive"
            className="ml-auto h-8 gap-1.5 text-xs"
            onClick={() => removeBlock(block.id)}
          >
            <Trash2 className="h-3.5 w-3.5" />
            Remove
          </Button>
        </div>
      )}
    </div>
  );
}

export function QuickAddBar() {
  const addBlock = useSpBuilderStore((state) => state.addBlock);
  return (
    <div className="flex flex-wrap gap-2">
      {BLOCK_DEFINITIONS.slice(0, 8).map((definition) => (
        <Button
          key={definition.kind}
          type="button"
          size="sm"
          variant="outline"
          className="h-7 gap-1 text-xs"
          onClick={() => addBlock(definition.kind)}
        >
          <Plus className="h-3 w-3" />
          {definition.title}
        </Button>
      ))}
    </div>
  );
}
