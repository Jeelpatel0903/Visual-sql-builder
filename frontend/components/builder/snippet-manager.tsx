"use client";

import * as React from "react";
import { Download, FilePlus2, Loader2, Save, Trash2, Upload } from "lucide-react";
import { api } from "@/lib/api";
import type {
  SnippetCreate,
  SnippetDetail,
  SnippetExport,
  SnippetPayload,
  SnippetSummary,
} from "@/lib/types";
import { newIdempotencyKey } from "@/lib/workspace-runtime";
import { useConnectionStore } from "@/stores/connection-store";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

function payload(source: string): SnippetPayload {
  const names = new Set<string>();
  const pattern = /\$\{([A-Za-z][A-Za-z0-9_]*)\}/gu;
  for (const match of source.matchAll(pattern)) names.add(match[1]);
  return {
    payload_version: 1,
    source,
    placeholders: [...names].map((name, index) => ({
      name,
      order: index + 1,
      default: "",
      choices: [],
    })),
    selected_text_placeholder: null,
    final_cursor_marker: "$0",
  };
}

export default function SnippetManager({
  open,
  onOpenChange,
  onChanged,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onChanged?: () => void;
}) {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const [items, setItems] = React.useState<SnippetSummary[]>([]);
  const [selected, setSelected] = React.useState<SnippetDetail | null>(null);
  const [query, setQuery] = React.useState("");
  const [name, setName] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [source, setSource] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const fileRef = React.useRef<HTMLInputElement>(null);

  const load = React.useCallback(async () => {
    if (!sessionId) return;
    setBusy(true);
    setError(null);
    try {
      setItems(await api.listSnippets(sessionId, query));
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Snippets could not be loaded.");
    } finally {
      setBusy(false);
    }
  }, [query, sessionId]);

  React.useEffect(() => {
    if (open) void load();
  }, [load, open]);

  const choose = React.useCallback(async (summary: SnippetSummary) => {
    if (!sessionId) return;
    setBusy(true);
    try {
      const detail = await api.getSnippet(sessionId, summary.id);
      setSelected(detail);
      setName(detail.name);
      setDescription(detail.description);
      setSource(detail.payload.source);
      setError(null);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Snippet could not be opened.");
    } finally {
      setBusy(false);
    }
  }, [sessionId]);

  const startNew = React.useCallback(() => {
    setSelected(null);
    setName("");
    setDescription("");
    setSource("");
    setError(null);
  }, []);

  const save = React.useCallback(async () => {
    if (!sessionId || !name.trim() || !source.trim()) {
      setError("Enter a snippet name and source.");
      return;
    }
    setBusy(true);
    const body: SnippetCreate = {
      name: name.trim(),
      description: description.trim(),
      payload: payload(source),
    };
    try {
      const detail = selected
        ? await api.updateSnippet(
            sessionId,
            selected.id,
            newIdempotencyKey("snippet-update"),
            { ...body, expected_revision: selected.revision }
          )
        : await api.createSnippet(
            sessionId,
            newIdempotencyKey("snippet-create"),
            body
          );
      setSelected(detail);
      setName(detail.name);
      setDescription(detail.description);
      setSource(detail.payload.source);
      await load();
      onChanged?.();
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Snippet could not be saved.");
    } finally {
      setBusy(false);
    }
  }, [description, load, name, onChanged, selected, sessionId, source]);

  const remove = React.useCallback(async () => {
    if (!sessionId || !selected || !window.confirm(`Delete ${selected.name}?`)) return;
    setBusy(true);
    try {
      await api.deleteSnippet(
        sessionId,
        selected.id,
        selected.revision,
        newIdempotencyKey("snippet-delete")
      );
      startNew();
      await load();
      onChanged?.();
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : "Snippet could not be deleted.");
    } finally {
      setBusy(false);
    }
  }, [load, onChanged, selected, sessionId, startNew]);

  const exportAll = React.useCallback(async () => {
    if (!sessionId) return;
    setBusy(true);
    try {
      const exported = await api.exportSnippets(sessionId);
      const blob = new Blob(
        [JSON.stringify(exported, null, 2)],
        { type: "application/json" }
      );
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "visual-sql-builder-snippets.json";
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (exportError) {
      setError(exportError instanceof Error ? exportError.message : "Snippets could not be exported.");
    } finally {
      setBusy(false);
    }
  }, [sessionId]);

  const importFile = React.useCallback(async (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || !sessionId) return;
    if (file.size > 5_000_000) {
      setError("Snippet import files must be 5 MB or smaller.");
      return;
    }
    setBusy(true);
    try {
      const parsed = JSON.parse(await file.text()) as Partial<SnippetExport>;
      if (
        parsed.format_version !== 1
        || !Array.isArray(parsed.snippets)
      ) {
        throw new Error("This is not a version-1 Visual SQL Builder snippet export.");
      }
      await api.importSnippets(
        sessionId,
        newIdempotencyKey("snippet-import"),
        parsed.snippets,
        "rename"
      );
      await load();
      onChanged?.();
    } catch (importError) {
      setError(importError instanceof Error ? importError.message : "Snippet import failed.");
    } finally {
      setBusy(false);
    }
  }, [load, onChanged, sessionId]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] max-w-4xl overflow-hidden">
        <DialogHeader>
          <DialogTitle>Personal SQL snippets</DialogTitle>
          <p className="text-sm text-muted-foreground">
            Snippet source is encrypted. Expansion inserts editor text only and never runs it. Use {"${Name}"} placeholders and $0 for the final cursor.
          </p>
        </DialogHeader>
        <div className="grid min-h-0 gap-4 md:grid-cols-[260px_1fr]">
          <div className="min-h-0 space-y-2">
            <div className="flex gap-1">
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => event.key === "Enter" && void load()}
                placeholder="Search snippets"
                aria-label="Search snippets"
              />
              <Button variant="outline" size="sm" onClick={() => void load()}>Search</Button>
            </div>
            <div className="max-h-[44vh] space-y-1 overflow-auto rounded-md border border-border p-1">
              {items.map((item) => (
                <button
                  type="button"
                  key={item.id}
                  onClick={() => void choose(item)}
                  className={`block w-full rounded px-2 py-2 text-left text-xs hover:bg-accent ${selected?.id === item.id ? "bg-accent" : ""}`}
                >
                  <span className="block truncate font-medium">{item.name}</span>
                  <span className="block truncate text-[10px] text-muted-foreground">{item.description || `Revision ${item.revision}`}</span>
                </button>
              ))}
              {items.length === 0 && !busy && <p className="p-4 text-center text-xs text-muted-foreground">No snippets found.</p>}
            </div>
            <div className="flex flex-wrap gap-1">
              <Button size="sm" variant="outline" onClick={startNew}><FilePlus2 className="mr-1 h-3.5 w-3.5" />New</Button>
              <Button size="sm" variant="outline" onClick={() => void exportAll()}><Download className="mr-1 h-3.5 w-3.5" />Export</Button>
              <Button size="sm" variant="outline" onClick={() => fileRef.current?.click()}><Upload className="mr-1 h-3.5 w-3.5" />Import</Button>
              <input ref={fileRef} type="file" accept="application/json,.json" className="hidden" onChange={(event) => void importFile(event)} />
            </div>
          </div>
          <div className="space-y-3">
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="space-y-1 text-xs">
                <span>Name</span>
                <Input value={name} maxLength={160} onChange={(event) => setName(event.target.value)} />
              </label>
              <label className="space-y-1 text-xs">
                <span>Description</span>
                <Input value={description} maxLength={1_000} onChange={(event) => setDescription(event.target.value)} />
              </label>
            </div>
            <label className="block space-y-1 text-xs">
              <span>Snippet source</span>
              <Textarea
                value={source}
                maxLength={500_000}
                onChange={(event) => setSource(event.target.value)}
                className="min-h-64 font-mono text-xs"
                spellCheck={false}
              />
            </label>
            <p className="text-[11px] text-muted-foreground">
              Detected placeholders: {[...source.matchAll(/\$\{([A-Za-z][A-Za-z0-9_]*)\}/gu)].map((match) => match[1]).join(", ") || "none"}
            </p>
            {error && <p className="rounded border border-red-500/30 bg-red-500/10 p-2 text-xs text-red-200" role="alert">{error}</p>}
          </div>
        </div>
        <DialogFooter className="flex-wrap">
          {selected && <Button variant="destructive" onClick={() => void remove()} disabled={busy}><Trash2 className="mr-1 h-4 w-4" />Delete</Button>}
          <Button variant="outline" onClick={() => onOpenChange(false)}>Close</Button>
          <Button onClick={() => void save()} disabled={busy || !name.trim() || !source.trim()}>
            {busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Save className="mr-1 h-4 w-4" />}
            Save snippet
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
