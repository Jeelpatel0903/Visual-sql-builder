"use client";

import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  ArrowUpDown,
  Columns3,
  Filter,
  Hash,
  ListOrdered,
  Plus,
  SlidersHorizontal,
  X,
} from "lucide-react";
import type { Aggregate, FilterOperator, SelectedColumn } from "@/lib/types";
import {
  AGGREGATE_OPTIONS,
  SQL_FUNCTION_CATEGORIES,
  SQL_FUNCTION_MAP,
} from "@/lib/sql-functions";
import { useCanvasStore } from "@/stores/canvas-store";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { cn } from "@/lib/utils";

const OPERATORS: FilterOperator[] = [
  "=",
  "!=",
  "<",
  "<=",
  ">",
  ">=",
  "LIKE",
  "NOT LIKE",
  "IN",
  "NOT IN",
  "IS NULL",
  "IS NOT NULL",
  "BETWEEN",
];

const fieldCls =
  "h-8 rounded-md border border-input bg-background px-2 text-xs focus:outline-none focus:ring-1 focus:ring-ring";

interface ColumnOption {
  nodeId: string;
  column: string;
  label: string;
  dataType: string;
}

function useColumnOptions(): ColumnOption[] {
  const nodes = useCanvasStore((s) => s.nodes);
  const tableMeta = useCanvasStore((s) => s.tableMeta);
  return React.useMemo(
    () =>
      nodes.flatMap((n) =>
        (tableMeta[n.id]?.columns ?? []).map((c) => ({
          nodeId: n.id,
          column: c.name,
          label: `${n.table}.${c.name}`,
          dataType: c.data_type,
        }))
      ),
    [nodes, tableMeta]
  );
}

function ColumnSelect({
  options,
  nodeId,
  column,
  onChange,
}: {
  options: ColumnOption[];
  nodeId: string;
  column: string;
  onChange: (nodeId: string, column: string) => void;
}) {
  return (
    <Select
      className={`${fieldCls} min-w-0 flex-1`}
      value={`${nodeId}|${column}`}
      onChange={(e) => {
        const [nid, col] = e.target.value.split("|");
        onChange(nid, col);
      }}
      disabled={options.length === 0}
    >
      {options.map((o) => (
        <option key={`${o.nodeId}|${o.column}`} value={`${o.nodeId}|${o.column}`}>
          {o.label}
        </option>
      ))}
    </Select>
  );
}

function PanelSection({
  icon: Icon,
  title,
  count,
  onAdd,
  addLabel,
  disabled,
  children,
}: {
  icon: React.ElementType;
  title: string;
  count?: number;
  onAdd?: () => void;
  addLabel?: string;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border border-border bg-background/70">
      <div className="flex items-center gap-2 border-b border-border px-3 py-2">
        <Icon className="h-3.5 w-3.5 text-primary" />
        <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {title}
        </h4>
        {typeof count === "number" && (
          <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
            {count}
          </span>
        )}
        {onAdd && (
          <Button
            variant="ghost"
            size="sm"
            onClick={onAdd}
            disabled={disabled}
            className="ml-auto h-7 gap-1 px-2 text-xs"
          >
            <Plus className="h-3 w-3" />
            {addLabel ?? "Add"}
          </Button>
        )}
      </div>
      <div className="space-y-2 p-3">{children}</div>
    </section>
  );
}

function EmptyState({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded-md border border-dashed border-border bg-card/40 px-3 py-2 text-xs text-muted-foreground">
      {children}
    </div>
  );
}

function SelectedColumnCard({
  col,
  tableName,
}: {
  col: SelectedColumn;
  tableName: string;
}) {
  const toggleColumn = useCanvasStore((s) => s.toggleColumn);
  const setColumnAggregate = useCanvasStore((s) => s.setColumnAggregate);
  const setColumnFunc = useCanvasStore((s) => s.setColumnFunc);
  const setColumnFuncArgs = useCanvasStore((s) => s.setColumnFuncArgs);
  const setColumnAlias = useCanvasStore((s) => s.setColumnAlias);
  const document = useCanvasStore((s) => s.document);

  const funcDef = col.func ? SQL_FUNCTION_MAP.get(col.func) : undefined;
  const sourceLocked = Boolean(document);

  return (
    <div data-testid="selected-column-card" className="rounded-md border border-border bg-card/60 p-2">
      <div className="mb-2 flex items-center gap-2">
        <Columns3 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs font-medium">
            {tableName}.{col.column}
          </p>
        </div>
        <button
          onClick={() => toggleColumn(col.node_id, col.column)}
          disabled={Boolean(col.source_locked)}
          className="rounded p-1 text-muted-foreground hover:bg-red-950 hover:text-red-400"
          title={col.source_locked ? "Remove this expression in SQL mode" : "Remove output column"}
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      {col.expression && (
        <code className="mb-2 block overflow-x-auto rounded bg-background px-2 py-1 font-mono text-[10px] text-sky-300">
          {col.expression}
          {col.source_locked ? "  /* source-locked */" : ""}
        </code>
      )}

      <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4">
        <label className="space-y-1">
          <span className="text-[10px] uppercase text-muted-foreground">
            Function
          </span>
          <Select
            className={`${fieldCls} w-full`}
            disabled={sourceLocked}
            value={col.func ?? ""}
            onChange={(e) => {
              const fn = e.target.value || null;
              const def = fn ? SQL_FUNCTION_MAP.get(fn) : undefined;
              setColumnFunc(col.node_id, col.column, fn, def?.defaultArgs ?? null);
            }}
          >
            <option value="">None</option>
            {SQL_FUNCTION_CATEGORIES.map((cat) => (
              <optgroup key={cat.label} label={cat.label}>
                {cat.functions.map((f) => (
                  <option key={f.name} value={f.name}>
                    {f.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </Select>
        </label>

        <label className="space-y-1">
          <span className="text-[10px] uppercase text-muted-foreground">
            Args
          </span>
          <Input
            className="h-8 font-mono text-xs"
            disabled={sourceLocked || !col.func}
            placeholder={funcDef?.argsHint ?? "Optional"}
            value={col.func_args ?? ""}
            onChange={(e) =>
              setColumnFuncArgs(col.node_id, col.column, e.target.value || null)
            }
          />
        </label>

        <label className="space-y-1">
          <span className="text-[10px] uppercase text-muted-foreground">
            Aggregate
          </span>
          <Select
            className={`${fieldCls} w-full`}
            disabled={sourceLocked}
            value={col.aggregate ?? ""}
            onChange={(e) =>
              setColumnAggregate(
                col.node_id,
                col.column,
                (e.target.value || null) as Aggregate | null
              )
            }
          >
            <option value="">None</option>
            {AGGREGATE_OPTIONS.map((a) => (
              <option key={a.value} value={a.value}>
                {a.label}
              </option>
            ))}
          </Select>
        </label>

        <label className="space-y-1">
          <span className="text-[10px] uppercase text-muted-foreground">
            Alias
          </span>
          <Input
            className="h-8 text-xs"
            disabled={sourceLocked}
            placeholder="Output name"
            value={col.alias ?? ""}
            onChange={(e) =>
              setColumnAlias(col.node_id, col.column, e.target.value || null)
            }
          />
        </label>
      </div>
    </div>
  );
}

function VirtualSelectedColumnList({
  columns,
  tableName,
}: {
  columns: SelectedColumn[];
  tableName: (nodeId: string) => string;
}) {
  const viewportRef = React.useRef<HTMLDivElement>(null);
  const virtualizer = useVirtualizer({
    count: columns.length,
    getScrollElement: () => viewportRef.current,
    estimateSize: () => 176,
    getItemKey: (index) => {
      const column = columns[index];
      return column?.projection_id ?? `${column?.node_id}|${column?.column}|${index}`;
    },
    overscan: 4,
    initialRect: { width: 900, height: 560 },
  });

  return (
    <div
      ref={viewportRef}
      data-testid="selected-columns-scroll"
      className="max-h-[55vh] overflow-y-auto overscroll-contain [scrollbar-gutter:stable]"
    >
      <div
        className="relative w-full"
        style={{ height: virtualizer.getTotalSize() }}
      >
        {virtualizer.getVirtualItems().map((virtualRow) => {
          const column = columns[virtualRow.index];
          if (!column) return null;
          return (
            <div
              key={virtualRow.key}
              ref={virtualizer.measureElement}
              data-index={virtualRow.index}
              className="absolute left-0 top-0 w-full pb-2"
              style={{ transform: `translateY(${virtualRow.start}px)` }}
            >
              <SelectedColumnCard
                col={column}
                tableName={tableName(column.node_id)}
              />
            </div>
          );
        })}
      </div>
    </div>
  );
}

function FilterCard({
  index,
  options,
}: {
  index: number;
  options: ColumnOption[];
}) {
  const filter = useCanvasStore((s) => s.filters[index]);
  const updateFilter = useCanvasStore((s) => s.updateFilter);
  const removeFilter = useCanvasStore((s) => s.removeFilter);

  if (!filter) return null;

  const noValue =
    filter.operator === "IS NULL" || filter.operator === "IS NOT NULL";
  const between = filter.operator === "BETWEEN";
  const listValue = filter.operator === "IN" || filter.operator === "NOT IN";
  const selectedOption = options.find(
    (option) => option.nodeId === filter.node_id && option.column === filter.column
  );
  const dataType = selectedOption?.dataType.toLowerCase() ?? "";
  const dateValue = /\b(date|datetime|time)\b/i.test(dataType);
  const boolValue = /\bbit\b/i.test(dataType);

  return (
    <div className="rounded-md border border-border bg-card/60 p-2">
      <div className="flex items-center gap-2">
        {index > 0 ? (
          <Select
            className={`${fieldCls} w-20 shrink-0`}
            value={filter.conjunction}
            onChange={(e) =>
              updateFilter(index, {
                conjunction: e.target.value as "AND" | "OR",
              })
            }
          >
            <option>AND</option>
            <option>OR</option>
          </Select>
        ) : (
          <span className="w-20 shrink-0 rounded bg-muted px-2 py-1.5 text-center text-[10px] font-semibold text-muted-foreground">
            WHERE
          </span>
        )}

        <ColumnSelect
          options={options}
          nodeId={filter.node_id}
          column={filter.column}
          onChange={(nodeId, column) => updateFilter(index, { node_id: nodeId, column })}
        />

        <button
          onClick={() => removeFilter(index)}
          className="rounded p-1 text-muted-foreground hover:bg-red-950 hover:text-red-400"
          title="Remove filter"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="mt-2 grid gap-2 sm:grid-cols-[150px_1fr]">
        <Select
          className={`${fieldCls} w-full`}
          value={filter.operator}
          onChange={(e) =>
            updateFilter(index, { operator: e.target.value as FilterOperator })
          }
        >
          {OPERATORS.map((op) => (
            <option key={op}>{op}</option>
          ))}
        </Select>

        {!noValue && boolValue && !between && !listValue && (
          <label className="flex h-8 items-center gap-2 rounded-md border border-input px-2 text-xs">
            <input
              type="checkbox"
              checked={filter.value === "1" || filter.value === true}
              onChange={(e) => updateFilter(index, { value: e.target.checked ? "1" : "0" })}
              className="h-3.5 w-3.5 accent-primary"
            />
            True / false
          </label>
        )}

        {!noValue && !boolValue && (
          <div
            className={cn(
              "grid gap-2",
              between && "sm:grid-cols-2"
            )}
          >
            {listValue ? (
              <textarea
                className={`${fieldCls} min-h-8 resize-y py-1`}
                placeholder="One value per line, or comma separated"
                value={String(filter.value ?? "")}
                onChange={(e) => updateFilter(index, { value: e.target.value })}
              />
            ) : (
              <Input
                type={dateValue ? "date" : "text"}
                className="h-8 text-xs"
                placeholder={dateValue ? "Select date" : "Value"}
                value={String(filter.value ?? "")}
                onChange={(e) => updateFilter(index, { value: e.target.value })}
              />
            )}
            {between && (
              <Input
                type={dateValue ? "date" : "text"}
                className="h-8 text-xs"
                placeholder="Second value"
                value={String(filter.value2 ?? "")}
                onChange={(e) => updateFilter(index, { value2: e.target.value })}
              />
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export default function QueryOptionsPanel() {
  const columns = useCanvasStore((s) => s.columns);
  const filters = useCanvasStore((s) => s.filters);
  const groupBy = useCanvasStore((s) => s.groupBy);
  const orderBy = useCanvasStore((s) => s.orderBy);
  const distinct = useCanvasStore((s) => s.distinct);
  const top = useCanvasStore((s) => s.top);
  const nodes = useCanvasStore((s) => s.nodes);
  const document = useCanvasStore((s) => s.document);

  const addFilter = useCanvasStore((s) => s.addFilter);
  const addGroupBy = useCanvasStore((s) => s.addGroupBy);
  const updateGroupBy = useCanvasStore((s) => s.updateGroupBy);
  const removeGroupBy = useCanvasStore((s) => s.removeGroupBy);
  const addOrderBy = useCanvasStore((s) => s.addOrderBy);
  const updateOrderBy = useCanvasStore((s) => s.updateOrderBy);
  const removeOrderBy = useCanvasStore((s) => s.removeOrderBy);
  const setDistinct = useCanvasStore((s) => s.setDistinct);
  const setTop = useCanvasStore((s) => s.setTop);

  const options = useColumnOptions();
  const empty = options.length === 0;
  const imported = Boolean(document);

  const nodeName = React.useCallback(
    (id: string) => nodes.find((n) => n.id === id)?.table ?? id,
    [nodes]
  );

  const firstOption = options[0];

  return (
    <div className="space-y-3 p-3">
      {document && (
        <div className="rounded-md border border-sky-300 bg-sky-100 px-3 py-2 text-xs text-sky-950 dark:border-sky-900 dark:bg-sky-950/30 dark:text-sky-100">
          Lossless source mode is active. Select a new table column to append it safely;
          edit existing expressions, filters and grouping in SQL, then choose Apply.
        </div>
      )}
      <PanelSection icon={Columns3} title="Output columns" count={columns.length}>
        {columns.length === 0 ? (
          <EmptyState>
            No output columns are selected. Select at least one column before
            validating or running the query.
          </EmptyState>
        ) : (
          <VirtualSelectedColumnList columns={columns} tableName={nodeName} />
        )}
      </PanelSection>

      <PanelSection
        icon={Filter}
        title="Filters"
        count={filters.length}
        addLabel="Add filter"
        disabled={empty || imported}
        onAdd={() =>
          firstOption &&
          addFilter({
            node_id: firstOption.nodeId,
            column: firstOption.column,
            operator: "=",
            value: "",
            conjunction: "AND",
          })
        }
      >
        {filters.length === 0 ? (
          <EmptyState>Add a filter when the result needs to be narrowed.</EmptyState>
        ) : (
          filters.map((_, i) => (
            <FilterCard key={i} index={i} options={options} />
          ))
        )}
      </PanelSection>

      <div className="grid gap-3 xl:grid-cols-2">
        <PanelSection
          icon={Hash}
          title="Group by"
          count={groupBy.length}
          addLabel="Add group"
          disabled={empty || imported}
          onAdd={() =>
            firstOption &&
            addGroupBy({ node_id: firstOption.nodeId, column: firstOption.column })
          }
        >
          {groupBy.length === 0 ? (
            <EmptyState>No grouping applied.</EmptyState>
          ) : (
            groupBy.map((g, i) => (
              <div key={i} className="flex items-center gap-2">
                <ColumnSelect
                  options={options}
                  nodeId={g.node_id}
                  column={g.column}
                  onChange={(nodeId, column) => updateGroupBy(i, { node_id: nodeId, column })}
                />
                <button
                  onClick={() => removeGroupBy(i)}
                  className="rounded p-1 text-muted-foreground hover:bg-red-950 hover:text-red-400"
                  title="Remove group"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ))
          )}
        </PanelSection>

        <PanelSection
          icon={ArrowUpDown}
          title="Sort"
          count={orderBy.length}
          addLabel="Add sort"
          disabled={empty || imported}
          onAdd={() =>
            firstOption &&
            addOrderBy({
              node_id: firstOption.nodeId,
              column: firstOption.column,
              direction: "ASC",
            })
          }
        >
          {orderBy.length === 0 ? (
            <EmptyState>No sorting applied.</EmptyState>
          ) : (
            orderBy.map((o, i) => (
              <div key={i} className="flex items-center gap-2">
                <ColumnSelect
                  options={options}
                  nodeId={o.node_id}
                  column={o.column}
                  onChange={(nodeId, column) => updateOrderBy(i, { node_id: nodeId, column })}
                />
                <Select
                  className={`${fieldCls} w-24 shrink-0`}
                  value={o.direction}
                  onChange={(e) =>
                    updateOrderBy(i, {
                      direction: e.target.value as "ASC" | "DESC",
                    })
                  }
                >
                  <option>ASC</option>
                  <option>DESC</option>
                </Select>
                <button
                  onClick={() => removeOrderBy(i)}
                  className="rounded p-1 text-muted-foreground hover:bg-red-950 hover:text-red-400"
                  title="Remove sort"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ))
          )}
        </PanelSection>
      </div>

      <PanelSection icon={SlidersHorizontal} title="Result options">
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2 text-xs">
            <Checkbox
              checked={distinct}
              disabled={imported}
              onChange={(e) => setDistinct(e.target.checked)}
            />
            Distinct rows
          </label>

          <label className="flex items-center gap-2 text-xs">
            <ListOrdered className="h-3.5 w-3.5 text-muted-foreground" />
            Top
            <Input
              type="number"
              min={1}
              className="h-8 w-24 text-xs"
              disabled={imported}
              value={top ?? ""}
              placeholder="All"
              onChange={(e) =>
                setTop(e.target.value ? Math.max(1, Number(e.target.value)) : null)
              }
            />
          </label>
        </div>
      </PanelSection>
    </div>
  );
}
