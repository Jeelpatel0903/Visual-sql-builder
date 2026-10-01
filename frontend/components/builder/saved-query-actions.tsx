"use client";

import * as React from "react";
import {
  Clock3,
  CopyPlus,
  FolderOpen,
  Loader2,
  Save,
  Trash2,
} from "lucide-react";
import { api, ApiError, getExplorerWorkspaceId } from "@/lib/api";
import { documentToCanvas } from "@/lib/query-document";
import type { NodePosition } from "@/stores/canvas-store";
import type { SavedQuery, SavedQueryRevisionSummary, SavedQuerySummary } from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

type DialogMode = "open" | "save-as" | "history" | null;

function describeError(error: unknown, fallback: string) {
  return error instanceof ApiError || error instanceof Error ? error.message : fallback;
}

function readSavedPositions(
  value: Record<string, unknown>,
  validNodeIds: Set<string>
): Record<string, NodePosition> {
  const candidate = value.positions;
  if (!candidate || typeof candidate !== "object" || Array.isArray(candidate)) return {};
  const positions: Record<string, NodePosition> = {};
  for (const [nodeId, raw] of Object.entries(candidate)) {
    if (!validNodeIds.has(nodeId) || !raw || typeof raw !== "object" || Array.isArray(raw)) continue;
    const item = raw as Record<string, unknown>;
    if (typeof item.x === "number" && Number.isFinite(item.x)
      && typeof item.y === "number" && Number.isFinite(item.y)) {
      positions[nodeId] = { x: item.x, y: item.y };
    }
  }
  return positions;
}

export default function SavedQueryActions() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const database = useConnectionStore((state) => state.database);
  const active = useCanvasStore((state) => state.activeSavedQuery);
  const draftSql = useCanvasStore((state) => state.draftSql);
  const consistencyMode = useCanvasStore((state) => state.consistencyMode);
  const positions = useCanvasStore((state) => state.positions);
  const generating = useCanvasStore((state) => state.generating);

  const [dialog, setDialog] = React.useState<DialogMode>(null);
  const [queries, setQueries] = React.useState<SavedQuerySummary[]>([]);
  const [revisions, setRevisions] = React.useState<SavedQueryRevisionSummary[]>([]);
  const [name, setName] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [workspaceId] = React.useState(() => getExplorerWorkspaceId());

  const ensureSql = React.useCallback(() => {
    if (!draftSql.trim()) {
      setError("Write or build a query before saving it.");
      return false;
    }
    return true;
  }, [draftSql]);

  const refreshQueries = React.useCallback(async () => {
    if (!sessionId) return;
    setBusy(true);
    setError(null);
    try {
      setQueries(await api.listSavedQueries(sessionId, workspaceId));
    } catch (requestError) {
      setError(describeError(requestError, "Saved queries could not be loaded."));
    } finally {
      setBusy(false);
    }
  }, [sessionId, workspaceId]);

  const openList = React.useCallback(() => {
    setDialog("open");
    void refreshQueries();
  }, [refreshQueries]);

  const savePayload = React.useCallback(() => ({
    sql: draftSql,
    consistency_mode: consistencyMode,
    layout: { version: 2, positions },
  }), [consistencyMode, draftSql, positions]);

  const saveActive = React.useCallback(async () => {
    if (!sessionId || !active || !ensureSql()) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await api.updateSavedQuery(sessionId, workspaceId, active.id, {
        name: active.name,
        ...savePayload(),
        expected_revision: active.revision,
      });
      useCanvasStore.getState().setActiveSavedQuery(saved);
    } catch (requestError) {
      setError(describeError(requestError, "The query could not be saved."));
    } finally {
      setBusy(false);
    }
  }, [active, ensureSql, savePayload, sessionId, workspaceId]);

  const saveAs = React.useCallback(async () => {
    if (!sessionId || !ensureSql()) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Enter a name for this query.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const saved = await api.createSavedQuery(sessionId, workspaceId, {
        name: trimmedName,
        ...savePayload(),
      });
      useCanvasStore.getState().setActiveSavedQuery(saved);
      setDialog(null);
      setName("");
    } catch (requestError) {
      setError(describeError(requestError, "The query could not be saved."));
    } finally {
      setBusy(false);
    }
  }, [ensureSql, name, savePayload, sessionId, workspaceId]);

  const loadSource = React.useCallback(async (
    saved: Pick<SavedQuery, "id" | "name" | "revision" | "sql" | "consistency_mode"> & {
      layout?: Record<string, unknown>;
    }
  ) => {
    setBusy(true);
    setError(null);
    try {
      const response = await api.parseQueryDocument({
        session_id: sessionId,
        sql: saved.sql,
        consistency_mode: saved.consistency_mode,
      });
      const store = useCanvasStore.getState();
      store.clearCanvas();
      store.setConsistencyMode(saved.consistency_mode);
      if (response.document) {
        const converted = documentToCanvas(response.document, useSchemaStore.getState().schema);
        const savedPositions = readSavedPositions(
          saved.layout ?? {},
          new Set(converted.canvas.nodes.map((node) => node.id))
        );
        store.loadQueryDocument(
          saved.sql,
          response,
          converted.canvas,
          converted.tableMeta,
          { ...converted.positions, ...savedPositions }
        );
      } else {
        store.setDraftSql(saved.sql);
        store.setDocumentDiagnostics(response.diagnostics);
        store.setRunError(response.diagnostics[0]?.message ?? "This saved SQL needs attention before it can run.");
      }
      store.setActiveSavedQuery(saved);
      setDialog(null);
    } catch (requestError) {
      setError(describeError(requestError, "The saved query could not be opened."));
    } finally {
      setBusy(false);
    }
  }, [sessionId]);

  const openSaved = React.useCallback(async (summary: SavedQuerySummary) => {
    if (!sessionId) return;
    setBusy(true);
    setError(null);
    try {
      await loadSource(await api.getSavedQuery(sessionId, workspaceId, summary.id));
    } catch (requestError) {
      setError(describeError(requestError, "The saved query could not be opened."));
      setBusy(false);
    }
  }, [loadSource, sessionId, workspaceId]);

  const removeSaved = React.useCallback(async (saved: SavedQuerySummary) => {
    if (!sessionId || !window.confirm(`Delete saved query "${saved.name}"?`)) return;
    setBusy(true);
    setError(null);
    try {
      await api.deleteSavedQuery(sessionId, workspaceId, saved.id);
      if (useCanvasStore.getState().activeSavedQuery?.id === saved.id) {
        useCanvasStore.getState().setActiveSavedQuery(null);
      }
      await refreshQueries();
    } catch (requestError) {
      setError(describeError(requestError, "The saved query could not be deleted."));
      setBusy(false);
    }
  }, [refreshQueries, sessionId, workspaceId]);

  const openHistory = React.useCallback(async () => {
    if (!sessionId || !active) return;
    setDialog("history");
    setBusy(true);
    setError(null);
    try {
      setRevisions(await api.savedQueryRevisions(sessionId, workspaceId, active.id));
    } catch (requestError) {
      setError(describeError(requestError, "Revision history could not be loaded."));
    } finally {
      setBusy(false);
    }
  }, [active, sessionId, workspaceId]);

  const openRevision = React.useCallback(async (revision: SavedQueryRevisionSummary) => {
    if (!sessionId || !active) return;
    setBusy(true);
    setError(null);
    try {
      const source = await api.getSavedQueryRevision(
        sessionId, workspaceId, active.id, revision.revision
      );
      await loadSource({
        ...active,
        sql: source.sql,
        consistency_mode: source.consistency_mode,
      });
    } catch (requestError) {
      setError(describeError(requestError, "The saved revision could not be opened."));
      setBusy(false);
    }
  }, [active, loadSource, sessionId, workspaceId]);

  const disconnected = !sessionId;
  const operationBusy = busy || generating;
  const disabledTitle = disconnected ? "Connect to a database to use database-scoped saved queries." : undefined;

  return (
    <>
      <div className="flex min-w-0 items-center gap-1">
        <Button variant="ghost" size="sm" className="h-7 gap-1 px-2 text-[11px]"
          disabled={disconnected || operationBusy} title={disabledTitle} onClick={openList}>
          <FolderOpen className="h-3.5 w-3.5" /> Open
        </Button>
        <Button variant="ghost" size="sm" className="h-7 gap-1 px-2 text-[11px]"
          disabled={disconnected || operationBusy || !active || !draftSql.trim()} title={disabledTitle}
          onClick={() => void saveActive()}>
          {busy && active ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
          Save
        </Button>
        <Button variant="ghost" size="sm" className="h-7 gap-1 px-2 text-[11px]"
          disabled={disconnected || operationBusy || !draftSql.trim()} title={disabledTitle}
          onClick={() => { setError(null); setName(active ? `${active.name} copy` : ""); setDialog("save-as"); }}>
          <CopyPlus className="h-3.5 w-3.5" /> Save as
        </Button>
        <Button variant="ghost" size="sm" className="h-7 gap-1 px-2 text-[11px]"
          disabled={disconnected || operationBusy || !active} title={disabledTitle} onClick={() => void openHistory()}>
          <Clock3 className="h-3.5 w-3.5" /> History
        </Button>
        {active && <Badge variant="outline" className="max-w-44 truncate text-[10px]" title={active.name}>
          {active.name} · r{active.revision}
        </Badge>}
        {error && dialog === null && <span className="max-w-64 truncate text-[10px] text-red-400" title={error}>{error}</span>}
      </div>

      <Dialog open={dialog === "save-as"} onOpenChange={(open) => !open && setDialog(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Save query as</DialogTitle>
            <p className="text-sm text-muted-foreground">Saved in the {database ?? "current"} database workspace.</p>
          </DialogHeader>
          <div className="space-y-2">
            <Label htmlFor="saved-query-name">Query name</Label>
            <Input id="saved-query-name" autoFocus maxLength={160} value={name}
              placeholder="e.g. Monthly customer revenue" onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => { if (event.key === "Enter") void saveAs(); }} />
            {error && <p className="text-sm text-red-400">{error}</p>}
          </div>
          <DialogFooter>
            <Button variant="outline" disabled={busy} onClick={() => setDialog(null)}>Cancel</Button>
            <Button disabled={busy || !name.trim()} onClick={() => void saveAs()}>
              {busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />} Save query
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={dialog === "open"} onOpenChange={(open) => !open && setDialog(null)}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Open saved query</DialogTitle>
            <p className="text-sm text-muted-foreground">Queries saved for {database ?? "this database"} in this browser workspace.</p>
          </DialogHeader>
          <div className="max-h-[55vh] space-y-2 overflow-auto">
            {busy && queries.length === 0 && <p className="py-8 text-center text-sm text-muted-foreground">Loading saved queries...</p>}
            {!busy && queries.length === 0 && !error && <p className="py-8 text-center text-sm text-muted-foreground">No saved queries yet.</p>}
            {queries.map((saved) => (
              <div key={saved.id} className="flex items-center gap-3 rounded-md border p-3">
                <button className="min-w-0 flex-1 text-left" disabled={busy} onClick={() => void openSaved(saved)}>
                  <span className="block truncate text-sm font-medium">{saved.name}</span>
                  <span className="block text-xs text-muted-foreground">
                    r{saved.revision} · {saved.consistency_mode === "client_nolock" ? "NOLOCK policy" : "Exact SQL"} · {new Date(saved.updated_at).toLocaleString()}
                  </span>
                </button>
                <Button variant="ghost" size="sm" disabled={busy} title={`Delete ${saved.name}`}
                  onClick={() => void removeSaved(saved)}>
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            ))}
            {error && <p className="text-sm text-red-400">{error}</p>}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialog(null)}>Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={dialog === "history"} onOpenChange={(open) => !open && setDialog(null)}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>{active?.name ?? "Saved query"} history</DialogTitle>
            <p className="text-sm text-muted-foreground">Opening an older revision does not delete newer revisions. Save creates the next revision.</p>
          </DialogHeader>
          <div className="max-h-[55vh] space-y-2 overflow-auto">
            {busy && revisions.length === 0 && <p className="py-8 text-center text-sm text-muted-foreground">Loading revisions...</p>}
            {revisions.map((revision) => (
              <button key={revision.revision} disabled={busy || !active}
                className="flex w-full items-center justify-between rounded-md border p-3 text-left hover:bg-muted/50 disabled:opacity-50"
                onClick={() => void openRevision(revision)}>
                <span className="text-sm font-medium">Revision {revision.revision}</span>
                <span className="text-xs text-muted-foreground">{new Date(revision.created_at).toLocaleString()}</span>
              </button>
            ))}
            {error && <p className="text-sm text-red-400">{error}</p>}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialog(null)}>Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
