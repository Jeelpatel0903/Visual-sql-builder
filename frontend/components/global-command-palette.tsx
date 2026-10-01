"use client";

import * as React from "react";
import {
  Braces,
  Command,
  Database,
  FileCheck2,
  FolderOpen,
  History,
  Loader2,
  Play,
  Search,
  Settings2,
  Share2,
  WandSparkles,
} from "lucide-react";
import { api, getExplorerWorkspaceId } from "@/lib/api";
import type {
  ExplorerSearchResult,
  QueryHistorySummaryV2,
  SavedQuerySummary,
  TeamQueryArtifact,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useCanvasStore } from "@/stores/canvas-store";
import { useFeatureStore } from "@/stores/feature-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useUiStore, type AppTab } from "@/stores/ui-store";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

const RECENT_KEY = "vsb-global-command-recents-v1";
const PALETTE_TRIGGER_ID = "vsb-global-command-palette-trigger";
const REMOTE_SEARCH_DEBOUNCE_MS = 75;

interface PaletteItem {
  id: string;
  group: "Action" | "Workspace" | "Query" | "Object";
  title: string;
  detail: string;
  evidence: string;
  keywords: string;
  disabledReason?: string;
  run: () => void;
}

function readRecents(): string[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]");
    return Array.isArray(parsed)
      ? parsed.filter((item): item is string => typeof item === "string").slice(0, 20)
      : [];
  } catch {
    return [];
  }
}

function recordRecent(id: string) {
  try {
    localStorage.setItem(
      RECENT_KEY,
      JSON.stringify([id, ...readRecents().filter((item) => item !== id)].slice(0, 20))
    );
  } catch {
    // Recent ordering remains optional and local-only.
  }
}

export default function GlobalCommandPalette() {
  const enabled = useFeatureStore((state) => state.features.some(
    (feature) => feature.key === "global_navigation" && feature.enabled && feature.available
  ));
  const features = useFeatureStore((state) => state.features);
  const sessionId = useConnectionStore((state) => state.sessionId);
  const database = useConnectionStore((state) => state.database);
  const schema = useSchemaStore((state) => state.schema);
  const workspaces = useWorkspaceIndexStore((state) => state.workspaces);
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const [remote, setRemote] = React.useState<ExplorerSearchResult[]>([]);
  const [savedTargets, setSavedTargets] = React.useState<SavedQuerySummary[]>([]);
  const [historyTargets, setHistoryTargets] = React.useState<QueryHistorySummaryV2[]>([]);
  const [teamTargets, setTeamTargets] = React.useState<Array<{
    teamId: string;
    teamName: string;
    artifact: TeamQueryArtifact;
  }>>([]);
  const [searching, setSearching] = React.useState(false);
  const [notice, setNotice] = React.useState<string | null>(null);
  const [editorContext, setEditorContext] = React.useState<{
    cursor: number;
    sql: string;
    dirty: boolean;
    consistencyMode: "client_nolock" | "exact";
  } | null>(null);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const localObjectIndex = React.useMemo<PaletteItem[]>(() => (
    (schema?.tables ?? []).map((table) => ({
      id: `local-object.${table.schema}.${table.name}`,
      group: "Object",
      title: `${table.schema}.${table.name}`,
      detail: `${table.type} · ${database ?? "current database"} · loaded catalog`,
      evidence: "current loaded catalog snapshot",
      keywords: `${table.schema} ${table.name} ${table.type} ${table.columns
        .map((column) => column.name)
        .join(" ")}`.toLocaleLowerCase(),
      run: () => useUiStore.getState().setTab("builder"),
    }))
  ), [database, schema?.tables]);

  React.useEffect(() => {
    if (!enabled) return;
    const keydown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLocaleLowerCase() === "k") {
        event.preventDefault();
        setOpen((value) => !value);
      }
    };
    const show = () => setOpen(true);
    window.addEventListener("keydown", keydown);
    window.addEventListener("vsb:open-command-palette", show);
    return () => {
      window.removeEventListener("keydown", keydown);
      window.removeEventListener("vsb:open-command-palette", show);
    };
  }, [enabled]);

  React.useEffect(() => {
    if (open) {
      window.setTimeout(() => {
        inputRef.current?.focus();
        window.dispatchEvent(new Event("vsb:request-editor-context"));
      }, 0);
    }
    else {
      setQuery("");
      setRemote([]);
      setSavedTargets([]);
      setHistoryTargets([]);
      setTeamTargets([]);
      setNotice(null);
      setEditorContext(null);
    }
  }, [open]);

  React.useEffect(() => {
    const receive = (event: Event) => {
      const detail = (event as CustomEvent<typeof editorContext>).detail;
      if (detail) setEditorContext(detail);
    };
    window.addEventListener("vsb:editor-context", receive);
    return () => window.removeEventListener("vsb:editor-context", receive);
  }, []);

  const featureEnabled = React.useCallback((key: string) => features.some(
    (feature) => feature.key === key && feature.enabled && feature.available
  ), [features]);

  React.useEffect(() => {
    if (
      !open
      || query.trim().length < 2
      || !sessionId
      || !featureEnabled("schema_explorer")
    ) {
      setRemote([]);
      setSearching(false);
      return;
    }
    const controller = new AbortController();
    const expectedGeneration = useConnectionStore.getState().contextGeneration;
    const timeout = window.setTimeout(() => {
      setSearching(true);
      void api.explorerSearch(
        sessionId,
        getExplorerWorkspaceId(),
        { q: query.trim(), limit: 50, mode: "auto", database: database ?? undefined },
        controller.signal
      ).then((response) => {
        if (
          !controller.signal.aborted
          && useConnectionStore.getState().contextGeneration === expectedGeneration
        ) setRemote(response.items);
      }).catch(() => {
        if (!controller.signal.aborted) setRemote([]);
      }).finally(() => {
        if (!controller.signal.aborted) setSearching(false);
      });
    }, REMOTE_SEARCH_DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [database, featureEnabled, open, query, sessionId]);

  React.useEffect(() => {
    if (!open || query.trim().length < 2 || !sessionId) {
      setSavedTargets([]);
      setHistoryTargets([]);
      setTeamTargets([]);
      return;
    }
    let active = true;
    const controller = new AbortController();
    const expectedGeneration = useConnectionStore.getState().contextGeneration;
    const stillCurrent = () => (
      active
      && useConnectionStore.getState().contextGeneration === expectedGeneration
    );
    const term = query.trim().toLocaleLowerCase();
    const load = async () => {
      const [saved, history, teams] = await Promise.allSettled([
        api.listSavedQueries(sessionId, getExplorerWorkspaceId()),
        featureEnabled("query_history_v2")
          ? api.queryHistory(
            sessionId, { limit: 20, query: query.trim() }, controller.signal
          )
          : Promise.resolve({ items: [] } as { items: QueryHistorySummaryV2[] }),
        featureEnabled("team_query_library")
          ? api.listTeams(sessionId)
          : Promise.resolve([]),
      ]);
      if (!stillCurrent()) return;
      setSavedTargets(
        saved.status === "fulfilled"
          ? saved.value.filter((item) => (
            `${item.name} ${item.database}`.toLocaleLowerCase().includes(term)
          )).slice(0, 20)
          : []
      );
      setHistoryTargets(
        history.status === "fulfilled" ? history.value.items.slice(0, 20) : []
      );
      if (teams.status !== "fulfilled") {
        setTeamTargets([]);
        return;
      }
      const visibleTeams = teams.value.filter((team) => !team.archived).slice(0, 10);
      const artifactPages = await Promise.allSettled(
        visibleTeams.map((team) => api.listTeamArtifacts(
          sessionId, team.id, { q: query.trim() }
        ))
      );
      if (!stillCurrent()) return;
      setTeamTargets(artifactPages.flatMap((page, index) => (
        page.status === "fulfilled"
          ? page.value.slice(0, 10).map((artifact) => ({
            teamId: visibleTeams[index].id,
            teamName: visibleTeams[index].name,
            artifact,
          }))
          : []
      )).slice(0, 50));
    };
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [database, featureEnabled, open, query, sessionId]);

  if (!enabled) return null;

  const setTab = (tab: AppTab) => useUiStore.getState().setTab(tab);
  const action = (
    id: string,
    title: string,
    detail: string,
    eventName?: string,
    tab: AppTab = "builder",
    requiredFeature?: string,
  ): PaletteItem => ({
    id,
    group: "Action",
    title,
    detail,
    evidence: requiredFeature
      ? "current feature capability"
      : "registered local action",
    keywords: `${title} ${detail}`,
    disabledReason: requiredFeature && !featureEnabled(requiredFeature)
      ? `${title} is disabled in Feature Settings.`
      : undefined,
    run: () => {
      setTab(tab);
      if (eventName) window.setTimeout(() => window.dispatchEvent(
        new CustomEvent("vsb:query-command", { detail: { command: eventName } })
      ), 0);
    },
  });
  const actions: PaletteItem[] = [
    action("action.validate", "Validate current query", "Builder · current database", "validate"),
    action("action.run", "Run current query", "Builder · requires applied SQL", "run"),
    action("action.format", "Format current query", "Token-equivalent preview", "format", "builder", "daily_workspace_v3"),
    action("action.snippets", "Open personal snippets", "Encrypted snippets", "snippets", "builder", "daily_workspace_v3"),
    action("action.history", "Open semantic query history", "Encrypted history; no result rows", "history", "builder", "query_history_v2"),
    action("action.settings", "Open Feature Settings", "Application action", undefined, "feature-settings"),
    action("action.explorer", "Open Schema Explorer", "Permission-scoped catalog", undefined, "schema-explorer", "schema_explorer"),
    {
      id: "action.resolve-cursor",
      group: "Action",
      title: "Go to definition at cursor",
      detail: "Parser-resolved table/view reference · ambiguity is listed",
      evidence: "parser span plus current catalog",
      keywords: "go to definition cursor resolve reference peek",
      disabledReason: !editorContext
        ? "Open the Query Builder editor to resolve a cursor reference."
        : editorContext.dirty
          ? "Apply or discard the SQL draft before resolving references."
          : !featureEnabled("schema_explorer")
            ? "Schema Explorer is disabled in Feature Settings."
            : undefined,
      run: () => {
        if (!sessionId || !editorContext) return;
        void api.parseQueryDocument({
          session_id: sessionId,
          sql: editorContext.sql,
          consistency_mode: editorContext.consistencyMode,
        }).then(async (parsed) => {
          const target = parsed.document?.nodes
            .filter((node) => (
              editorContext.cursor >= node.span.start_offset
              && editorContext.cursor <= node.span.start_offset + node.span.length
            ))
            .sort((left, right) => left.span.length - right.span.length)[0];
          if (!target) {
            setNotice(
              "The parser did not resolve a table or view at the current cursor."
            );
            setOpen(true);
            return;
          }
          const qualified = [
            target.database,
            target.schema,
            target.table,
          ].filter(Boolean).join(".");
          const response = await api.explorerSearch(
            sessionId,
            getExplorerWorkspaceId(),
            {
              q: qualified,
              limit: 20,
              mode: "exact",
              database: target.database ?? database ?? undefined,
            }
          );
          setRemote(response.items);
          setQuery(qualified);
          setNotice(
            response.items.length === 1
              ? "One catalog-verified target resolved. Select it to navigate."
              : `${response.items.length} candidates resolved; choose explicitly.`
          );
          setOpen(true);
        }).catch((error) => {
          setNotice(error instanceof Error ? error.message : "Cursor resolution failed.");
          setOpen(true);
        });
      },
    },
    {
      id: "action.rename-parameter",
      group: "Action",
      title: "Rename parameter at cursor",
      detail: "Parser-owned all-occurrence preview · comments and strings unchanged",
      evidence: "parser-proven occurrences",
      keywords: "rename local parameter refactor cursor",
      disabledReason: !editorContext
        ? "Open the Query Builder editor to rename a parameter."
        : editorContext.dirty
          ? "Apply or discard the SQL draft before refactoring."
          : !featureEnabled("query_parameters")
            ? "Typed Query Parameters are disabled in Feature Settings."
            : undefined,
      run: () => {
        if (!sessionId || !editorContext) return;
        void api.discoverQueryParameters(sessionId, {
          sql: editorContext.sql,
          consistency_mode: editorContext.consistencyMode,
        }).then(async (discovery) => {
          const parameter = discovery.parameters.find((item) => (
            item.occurrences.some((occurrence) => (
              editorContext.cursor >= occurrence.span.start_offset
              && editorContext.cursor
                <= occurrence.span.start_offset + occurrence.span.length
            ))
          ));
          if (!parameter) {
            setNotice("No parser-proven parameter occurrence is at the cursor.");
            setOpen(true);
            return;
          }
          const replacement = window.prompt(
            `Rename ${parameter.name} across ${parameter.occurrences.length} parser-proven occurrence(s)`,
            parameter.name
          )?.trim();
          if (!replacement || replacement === parameter.name) {
            setOpen(true);
            return;
          }
          const preview = await api.editQueryDocument({
            session_id: sessionId,
            sql: editorContext.sql,
            base_source_hash: discovery.source_hash,
            consistency_mode: editorContext.consistencyMode,
            operation: {
              type: "rename_parameter",
              projection_id: parameter.canonical_name,
              expression: replacement,
            },
          });
          useCanvasStore.getState().stageExternalSqlDraft(preview.source);
          setNotice(
            `Renamed ${preview.changed_ranges.length} parser-proven occurrence(s) in an unapplied draft. Apply and database-validate before Run.`
          );
          setOpen(true);
        }).catch((error) => {
          setNotice(error instanceof Error ? error.message : "Parameter refactor failed.");
          setOpen(true);
        });
      },
    },
  ];
  const workspaceItems: PaletteItem[] = workspaces.map((workspace) => ({
    id: `workspace.${workspace.id}`,
    group: "Workspace",
    title: workspace.name,
    detail: `${workspace.binding.database_name} · revision ${workspace.revision} · ${workspace.state}`,
    evidence: "current encrypted workspace index",
    keywords: `${workspace.name} ${workspace.binding.database_name} workspace query`,
    run: () => {
      const index = useWorkspaceIndexStore.getState();
      index.open(workspace.id);
      index.activate(workspace.id);
      setTab("builder");
    },
  }));
  const savedItems: PaletteItem[] = savedTargets.map((saved) => ({
    id: `saved-query.${saved.id}`,
    group: "Query",
    title: saved.name,
    detail: `Personal saved query · ${saved.database} · revision ${saved.revision}`,
    evidence: "current principal-scoped saved query",
    keywords: `${saved.name} ${saved.database} saved query`,
    run: () => {
      void api.getSavedQuery(
        sessionId!, getExplorerWorkspaceId(), saved.id
      ).then((detail) => {
        useCanvasStore.getState().stageExternalSqlDraft(detail.sql);
        setTab("builder");
      });
    },
  }));
  const historyItems: PaletteItem[] = historyTargets.map((entry) => ({
    id: `history-query.${entry.id}`,
    group: "Query",
    title: `Query run ${new Date(entry.created_at).toLocaleString()}`,
    detail: `${entry.status} · ${entry.binding.database_name} · ${entry.source_hash.slice(0, 10)}`,
    evidence: "current principal-scoped retained history",
    keywords: `${entry.status} ${entry.binding.database_name} history ${entry.source_hash}`,
    disabledReason: entry.exact_source_available
      ? undefined
      : "Exact source is no longer retained for this history entry.",
    run: () => {
      void api.reopenQueryHistory(sessionId!, entry.id).then((workspace) => {
        window.dispatchEvent(new CustomEvent("vsb:open-workspace", {
          detail: { workspaceId: workspace.id },
        }));
        setTab("builder");
      });
    },
  }));
  const teamItems: PaletteItem[] = teamTargets.map(({ teamId, teamName, artifact }) => ({
    id: `team-query.${artifact.id}`,
    group: "Query",
    title: artifact.name,
    detail: `Team query · ${teamName} · r${artifact.revision} · ${artifact.status}`,
    evidence: "current membership-authorized team artifact",
    keywords: `${artifact.name} ${artifact.description} ${artifact.tags.join(" ")} ${teamName}`,
    run: () => {
      window.dispatchEvent(new CustomEvent("vsb:open-team-artifact", {
        detail: { teamId, artifactId: artifact.id },
      }));
      setTab("builder");
    },
  }));
  const needle = query.trim().toLocaleLowerCase();
  // Keep opening work independent of catalogue size. The normalized index is
  // rebuilt only when the loaded schema changes, and catalogue candidates are
  // materialized only for an intentional search.
  const localObjects = needle.length >= 2
    ? localObjectIndex.filter((item) => item.keywords.includes(needle)).slice(0, 100)
    : [];
  const openObject = (object: ExplorerSearchResult) => {
    const origin = {
      ...(window.history.state && typeof window.history.state === "object"
        ? window.history.state
        : {}),
      vsbTab: useUiStore.getState().tab,
      vsbFocusId: PALETTE_TRIGGER_ID,
    };
    window.history.replaceState(origin, "", window.location.href);
    const url = new URL(window.location.href);
    url.searchParams.set("tab", "schema-explorer");
    url.searchParams.set("object", object.id);
    if (object.database) url.searchParams.set("database", object.database);
    window.history.pushState(
      { vsbTab: "schema-explorer" },
      "",
      url
    );
    window.dispatchEvent(new Event("vsb:location-change"));
    setTab("schema-explorer");
  };
  const remoteObjects: PaletteItem[] = remote.map((object) => ({
    id: `catalog-object.${object.id}`,
    group: "Object",
    title: object.qualified_name,
    detail: `${object.kind} · ${object.database} · catalog verified · ${object.highlights.join(", ") || "name match"}`,
    evidence: "current permission-scoped catalog search",
    keywords: `${object.qualified_name} ${object.database}.${object.qualified_name} ${object.kind} ${object.database} ${object.description ?? ""}`,
    run: () => openObject(object),
  }));
  const all = [
    ...actions,
    ...workspaceItems,
    ...savedItems,
    ...historyItems,
    ...teamItems,
    ...remoteObjects,
    ...localObjects,
  ];
  const unique = Array.from(new Map(all.map((item) => [item.id, item])).values());
  const recents = readRecents();
  const filtered = unique
    .filter((item) => !needle || item.keywords.toLocaleLowerCase().includes(needle))
    .sort((left, right) => {
      const leftRecent = recents.indexOf(left.id);
      const rightRecent = recents.indexOf(right.id);
      return (leftRecent < 0 ? 999 : leftRecent) - (rightRecent < 0 ? 999 : rightRecent);
    })
    .slice(0, 100);
  const run = (item: PaletteItem) => {
    if (item.disabledReason) return;
    recordRecent(item.id);
    setOpen(false);
    item.run();
  };

  const icons = {
    Action: Command,
    Workspace: FolderOpen,
    Query: Share2,
    Object: Database,
  };
  const actionIcons: Record<string, React.ComponentType<{ className?: string }>> = {
    "action.validate": FileCheck2,
    "action.run": Play,
    "action.format": WandSparkles,
    "action.snippets": Braces,
    "action.history": History,
    "action.settings": Settings2,
    "action.explorer": Search,
  };

  return (
    <>
      <Button id={PALETTE_TRIGGER_ID} variant="outline" size="sm" className="h-8 gap-1.5 px-2 text-xs" onClick={() => setOpen(true)} aria-label="Open global command palette">
        <Command className="h-3.5 w-3.5" />
        <span className="hidden lg:inline">Search</span>
        <kbd className="hidden rounded border border-border px-1 text-[10px] xl:inline">Ctrl K</kbd>
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-2xl gap-0 overflow-hidden p-0">
          <DialogHeader className="border-b border-border p-3">
            <DialogTitle className="flex items-center gap-2 text-sm"><Command className="h-4 w-4" />Global navigation</DialogTitle>
          </DialogHeader>
          <div className="relative border-b border-border">
            <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted-foreground" />
            <Input ref={inputRef} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search actions, workspaces, objects, or columns" className="h-10 rounded-none border-0 pl-9 pr-9 focus-visible:ring-0" onKeyDown={(event) => {
              if (event.key === "Enter" && filtered[0] && !filtered[0].disabledReason) {
                event.preventDefault();
                run(filtered[0]);
              }
            }} />
            {searching && <Loader2 className="absolute right-3 top-3 h-4 w-4 animate-spin text-muted-foreground" />}
          </div>
          <div className="max-h-[60vh] overflow-auto p-1" role="listbox" aria-label="Global navigation results">
            {notice && (
              <p className="m-1 rounded border border-border px-2 py-1 text-[10px]" role="status">
                {notice}
              </p>
            )}
            {(["Action", "Workspace", "Query", "Object"] as const).map((group) => {
              const groupItems = filtered.filter((item) => item.group === group);
              if (!groupItems.length) return null;
              const GroupIcon = icons[group];
              return (
                <div key={group}>
                  <p className="flex items-center gap-1 px-2 py-1 text-[10px] font-semibold uppercase text-muted-foreground"><GroupIcon className="h-3 w-3" />{group}</p>
                  {groupItems.map((item) => {
                    const ItemIcon = actionIcons[item.id] ?? GroupIcon;
                    return (
                      <button key={item.id} type="button" role="option" aria-selected={false} aria-disabled={Boolean(item.disabledReason)} className="flex w-full items-start gap-2 rounded px-2 py-1.5 text-left text-xs hover:bg-accent disabled:opacity-50" disabled={Boolean(item.disabledReason)} title={item.disabledReason} onClick={() => run(item)}>
                        <ItemIcon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        <span className="min-w-0"><span className="block truncate font-medium">{item.title}</span><span className="block truncate text-[10px] text-muted-foreground">{item.disabledReason || `${item.detail} · ${item.evidence}`}</span></span>
                      </button>
                    );
                  })}
                </div>
              );
            })}
            {filtered.length === 0 && <p className="p-4 text-center text-xs text-muted-foreground">No permission-visible target or registered action matches this search.</p>}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
