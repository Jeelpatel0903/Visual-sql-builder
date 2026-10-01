"use client";

import * as React from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  DatabaseZap,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  DataMutationCapabilities,
  DataMutationFilter,
  DataMutationPreviewResponse,
  DataMutationRequest,
  DataMutationRowsResponse,
  FilterOperator,
} from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useCanvasStore } from "@/stores/canvas-store";
import {
  validateMutationFilters,
  validateMutationValue,
} from "@/lib/mutation-validation";
import { executeCurrentCanvasQuery } from "@/lib/query-execution";
import { recordActivity } from "@/lib/observability";
import { beginCriticalOperation } from "@/lib/operation-guard";

const OPERATORS: FilterOperator[] = [
  "=", "!=", "<", "<=", ">", ">=", "LIKE", "NOT LIKE",
  "IN", "NOT IN", "IS NULL", "IS NOT NULL", "BETWEEN",
];

interface AssignmentDraft {
  selected: boolean;
  value: string;
  isNull: boolean;
}

type WizardStep = 1 | 2 | 3;

function inputType(dataType: string) {
  const normalized = dataType.toLocaleLowerCase();
  if (["tinyint", "smallint", "int", "bigint", "decimal", "numeric", "money", "smallmoney", "float", "real"].includes(normalized)) return "number";
  if (normalized === "date") return "date";
  if (["datetime", "datetime2", "smalldatetime", "datetimeoffset"].includes(normalized)) return "datetime-local";
  if (normalized === "time") return "time";
  return "text";
}

function displayValue(value: unknown) {
  if (value === null || value === undefined) {
    return <span className="italic text-muted-foreground">NULL</span>;
  }
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function mutationError(reason: unknown, fallback: string) {
  if (!(reason instanceof Error)) return fallback;
  if (reason instanceof ApiError && reason.correlationId) {
    return `${reason.message} Reference: ${reason.correlationId}`;
  }
  return reason.message || fallback;
}

export default function DataChangesDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const schema = useSchemaStore((state) => state.schema);
  const canvasNodes = useCanvasStore((state) => state.nodes);
  const tables = React.useMemo(
    () => (schema?.tables ?? []).filter((table) => table.type === "table"),
    [schema]
  );

  const [target, setTarget] = React.useState("");
  const [operation, setOperation] = React.useState<"update" | "delete">("update");
  const [mode, setMode] = React.useState<"selected_rows" | "filter">("selected_rows");
  const [step, setStep] = React.useState<WizardStep>(1);
  const [capabilities, setCapabilities] = React.useState<DataMutationCapabilities | null>(null);
  const [rows, setRows] = React.useState<DataMutationRowsResponse | null>(null);
  const [selectedRows, setSelectedRows] = React.useState<Map<string, Record<string, unknown>>>(() => new Map());
  const [filters, setFilters] = React.useState<DataMutationFilter[]>([]);
  const [assignments, setAssignments] = React.useState<Record<string, AssignmentDraft>>({});
  const [offset, setOffset] = React.useState(0);
  const [loading, setLoading] = React.useState(false);
  const [previewing, setPreviewing] = React.useState(false);
  const [executing, setExecuting] = React.useState(false);
  const [preview, setPreview] = React.useState<DataMutationPreviewResponse | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [success, setSuccess] = React.useState<string | null>(null);
  const [assignmentSearch, setAssignmentSearch] = React.useState("");
  const [previewColumnSearch, setPreviewColumnSearch] = React.useState("");
  const [assignmentPage, setAssignmentPage] = React.useState(0);
  const [previewColumnPage, setPreviewColumnPage] = React.useState(0);
  const [confirmationOpen, setConfirmationOpen] = React.useState(false);
  const [reloadNonce, setReloadNonce] = React.useState(0);
  const previousTarget = React.useRef("");
  const deferredAssignmentSearch = React.useDeferredValue(assignmentSearch);
  const deferredPreviewColumnSearch = React.useDeferredValue(previewColumnSearch);

  const clearReview = React.useCallback(() => {
    setPreview(null);
    setConfirmationOpen(false);
    setSuccess(null);
  }, []);

  React.useEffect(() => {
    if (!open || target || tables.length === 0) return;
    const canvasTable = canvasNodes.find((node) =>
      node.type === "table" && tables.some(
        (table) => table.schema === node.schema && table.name === node.table
      )
    );
    setTarget(canvasTable
      ? `${canvasTable.schema}.${canvasTable.table}`
      : `${tables[0].schema}.${tables[0].name}`
    );
  }, [canvasNodes, open, tables, target]);

  const selectedTable = React.useMemo(
    () => tables.find((table) => `${table.schema}.${table.name}` === target) ?? null,
    [tables, target]
  );
  const editableColumns = React.useMemo(
    () => capabilities?.columns.filter((column) => column.editable) ?? [],
    [capabilities]
  );
  const visibleEditableColumns = React.useMemo(() => {
    const query = deferredAssignmentSearch.trim().toLocaleLowerCase();
    return query
      ? editableColumns.filter((column) =>
          `${column.name} ${column.data_type}`.toLocaleLowerCase().includes(query)
        )
      : editableColumns;
  }, [deferredAssignmentSearch, editableColumns]);
  const visiblePreviewColumns = React.useMemo(() => {
    const query = deferredPreviewColumnSearch.trim().toLocaleLowerCase();
    return query
      ? (rows?.columns ?? []).filter((column) =>
          column.toLocaleLowerCase().includes(query)
        )
      : (rows?.columns ?? []);
  }, [deferredPreviewColumnSearch, rows]);
  React.useEffect(() => {
    setAssignmentPage(0);
  }, [deferredAssignmentSearch, editableColumns]);
  React.useEffect(() => {
    setPreviewColumnPage(0);
  }, [deferredPreviewColumnSearch, rows]);
  const assignmentPageSize = 100;
  const assignmentPageCount = Math.max(
    1,
    Math.ceil(visibleEditableColumns.length / assignmentPageSize)
  );
  const assignmentPageIndex = Math.min(assignmentPage, assignmentPageCount - 1);
  const displayedEditableColumns = visibleEditableColumns.slice(
    assignmentPageIndex * assignmentPageSize,
    (assignmentPageIndex + 1) * assignmentPageSize
  );
  const previewColumnPageSize = 30;
  const previewColumnPageCount = Math.max(
    1,
    Math.ceil(visiblePreviewColumns.length / previewColumnPageSize)
  );
  const previewColumnPageIndex = Math.min(
    previewColumnPage,
    previewColumnPageCount - 1
  );
  const displayedPreviewColumns = visiblePreviewColumns.slice(
    previewColumnPageIndex * previewColumnPageSize,
    (previewColumnPageIndex + 1) * previewColumnPageSize
  );
  const selectedAssignmentCount = React.useMemo(
    () => Object.values(assignments).filter((assignment) => assignment.selected).length,
    [assignments]
  );

  const loadRows = React.useCallback(async (
    nextOffset = offset,
    nextCapabilities = capabilities
  ) => {
    if (!sessionId || !selectedTable || !nextCapabilities) return;
    const response = await api.mutationRows(sessionId, {
      target: { schema: selectedTable.schema, table: selectedTable.name },
      filters: mode === "filter" ? filters : [],
      offset: nextOffset,
      limit: 100,
    });
    setRows(response);
    setOffset(nextOffset);
  }, [capabilities, filters, mode, offset, selectedTable, sessionId]);

  React.useEffect(() => {
    if (!open || !sessionId || !selectedTable) return;
    let cancelled = false;
    const targetChanged = previousTarget.current !== target;
    previousTarget.current = target;
    if (targetChanged) {
      setFilters([]);
      setStep(1);
    }
    setLoading(true);
    setError(null);
    setPreview(null);
    setSuccess(null);
    setRows(null);
    setCapabilities(null);
    setSelectedRows(new Map());
    setOffset(0);

    void api.mutationCapabilities(sessionId, selectedTable.schema, selectedTable.name)
      .then(async (response) => {
        if (cancelled) return;
        setCapabilities(response);
        setAssignments(Object.fromEntries(
          response.columns.filter((column) => column.editable)
            .map((column) => [column.name, { selected: false, value: "", isNull: false }])
        ));
        setMode(response.selected_key.length > 0 ? "selected_rows" : "filter");
        if (!response.permissions.update && response.permissions.delete) setOperation("delete");
        if (response.permissions.select) {
          const rowResponse = await api.mutationRows(sessionId, {
            target: { schema: selectedTable.schema, table: selectedTable.name },
            filters: [],
            offset: 0,
            limit: 100,
          });
          if (!cancelled) setRows(rowResponse);
        }
      })
      .catch((reason) => {
        if (!cancelled) setError(mutationError(reason, "Table data could not be loaded."));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [open, reloadNonce, selectedTable, sessionId, target]);

  React.useEffect(() => {
    if (open) return;
    setConfirmationOpen(false);
    setAssignmentSearch("");
    setPreviewColumnSearch("");
    setStep(1);
  }, [open]);

  function rowKey(row: Record<string, unknown>) {
    return JSON.stringify((capabilities?.selected_key ?? []).map((column) => row[column]));
  }

  function selectedKey(row: Record<string, unknown>) {
    return Object.fromEntries(
      (capabilities?.selected_key ?? []).map((column) => [column, row[column]])
    );
  }

  function validateScope() {
    if (mode === "selected_rows" && selectedRows.size === 0) {
      throw new Error("Select at least one record to continue.");
    }
    if (mode === "filter") {
      const validationError = validateMutationFilters(
        filters, capabilities?.columns ?? []
      );
      if (validationError) throw new Error(validationError);
    }
  }

  function buildMutation(): DataMutationRequest {
    if (!selectedTable) throw new Error("Select a table.");
    validateScope();
    const selectedAssignments = Object.entries(assignments)
      .filter(([, value]) => value.selected)
      .map(([column, value]) => ({ column, value: value.value, is_null: value.isNull }));
    if (operation === "update" && selectedAssignments.length === 0) {
      throw new Error("Select at least one column to update.");
    }
    for (const assignment of selectedAssignments) {
      const column = capabilities?.columns.find((item) => item.name === assignment.column);
      if (!column) throw new Error(`${assignment.column} is not available on this table.`);
      const validationError = validateMutationValue(
        assignment.value, column, assignment.is_null
      );
      if (validationError) throw new Error(validationError);
    }
    return {
      operation,
      target: { schema: selectedTable.schema, table: selectedTable.name },
      mode,
      selected_keys: mode === "selected_rows" ? [...selectedRows.values()] : [],
      filters: mode === "filter" ? filters : [],
      assignments: operation === "update" ? selectedAssignments : [],
    };
  }

  async function handlePreview() {
    if (!sessionId) return;
    setPreviewing(true);
    setConfirmationOpen(false);
    setError(null);
    setSuccess(null);
    try {
      const response = await api.previewMutation(sessionId, buildMutation());
      setPreview(response);
      setStep(3);
      recordActivity("mutation_previewed", {
        workspace: "query_builder",
        outcome: "success",
        detail: { row_count: response.matched_count },
      });
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 403) {
        recordActivity("mutation_denied", {
          workspace: "query_builder",
          outcome: "denied",
          correlation_id: reason.correlationId,
        });
      }
      setError(mutationError(reason, "The change could not be reviewed."));
    } finally {
      setPreviewing(false);
    }
  }

  async function continueFromTarget() {
    setError(null);
    try {
      validateScope();
      if (operation === "update") {
        setStep(2);
      } else {
        await handlePreview();
      }
    } catch (reason) {
      setError(mutationError(reason, "Choose the records to change."));
    }
  }

  async function handleExecute() {
    if (!sessionId || !preview) return;
    setExecuting(true);
    setError(null);
    const finishCriticalOperation = beginCriticalOperation("mutation");
    try {
      const mutation = buildMutation();
      const result = await api.executeMutation(
        sessionId, preview.confirmation_token, mutation
      );
      setConfirmationOpen(false);
      setSuccess(result.message);
      recordActivity("mutation_completed", {
        workspace: "query_builder",
        outcome: "success",
        workflow_key: result.audit_id,
        object_name: selectedTable ? `${selectedTable.schema}.${selectedTable.name}` : "",
        detail: { row_count: result.affected_count },
      });
      setPreview(null);
      setSelectedRows(new Map());
      setStep(1);
      await loadRows(0);
      const canvas = useCanvasStore.getState();
      if (canvas.results) {
        if (!canvas.sql || canvas.sqlDirty) {
          canvas.setResultsStale(true);
        } else {
          canvas.setRunning(true);
          void executeCurrentCanvasQuery(sessionId)
            .then((reran) => {
              if (!reran) useCanvasStore.getState().setResultsStale(true);
            })
            .catch((reason) => {
              const current = useCanvasStore.getState();
              current.setResultsStale(true);
              current.setRunError(
                reason instanceof Error
                  ? `Data changed, but the existing result query could not be refreshed: ${reason.message}`
                  : "Data changed, but the existing result query could not be refreshed."
              );
            })
            .finally(() => useCanvasStore.getState().setRunning(false));
        }
      }
    } catch (reason) {
      setConfirmationOpen(false);
      if (reason instanceof ApiError && reason.status === 0) {
        setPreview(null);
        setError(
          "The database change outcome is unknown because the local service disconnected during execution. "
          + "Do not repeat it. Reconnect, verify the affected records, and review App Center activity/diagnostics first."
        );
      } else {
        setError(mutationError(reason, "The change could not be executed."));
      }
    } finally {
      finishCriticalOperation();
      setExecuting(false);
    }
  }

  function addFilter() {
    const firstColumn = capabilities?.columns[0]?.name;
    if (!firstColumn) return;
    clearReview();
    setFilters((current) => [
      ...current,
      { column: firstColumn, operator: "=", value: "", conjunction: "AND" },
    ]);
  }

  function updateFilter(index: number, patch: Partial<DataMutationFilter>) {
    clearReview();
    setFilters((current) => current.map((item, itemIndex) =>
      itemIndex === index ? { ...item, ...patch } : item
    ));
  }

  function updateAssignment(column: string, patch: Partial<AssignmentDraft>) {
    clearReview();
    setAssignments((current) => ({
      ...current,
      [column]: {
        ...(current[column] ?? { selected: false, value: "", isNull: false }),
        ...patch,
      },
    }));
  }

  function toggleRow(row: Record<string, unknown>, checked: boolean) {
    clearReview();
    setSelectedRows((current) => {
      const next = new Map(current);
      const key = rowKey(row);
      if (checked) {
        if (next.size >= 200 && !next.has(key)) {
          setError("Selected-row changes are limited to 200 records. Use filters for larger changes.");
          return current;
        }
        next.set(key, selectedKey(row));
      } else {
        next.delete(key);
      }
      return next;
    });
  }

  function toggleVisibleRows(checked: boolean) {
    if (!rows) return;
    clearReview();
    setSelectedRows((current) => {
      const next = new Map(current);
      for (const row of rows.rows) {
        const key = rowKey(row);
        if (!checked) next.delete(key);
        else if (next.size < 200) next.set(key, selectedKey(row));
      }
      if (checked && rows.rows.some((row) => !next.has(rowKey(row)))) {
        setError("Only 200 records can be selected. Use filters for larger changes.");
      }
      return next;
    });
  }

  const canMutate = operation === "update"
    ? capabilities?.permissions.update
    : capabilities?.permissions.delete;
  const pageRowsSelected = Boolean(
    rows?.rows.length &&
    rows.rows.every((row) => selectedRows.has(rowKey(row)))
  );
  const operationLabel = operation === "update" ? "Update" : "Delete";
  const steps = operation === "update"
    ? [{ number: 1, label: "Target" }, { number: 2, label: "Values" }, { number: 3, label: "Review" }]
    : [{ number: 1, label: "Target" }, { number: 3, label: "Review" }];

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen && confirmationOpen) {
          if (!executing) setConfirmationOpen(false);
          return;
        }
        onOpenChange(nextOpen);
      }}
      containerClassName="max-h-none w-auto max-w-none overflow-visible"
    >
      <DialogContent
        role="dialog"
        aria-modal="true"
        aria-labelledby="data-changes-title"
        className="relative flex h-[90dvh] max-h-[680px] w-[94vw] max-w-[900px] flex-col overflow-hidden p-0 sm:h-[82dvh]"
      >
        <DialogHeader className="mb-0 flex-row items-center border-b px-4 py-3">
          <div className="flex items-center gap-2">
            <DatabaseZap className="h-5 w-5 text-primary" />
            <div>
              <DialogTitle id="data-changes-title" className="text-base">Data changes</DialogTitle>
              <p className="text-[11px] text-muted-foreground">
                {step === 1 ? "Choose exactly which records to change." : step === 2 ? "Choose columns and enter their new values." : "Check the impact before confirmation."}
              </p>
            </div>
          </div>
          <ol className="mx-auto hidden items-center gap-2 sm:flex" aria-label="Progress">
            {steps.map((item, index) => {
              const active = step === item.number;
              const done = step > item.number;
              return (
                <React.Fragment key={item.number}>
                  {index > 0 && <span className="h-px w-6 bg-border" />}
                  <li className={`flex items-center gap-1.5 text-[10px] ${active ? "font-semibold text-foreground" : "text-muted-foreground"}`}>
                    <span className={`flex h-5 w-5 items-center justify-center rounded-full ${active ? "bg-primary text-primary-foreground" : done ? "bg-emerald-700 text-white" : "bg-secondary"}`}>
                      {done ? <Check className="h-3 w-3" /> : index + 1}
                    </span>
                    {item.label}
                  </li>
                </React.Fragment>
              );
            })}
          </ol>
          <button type="button" onClick={() => onOpenChange(false)} className="ml-auto rounded p-1 text-muted-foreground hover:bg-accent" aria-label="Close data changes"><X className="h-4 w-4" /></button>
        </DialogHeader>

        {error && (
          <div className="mx-4 mt-3 flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 p-2.5 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span className="min-w-0 flex-1">{error}</span>
            {!capabilities && <Button variant="outline" size="sm" className="h-6 px-2 text-[10px]" onClick={() => setReloadNonce((value) => value + 1)}>Try again</Button>}
            <button type="button" onClick={() => setError(null)} aria-label="Dismiss error"><X className="h-3.5 w-3.5" /></button>
          </div>
        )}
        {success && (
          <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-emerald-300 bg-emerald-50 p-2.5 text-xs text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300">
            <CheckCircle2 className="h-3.5 w-3.5" /> {success}
          </div>
        )}

        <main className="min-h-0 flex-1 overflow-hidden">
          {step === 1 && (
            <div className="flex h-full min-h-0 flex-col">
              <div className="grid gap-3 border-b p-4 md:grid-cols-[minmax(260px,1fr)_220px_220px]">
                <label className="text-xs font-medium">
                  Table
                  <Select
                    value={target}
                    onChange={(event) => {
                      clearReview();
                      setTarget(event.target.value);
                    }}
                    className="mt-1 h-9 w-full rounded border border-input bg-background px-2 text-sm"
                  >
                    {tables.map((table) => <option key={`${table.schema}.${table.name}`} value={`${table.schema}.${table.name}`}>{table.schema}.{table.name}</option>)}
                  </Select>
                </label>
                <div>
                  <p className="text-xs font-medium">Action</p>
                  <div className="mt-1 grid grid-cols-2 gap-1 rounded-lg bg-secondary/60 p-1" role="group" aria-label="Change type">
                    <Button variant={operation === "update" ? "default" : "ghost"} className="h-7" disabled={Boolean(capabilities && !capabilities.permissions.update)} onClick={() => { clearReview(); setOperation("update"); }}>Update</Button>
                    <Button variant={operation === "delete" ? "destructive" : "ghost"} className="h-7" disabled={Boolean(capabilities && !capabilities.permissions.delete)} onClick={() => { clearReview(); setOperation("delete"); }}><Trash2 className="h-3.5 w-3.5" />Delete</Button>
                  </div>
                </div>
                <div>
                  <p className="text-xs font-medium">Target by</p>
                  <div className="mt-1 grid grid-cols-2 gap-1 rounded-lg bg-secondary/60 p-1">
                    <Button variant={mode === "selected_rows" ? "secondary" : "ghost"} className="h-7" disabled={Boolean(capabilities && capabilities.selected_key.length === 0)} onClick={() => { clearReview(); setMode("selected_rows"); }}>Rows</Button>
                    <Button variant={mode === "filter" ? "secondary" : "ghost"} className="h-7" onClick={() => { clearReview(); setMode("filter"); }}>Filter</Button>
                  </div>
                </div>
              </div>

              {capabilities && (
                <div className={`mx-4 mt-3 flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-[10px] ${canMutate && capabilities.permissions.select ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" : "bg-red-500/10 text-red-700 dark:text-red-300"}`}>
                  {canMutate && capabilities.permissions.select
                    ? <><ShieldCheck className="h-3.5 w-3.5" /> SQL Server permits this action.</>
                    : <><AlertTriangle className="h-3.5 w-3.5" /> This action is not permitted for this user.</>}
                  {mode === "selected_rows" && capabilities.selected_key.length > 0 && <span className="ml-auto">Unique key: {capabilities.selected_key.join(", ")}</span>}
                </div>
              )}

              {mode === "filter" && (
                <div className="mx-4 mt-3 rounded-lg border bg-card/30 p-3">
                  <div className="flex items-center">
                    <div>
                      <p className="text-xs font-medium">Matching filter</p>
                      <p className="text-[10px] text-muted-foreground">At least one complete filter is required.</p>
                    </div>
                    <Button variant="ghost" size="sm" className="ml-auto h-7" onClick={addFilter}><Plus className="h-3 w-3" /> Add filter</Button>
                  </div>
                  <div className="mt-2 space-y-2">
                    {filters.map((filter, index) => {
                      const noValue = filter.operator === "IS NULL" || filter.operator === "IS NOT NULL";
                      return (
                        <div key={index} className="grid items-center gap-2 md:grid-cols-[70px_minmax(130px,1fr)_110px_minmax(130px,1fr)_auto]">
                          {index > 0
                            ? <Select value={filter.conjunction} onChange={(event) => updateFilter(index, { conjunction: event.target.value as "AND" | "OR" })} className="h-8 rounded border bg-background px-2 text-xs"><option>AND</option><option>OR</option></Select>
                            : <span className="text-[10px] text-muted-foreground">Where</span>}
                          <Select value={filter.column} onChange={(event) => updateFilter(index, { column: event.target.value })} className="h-8 min-w-0 rounded border bg-background px-2 text-xs">
                            {capabilities?.columns.map((column) => <option key={column.name}>{column.name}</option>)}
                          </Select>
                          <Select value={filter.operator} onChange={(event) => updateFilter(index, { operator: event.target.value as FilterOperator })} className="h-8 rounded border bg-background px-2 text-xs">
                            {OPERATORS.map((operator) => <option key={operator}>{operator}</option>)}
                          </Select>
                          <div className="flex gap-1">
                            {!noValue && <input value={String(filter.value ?? "")} onChange={(event) => updateFilter(index, { value: event.target.value })} placeholder={filter.operator.includes("IN") ? "Comma-separated" : "Value"} className="h-8 min-w-0 flex-1 rounded border bg-background px-2 text-xs" />}
                            {filter.operator === "BETWEEN" && <input value={String(filter.value2 ?? "")} onChange={(event) => updateFilter(index, { value2: event.target.value })} placeholder="Second value" className="h-8 min-w-0 flex-1 rounded border bg-background px-2 text-xs" />}
                          </div>
                          <button type="button" onClick={() => { clearReview(); setFilters((current) => current.filter((_, itemIndex) => itemIndex !== index)); }} className="rounded p-1 text-muted-foreground hover:bg-red-950 hover:text-red-300" aria-label={`Remove filter ${index + 1}`}><X className="h-4 w-4" /></button>
                        </div>
                      );
                    })}
                    {filters.length === 0 && <button type="button" onClick={addFilter} className="w-full rounded-lg border border-dashed py-3 text-xs text-muted-foreground hover:border-primary hover:text-foreground">+ Add your first filter</button>}
                  </div>
                  {filters.length > 0 && (
                    <div className="mt-2 flex justify-end">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={loading}
                        onClick={() => {
                          setLoading(true);
                          setSelectedRows(new Map());
                          void loadRows(0)
                            .catch((reason) => setError(mutationError(reason, "Matching rows could not be loaded.")))
                            .finally(() => setLoading(false));
                        }}
                      >
                        <RefreshCw className="h-3 w-3" /> Refresh matching rows
                      </Button>
                    </div>
                  )}
                </div>
              )}

              <div className="mx-4 mt-3 flex min-h-0 flex-1 flex-col overflow-hidden rounded-lg border">
                <div className="flex flex-wrap items-center gap-2 border-b bg-card/30 px-3 py-2">
                  <div>
                    <p className="text-xs font-medium">{mode === "selected_rows" ? "Select records" : "Matching records"}</p>
                    <p className="text-[10px] text-muted-foreground">{mode === "selected_rows" ? "Select up to 200 rows." : "Use Refresh matching rows after editing filters."}</p>
                  </div>
                  {mode === "selected_rows" && <Badge variant="secondary" className="text-[10px]">{selectedRows.size} selected</Badge>}
                  {selectedRows.size > 0 && <button type="button" onClick={() => { setSelectedRows(new Map()); clearReview(); }} className="text-[10px] text-muted-foreground hover:text-foreground">Clear</button>}
                  <label className="relative ml-auto block w-44 max-w-full">
                    <Search className="pointer-events-none absolute left-2 top-2 h-3 w-3 text-muted-foreground" />
                    <input type="search" value={previewColumnSearch} onChange={(event) => setPreviewColumnSearch(event.target.value)} placeholder="Find a column..." aria-label="Search preview columns" className="h-7 w-full rounded border bg-background pl-7 pr-2 text-[10px]" />
                  </label>
                  <Button variant="ghost" size="icon" className="h-7 w-7" disabled={loading} onClick={() => { setLoading(true); void loadRows(offset).catch((reason) => setError(mutationError(reason, "Rows could not be loaded."))).finally(() => setLoading(false)); }} aria-label="Refresh record preview"><RefreshCw className="h-3 w-3" /></Button>
                </div>
                <div className="min-h-0 flex-1 overflow-auto">
                  {loading && <div className="flex h-full items-center justify-center gap-2 text-xs text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading records...</div>}
                  {!loading && rows && visiblePreviewColumns.length > 0 && (
                    <table className="min-w-full border-collapse text-[11px]">
                      <thead className="sticky top-0 z-10 bg-card">
                        <tr>
                          {mode === "selected_rows" && <th className="border-b border-r p-1.5"><input type="checkbox" aria-label="Select all loaded records" disabled={!capabilities?.selected_key.length || rows.rows.length === 0} checked={pageRowsSelected} onChange={(event) => toggleVisibleRows(event.target.checked)} className="accent-primary" /></th>}
                          {displayedPreviewColumns.map((column) => <th key={column} className="whitespace-nowrap border-b border-r px-2 py-1.5 text-left font-medium">{column}</th>)}
                        </tr>
                      </thead>
                      <tbody>
                        {rows.rows.map((row) => {
                          const key = rowKey(row);
                          return (
                            <tr key={key} className={selectedRows.has(key) ? "bg-primary/10" : "hover:bg-accent/30"}>
                              {mode === "selected_rows" && <td className="border-b border-r p-1.5 text-center"><input type="checkbox" aria-label={`Select record ${key}`} disabled={!capabilities?.selected_key.length} checked={selectedRows.has(key)} onChange={(event) => toggleRow(row, event.target.checked)} className="accent-primary" /></td>}
                              {displayedPreviewColumns.map((column) => <td key={column} className="max-w-72 truncate whitespace-nowrap border-b border-r px-2 py-1 font-mono" title={String(row[column] ?? "NULL")}>{displayValue(row[column])}</td>)}
                            </tr>
                          );
                        })}
                        {rows.rows.length === 0 && <tr><td colSpan={displayedPreviewColumns.length + 1} className="p-8 text-center text-muted-foreground">No matching records found.</td></tr>}
                      </tbody>
                    </table>
                  )}
                  {!loading && rows && visiblePreviewColumns.length === 0 && <div className="flex h-full items-center justify-center p-6 text-xs text-muted-foreground">No columns match “{previewColumnSearch}”.</div>}
                </div>
                {rows && (
                  <div className="flex items-center gap-2 border-t bg-card/30 px-3 py-2">
                    <span className="text-[10px] text-muted-foreground">Rows {rows.offset + (rows.rows.length ? 1 : 0)}–{rows.offset + rows.rows.length}</span>
                    <span className="ml-auto text-[10px] text-muted-foreground">{visiblePreviewColumns.length}/{rows.columns.length} columns</span>
                    {previewColumnPageCount > 1 && (
                      <>
                        <Button variant="outline" size="icon" className="h-7 w-7" disabled={previewColumnPageIndex === 0} onClick={() => setPreviewColumnPage((current) => Math.max(0, current - 1))} aria-label="Previous columns"><ChevronLeft className="h-3.5 w-3.5" /></Button>
                        <span className="text-[10px] text-muted-foreground">{previewColumnPageIndex + 1}/{previewColumnPageCount}</span>
                        <Button variant="outline" size="icon" className="h-7 w-7" disabled={previewColumnPageIndex >= previewColumnPageCount - 1} onClick={() => setPreviewColumnPage((current) => Math.min(previewColumnPageCount - 1, current + 1))} aria-label="Next columns"><ChevronRight className="h-3.5 w-3.5" /></Button>
                      </>
                    )}
                    <Button variant="outline" size="icon" className="h-7 w-7" disabled={offset === 0 || loading} onClick={() => void loadRows(Math.max(0, offset - 100))} aria-label="Previous records"><ChevronLeft className="h-3.5 w-3.5" /></Button>
                    <Button variant="outline" size="icon" className="h-7 w-7" disabled={!rows.has_more || loading} onClick={() => void loadRows(offset + 100)} aria-label="Next records"><ChevronRight className="h-3.5 w-3.5" /></Button>
                  </div>
                )}
              </div>
            </div>
          )}

          {step === 2 && operation === "update" && (
            <div className="flex h-full min-h-0 flex-col p-4">
              <div className="flex flex-wrap items-end gap-3">
                <div>
                  <h3 className="text-sm font-semibold">Set new values</h3>
                  <p className="text-[11px] text-muted-foreground">Choose only the columns you want to change. Existing values in other columns stay untouched.</p>
                </div>
                <Badge variant={selectedAssignmentCount > 0 ? "default" : "secondary"} className="ml-auto">{selectedAssignmentCount} selected</Badge>
                {selectedAssignmentCount > 0 && <Button variant="ghost" size="sm" onClick={() => { clearReview(); setAssignments((current) => Object.fromEntries(Object.entries(current).map(([name, value]) => [name, { ...value, selected: false }]))); }}>Clear</Button>}
              </div>
              <label className="relative mt-3 block max-w-sm">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
                <input type="search" value={assignmentSearch} onChange={(event) => setAssignmentSearch(event.target.value)} placeholder="Search editable columns..." aria-label="Search editable columns" className="h-9 w-full rounded-lg border bg-background pl-8 pr-3 text-xs" />
              </label>
              <div className="mt-3 min-h-0 flex-1 overflow-y-auto pr-1">
                <div className="grid gap-2 md:grid-cols-2">
                  {displayedEditableColumns.map((column) => {
                    const assignment = assignments[column.name] ?? { selected: false, value: "", isNull: false };
                    return (
                      <div key={column.name} className={`rounded-lg border p-3 ${assignment.selected ? "border-primary bg-primary/5" : "bg-card/30"}`}>
                        <label className="flex min-w-0 items-center gap-2 text-xs">
                          <input type="checkbox" aria-label={`Select ${column.name} for update`} checked={assignment.selected} onChange={(event) => updateAssignment(column.name, { selected: event.target.checked })} className="accent-primary" />
                          <span className="min-w-0 truncate font-medium" title={column.name}>{column.name}</span>
                          <Badge variant="outline" className="ml-auto shrink-0 px-1.5 py-0 font-mono text-[9px]">{column.data_type}</Badge>
                        </label>
                        {assignment.selected && (
                          <div className="mt-3 flex gap-2">
                            {column.data_type === "bit" ? (
                              <Select value={assignment.value} disabled={assignment.isNull} onChange={(event) => updateAssignment(column.name, { value: event.target.value })} aria-label={`New value for ${column.name}`} className="h-9 min-w-0 flex-1 rounded border bg-background px-2 text-xs"><option value="">Choose value</option><option value="1">True</option><option value="0">False</option></Select>
                            ) : (
                              <input type={inputType(column.data_type)} value={assignment.value} disabled={assignment.isNull} maxLength={column.max_length ?? undefined} onChange={(event) => updateAssignment(column.name, { value: event.target.value })} aria-label={`New value for ${column.name}`} placeholder={`New ${column.name}`} className="h-9 min-w-0 flex-1 rounded border bg-background px-2 text-xs" />
                            )}
                            {column.is_nullable && <label className="flex shrink-0 items-center gap-1 text-[10px]"><input type="checkbox" checked={assignment.isNull} onChange={(event) => updateAssignment(column.name, { isNull: event.target.checked })} /> Set NULL</label>}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
                {visibleEditableColumns.length === 0 && <p className="rounded-lg border border-dashed p-8 text-center text-xs text-muted-foreground">No editable columns match “{assignmentSearch}”.</p>}
                {assignmentPageCount > 1 && (
                  <div className="sticky bottom-0 mt-2 flex items-center justify-end gap-2 rounded-lg border bg-card/95 p-2 text-xs shadow">
                    <span className="mr-auto text-muted-foreground">
                      Columns {assignmentPageIndex * assignmentPageSize + 1}-{Math.min((assignmentPageIndex + 1) * assignmentPageSize, visibleEditableColumns.length)} of {visibleEditableColumns.length}
                    </span>
                    <Button variant="outline" size="sm" className="h-7" disabled={assignmentPageIndex === 0} onClick={() => setAssignmentPage((current) => Math.max(0, current - 1))}>Previous</Button>
                    <span className="text-muted-foreground">{assignmentPageIndex + 1}/{assignmentPageCount}</span>
                    <Button variant="outline" size="sm" className="h-7" disabled={assignmentPageIndex >= assignmentPageCount - 1} onClick={() => setAssignmentPage((current) => Math.min(assignmentPageCount - 1, current + 1))}>Next</Button>
                  </div>
                )}
              </div>
            </div>
          )}

          {step === 3 && preview && (
            <div className="h-full overflow-y-auto p-4">
              <div className="mx-auto max-w-2xl">
                <div className={`rounded-xl border p-5 text-center ${operation === "delete" ? "border-red-300 bg-red-50 dark:border-red-900 dark:bg-red-950/20" : "bg-card/30"}`}>
                  <div className={`mx-auto flex h-11 w-11 items-center justify-center rounded-full ${operation === "delete" ? "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300" : "bg-primary/15 text-primary"}`}>
                    {operation === "delete" ? <Trash2 className="h-5 w-5" /> : <ShieldCheck className="h-5 w-5" />}
                  </div>
                  <p className="mt-3 text-3xl font-semibold">{preview.matched_count}</p>
                  <p className="text-sm">record{preview.matched_count === 1 ? "" : "s"} will be {operation === "update" ? "updated" : "deleted"}</p>
                  <p className="mt-1 text-[11px] text-muted-foreground">Nothing has been changed yet.</p>
                </div>

                <div className="mt-3 divide-y rounded-lg border bg-card/30 text-xs">
                  <div className="flex gap-4 px-3 py-2.5"><span className="text-muted-foreground">Table</span><span className="ml-auto font-mono">{target}</span></div>
                  <div className="flex gap-4 px-3 py-2.5"><span className="text-muted-foreground">Targeting</span><span className="ml-auto">{mode === "selected_rows" ? `${selectedRows.size} selected row${selectedRows.size === 1 ? "" : "s"}` : `${filters.length} filter${filters.length === 1 ? "" : "s"}`}</span></div>
                  {operation === "update" && <div className="flex gap-4 px-3 py-2.5"><span className="text-muted-foreground">Columns</span><span className="ml-auto max-w-[70%] text-right">{Object.entries(assignments).filter(([, value]) => value.selected).map(([name]) => name).join(", ")}</span></div>}
                  <div className="flex gap-4 px-3 py-2.5"><span className="text-muted-foreground">Review expires</span><span className="ml-auto">{new Date(preview.expires_at).toLocaleTimeString()}</span></div>
                </div>

                {preview.matched_count === 0 && <p className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">No records match. Go back and change your selection or filters.</p>}
                <details className="mt-3 rounded-lg border bg-card/30">
                  <summary className="cursor-pointer px-3 py-2 text-xs font-medium text-muted-foreground">Technical SQL and parameter values</summary>
                  <div className="border-t p-3">
                    <pre className="overflow-auto whitespace-pre-wrap font-mono text-[10px]">{preview.sql}</pre>
                    <div className="mt-2 flex flex-wrap gap-1">{preview.parameters.map((parameter) => <Badge key={parameter.name} variant="outline" className="font-mono text-[9px]">{parameter.name} = {String(parameter.value ?? "NULL")}</Badge>)}</div>
                  </div>
                </details>
              </div>
            </div>
          )}
        </main>

        <DialogFooter className="mt-0 flex-wrap items-center border-t px-4 py-2.5">
          <p className="mr-auto hidden text-[10px] text-muted-foreground sm:block">Every change requires review and confirmation.</p>
          <Button variant="outline" className="h-8" onClick={() => onOpenChange(false)}>Close</Button>
          {step === 1 && (
            <Button className="h-8" variant={operation === "delete" ? "destructive" : "default"} disabled={!sessionId || !canMutate || loading || previewing} onClick={() => void continueFromTarget()}>
              {previewing && <Loader2 className="h-4 w-4 animate-spin" />}
              {operation === "update" ? "Continue" : "Review delete"}
            </Button>
          )}
          {step === 2 && (
            <>
              <Button variant="ghost" className="h-8" onClick={() => { setError(null); setStep(1); }}><ArrowLeft className="h-3.5 w-3.5" />Back</Button>
              <Button className="h-8" disabled={previewing} onClick={() => void handlePreview()}>
                {previewing && <Loader2 className="h-4 w-4 animate-spin" />}Review update
              </Button>
            </>
          )}
          {step === 3 && preview && (
            <>
              <Button variant="ghost" className="h-8" onClick={() => { clearReview(); setStep(operation === "update" ? 2 : 1); }}><ArrowLeft className="h-3.5 w-3.5" />Edit</Button>
              <Button variant={operation === "delete" ? "destructive" : "default"} className="h-8" disabled={preview.matched_count === 0} onClick={() => setConfirmationOpen(true)}>Continue to confirmation</Button>
            </>
          )}
        </DialogFooter>

        {confirmationOpen && preview && (
          <div className="absolute inset-0 z-30 flex items-center justify-center bg-black/75 p-4" onMouseDown={() => !executing && setConfirmationOpen(false)}>
            <div role="alertdialog" aria-modal="true" aria-labelledby="mutation-confirmation-title" className="w-full max-w-md rounded-xl border bg-background p-5 shadow-2xl" onMouseDown={(event) => event.stopPropagation()}>
              <div className={`mx-auto flex h-11 w-11 items-center justify-center rounded-full ${operation === "delete" ? "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300" : "bg-primary/15 text-primary"}`}>
                {operation === "delete" ? <Trash2 className="h-5 w-5" /> : <ShieldCheck className="h-5 w-5" />}
              </div>
              <h3 id="mutation-confirmation-title" className="mt-3 text-center text-base font-semibold">Confirm {operationLabel.toLowerCase()}</h3>
              <p className="mt-1 text-center text-xs text-muted-foreground">This is the final step. The database has not been changed yet.</p>
              <div className="mt-4 divide-y rounded-lg border bg-card/50 text-xs">
                <div className="flex gap-4 px-3 py-2"><span className="text-muted-foreground">Table</span><span className="ml-auto max-w-[70%] truncate font-mono">{target}</span></div>
                <div className="flex gap-4 px-3 py-2"><span className="text-muted-foreground">Records</span><strong className="ml-auto">{preview.matched_count}</strong></div>
                {operation === "update" && <div className="flex gap-4 px-3 py-2"><span className="text-muted-foreground">Columns</span><span className="ml-auto max-w-[70%] text-right">{Object.entries(assignments).filter(([, value]) => value.selected).map(([name]) => name).join(", ")}</span></div>}
              </div>
              <p className={`mt-3 rounded p-2 text-[11px] leading-relaxed ${operation === "delete" ? "bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-200" : "bg-amber-50 text-amber-800 dark:bg-amber-950/30 dark:text-amber-200"}`}>
                {operation === "delete"
                  ? "Deleted records cannot be restored from this screen. Continue only if the table and count are correct."
                  : "The chosen values will replace these columns for every matched record. Continue only if the count is correct."}
              </p>
              <div className="mt-5 flex justify-end gap-2">
                <Button variant="outline" disabled={executing} onClick={() => setConfirmationOpen(false)}>Cancel</Button>
                <Button variant={operation === "delete" ? "destructive" : "default"} disabled={executing} onClick={() => void handleExecute()}>
                  {executing && <Loader2 className="h-4 w-4 animate-spin" />}
                  Yes, {operationLabel.toLowerCase()} {preview.matched_count} record{preview.matched_count === 1 ? "" : "s"}
                </Button>
              </div>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
