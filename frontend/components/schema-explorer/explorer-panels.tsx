"use client";

import * as React from "react";
import {
  AlertTriangle,
  Bookmark,
  Check,
  ChevronRight,
  CircleDot,
  Clock,
  Columns3,
  Copy,
  Download,
  Eye,
  FileCode2,
  FileText,
  GitCompare,
  Heart,
  KeyRound,
  Loader2,
  Network,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  Table2,
  Tag,
  Trash2,
  Workflow,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import type {
  ExplorerArtifact,
  ExplorerContext,
  ExplorerGraphEdge,
  ExplorerJob,
  ExplorerObjectDetail,
  ExplorerSearchResult,
} from "@/lib/types";
import type { ExplorerDetailTab } from "@/stores/schema-explorer-store";
import { cn } from "@/lib/utils";

function objectIcon(kind: string) {
  if (kind === "column") return <Columns3 className="h-3.5 w-3.5 text-cyan-700 dark:text-cyan-400" />;
  if (kind === "view") return <Eye className="h-3.5 w-3.5 text-sky-700 dark:text-sky-400" />;
  if (kind === "procedure" || kind === "function") return <Workflow className="h-3.5 w-3.5 text-violet-700 dark:text-violet-400" />;
  if (kind === "constraint") return <KeyRound className="h-3.5 w-3.5 text-amber-700 dark:text-amber-400" />;
  if (kind === "index") return <CircleDot className="h-3.5 w-3.5 text-emerald-700 dark:text-emerald-400" />;
  if (kind === "relationship") return <Network className="h-3.5 w-3.5 text-pink-400" />;
  return <Table2 className="h-3.5 w-3.5 text-emerald-700 dark:text-emerald-400" />;
}

function highlighted(value: string, query: string) {
  const index = query ? value.toLowerCase().indexOf(query.toLowerCase()) : -1;
  if (index < 0) return value;
  return <>{value.slice(0, index)}<mark className="rounded bg-amber-400/30 text-inherit">{value.slice(index, index + query.length)}</mark>{value.slice(index + query.length)}</>;
}

interface SearchPanelProps {
  context: ExplorerContext;
  database: string;
  query: string;
  mode: string;
  kinds: string[];
  schemas: string[];
  results: ExplorerSearchResult[];
  total: number;
  nextCursor: string | null;
  selectedId?: string | null;
  compareIds: string[];
  artifacts: ExplorerArtifact[];
  loading: boolean;
  activeJob: ExplorerJob | null;
  quickPreview: boolean;
  onDatabase: (value: string) => void;
  onQuery: (value: string) => void;
  onMode: (value: "exact" | "prefix" | "partial" | "fuzzy") => void;
  onKind: (value: string) => void;
  onSchema: (value: string) => void;
  onSelect: (item: ExplorerSearchResult) => void;
  onToggleCompare: (id: string) => void;
  onCompare: () => void;
  onLoadMore: () => void;
  onRefresh: (force: boolean) => void;
  onSaveSearch: () => void;
  onArtifactSelect: (artifact: ExplorerArtifact) => void;
  onDeleteArtifact: (artifact: ExplorerArtifact) => void;
}

export const ExplorerSearchPanel = React.memo(function ExplorerSearchPanel(props: SearchPanelProps) {
  const resultRefs = React.useRef<Array<HTMLButtonElement | null>>([]);
  const [focusIndex, setFocusIndex] = React.useState(-1);
  const saved = props.artifacts.filter((item) => item.kind === "saved_search");
  const favourites = props.artifacts.filter((item) => item.kind === "favourite");
  const recent = props.artifacts.filter((item) => item.kind === "recent_search").slice(0, 8);
  return (
    <aside className="flex h-full min-w-0 flex-col bg-card/30" aria-label="Schema Explorer search">
      <div className="space-y-2 border-b p-2">
        <div className="flex items-center gap-1">
          <Select value={props.database} onChange={(event) => props.onDatabase(event.target.value)} className="h-8 min-w-0 flex-1 text-xs" aria-label="Database filter">
            {(props.context.indexed_databases?.length ?? 0) > 1 && <option value="*">All indexed databases</option>}
            {props.context.databases.map((database) => <option key={database}>{database}</option>)}
          </Select>
          <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => props.onRefresh(true)} disabled={props.activeJob?.status === "running" || props.activeJob?.status === "queued"} title="Refresh metadata catalogue">
            <RefreshCw className={cn("h-3.5 w-3.5", props.activeJob && ["queued", "running"].includes(props.activeJob.status) && "animate-spin")} />
          </Button>
        </div>
        <div className="relative">
          <Search className="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            data-explorer-search
            value={props.query}
            onChange={(event) => props.onQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                const next = Math.min(props.results.length - 1, focusIndex + 1);
                setFocusIndex(next);
                resultRefs.current[next]?.focus();
              }
              if (event.key === "Escape") props.onQuery("");
            }}
            placeholder="Search tables, columns, indexes…"
            className="h-9 pl-7 pr-8 text-sm"
            aria-label="Search database metadata"
          />
          <button type="button" onClick={props.onSaveSearch} className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-primary" title="Save this search"><Bookmark className="h-3.5 w-3.5" /></button>
        </div>
        <div className="grid grid-cols-3 gap-1">
          <Select value={props.kinds.length === 3 && ["table", "view", "column"].every((kind) => props.kinds.includes(kind)) ? "all" : props.kinds[0] ?? "all"} onChange={(event) => props.onKind(event.target.value)} className="h-7 text-[11px]" aria-label="Search type">
            <option value="all">Tables + columns</option><option value="table">Tables only</option><option value="view">Views only</option><option value="column">Columns only</option>
          </Select>
          <Select value={props.schemas[0] ?? "all"} onChange={(event) => props.onSchema(event.target.value)} className="h-7 text-[11px]" aria-label="Schema filter">
            <option value="all">All schemas</option>{props.context.schemas.map((schema) => <option key={schema}>{schema}</option>)}
          </Select>
          <Select value={props.mode} onChange={(event) => props.onMode(event.target.value as "exact" | "prefix" | "partial" | "fuzzy")} className="h-7 text-[11px]" aria-label="Search matching mode">
            <option value="partial">Contains</option><option value="exact">Exact</option><option value="prefix">Prefix</option><option value="fuzzy">Fuzzy</option>
          </Select>
        </div>
        {props.activeJob && ["queued", "running"].includes(props.activeJob.status) && (
          <div className="space-y-1 rounded border bg-muted/40 p-2 text-[10px] text-muted-foreground">
            <div className="flex justify-between"><span>{props.activeJob.message}</span><span>{props.activeJob.progress}%</span></div>
            <div className="h-1 overflow-hidden rounded bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${props.activeJob.progress}%` }} /></div>
          </div>
        )}
        {props.quickPreview && (
          <div className="rounded-md border border-primary/30 bg-primary/10 px-2.5 py-2 text-[10px] text-foreground">
            <div className="flex items-center gap-1.5 font-semibold text-primary"><Loader2 className="h-3 w-3 animate-spin" />Fast preview is ready</div>
            <p className="mt-1 text-muted-foreground">Tables, columns, and relationships come from the connected schema while advanced indexes and dependencies finish in the background.</p>
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {(favourites.length > 0 || saved.length > 0 || recent.length > 0) && !props.query && (
          <div className="mb-3 space-y-3">
            {favourites.length > 0 && <ArtifactGroup title="Favourites" icon={<Heart className="h-3 w-3" />} items={favourites} onSelect={props.onArtifactSelect} onDelete={props.onDeleteArtifact} />}
            {saved.length > 0 && <ArtifactGroup title="Saved searches" icon={<Bookmark className="h-3 w-3" />} items={saved} onSelect={props.onArtifactSelect} onDelete={props.onDeleteArtifact} />}
            {recent.length > 0 && <ArtifactGroup title="Recent" icon={<Clock className="h-3 w-3" />} items={recent} onSelect={props.onArtifactSelect} onDelete={props.onDeleteArtifact} />}
          </div>
        )}
        <div className="mb-1 flex items-center justify-between px-1 text-[10px] uppercase tracking-wide text-muted-foreground">
          <span>Results</span><span>{props.total.toLocaleString()}</span>
        </div>
        {props.loading && props.results.length === 0 && !props.quickPreview && <div className="flex items-center gap-2 p-3 text-xs text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Searching indexed metadata...</div>}
        {!props.loading && props.results.length === 0 && <p className="p-3 text-xs text-muted-foreground">No metadata matches the current search and filters.</p>}
        <div role="listbox" aria-label="Metadata search results" className="space-y-0.5">
          {props.results.map((item, index) => (
            <div key={`${item.database}:${item.kind}:${item.id}:${item.qualified_name}:${index}`} className={cn("group flex items-start rounded-md", props.selectedId === item.id && "bg-accent")}>
              <input type="checkbox" checked={props.compareIds.includes(item.parent_id ?? item.id)} onChange={() => props.onToggleCompare(item.parent_id ?? item.id)} disabled={props.quickPreview} className="ml-1.5 mt-2.5 h-3 w-3 shrink-0 accent-primary disabled:opacity-40" aria-label={`Add ${item.qualified_name} to comparison`} />
              <button
                ref={(element) => { resultRefs.current[index] = element; }}
                type="button"
                role="option"
                aria-selected={props.selectedId === item.id}
                onClick={() => props.onSelect(item)}
                onKeyDown={(event) => {
                  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                    event.preventDefault();
                    const next = event.key === "ArrowDown" ? Math.min(props.results.length - 1, index + 1) : Math.max(0, index - 1);
                    setFocusIndex(next);
                    resultRefs.current[next]?.focus();
                  }
                  if (event.key === "Enter") props.onSelect(item);
                }}
                className="flex min-w-0 flex-1 items-start gap-2 px-1.5 py-2 text-left hover:bg-accent"
              >
                <span className="mt-0.5 shrink-0">{objectIcon(item.kind)}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-xs font-medium">{highlighted(item.name, props.query)}</span>
                  <span className="block truncate text-[10px] text-muted-foreground">{item.parent_name ?? item.qualified_name}</span>
                  <span className="mt-1 flex flex-wrap gap-1">{item.data_type && <Badge variant="outline" className="px-1 py-0 text-[8px]">{item.data_type}</Badge>}{[...new Set(item.flags)].slice(0, 4).map((flag) => <Badge key={flag} variant="secondary" className="px-1 py-0 text-[8px]">{flag}</Badge>)}</span>
                </span>
                <ChevronRight className="mt-1 h-3 w-3 shrink-0 text-muted-foreground opacity-0 group-hover:opacity-100" />
              </button>
            </div>
          ))}
        </div>
        {props.nextCursor && <Button variant="ghost" size="sm" className="mt-2 w-full text-xs" onClick={props.onLoadMore} disabled={props.loading}>Load more</Button>}
      </div>
      {props.compareIds.length > 0 && (
        <div className="border-t p-2">
          <Button size="sm" className="w-full text-xs" onClick={props.onCompare} disabled={props.compareIds.length !== 2}><GitCompare className="mr-1 h-3.5 w-3.5" />Compare {props.compareIds.length}/2 selected</Button>
        </div>
      )}
    </aside>
  );
});

function ArtifactGroup({ title, icon, items, onSelect, onDelete }: { title: string; icon: React.ReactNode; items: ExplorerArtifact[]; onSelect: (item: ExplorerArtifact) => void; onDelete: (item: ExplorerArtifact) => void }) {
  return <section><h3 className="mb-1 flex items-center gap-1 px-1 text-[10px] font-semibold uppercase text-muted-foreground">{icon}{title}</h3>{items.slice(0, 8).map((item) => <div key={item.id} className="group flex items-center rounded hover:bg-accent"><button type="button" onClick={() => onSelect(item)} className="min-w-0 flex-1 truncate px-2 py-1 text-left text-xs">{item.name || String(item.value.query ?? item.target_id ?? "Saved item")}</button><button type="button" onClick={() => onDelete(item)} className="p-1 text-muted-foreground opacity-0 hover:text-destructive group-hover:opacity-100" aria-label={`Delete ${item.name ?? "saved item"}`}><Trash2 className="h-3 w-3" /></button></div>)}</section>;
}

interface DetailPanelProps {
  detail: ExplorerObjectDetail | null;
  edge: ExplorerGraphEdge | null;
  artifacts: ExplorerArtifact[];
  loading: boolean;
  onFavourite: () => void;
  onSaveNote: (text: string) => void;
  onSaveTag: (text: string) => void;
  onExport: (format: string) => void;
  onValidateRelationship: (relationshipId: string) => void;
  validationEnabled: boolean;
  quickPreview?: boolean;
}

export const ExplorerDetailPanel = React.memo(function ExplorerDetailPanel({ detail, edge, artifacts, loading, onFavourite, onSaveNote, onSaveTag, onExport, onValidateRelationship, validationEnabled, quickPreview = false }: DetailPanelProps) {
  const [note, setNote] = React.useState("");
  const [tag, setTag] = React.useState("");
  React.useEffect(() => {
    setNote(String(artifacts.find((item) => item.kind === "note" && item.target_id === detail?.id)?.value.text ?? ""));
  }, [artifacts, detail?.id]);
  if (loading && !detail) return <div className="flex h-full items-center justify-center gap-2 text-xs text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin text-primary" />Loading metadata...</div>;
  if (edge) return <aside className="h-full overflow-auto bg-card/20 p-3"><h2 className="text-sm font-semibold">Relationship</h2><Badge className={cn("mt-2", edge.derived && "border-amber-500 text-amber-800 dark:text-amber-300")} variant={edge.derived ? "outline" : "secondary"}>{edge.kind}</Badge><dl className="mt-3 space-y-2 text-xs"><Info label="Name" value={edge.label} /><Info label="Cardinality" value={edge.cardinality} /><Info label="Evidence" value={edge.evidence} /><Info label="Delete" value={edge.delete_action ?? "—"} /><Info label="Update" value={edge.update_action ?? "—"} /></dl>{edge.column_mappings.length > 0 && <div className="mt-4"><h3 className="text-xs font-semibold">Column mappings</h3>{edge.column_mappings.map((mapping, index) => <p key={index} className="mt-1 font-mono text-[10px]">{mapping.source_column} → {mapping.target_column}</p>)}</div>}{!edge.derived && <Button size="sm" className="mt-4" disabled={!validationEnabled} onClick={() => onValidateRelationship(edge.id)}><ShieldAlert className="mr-1 h-3.5 w-3.5" />Validate orphan references</Button>}{!validationEnabled && !edge.derived && <p className="mt-2 text-[10px] text-muted-foreground">Relationship validation requires profiling permission.</p>}</aside>;
  if (!detail) return <div className="flex h-full items-center justify-center p-6 text-center text-xs text-muted-foreground">Select an object, column, or relationship to inspect its metadata.</div>;
  const favourite = artifacts.some((item) => item.kind === "favourite" && item.target_id === detail.id);
  const objectTags = artifacts.filter((item) => item.kind === "tag" && item.target_id === detail.id);
  return (
    <aside className="flex h-full flex-col overflow-hidden bg-card/20">
      <div className="border-b p-3">
        <div className="flex items-start gap-2">{objectIcon(detail.kind)}<div className="min-w-0 flex-1"><h2 className="truncate text-sm font-semibold">{detail.name}</h2><p className="truncate font-mono text-[10px] text-muted-foreground">{detail.qualified_name}</p></div>{loading && <Loader2 className="mt-1 h-3.5 w-3.5 animate-spin text-primary" />}<Button size="icon" variant="ghost" className="h-7 w-7" onClick={onFavourite} disabled={quickPreview} title={favourite ? "Remove favourite" : "Add favourite"}><Heart className={cn("h-4 w-4", favourite && "fill-rose-500 text-rose-600 dark:fill-rose-400 dark:text-rose-400")} /></Button></div>
        <div className="mt-2 flex flex-wrap gap-1"><Badge variant="secondary">{detail.kind}</Badge>{detail.row_count != null && <Badge variant="outline">{detail.row_count.toLocaleString()} rows</Badge>}{detail.warnings.length > 0 && <Badge variant="outline" className="border-amber-500 text-amber-800 dark:text-amber-300">{detail.warnings.length} warnings</Badge>}</div>
        <div className="mt-2 flex flex-wrap gap-1">
          <Button size="sm" variant="outline" className="h-7 px-2 text-[10px]" onClick={() => { void navigator.clipboard.writeText(`[${detail.schema}].[${detail.name}]`).catch(() => undefined); }}><Copy className="mr-1 h-3 w-3" />Copy name</Button>
          <div className="group relative"><Button size="sm" variant="outline" className="h-7 px-2 text-[10px]" disabled={quickPreview}><Download className="mr-1 h-3 w-3" />Export</Button><div className="invisible absolute right-0 top-full z-40 mt-1 grid min-w-32 rounded border bg-popover p-1 opacity-0 shadow group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100">{["json", "csv", "xlsx", "markdown", "html", "pdf"].map((format) => <button key={format} type="button" onClick={() => onExport(format)} className="rounded px-2 py-1 text-left text-xs hover:bg-accent">{format.toUpperCase()}</button>)}</div></div>
        </div>
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3 text-xs">
        {quickPreview && <p className="rounded-md border border-primary/30 bg-primary/10 p-2 text-[10px] text-muted-foreground"><strong className="text-primary">Fast preview:</strong> basic columns and foreign keys are usable now. Advanced actions unlock automatically when background indexing finishes.</p>}
        <section><h3 className="mb-2 font-semibold">Object summary</h3><dl className="space-y-1.5"><Info label="Database" value={detail.database} /><Info label="Schema" value={detail.schema} /><Info label="Columns" value={String(detail.columns.length)} /><Info label="Relationships" value={String(detail.relationships.length)} /><Info label="Partitions" value={detail.partition_count?.toLocaleString() ?? "—"} /><Info label="Data size" value={formatBytes(detail.data_size_bytes)} /><Info label="Index size" value={formatBytes(detail.index_size_bytes)} /><Info label="Created" value={formatDate(detail.created_at)} /><Info label="Modified" value={formatDate(detail.modified_at)} /></dl></section>
        {detail.description && <section><h3 className="mb-1 font-semibold">Description</h3><p className="text-muted-foreground">{detail.description}</p></section>}
        <section><h3 className="mb-1 flex items-center gap-1 font-semibold"><FileText className="h-3 w-3" />Notes</h3><Textarea value={note} onChange={(event) => setNote(event.target.value)} disabled={quickPreview} maxLength={5000} placeholder="Add an app-only note; the database is not modified." className="min-h-20 text-xs" /><Button size="sm" className="mt-1 h-7 text-xs" disabled={quickPreview} onClick={() => onSaveNote(note)}>Save note</Button></section>
        <section><h3 className="mb-1 flex items-center gap-1 font-semibold"><Tag className="h-3 w-3" />Tags</h3><div className="mb-1 flex flex-wrap gap-1">{objectTags.map((item) => <Badge key={item.id} variant="outline">{item.name}</Badge>)}</div><div className="flex gap-1"><Input value={tag} onChange={(event) => setTag(event.target.value)} disabled={quickPreview} maxLength={50} placeholder="Tag" className="h-7 text-xs" /><Button size="sm" className="h-7" disabled={quickPreview} onClick={() => { if (tag.trim()) { onSaveTag(tag.trim()); setTag(""); } }}>Add</Button></div></section>
        <p className="rounded border border-amber-500/40 bg-amber-500/10 p-2 text-[10px] text-amber-900 dark:text-amber-200">Notes and tags are stored in this browser workspace. They do not change SQL Server extended properties.</p>
      </div>
    </aside>
  );
});

function Info({ label, value }: { label: string; value: string }) { return <div className="grid grid-cols-[90px_1fr] gap-2"><dt className="text-muted-foreground">{label}</dt><dd className="min-w-0 break-words font-medium">{value}</dd></div>; }
function formatDate(value?: string | null) { return value ? new Date(value).toLocaleString() : "—"; }
function formatBytes(value?: number | null) { if (value == null) return "—"; if (value < 1024) return `${value} B`; const units = ["KB", "MB", "GB", "TB"]; let amount = value / 1024; let index = 0; while (amount >= 1024 && index < units.length - 1) { amount /= 1024; index++; } return `${amount.toFixed(1)} ${units[index]}`; }

interface SecondaryPanelProps {
  detail: ExplorerObjectDetail | null;
  tab: ExplorerDetailTab;
  diagnostics: Array<Record<string, unknown>>;
  history: Array<Record<string, unknown>>;
  changes: Array<Record<string, unknown>>;
  comparison: Record<string, unknown> | null;
  profile: Record<string, unknown> | null;
  generatedSql: string;
  selectedIds: string[];
  profilingEnabled: boolean;
  samplesEnabled: boolean;
  advancedReady: boolean;
  schemas: string[];
  onTab: (tab: ExplorerDetailTab) => void;
  onProfile: (columnId: string, samples: boolean) => void;
  onGenerateSql: (kind: "select" | "join" | "path") => void;
  onCompareSchemas: (left: string, right: string) => void;
}

const tabItems: Array<[ExplorerDetailTab, string]> = [["overview", "Overview"], ["columns", "Columns"], ["relationships", "Relations"], ["constraints", "Constraints"], ["indexes", "Indexes"], ["profiling", "Profiling"], ["performance", "Insights"], ["sql", "SQL"], ["raw", "Raw"], ["warnings", "Warnings"], ["history", "History"]];

export const ExplorerSecondaryPanel = React.memo(function ExplorerSecondaryPanel(props: SecondaryPanelProps) {
  const detail = props.detail;
  const [profileColumn, setProfileColumn] = React.useState("");
  const [samples, setSamples] = React.useState(false);
  React.useEffect(() => setProfileColumn(detail?.columns[0]?.id ?? ""), [detail?.id, detail?.columns]);
  return (
    <div className="h-full overflow-hidden bg-card/30">
      <Tabs value={props.tab} onValueChange={(value) => props.onTab(value as ExplorerDetailTab)} className="flex h-full flex-col">
        <div className="overflow-x-auto border-b"><TabsList className="h-8 w-max rounded-none bg-transparent px-1">{tabItems.map(([value, label]) => <TabsTrigger key={value} value={value} className="h-7 px-2 text-[10px]">{label}</TabsTrigger>)}</TabsList></div>
        <div className="min-h-0 flex-1 overflow-auto p-3">
          <TabsContent value="overview" className="m-0 space-y-3"><SchemaComparison schemas={props.schemas} onCompare={props.onCompareSchemas} enabled={props.advancedReady} /><Overview detail={detail} comparison={props.comparison} /></TabsContent>
          <TabsContent value="columns" className="m-0"><Columns detail={detail} /></TabsContent>
          <TabsContent value="relationships" className="m-0"><Relationships detail={detail} /></TabsContent>
          <TabsContent value="constraints" className="m-0"><Constraints detail={detail} /></TabsContent>
          <TabsContent value="indexes" className="m-0"><Indexes detail={detail} /></TabsContent>
          <TabsContent value="profiling" className="m-0"><section className="space-y-3"><h3 className="text-xs font-semibold">Permission-controlled column profiling</h3>{!props.profilingEnabled ? <State icon={<ShieldAlert className="h-4 w-4" />} text="Profiling is disabled by deployment policy or database permissions." /> : detail ? <><div className="flex flex-wrap gap-2"><Select value={profileColumn} onChange={(event) => setProfileColumn(event.target.value)} className="h-8 min-w-48 text-xs">{detail.columns.map((column) => <option key={column.id} value={column.id} disabled={column.sensitive}>{column.name} · {column.data_type}{column.sensitive ? " · sensitive" : ""}</option>)}</Select><label className="flex items-center gap-1 text-xs"><input type="checkbox" checked={samples} disabled={!props.samplesEnabled} onChange={(event) => setSamples(event.target.checked)} />Sample values</label><Button size="sm" onClick={() => props.onProfile(profileColumn, samples)} disabled={!profileColumn}><Play className="mr-1 h-3.5 w-3.5" />Run profile</Button></div>{props.profile ? <pre className="overflow-auto rounded border bg-background p-3 text-[10px]">{JSON.stringify(props.profile, null, 2)}</pre> : <p className="text-xs text-muted-foreground">Profiles use strict timeouts and sampling for large tables. Sensitive columns are blocked.</p>}</> : <Empty />}</section></TabsContent>
          <TabsContent value="performance" className="m-0"><Insights items={props.diagnostics} /></TabsContent>
          <TabsContent value="sql" className="m-0"><section className="space-y-2"><div className="flex flex-wrap gap-1"><Button size="sm" variant="outline" onClick={() => props.onGenerateSql("select")} disabled={!detail || !props.advancedReady}><FileCode2 className="mr-1 h-3.5 w-3.5" />SELECT</Button><Button size="sm" variant="outline" onClick={() => props.onGenerateSql("join")} disabled={!props.advancedReady || props.selectedIds.length < 2}><Network className="mr-1 h-3.5 w-3.5" />Join SQL</Button><Button size="sm" variant="outline" onClick={() => props.onGenerateSql("path")} disabled={!props.advancedReady || props.selectedIds.length < 2}>Path SQL</Button>{props.generatedSql && <Button size="sm" variant="ghost" onClick={() => { void navigator.clipboard.writeText(props.generatedSql).catch(() => undefined); }}><Copy className="mr-1 h-3.5 w-3.5" />Copy</Button>}</div><Textarea readOnly value={props.generatedSql || (props.advancedReady ? "-- Select an object or two related tables to generate reviewed, read-only SQL." : "-- SQL generation unlocks when advanced metadata indexing finishes.")} className="min-h-40 font-mono text-xs" /><p className="text-[10px] text-muted-foreground">The Explorer generates SQL for review only and never executes it.</p></section></TabsContent>
          <TabsContent value="raw" className="m-0"><pre className="overflow-auto rounded border bg-background p-3 text-[10px]">{detail ? JSON.stringify(detail, null, 2) : "No object selected."}</pre></TabsContent>
          <TabsContent value="warnings" className="m-0"><Warnings detail={detail} /></TabsContent>
          <TabsContent value="history" className="m-0"><History history={props.history} changes={props.changes} /></TabsContent>
        </div>
      </Tabs>
    </div>
  );
});

function Empty() { return <p className="text-xs text-muted-foreground">Select an object to view this section.</p>; }
function State({ icon, text }: { icon: React.ReactNode; text: string }) { return <div className="flex items-center gap-2 rounded border p-3 text-xs text-muted-foreground">{icon}{text}</div>; }
function SchemaComparison({ schemas, onCompare, enabled }: { schemas: string[]; onCompare: (left: string, right: string) => void; enabled: boolean }) {
  const [left, setLeft] = React.useState(schemas[0] ?? "");
  const [right, setRight] = React.useState(schemas[1] ?? schemas[0] ?? "");
  React.useEffect(() => {
    setLeft((value) => schemas.includes(value) ? value : schemas[0] ?? "");
    setRight((value) => schemas.includes(value) ? value : schemas[1] ?? schemas[0] ?? "");
  }, [schemas]);
  return <section className="flex flex-wrap items-center gap-2 rounded border bg-background p-2" aria-label="Compare schemas"><GitCompare className="h-3.5 w-3.5 text-primary" /><span className="text-xs font-semibold">Schema comparison</span><Select value={left} onChange={(event) => setLeft(event.target.value)} disabled={!enabled} className="h-7 min-w-28 text-xs" aria-label="Left schema">{schemas.map((schema) => <option key={schema}>{schema}</option>)}</Select><Select value={right} onChange={(event) => setRight(event.target.value)} disabled={!enabled} className="h-7 min-w-28 text-xs" aria-label="Right schema">{schemas.map((schema) => <option key={schema}>{schema}</option>)}</Select><Button size="sm" variant="outline" className="h-7" disabled={!enabled || !left || !right || left === right} onClick={() => onCompare(left, right)}>Compare</Button></section>;
}
function Overview({ detail, comparison }: { detail: ExplorerObjectDetail | null; comparison: Record<string, unknown> | null }) { if (comparison) return <section><h3 className="mb-2 text-xs font-semibold">Comparison</h3><pre className="overflow-auto rounded border bg-background p-3 text-[10px]">{JSON.stringify(comparison, null, 2)}</pre></section>; if (!detail) return <Empty />; return <div className="grid gap-2 sm:grid-cols-3">{[["Columns", detail.columns.length], ["Relationships", detail.relationships.length], ["Indexes", detail.indexes.length]].map(([label, value]) => <div key={label} className="rounded border bg-background p-3"><p className="text-[10px] uppercase text-muted-foreground">{label}</p><p className="mt-1 text-lg font-semibold">{value}</p></div>)}</div>; }
function Columns({ detail }: { detail: ExplorerObjectDetail | null }) { if (!detail) return <Empty />; return <div className="overflow-auto"><table className="w-full min-w-[720px] text-left text-[10px]"><thead><tr>{["#", "Column", "Type", "Null", "Default", "Keys", "Indexes", "Description"].map((item) => <th key={item} className="p-2">{item}</th>)}</tr></thead><tbody>{detail.columns.map((column) => <tr key={column.id} className="border-t"><td className="p-2">{column.ordinal}</td><td className="p-2 font-medium">{column.name}{column.sensitive && <ShieldAlert className="ml-1 inline h-3 w-3 text-amber-700 dark:text-amber-400" />}</td><td className="p-2 font-mono">{column.data_type}{column.max_length ? `(${column.max_length})` : ""}</td><td className="p-2">{column.nullable ? "Yes" : "No"}</td><td className="max-w-40 truncate p-2 font-mono">{column.default ?? "—"}</td><td className="p-2">{column.primary_key ? "PK " : ""}{column.foreign_key ? "FK " : ""}{column.unique ? "UQ" : ""}</td><td className="p-2">{column.index_names.join(", ") || "—"}</td><td className="p-2">{column.description ?? "—"}</td></tr>)}</tbody></table></div>; }
function Relationships({ detail }: { detail: ExplorerObjectDetail | null }) { if (!detail) return <Empty />; if (!detail.relationships.length) return <State icon={<Network className="h-4 w-4" />} text="No declared relationships." />; return <div className="space-y-2">{detail.relationships.map((relationship) => <div key={relationship.id} className="rounded border p-2 text-xs"><div className="flex items-center justify-between"><strong>{relationship.name}</strong><Badge variant="outline">{relationship.cardinality}</Badge></div><p className="mt-1 font-mono text-[10px] text-muted-foreground">{relationship.source_name} → {relationship.target_name}</p><p className="mt-1 text-[10px]">{relationship.column_mappings.map((mapping) => `${mapping.source_column} → ${mapping.target_column}`).join(", ")}</p><p className="mt-1 text-[10px] text-muted-foreground">DELETE {relationship.delete_action} · UPDATE {relationship.update_action}</p></div>)}</div>; }
function Constraints({ detail }: { detail: ExplorerObjectDetail | null }) { if (!detail) return <Empty />; return <div className="space-y-1">{detail.constraints.map((item) => <div key={item.id} className="rounded border p-2 text-xs"><strong>{item.name}</strong><Badge variant="outline" className="ml-2">{item.kind}</Badge><p className="mt-1 font-mono text-[10px]">{item.columns.join(", ")}{item.definition ? ` · ${item.definition}` : ""}</p></div>)}{!detail.constraints.length && <Empty />}</div>; }
function Indexes({ detail }: { detail: ExplorerObjectDetail | null }) { if (!detail) return <Empty />; return <div className="overflow-auto"><table className="w-full min-w-[650px] text-left text-[10px]"><thead><tr><th className="p-2">Index</th><th className="p-2">Type</th><th className="p-2">Keys</th><th className="p-2">Included</th><th className="p-2">Usage window</th></tr></thead><tbody>{detail.indexes.map((item) => <tr key={item.id} className="border-t"><td className="p-2 font-medium">{item.name}{item.primary_key ? " · PK" : ""}{item.unique ? " · Unique" : ""}</td><td className="p-2">{item.type}</td><td className="p-2 font-mono">{item.columns.join(", ")}</td><td className="p-2 font-mono">{item.included_columns.join(", ") || "—"}</td><td className="p-2"><pre className="whitespace-pre-wrap">{item.usage ? JSON.stringify(item.usage) : "Permission unavailable"}</pre></td></tr>)}</tbody></table>{!detail.indexes.length && <Empty />}</div>; }
function Insights({ items }: { items: Array<Record<string, unknown>> }) { if (!items.length) return <State icon={<Check className="h-4 w-4 text-emerald-700 dark:text-emerald-400" />} text="No catalogue or heuristic findings for the current snapshot." />; return <div className="space-y-1">{items.map((item, index) => <div key={`${item.code}-${index}`} className="flex gap-2 rounded border p-2 text-xs"><AlertTriangle className={cn("mt-0.5 h-3.5 w-3.5 shrink-0", item.severity === "warning" ? "text-amber-700 dark:text-amber-400" : "text-sky-700 dark:text-sky-400")} /><div><strong>{String(item.code)}</strong><p className="text-muted-foreground">{String(item.message)}</p><p className="mt-1 text-[9px] uppercase text-muted-foreground">Evidence: {String(item.evidence ?? "unknown")}</p></div></div>)}</div>; }
function Warnings({ detail }: { detail: ExplorerObjectDetail | null }) { if (!detail) return <Empty />; return <Insights items={detail.warnings} />; }
function History({ history, changes }: { history: Array<Record<string, unknown>>; changes: Array<Record<string, unknown>> }) { return <div className="grid gap-4 lg:grid-cols-2"><section><h3 className="mb-2 text-xs font-semibold">Snapshots</h3><div className="space-y-1">{history.map((item, index) => <div key={String(item.id ?? index)} className="rounded border p-2 text-[10px]"><strong>{new Date(String(item.created_at)).toLocaleString()}</strong><p className="text-muted-foreground">{String(item.object_count)} objects · {String(item.column_count)} columns · {String(item.relationship_count)} relationships</p></div>)}</div></section><section><h3 className="mb-2 text-xs font-semibold">Changes</h3><div className="space-y-1">{changes.map((item, index) => <div key={String(item.id ?? index)} className="rounded border p-2 text-[10px]"><Badge variant={item.change_kind === "removed" ? "destructive" : "outline"}>{String(item.change_kind)}</Badge><span className="ml-2 font-mono">{String(item.qualified_name)}</span></div>)}</div></section></div>; }
