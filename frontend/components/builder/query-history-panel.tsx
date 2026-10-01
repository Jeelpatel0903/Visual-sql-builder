"use client";

import * as React from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Diff,
  History,
  Loader2,
  RotateCcw,
  Trash2,
  Upload,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import {
  clearQueryHistory,
  loadQueryHistory,
} from "@/lib/feature-storage";
import type {
  QueryHistoryDetailV2,
  QueryHistoryDiffResponse,
  QueryHistoryStatus,
  QueryHistorySummaryV2,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";

export default function QueryHistoryPanel() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const [expanded, setExpanded] = React.useState(false);
  const [items, setItems] = React.useState<QueryHistorySummaryV2[]>([]);
  const [query, setQuery] = React.useState("");
  const [status, setStatus] = React.useState<QueryHistoryStatus | "">("");
  const [selected, setSelected] = React.useState<QueryHistoryDetailV2 | null>(null);
  const [left, setLeft] = React.useState("");
  const [right, setRight] = React.useState("");
  const [diff, setDiff] = React.useState<QueryHistoryDiffResponse | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [message, setMessage] = React.useState<string | null>(null);

  React.useEffect(() => {
    const show = () => setExpanded(true);
    window.addEventListener("vsb:open-query-history", show);
    return () => window.removeEventListener("vsb:open-query-history", show);
  }, []);

  const refresh = React.useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    setError(null);
    try {
      const page = await api.queryHistory(sessionId, {
        limit: 100,
        query,
        status,
      });
      setItems(page.items);
      setLeft((value) => value || page.items[1]?.id || "");
      setRight((value) => value || page.items[0]?.id || "");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Query history could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [query, sessionId, status]);

  React.useEffect(() => {
    if (!expanded) return;
    const timeout = window.setTimeout(() => void refresh(), 250);
    return () => window.clearTimeout(timeout);
  }, [expanded, refresh]);

  const open = async (entryId: string) => {
    if (!sessionId) return;
    setLoading(true);
    setError(null);
    try {
      setSelected(await api.queryHistoryDetail(sessionId, entryId));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The history entry could not be opened.");
    } finally {
      setLoading(false);
    }
  };

  const reopen = async (entryId: string) => {
    if (!sessionId) return;
    setLoading(true);
    setError(null);
    try {
      const workspace = await api.reopenQueryHistory(sessionId, entryId);
      const index = useWorkspaceIndexStore.getState();
      index.upsert(workspace);
      index.open(workspace.id);
      index.activate(workspace.id);
      setMessage("History opened as a separate unapplied workspace copy. Review, Apply, and validate before Run.");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "History could not be reopened.");
    } finally {
      setLoading(false);
    }
  };

  const remove = async (entryId: string) => {
    if (!sessionId || !window.confirm("Delete this personal query history entry?")) return;
    try {
      await api.deleteQueryHistory(sessionId, entryId);
      if (selected?.id === entryId) setSelected(null);
      await refresh();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "History could not be deleted.");
    }
  };

  const compare = async () => {
    if (!sessionId || !left || !right || left === right) {
      setError("Choose two different decryptable history entries.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setDiff(await api.diffQueryHistory(sessionId, left, right));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Semantic history diff failed.");
    } finally {
      setLoading(false);
    }
  };

  const migrate = async () => {
    if (!sessionId) return;
    const local = loadQueryHistory();
    if (local.length === 0) {
      setMessage("No browser-local query history is available to migrate.");
      return;
    }
    if (!window.confirm(`Encrypt and import ${local.length} browser-local history entries into your server-side history? Browser data will be retained until you confirm success.`)) return;
    setLoading(true);
    try {
      const result = await api.migrateBrowserQueryHistory(
        sessionId,
        local.map((item) => ({
          sql: item.sql,
          status: "succeeded",
          row_count: item.row_count,
          duration_ms: item.elapsed_ms,
          created_at: item.ran_at,
        }))
      );
      setMessage(`Imported ${result.imported}; skipped ${result.skipped}.`);
      if (
        result.imported > 0
        && window.confirm("The encrypted import succeeded. Delete the migrated browser-local history now?")
      ) {
        clearQueryHistory();
        setMessage(`Imported ${result.imported}; skipped ${result.skipped}; browser-local history deleted.`);
      }
      await refresh();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Browser history migration failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="shrink-0 border-b border-border bg-card/30" aria-label="Semantic Query History">
      <button type="button" className="flex w-full items-center gap-2 px-2 py-1 text-left text-[11px] font-medium" onClick={() => setExpanded((value) => !value)} aria-expanded={expanded}>
        {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        <History className="h-3 w-3" />Semantic Query History
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">{items.length}</Badge>
        <span className="ml-auto text-muted-foreground">Encrypted source; no rows or parameter values</span>
      </button>
      {expanded && (
        <div className="max-h-96 overflow-auto border-t border-border p-2 text-[11px]">
          <div className="flex flex-wrap items-center gap-1">
            <Input aria-label="Search owned query history" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search decryptable source" className="h-6 w-52 text-[11px]" />
            <Select aria-label="History status" className="h-6 rounded border border-border bg-background px-1" value={status} onChange={(event) => setStatus(event.target.value as QueryHistoryStatus | "")}>
              <option value="">All statuses</option>
              {["running", "succeeded", "cancelled", "timed_out", "failed", "validation_failed", "blocked", "imported"].map((value) => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}
            </Select>
            <Button variant="outline" size="sm" className="h-6 gap-1 text-[11px]" onClick={() => void migrate()} disabled={loading}><Upload className="h-3 w-3" />Migrate browser history</Button>
            {loading && <Loader2 className="h-3 w-3 animate-spin" />}
          </div>
          {error && <p className="mt-1 flex items-center gap-1 text-red-300"><AlertTriangle className="h-3 w-3" />{error}</p>}
          {message && <p className="mt-1 text-emerald-300" role="status">{message}</p>}
          <div className="mt-2 grid gap-2 lg:grid-cols-[1.2fr_1fr]">
            <div className="rounded border border-border">
              {items.length === 0 && <p className="p-2 text-muted-foreground">No matching encrypted history entries.</p>}
              {items.map((item) => (
                <div key={item.id} className="flex items-center gap-2 border-b border-border/60 px-2 py-1 last:border-0">
                  <button type="button" className="min-w-0 flex-1 text-left" onClick={() => void open(item.id)}>
                    <span className="block">{new Date(item.created_at).toLocaleString()} · {item.status.replaceAll("_", " ")} · {item.duration_bucket} · {item.row_bucket}</span>
                    <span className="block truncate font-mono text-[10px] text-muted-foreground">{item.binding.database_name} · {item.source_hash.slice(0, 12)} · shape {item.shape_hash.slice(0, 12)}</span>
                  </button>
                  <Button variant="ghost" size="sm" className="h-6 gap-1 px-1 text-[10px]" disabled={!item.exact_source_available} onClick={() => void reopen(item.id)}><RotateCcw className="h-3 w-3" />Reopen</Button>
                  <Button variant="ghost" size="sm" className="h-6 w-6 p-0" aria-label="Delete history entry" onClick={() => void remove(item.id)}><Trash2 className="h-3 w-3" /></Button>
                </div>
              ))}
            </div>
            <div className="rounded border border-border p-2">
              <p className="mb-1 flex items-center gap-1 font-medium"><Diff className="h-3 w-3" />Semantic and text diff</p>
              <Select aria-label="Left history entry" className="mb-1 h-6 w-full rounded border border-border bg-background" value={left} onChange={(event) => setLeft(event.target.value)}>
                <option value="">Choose left</option>
                {items.filter((item) => item.exact_source_available).map((item) => <option key={item.id} value={item.id}>{new Date(item.created_at).toLocaleString()} · {item.source_hash.slice(0, 8)}</option>)}
              </Select>
              <Select aria-label="Right history entry" className="mb-1 h-6 w-full rounded border border-border bg-background" value={right} onChange={(event) => setRight(event.target.value)}>
                <option value="">Choose right</option>
                {items.filter((item) => item.exact_source_available).map((item) => <option key={item.id} value={item.id}>{new Date(item.created_at).toLocaleString()} · {item.source_hash.slice(0, 8)}</option>)}
              </Select>
              <Button variant="outline" size="sm" className="h-6 text-[11px]" onClick={() => void compare()} disabled={!left || !right || left === right}>Compare</Button>
              {diff && (
                <div className="mt-2">
                  <p>{diff.summary}</p>
                  <p className="text-muted-foreground">{diff.supported_nodes} supported nodes · {diff.unresolved_nodes} unresolved · {diff.text_hunks.filter((item) => item.kind !== "equal").length} text hunks</p>
                  {diff.semantic_changes.map((change, index) => (
                    <div key={`${change.category}-${index}`} className="mt-1 rounded bg-card p-1">
                      {change.kind} {change.category} · {change.evidence_status.replaceAll("_", " ")}
                      <p className="truncate font-mono text-[10px] text-muted-foreground">{change.before || "∅"} → {change.after || "∅"}</p>
                    </div>
                  ))}
                  <p className="mt-1 text-amber-300">“No supported semantic change detected” is not a general equivalence claim.</p>
                </div>
              )}
            </div>
          </div>
          {selected && (
            <div className="mt-2 rounded border border-border">
              <div className="flex items-center gap-2 border-b border-border px-2 py-1">
                <strong>{selected.status.replaceAll("_", " ")}</strong>
                <span>{selected.binding.server_name} / {selected.binding.database_name}</span>
                <span>revision {selected.workspace_revision ?? "unbound"}</span>
                <span>{selected.truncated ? `truncated: ${selected.truncation_reason}` : "not truncated"}</span>
              </div>
              <pre className="max-h-44 overflow-auto whitespace-pre-wrap p-2 font-mono text-[10px]">{selected.sql || "Metadata-only entry: exact source was not retained."}</pre>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
