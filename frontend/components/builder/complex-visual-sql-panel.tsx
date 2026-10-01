"use client";

import * as React from "react";
import {
  Check, ChevronRight, Layers3, Loader2, LockKeyhole, PencilLine, X,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { QueryDocumentV3, QueryExpressionNodeV3 } from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

function ancestors(
  document: QueryDocumentV3,
  node: QueryExpressionNodeV3
): QueryExpressionNodeV3[] {
  const byId = new Map(document.nodes.map((item) => [item.id, item]));
  const path = [node];
  let current = node;
  while (current.parent_id && byId.has(current.parent_id)) {
    current = byId.get(current.parent_id)!;
    path.unshift(current);
  }
  return path;
}

export default function ComplexVisualSqlPanel() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const sql = useCanvasStore((state) => state.sql);
  const sqlDirty = useCanvasStore((state) => state.sqlDirty);
  const consistencyMode = useCanvasStore((state) => state.consistencyMode);
  const [expanded, setExpanded] = React.useState(false);
  const [document, setDocument] = React.useState<QueryDocumentV3 | null>(null);
  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [analyzer, setAnalyzer] = React.useState("");
  const [loading, setLoading] = React.useState(false);
  const [message, setMessage] = React.useState<string | null>(null);
  const [preview, setPreview] = React.useState<{
    source: string;
    operation: string;
    changedRanges: number;
  } | null>(null);
  const selected = document?.nodes.find((item) => item.id === selectedId)
    ?? document?.nodes.find((item) => item.id === document.root_id)
    ?? document?.nodes[0]
    ?? null;
  const children = document && selected
    ? document.nodes.filter((item) => item.parent_id === selected.id)
    : [];

  React.useEffect(() => {
    if (!expanded || !sessionId || !sql || sqlDirty) return;
    const controller = new AbortController();
    setLoading(true);
    void api.parseVisualSqlV3(
      sessionId,
      { sql, consistency_mode: consistencyMode },
      controller.signal
    ).then((response) => {
      if (!response.document) {
        setMessage(
          response.diagnostics[0]?.message
          ?? "V3 structure is unresolved; exact SQL remains authoritative."
        );
        setDocument(null);
        return;
      }
      setAnalyzer(response.analyzer_version);
      setDocument(response.document);
      setPreview(null);
      setSelectedId(response.document.root_id ?? response.document.nodes[0]?.id ?? null);
      setMessage(
        response.success
          ? null
          : "V3 shadow parse is partial. Source-locked fallback remains active."
      );
    }).catch((error) => {
      if (!controller.signal.aborted) {
        setMessage(
          error instanceof ApiError
            ? error.message
            : "V3 shadow parsing failed; exact SQL remains available."
        );
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [consistencyMode, expanded, sessionId, sql, sqlDirty]);

  const focus = (node: QueryExpressionNodeV3) => {
    setSelectedId(node.id);
    window.dispatchEvent(new CustomEvent("vsb:navigate-sql-span", {
      detail: {
        start: node.span.start_offset,
        length: node.span.length,
      },
    }));
  };

  const prepareEdit = async (operation: string) => {
    if (!sessionId || !document || !selected || !analyzer || loading) return;
    const scalarOperations = new Set([
      "add_projection",
      "add_projection_scope",
      "replace_predicate",
      "replace_scalar_expression",
    ]);
    const queryOperations = new Set([
      "replace_derived_query",
      "replace_cte_query",
      "replace_set_expression",
    ]);
    let expression: string | undefined;
    let alias: string | undefined;
    if (scalarOperations.has(operation)) {
      const current = operation === "add_projection_scope" || operation === "add_projection"
        ? ""
        : sql.slice(
          selected.span.start_offset,
          selected.span.start_offset + selected.span.length
        );
      expression = window.prompt(
        operation === "add_projection_scope" || operation === "add_projection"
          ? "Scalar SELECT expression"
          : "Replacement expression",
        current
      )?.trim();
      if (!expression) return;
    } else if (queryOperations.has(operation)) {
      expression = window.prompt(
        "Replacement read-only SELECT expression"
      )?.trim();
      if (!expression) return;
    } else if (operation === "rename_alias") {
      alias = window.prompt("Replacement alias")?.trim();
      if (!alias) return;
    } else if (operation !== "apply_nolock") {
      setMessage("This node operation has no approved property editor.");
      return;
    }
    setLoading(true);
    try {
      const response = await api.editVisualSqlV3(sessionId, {
        sql,
        consistency_mode: consistencyMode,
        base_source_hash: document.source_hash,
        expected_document_version: 3,
        expected_analyzer_version: analyzer,
        node_id: selected.id,
        operation: {
          type: operation as (
            | "add_projection_scope"
            | "add_projection"
            | "apply_nolock"
            | "replace_predicate"
            | "replace_scalar_expression"
            | "replace_derived_query"
            | "rename_alias"
            | "replace_cte_query"
            | "replace_set_expression"
          ),
          expression,
          alias,
        },
      });
      setPreview({
        source: response.source,
        operation,
        changedRanges: response.changed_ranges.length,
      });
      setMessage(
        "Parser-owned span preview is ready. Review it before staging the SQL draft."
      );
    } catch (error) {
      setPreview(null);
      setMessage(
        error instanceof ApiError ? error.message : "The V3 edit preview failed."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="shrink-0 border-b border-border bg-card/40">
      <button
        type="button"
        className="flex w-full items-center gap-2 px-2 py-1 text-left text-[11px] font-medium"
        onClick={() => setExpanded((value) => !value)}
        aria-expanded={expanded}
      >
        <Layers3 className="h-3 w-3" />
        Complex Visual SQL
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
          {document?.nodes.length ?? 0}
        </Badge>
        <span className="ml-auto text-muted-foreground">
          {expanded ? "Hide" : "Show"}
        </span>
      </button>
      {expanded && (
        <div className="space-y-2 border-t border-border p-2 text-[10px]">
          {loading && (
            <p className="flex items-center gap-1">
              <Loader2 className="h-3 w-3 animate-spin" /> Building V3 shadow structure…
            </p>
          )}
          {sqlDirty && (
            <p className="text-amber-300">
              Apply the exact SQL draft before refreshing V3 structure.
            </p>
          )}
          {document && selected && (
            <>
              <div className="flex min-w-0 flex-wrap items-center gap-0.5">
                {ancestors(document, selected).map((node, index) => (
                  <React.Fragment key={node.id}>
                    {index > 0 && <ChevronRight className="h-3 w-3" />}
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-5 px-1 text-[9px]"
                      onClick={() => focus(node)}
                    >
                      {node.label}
                    </Button>
                  </React.Fragment>
                ))}
              </div>
              <div className="rounded border border-border p-1.5">
                <div className="flex items-center gap-1">
                  <strong>{selected.label}</strong>
                  <Badge variant="outline" className="text-[9px]">
                    {selected.kind}
                  </Badge>
                  <Badge variant="outline" className="text-[9px]">
                    {selected.capability.edit}
                  </Badge>
                  {selected.capability.edit === "source_locked" && (
                    <LockKeyhole className="h-3 w-3 text-amber-300" />
                  )}
                </div>
                <p className="text-muted-foreground">
                  {selected.capability.message}
                </p>
                {selected.capability.operations.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {selected.capability.operations.map((operation) => (
                      <Button
                        key={operation}
                        variant="outline"
                        size="sm"
                        className="h-5 gap-1 px-1.5 text-[9px]"
                        onClick={() => void prepareEdit(operation)}
                        disabled={loading || sqlDirty}
                      >
                        <PencilLine className="h-3 w-3" />
                        {operation.replaceAll("_", " ")}
                      </Button>
                    ))}
                  </div>
                )}
                {selected.recursive && (
                  <p className="text-amber-300">
                    Recursive CTE: visible but source-locked.
                  </p>
                )}
                {!selected.correlation_resolved && (
                  <p className="text-amber-300">
                    Correlation binding is unresolved; property edits are locked.
                  </p>
                )}
              </div>
              {preview && (
                <div className="space-y-1 rounded border border-emerald-800 p-1.5">
                  <p>
                    Preview: {preview.operation.replaceAll("_", " ")} ·{" "}
                    {preview.changedRanges} parser-owned range
                  </p>
                  <textarea
                    readOnly
                    aria-label="V3 exact SQL edit preview"
                    value={preview.source}
                    className="min-h-28 w-full resize-y rounded border border-border bg-background p-1 font-mono text-[9px]"
                  />
                  <div className="flex gap-1">
                    <Button
                      size="sm"
                      className="h-5 gap-1 px-1.5 text-[9px]"
                      onClick={() => {
                        useCanvasStore.getState().stageExternalSqlDraft(
                          preview.source
                        );
                        setPreview(null);
                        setMessage(
                          "V3 preview staged as an unapplied SQL draft. Apply and database-validate it before Run."
                        );
                      }}
                    >
                      <Check className="h-3 w-3" /> Stage draft
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-5 gap-1 px-1.5 text-[9px]"
                      onClick={() => setPreview(null)}
                    >
                      <X className="h-3 w-3" /> Discard
                    </Button>
                  </div>
                </div>
              )}
              <div className="grid gap-1 sm:grid-cols-2">
                {children.map((node) => (
                  <button
                    type="button"
                    key={node.id}
                    className="rounded border border-border p-1.5 text-left hover:bg-accent"
                    onClick={() => focus(node)}
                  >
                    <span className="font-medium">{node.label}</span>
                    <span className="ml-1 text-muted-foreground">
                      {node.kind} · {node.capability.edit}
                    </span>
                  </button>
                ))}
              </div>
              <p className="text-muted-foreground">
                Shadow contract {analyzer}. Exact SQL remains authoritative;
                unsupported nodes stay visible and source-locked.
              </p>
            </>
          )}
          {message && <p role="status">{message}</p>}
        </div>
      )}
    </section>
  );
}
