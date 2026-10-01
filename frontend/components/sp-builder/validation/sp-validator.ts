import type { SpBlock, SpProcedure } from "@/components/sp-builder/blocks/block-types";

export type SpValidationSeverity = "error" | "warning";

export interface SpValidationIssue {
  blockId: string;
  severity: SpValidationSeverity;
  title: string;
  message: string;
}

function textValue(block: SpBlock, key: string): string {
  const value = block.props[key];
  return value == null ? "" : String(value);
}

function walk(blocks: SpBlock[]): SpBlock[] {
  return blocks.flatMap((block) => [
    block,
    ...walk(block.children ?? []),
    ...walk(block.elseChildren ?? []),
  ]);
}

function collectDeclaredVariables(blocks: SpBlock[]) {
  const declared = new Set<string>();
  for (const block of walk(blocks)) {
    if (["input_param", "output_param", "local_var", "table_var"].includes(block.kind)) {
      const name = textValue(block, "name").toLowerCase();
      if (name) declared.add(name.startsWith("@") ? name : `@${name}`);
    }
  }
  return declared;
}

function variableRefs(block: SpBlock): string[] {
  const text = Object.values(block.props).join(" ");
  return Array.from(text.matchAll(/@\w+/g))
    .map((match) => match[0].toLowerCase())
    .filter((name) => !name.startsWith("@@"));
}

export function validateSpProcedure(procedure: SpProcedure): SpValidationIssue[] {
  const issues: SpValidationIssue[] = [];
  const allBlocks = walk(procedure.blocks);
  const declared = collectDeclaredVariables(procedure.blocks);
  const tempCreates = new Map<string, string>();
  const tempReads = new Set<string>();

  let unreachable = false;
  for (const block of procedure.blocks) {
    if (unreachable) {
      issues.push({
        blockId: block.id,
        severity: "warning",
        title: "Unreachable block",
        message: "This block appears after RETURN, THROW, or GOTO.",
      });
    }
    if (["return", "throw", "goto"].includes(block.kind)) unreachable = true;
  }

  for (const block of allBlocks) {
    if (block.kind === "if_else" && !textValue(block, "thenSql") && (block.children?.length ?? 0) === 0) {
      issues.push({
        blockId: block.id,
        severity: "error",
        title: "Unconnected IF branch",
        message: "Add a THEN body or nested block.",
      });
    }

    if (block.kind === "try_catch" && !textValue(block, "catchSql") && (block.elseChildren?.length ?? 0) === 0) {
      issues.push({
        blockId: block.id,
        severity: "error",
        title: "Missing CATCH",
        message: "Every TRY block needs CATCH logic.",
      });
    }

    if ((block.kind === "update" || block.kind === "delete") && !textValue(block, "where").trim()) {
      issues.push({
        blockId: block.id,
        severity: "warning",
        title: "Missing WHERE on DML",
        message: `${block.kind.toUpperCase()} without WHERE can affect every row.`,
      });
    }

    if (block.kind === "join" && !textValue(block, "on").trim()) {
      issues.push({
        blockId: block.id,
        severity: "warning",
        title: "Cartesian product",
        message: "JOIN block has no ON condition.",
      });
    }

    if (block.kind === "temp_table") {
      const name = textValue(block, "name").toLowerCase();
      if (name.startsWith("#")) tempCreates.set(name, block.id);
    }

    const refs = Object.values(block.props).join(" ").toLowerCase();
    for (const temp of Array.from(tempCreates.keys())) {
      if (block.kind !== "temp_table" && refs.includes(temp)) tempReads.add(temp);
    }

    for (const variable of variableRefs(block)) {
      if (!declared.has(variable)) {
        issues.push({
          blockId: block.id,
          severity: "warning",
          title: "Undeclared variable",
          message: `${variable} is referenced before a matching parameter or DECLARE block.`,
        });
      }
    }
  }

  for (const [tempName, blockId] of Array.from(tempCreates.entries())) {
    if (!tempReads.has(tempName)) {
      issues.push({
        blockId,
        severity: "warning",
        title: "Temp table not read",
        message: `${tempName} is created but not referenced by later block config.`,
      });
    }
  }

  return issues;
}
