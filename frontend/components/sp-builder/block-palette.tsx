"use client";

import * as React from "react";
import { ChevronDown, ChevronRight, Database, GitMerge, Plus, Search, Table2 } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import {
  BLOCK_CATEGORIES,
  BLOCK_DEFINITIONS,
  SP_BUILDER_DRAG_MIME,
  type SpBlockKind,
} from "@/components/sp-builder/blocks/block-types";
import { useSchemaStore } from "@/stores/schema-store";
import { cn } from "@/lib/utils";
import type { TableInfo } from "@/lib/types";

type BlockProps = Record<string, string | number | boolean | null>;

interface BlockPaletteProps {
  onAdd: (kind: SpBlockKind) => void;
  onAddConfigured?: (kind: SpBlockKind, props: BlockProps, label?: string) => void;
}

function tableFullName(table: TableInfo) {
  return `${table.schema}.${table.name}`;
}

function tableAlias(table: TableInfo) {
  const letters = table.name
    .replace(/[^a-zA-Z0-9_]/g, " ")
    .split(/\s+/)
    .filter(Boolean)
    .map((part) => part[0])
    .join("")
    .slice(0, 3)
    .toLowerCase();
  return letters || table.name.slice(0, 1).toLowerCase() || "t";
}

export default function BlockPalette({ onAdd, onAddConfigured }: BlockPaletteProps) {
  const schema = useSchemaStore((state) => state.schema);
  const [query, setQuery] = React.useState("");
  const [closed, setClosed] = React.useState<Set<string>>(new Set());
  const deferredQuery = React.useDeferredValue(query);
  const searchableTables = React.useMemo(
    () => (schema?.tables ?? []).map((table) => ({
      table,
      searchText: [
        tableFullName(table),
        table.type,
        ...table.columns.map((column) => column.name),
      ].join(" ").toLocaleLowerCase(),
    })),
    [schema?.tables]
  );

  const filtered = React.useMemo(() => {
    const q = deferredQuery.trim().toLowerCase();
    if (!q) return BLOCK_DEFINITIONS;
    return BLOCK_DEFINITIONS.filter(
      (block) =>
        block.title.toLowerCase().includes(q) ||
        block.description.toLowerCase().includes(q) ||
        block.category.toLowerCase().includes(q) ||
        block.kind.toLowerCase().includes(q)
    );
  }, [deferredQuery]);

  const filteredTables = React.useMemo(() => {
    const q = deferredQuery.trim().toLowerCase();
    if (!q) return searchableTables.slice(0, 20).map((item) => item.table);
    return searchableTables
      .filter((item) => item.searchText.includes(q))
      .slice(0, 20)
      .map((item) => item.table);
  }, [deferredQuery, searchableTables]);

  function toggleCategory(category: string) {
    setClosed((prev) => {
      const next = new Set(prev);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      return next;
    });
  }

  function addConfigured(kind: SpBlockKind, props: BlockProps, label: string) {
    if (onAddConfigured) onAddConfigured(kind, props, label);
    else onAdd(kind);
  }

  return (
    <aside className="flex h-full min-h-0 flex-col bg-card/30">
      <div className="border-b border-border p-2">
        <div className="relative">
          <Search className="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search blocks..."
            className="h-8 pl-7 text-sm"
          />
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-2">
        {filteredTables.length > 0 && (
          <div className="mb-3 rounded-md border border-border bg-background/70">
            <div className="flex items-center gap-1.5 border-b border-border px-2 py-1.5">
              <Database className="h-3.5 w-3.5 text-emerald-500" />
              <p className="min-w-0 flex-1 truncate text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                Database tables
              </p>
              <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                {filteredTables.length}
              </span>
            </div>
            <div className="max-h-64 space-y-1 overflow-auto p-1.5">
              {filteredTables.map((table) => {
                const fullName = tableFullName(table);
                const alias = tableAlias(table);
                return (
                  <div key={`${table.type}-${fullName}`} className="rounded border border-border bg-card p-1.5">
                    <div className="flex items-center gap-1.5">
                      <Table2 className="h-3.5 w-3.5 shrink-0 text-emerald-500" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-medium" title={fullName}>
                          {fullName}
                        </p>
                        <p className="text-[10px] uppercase text-muted-foreground">
                          {table.type} / {table.columns.length} columns
                        </p>
                      </div>
                    </div>
                    <div className="mt-1.5 grid grid-cols-3 gap-1">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-6 px-1 text-[10px]"
                        onClick={() =>
                          addConfigured("real_table", { tableName: fullName, alias }, `Table ${table.name}`)
                        }
                      >
                        <Table2 className="h-3 w-3" />
                        Table
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-6 px-1 text-[10px]"
                        onClick={() =>
                          addConfigured(
                            "select",
                            { from: fullName, alias, columns: "*", joins: "", where: "" },
                            `SELECT ${table.name}`
                          )
                        }
                      >
                        <Search className="h-3 w-3" />
                        Select
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-6 px-1 text-[10px]"
                        onClick={() =>
                          addConfigured(
                            "join",
                            { tableName: fullName, alias, joinType: "INNER", on: `${alias}.Id = t.${table.name}Id` },
                            `JOIN ${table.name}`
                          )
                        }
                      >
                        <GitMerge className="h-3 w-3" />
                        Join
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {BLOCK_CATEGORIES.map((category) => {
          const blocks = filtered.filter((block) => block.category === category);
          if (blocks.length === 0) return null;
          const isClosed = closed.has(category);
          return (
            <div key={category} className="mb-2">
              <button
                type="button"
                className="flex w-full items-center gap-1 rounded px-1.5 py-1 text-left text-[11px] font-semibold uppercase tracking-wide text-muted-foreground hover:bg-accent"
                onClick={() => toggleCategory(category)}
              >
                {isClosed ? <ChevronRight className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                {category}
                <span className="ml-auto rounded bg-muted px-1.5 py-0.5 text-[10px]">
                  {blocks.length}
                </span>
              </button>
              {!isClosed && (
                <div className="space-y-1">
                  {blocks.map((block) => {
                    const Icon = block.icon;
                    return (
                      <div
                        key={block.kind}
                        draggable
                        onDragStart={(event) => {
                          event.dataTransfer.setData(SP_BUILDER_DRAG_MIME, block.kind);
                          event.dataTransfer.effectAllowed = "copy";
                        }}
                        className="group flex cursor-grab items-center gap-2 rounded-md border border-border bg-background/70 px-2 py-1.5 active:cursor-grabbing"
                        title="Drag onto the SP canvas"
                      >
                        <Icon className={cn("h-4 w-4 shrink-0", block.accent)} />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-xs font-medium">{block.title}</p>
                          <p className="truncate text-[10px] text-muted-foreground">
                            {block.description}
                          </p>
                        </div>
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          className="h-7 w-7 shrink-0 opacity-0 group-hover:opacity-100"
                          onClick={() => onAdd(block.kind)}
                          title="Add block"
                        >
                          <Plus className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </div>
      <div className="border-t border-border px-3 py-2 text-[11px] text-muted-foreground">
        {BLOCK_DEFINITIONS.length} SQL blocks available
      </div>
    </aside>
  );
}
