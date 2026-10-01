"use client";

import * as React from "react";
import {
  Activity,
  BookOpen,
  Copy,
  Database,
  Download,
  GitCompare,
  History,
  Lightbulb,
  Menu,
  Network,
  PanelLeftClose,
  Save,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/select";
import { api, ApiError } from "@/lib/api";
import {
  clearQueryHistory,
  deleteQueryTemplate,
  getSafetyMode,
  loadQueryHistory,
  loadQueryTemplates,
  saveQueryTemplate,
  setSafetyMode,
} from "@/lib/feature-storage";
import {
  analyzeSqlRisk,
  dependencySummary,
  explainCanvas,
  generateDocumentation,
  performanceInsights,
  suggestJoins,
} from "@/lib/sql-insights";
import type { CanvasState, QueryHistoryItem, QueryTemplate, SchemaResponse, TableInfo } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useSpStore } from "@/stores/sp-store";
import { useUiStore } from "@/stores/ui-store";

type Destination = "overview" | "schema" | "draft" | "health" | "performance" | "relationships" | "templates" | "history" | "compare" | "docs";
type Feedback = { tone: "success" | "error" | "info"; message: string } | null;

const NAV_GROUPS: Array<{ label: string; items: Array<{ id: Destination; label: string; description: string; icon: React.ElementType }> }> = [
  {
    label: "Query intelligence",
    items: [
      { id: "overview", label: "Overview", description: "Workspace status and shortcuts", icon: Activity },
      { id: "schema", label: "Schema Search", description: "Find tables, columns, and objects", icon: Search },
      { id: "draft", label: "Query Draft", description: "Deterministic keyword drafting", icon: Sparkles },
      { id: "health", label: "Query Health", description: "Explanation, risk, and export", icon: ShieldCheck },
      { id: "performance", label: "Join & Performance", description: "Connection and tuning guidance", icon: Lightbulb },
    ],
  },
  {
    label: "Knowledge & reuse",
    items: [
      { id: "relationships", label: "Table Relationships", description: "Database foreign-key evidence", icon: Network },
      { id: "templates", label: "Templates", description: "Save and restore visual queries", icon: Save },
      { id: "history", label: "History", description: "Recent query executions", icon: History },
      { id: "compare", label: "Object Compare", description: "Line-level SP and view comparison", icon: GitCompare },
      { id: "docs", label: "Documentation / Flow", description: "SP documentation and flow tools", icon: BookOpen },
    ],
  },
];

function objectName(table: TableInfo) {
  return `${table.schema}.${table.name}`;
}

function describeError(error: unknown, fallback: string) {
  return error instanceof ApiError || error instanceof Error ? error.message : fallback;
}

function downloadText(filename: string, mime: string, content: string): boolean {
  try {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    return true;
  } catch {
    return false;
  }
}

function useCanvasSnapshot(): CanvasState {
  const nodes = useCanvasStore((state) => state.nodes);
  const joins = useCanvasStore((state) => state.joins);
  const columns = useCanvasStore((state) => state.columns);
  const filters = useCanvasStore((state) => state.filters);
  const groupBy = useCanvasStore((state) => state.groupBy);
  const orderBy = useCanvasStore((state) => state.orderBy);
  const distinct = useCanvasStore((state) => state.distinct);
  const top = useCanvasStore((state) => state.top);
  return React.useMemo(() => ({ nodes, joins, columns, filters, group_by: groupBy, order_by: orderBy, distinct, top }), [nodes, joins, columns, filters, groupBy, orderBy, distinct, top]);
}

function buildMetaForCanvas(schema: SchemaResponse | null, canvas: CanvasState) {
  const index = new Map((schema?.tables ?? []).map((table) => [`${table.schema}.${table.name}`.toLocaleLowerCase(), table]));
  return Object.fromEntries(canvas.nodes.flatMap((node) => {
    const meta = index.get(`${node.schema}.${node.table}`.toLocaleLowerCase());
    return meta ? [[node.id, meta] as [string, TableInfo]] : [];
  }));
}

function Panel({ title, description, icon: Icon, children, actions }: { title: string; description: string; icon: React.ElementType; children: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <section className="mx-auto w-full max-w-6xl rounded-xl border border-border bg-card/50 shadow-sm">
      <header className="flex flex-wrap items-start gap-3 border-b border-border px-4 py-4 sm:px-6">
        <div className="rounded-lg border border-primary/25 bg-primary/10 p-2 text-primary"><Icon className="h-5 w-5" /></div>
        <div className="min-w-0 flex-1"><h2 className="text-base font-semibold">{title}</h2><p className="mt-0.5 text-xs text-muted-foreground">{description}</p></div>
        {actions}
      </header>
      <div className="space-y-4 p-4 sm:p-6">{children}</div>
    </section>
  );
}

function Notice({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null;
  return <div role={feedback.tone === "error" ? "alert" : "status"} className={cn("rounded-lg border px-3 py-2 text-xs", feedback.tone === "error" && "border-red-800 bg-red-950/30 text-red-200", feedback.tone === "success" && "border-emerald-800 bg-emerald-950/30 text-emerald-200", feedback.tone === "info" && "border-border bg-muted/40 text-muted-foreground")}>{feedback.message}</div>;
}

function EmptyState({ children }: { children: React.ReactNode }) {
  return <div className="rounded-lg border border-dashed border-border bg-background/40 px-4 py-8 text-center text-sm text-muted-foreground">{children}</div>;
}

function ConnectionState({ children }: { children: React.ReactNode }) {
  return <div className="rounded-lg border border-amber-800/60 bg-amber-950/20 px-4 py-3 text-sm text-amber-200"><Database className="mr-2 inline h-4 w-4" />{children}</div>;
}

function OverviewPanel() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const database = useConnectionStore((state) => state.database);
  const schema = useSchemaStore((state) => state.schema);
  const loading = useSchemaStore((state) => state.loading);
  const error = useSchemaStore((state) => state.error);
  const canvas = useCanvasSnapshot();
  const setTab = useUiStore((state) => state.setTab);
  const cards = [
    ["Tables and views", schema?.tables.length ?? 0],
    ["Stored procedures", schema?.procedures.length ?? 0],
    ["Canvas tables", canvas.nodes.length],
    ["Canvas joins", canvas.joins.length],
  ];
  return <Panel title="Insights Overview" description="A concise health check for the connected catalogue and current visual query." icon={Activity}>
    {!sessionId && <ConnectionState>Connect to SQL Server to load catalogue insights and object comparison.</ConnectionState>}
    {loading && <Notice feedback={{ tone: "info", message: "Loading schema metadata…" }} />}
    {error && <Notice feedback={{ tone: "error", message: error }} />}
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{cards.map(([label, value]) => <div key={label} className="rounded-lg border border-border bg-background/60 p-4"><p className="text-2xl font-semibold">{value}</p><p className="mt-1 text-xs text-muted-foreground">{label}</p></div>)}</div>
    <div className="grid gap-3 md:grid-cols-2">
      <div className="rounded-lg border border-border p-4"><h3 className="text-sm font-semibold">Current workspace</h3><p className="mt-2 text-xs text-muted-foreground">{database ? `Connected to ${database}.` : "No database selected."} The Query Builder contains {canvas.columns.length} output column{canvas.columns.length === 1 ? "" : "s"}.</p><Button size="sm" className="mt-3" onClick={() => setTab("builder")}>Open Query Builder</Button></div>
      <div className="rounded-lg border border-border p-4"><h3 className="text-sm font-semibold">Stored procedure flow</h3><p className="mt-2 text-xs text-muted-foreground">Deep procedure/view parsing, timelines, previews, and diagrams remain available in the dedicated SP Diagram workspace.</p><Button size="sm" variant="outline" className="mt-3" onClick={() => setTab("sp")}>Open SP Diagram</Button></div>
    </div>
  </Panel>;
}

function SchemaSearchPanel() {
  const schema = useSchemaStore((state) => state.schema);
  const loading = useSchemaStore((state) => state.loading);
  const error = useSchemaStore((state) => state.error);
  const [query, setQuery] = React.useState("");
  const deferredQuery = React.useDeferredValue(query.trim().toLocaleLowerCase());
  const index = React.useMemo(() => {
    if (!schema) return [];
    const entries: Array<{ key: string; label: string; detail: string }> = [];
    for (const table of schema.tables) {
      const full = objectName(table);
      entries.push({ key: `${table.type}:${full}`, label: full, detail: table.type });
      for (const column of table.columns) entries.push({ key: `column:${full}.${column.name}`, label: `${full}.${column.name}`, detail: `column · ${column.data_type}` });
    }
    for (const procedure of schema.procedures) entries.push({ key: `procedure:${procedure.schema}.${procedure.name}`, label: `${procedure.schema}.${procedure.name}`, detail: "stored procedure" });
    for (const relation of schema.foreign_keys) entries.push({ key: `relationship:${relation.name}`, label: `${relation.from_schema}.${relation.from_table}.${relation.from_column} → ${relation.to_schema}.${relation.to_table}.${relation.to_column}`, detail: "foreign-key relationship" });
    return entries;
  }, [schema]);
  const results = React.useMemo(() => !deferredQuery ? [] : index.filter((item) => `${item.label} ${item.detail}`.toLocaleLowerCase().includes(deferredQuery)).slice(0, 100), [deferredQuery, index]);
  return <Panel title="Schema Search" description="Search loaded tables, views, columns, data types, procedures, and verified foreign-key relationships." icon={Search}>
    <Input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search the loaded schema…" aria-label="Search schema" />
    {loading ? <Notice feedback={{ tone: "info", message: "Loading schema metadata…" }} /> : error ? <Notice feedback={{ tone: "error", message: error }} /> : !schema ? <ConnectionState>Connect to a database to search its schema.</ConnectionState> : !deferredQuery ? <EmptyState>Enter a table, column, data type, procedure, or relationship name.</EmptyState> : results.length === 0 ? <EmptyState>No schema items match “{query}”.</EmptyState> : <div className="divide-y divide-border overflow-hidden rounded-lg border border-border">{results.map((item) => <div key={item.key} className="flex items-center gap-3 bg-background/40 px-3 py-2.5 hover:bg-accent/40"><span className="min-w-0 flex-1 truncate text-xs">{item.label}</span><Badge variant="outline" className="shrink-0 text-[10px]">{item.detail}</Badge></div>)}</div>}
  </Panel>;
}

function QueryDraftPanel() {
  const schema = useSchemaStore((state) => state.schema);
  const clearCanvas = useCanvasStore((state) => state.clearCanvas);
  const addTableNode = useCanvasStore((state) => state.addTableNode);
  const selectAllColumns = useCanvasStore((state) => state.selectAllColumns);
  const setTab = useUiStore((state) => state.setTab);
  const [text, setText] = React.useState("");
  const [feedback, setFeedback] = React.useState<Feedback>(null);
  const createDraft = () => {
    if (!schema) { setFeedback({ tone: "error", message: "Connect and load a schema before creating a draft." }); return; }
    const normalized = text.toLocaleLowerCase().trim();
    if (!normalized) { setFeedback({ tone: "error", message: "Describe the tables or columns you want to query." }); return; }
    const scored = schema.tables.map((table) => ({
      table,
      score: (normalized.includes(table.name.toLocaleLowerCase()) || normalized.includes(objectName(table).toLocaleLowerCase()) ? 4 : 0) + table.columns.filter((column) => normalized.includes(column.name.toLocaleLowerCase())).length,
    })).filter((item) => item.score > 0).sort((left, right) => right.score - left.score || objectName(left.table).localeCompare(objectName(right.table))).slice(0, 3);
    if (!scored.length) { setFeedback({ tone: "error", message: "No loaded table or column names matched those keywords. Try a schema-qualified table name." }); return; }
    clearCanvas();
    for (const [index, item] of scored.entries()) {
      const nodeId = addTableNode(item.table, { x: 80 + index * 330, y: 100 });
      const matched = item.table.columns.filter((column) => normalized.includes(column.name.toLocaleLowerCase()));
      const selected = matched.length ? matched : item.table.columns.slice(0, 4);
      selectAllColumns(nodeId, selected.map((column) => column.name));
    }
    setFeedback({ tone: "success", message: `Created a deterministic visual draft from ${scored.length} matched table${scored.length === 1 ? "" : "s"}.` });
    setTab("builder");
  };
  return <Panel title="Query Draft" description="Build a predictable starter canvas by matching your words to loaded table and column names. This does not use AI or infer business meaning." icon={Sparkles}>
    {!schema && <ConnectionState>Connect to a database to make schema-aware drafts.</ConnectionState>}
    <Textarea value={text} onChange={(event) => setText(event.target.value)} placeholder="Example: Orders CustomerId OrderDate Total" className="min-h-32" />
    <Notice feedback={feedback} />
    <Button onClick={createDraft} disabled={!text.trim()}><Sparkles className="mr-2 h-4 w-4" />Create visual draft</Button>
  </Panel>;
}

function QueryHealthPanel() {
  const canvas = useCanvasSnapshot();
  const schema = useSchemaStore((state) => state.schema);
  const sql = useCanvasStore((state) => state.sql);
  const warnings = useCanvasStore((state) => state.warnings);
  const results = useCanvasStore((state) => state.results);
  const [safeMode, setSafeModeState] = React.useState(() => getSafetyMode());
  const [feedback, setFeedback] = React.useState<Feedback>(null);
  const explanations = React.useMemo(() => explainCanvas(canvas, schema), [canvas, schema]);
  const risks = React.useMemo(() => analyzeSqlRisk(sql, canvas, warnings, results), [canvas, results, sql, warnings]);
  const toggleGuard = () => {
    const next = !safeMode;
    setSafetyMode(next);
    setSafeModeState(next);
    setFeedback({ tone: "success", message: `Stored-procedure execution guard is ${next ? "enabled" : "disabled"}.` });
  };
  const exportReport = () => setFeedback(downloadText("query-health-report.txt", "text/plain", `${explanations.join("\n")}\n\n${risks.map((item) => `${item.title}: ${item.detail}`).join("\n")}\n\n${sql}`) ? { tone: "success", message: "Query health report downloaded." } : { tone: "error", message: "The browser blocked the download." });
  return <Panel title="Query Health" description="Explain the current canvas, surface query risks, and manage the explicit stored-procedure execution guard." icon={ShieldCheck} actions={<div className="flex gap-2"><Button size="sm" variant={safeMode ? "default" : "outline"} onClick={toggleGuard}><ShieldCheck className="mr-1.5 h-3.5 w-3.5" />SP guard {safeMode ? "on" : "off"}</Button><Button size="sm" variant="outline" onClick={exportReport}><Download className="mr-1.5 h-3.5 w-3.5" />Export</Button></div>}>
    <Notice feedback={feedback} />
    {!canvas.nodes.length ? <EmptyState>Build or apply a query to see its explanation and health findings.</EmptyState> : <><div className="rounded-lg border border-border bg-background/40 p-3">{explanations.map((line) => <p key={line} className="mb-1 text-xs text-muted-foreground last:mb-0">{line}</p>)}</div><div className="space-y-2">{risks.map((risk) => <div key={`${risk.title}-${risk.detail}`} className={cn("rounded-lg border px-3 py-2 text-xs", risk.severity === "danger" && "border-red-800 bg-red-950/30 text-red-200", risk.severity === "warning" && "border-amber-800 bg-amber-950/30 text-amber-200", risk.severity === "info" && "border-border bg-background/60 text-muted-foreground")}><strong>{risk.title}: </strong>{risk.detail}</div>)}</div></>}
  </Panel>;
}

function PerformancePanel() {
  const canvas = useCanvasSnapshot();
  const schema = useSchemaStore((state) => state.schema);
  const tableMeta = useCanvasStore((state) => state.tableMeta);
  const sql = useCanvasStore((state) => state.sql);
  const results = useCanvasStore((state) => state.results);
  const suggestions = React.useMemo(() => suggestJoins(schema, canvas.nodes, tableMeta, canvas.joins), [canvas.joins, canvas.nodes, schema, tableMeta]);
  const findings = React.useMemo(() => performanceInsights(canvas, sql, results), [canvas, results, sql]);
  return <Panel title="Join & Performance" description="Review evidence-backed join candidates and practical performance findings for the active query." icon={Lightbulb}>
    {!canvas.nodes.length ? <EmptyState>Add tables to Query Builder to receive join and performance guidance.</EmptyState> : <div className="grid gap-4 xl:grid-cols-2"><div className="rounded-lg border border-border p-3"><h3 className="mb-3 text-sm font-semibold">Join suggestions</h3>{suggestions.length ? <div className="space-y-2">{suggestions.slice(0, 12).map((item) => <div key={item.id} className="rounded border border-border bg-background/50 p-2 text-xs"><div className="flex items-center gap-2"><Badge variant="outline" className="text-[9px]">{item.confidence}</Badge><span>{item.source_column} = {item.target_column}</span></div><p className="mt-1 text-muted-foreground">{item.explanation}</p></div>)}</div> : <EmptyState>No additional join suggestions are available.</EmptyState>}</div><div className="rounded-lg border border-border p-3"><h3 className="mb-3 text-sm font-semibold">Performance findings</h3><div className="space-y-2">{findings.map((item) => <p key={item} className="rounded border border-border bg-background/50 p-2 text-xs text-muted-foreground">{item}</p>)}</div></div></div>}
  </Panel>;
}

function RelationshipsPanel() {
  const schema = useSchemaStore((state) => state.schema);
  const [selected, setSelected] = React.useState("");
  const target = selected || (schema?.tables[0] ? objectName(schema.tables[0]) : "");
  const dependencies = React.useMemo(() => dependencySummary(schema, target), [schema, target]);
  return <Panel title="Table Relationships" description="Inspect database-declared foreign-key relationships. This view does not infer full object or runtime dependencies." icon={Network}>
    {!schema ? <ConnectionState>Connect to a database to inspect table relationships.</ConnectionState> : schema.tables.length === 0 ? <EmptyState>No tables or views were returned by the catalogue.</EmptyState> : <><Select value={target} onChange={(event) => setSelected(event.target.value)} aria-label="Relationship table" className="w-full sm:max-w-md">{schema.tables.map((table) => <option key={objectName(table)} value={objectName(table)}>{objectName(table)}</option>)}</Select><div className="grid gap-3 md:grid-cols-2"><div className="rounded-lg border border-border p-3"><h3 className="mb-2 text-xs font-semibold uppercase text-muted-foreground">Referenced by</h3>{dependencies.incoming.length ? dependencies.incoming.map((relation) => <p key={relation.name} className="mb-1 text-xs">{relation.from_schema}.{relation.from_table}.{relation.from_column}</p>) : <p className="text-xs text-muted-foreground">No incoming foreign keys.</p>}</div><div className="rounded-lg border border-border p-3"><h3 className="mb-2 text-xs font-semibold uppercase text-muted-foreground">References</h3>{dependencies.outgoing.length ? dependencies.outgoing.map((relation) => <p key={relation.name} className="mb-1 text-xs">{relation.to_schema}.{relation.to_table}.{relation.to_column}</p>) : <p className="text-xs text-muted-foreground">No outgoing foreign keys.</p>}</div></div></>}
  </Panel>;
}

function TemplatesPanel() {
  const schema = useSchemaStore((state) => state.schema);
  const canvas = useCanvasSnapshot();
  const sql = useCanvasStore((state) => state.sql);
  const loadCanvas = useCanvasStore((state) => state.loadCanvas);
  const setSql = useCanvasStore((state) => state.setSql);
  const setTab = useUiStore((state) => state.setTab);
  const [name, setName] = React.useState("");
  const [templates, setTemplates] = React.useState<QueryTemplate[]>(() => loadQueryTemplates());
  const [feedback, setFeedback] = React.useState<Feedback>(null);
  const save = () => {
    if (!name.trim() || !canvas.nodes.length) { setFeedback({ tone: "error", message: "Enter a name and build a query before saving a template." }); return; }
    const item = saveQueryTemplate(name.trim(), canvas, sql);
    const refreshed = loadQueryTemplates();
    setTemplates(refreshed);
    if (!refreshed.some((template) => template.id === item.id)) { setFeedback({ tone: "error", message: "Browser storage is unavailable; the template was not saved." }); return; }
    setName("");
    setFeedback({ tone: "success", message: `Saved template “${item.name}”.` });
  };
  const load = (template: QueryTemplate) => {
    loadCanvas(template.canvas, buildMetaForCanvas(schema, template.canvas));
    setSql(template.sql, []);
    setTab("builder");
  };
  return <Panel title="Templates" description="Save reusable visual-query canvases locally in this browser and restore them without re-entering every option." icon={Save}>
    <div className="flex flex-col gap-2 sm:flex-row"><Input value={name} onChange={(event) => setName(event.target.value)} placeholder="Template name" /><Button onClick={save}><Save className="mr-2 h-4 w-4" />Save current query</Button></div><Notice feedback={feedback} />
    {!templates.length ? <EmptyState>No local query templates have been saved.</EmptyState> : <div className="divide-y divide-border overflow-hidden rounded-lg border border-border">{templates.map((template) => <div key={template.id} className="flex items-center gap-3 px-3 py-2.5 hover:bg-accent/30"><button type="button" onClick={() => load(template)} className="min-w-0 flex-1 text-left"><p className="truncate text-sm font-medium">{template.name}</p><p className="text-[10px] text-muted-foreground">{template.canvas.nodes.length} tables · {new Date(template.updated_at).toLocaleString()}</p></button><button type="button" className="rounded p-1.5 text-muted-foreground hover:bg-red-950 hover:text-red-300" onClick={() => { deleteQueryTemplate(template.id); const refreshed = loadQueryTemplates(); setTemplates(refreshed); setFeedback(refreshed.some((item) => item.id === template.id) ? { tone: "error", message: "Browser storage is unavailable; the template was not deleted." } : { tone: "success", message: "Template deleted." }); }} aria-label={`Delete ${template.name}`}><Trash2 className="h-4 w-4" /></button></div>)}</div>}
  </Panel>;
}

function HistoryPanel() {
  const database = useConnectionStore((state) => state.database);
  const [history, setHistory] = React.useState<QueryHistoryItem[]>(() => loadQueryHistory());
  const [feedback, setFeedback] = React.useState<Feedback>(null);
  const copy = async (sql: string) => { try { await navigator.clipboard.writeText(sql); setFeedback({ tone: "success", message: "SQL copied to the clipboard." }); } catch { setFeedback({ tone: "error", message: "Clipboard access was denied. Select and copy the SQL manually." }); } };
  return <Panel title="History" description={`Recent Query Builder executions stored in this browser${database ? ` for ${database}` : ""}.`} icon={History} actions={<Button size="sm" variant="outline" disabled={!history.length} onClick={() => { clearQueryHistory(); const refreshed = loadQueryHistory(); setHistory(refreshed); setFeedback(refreshed.length ? { tone: "error", message: "Browser storage is unavailable; history was not cleared." } : { tone: "success", message: "Query history cleared." }); }}>Clear history</Button>}>
    <Notice feedback={feedback} />{!history.length ? <EmptyState>Run a query to create a local history entry.</EmptyState> : <div className="space-y-2">{history.map((item) => <article key={item.id} className="rounded-lg border border-border bg-background/40 p-3"><div className="mb-2 flex flex-wrap items-center gap-2 text-[10px] text-muted-foreground"><span>{new Date(item.ran_at).toLocaleString()}</span><Badge variant="outline">{item.row_count} rows</Badge><span>{item.elapsed_ms} ms</span><button type="button" className="ml-auto rounded p-1 hover:bg-accent hover:text-foreground" onClick={() => void copy(item.sql)} aria-label="Copy historical SQL"><Copy className="h-4 w-4" /></button></div><pre className="max-h-28 overflow-auto whitespace-pre-wrap font-mono text-[10px]">{item.sql}</pre></article>)}</div>}
  </Panel>;
}

function ObjectComparePanel() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const schema = useSchemaStore((state) => state.schema);
  const options = React.useMemo(() => [...(schema?.tables ?? []).filter((table) => table.type === "view").map((table) => ({ kind: "view" as const, name: objectName(table) })), ...(schema?.procedures ?? []).map((procedure) => ({ kind: "procedure" as const, name: `${procedure.schema}.${procedure.name}` }))], [schema]);
  const [left, setLeft] = React.useState("");
  const [right, setRight] = React.useState("");
  const [result, setResult] = React.useState("");
  const [loading, setLoading] = React.useState(false);
  const [feedback, setFeedback] = React.useState<Feedback>(null);
  const fetchSource = React.useCallback(async (reference: string) => {
    if (!sessionId) throw new Error("Connect to a database first.");
    const selected = options.find((item) => item.name === reference);
    if (!selected) throw new Error("The selected object is no longer in the loaded schema.");
    return selected.kind === "view"
      ? api.getViewSource(sessionId, reference, undefined, "insights")
      : api.getSpSource(sessionId, reference, undefined, "insights");
  }, [options, sessionId]);
  const compare = async () => {
    if (!left || !right || left === right) { setFeedback({ tone: "error", message: "Choose two different procedures or views." }); return; }
    setLoading(true); setFeedback(null); setResult("");
    try {
      const [a, b] = await Promise.all([fetchSource(left), fetchSource(right)]);
      const aLines = a.definition.split(/\r?\n/); const bLines = b.definition.split(/\r?\n/); const max = Math.max(aLines.length, bLines.length); const changes: string[] = [];
      for (let index = 0; index < max; index += 1) if ((aLines[index] ?? "") !== (bLines[index] ?? "")) changes.push(`Line ${index + 1}\n− ${aLines[index] ?? ""}\n+ ${bLines[index] ?? ""}`);
      setResult(changes.length ? `${changes.length} line(s) differ.\n\n${changes.join("\n\n")}` : "The definitions are identical line by line.");
      setFeedback({ tone: "success", message: "Comparison completed." });
    } catch (error) { setFeedback({ tone: "error", message: describeError(error, "Object comparison failed.") }); } finally { setLoading(false); }
  };
  return <Panel title="Object Compare" description="Compare two stored procedure or view definitions line by line. No semantic equivalence is implied." icon={GitCompare}>
    {!sessionId && <ConnectionState>Connect to fetch live object definitions.</ConnectionState>}<div className="grid gap-2 md:grid-cols-2">{[[left, setLeft], [right, setRight]].map(([value, setter], index) => <Select key={index} value={value as string} onChange={(event) => (setter as React.Dispatch<React.SetStateAction<string>>)(event.target.value)} aria-label={index === 0 ? "First object" : "Second object"}><option value="">Choose object…</option>{options.map((item) => <option key={`${index}-${item.kind}-${item.name}`} value={item.name}>{item.kind}: {item.name}</option>)}</Select>)}</div><Button onClick={() => void compare()} disabled={!sessionId || loading}>{loading ? "Comparing…" : "Compare definitions"}</Button><Notice feedback={feedback} />{result && <pre className="max-h-[50vh] overflow-auto whitespace-pre-wrap rounded-lg border border-border bg-background/60 p-3 font-mono text-[11px]">{result}</pre>}
  </Panel>;
}

function DocumentationPanel() {
  const selectedSp = useSpStore((state) => state.selectedSp);
  const selectedKind = useSpStore((state) => state.selectedKind);
  const flow = useSpStore((state) => state.flow);
  const source = useSpStore((state) => state.source);
  const setTab = useUiStore((state) => state.setTab);
  const [feedback, setFeedback] = React.useState<Feedback>(null);
  const documentation = React.useMemo(() => selectedSp ? generateDocumentation(selectedSp, selectedKind, flow, source) : "", [flow, selectedKind, selectedSp, source]);
  return <Panel title="Documentation / Flow" description="Generate Markdown from the currently selected SP Diagram object or continue to its full control-flow workspace." icon={BookOpen} actions={<Button size="sm" onClick={() => setTab("sp")}><Database className="mr-1.5 h-3.5 w-3.5" />Open SP Diagram</Button>}>
    {!selectedSp ? <EmptyState>Select a stored procedure or view in SP Diagram, then return here to generate documentation.</EmptyState> : <><div className="flex items-center gap-2"><Badge variant="outline">{selectedKind}</Badge><span className="truncate text-sm">{selectedSp}</span></div><pre className="max-h-[55vh] overflow-auto whitespace-pre-wrap rounded-lg border border-border bg-background/60 p-3 text-[11px]">{documentation}</pre><Button variant="outline" onClick={() => setFeedback(downloadText("documentation.md", "text/markdown", documentation) ? { tone: "success", message: "Documentation downloaded." } : { tone: "error", message: "The browser blocked the download." })}><Download className="mr-2 h-4 w-4" />Download Markdown</Button></>}<Notice feedback={feedback} />
  </Panel>;
}

function Navigation({ active, onSelect }: { active: Destination; onSelect: (destination: Destination) => void }) {
  return <nav aria-label="Insights features" className="space-y-5 p-3">{NAV_GROUPS.map((group) => <div key={group.label}><p className="mb-2 px-2 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{group.label}</p><div className="space-y-1">{group.items.map((item) => { const Icon = item.icon; return <button type="button" key={item.id} onClick={() => onSelect(item.id)} aria-current={active === item.id ? "page" : undefined} className={cn("group flex w-full items-start gap-2.5 rounded-lg border px-2.5 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary", active === item.id ? "border-primary/40 bg-primary/10 text-foreground" : "border-transparent text-muted-foreground hover:border-border hover:bg-accent/50 hover:text-foreground")}><Icon className={cn("mt-0.5 h-4 w-4 shrink-0", active === item.id && "text-primary")} /><span className="min-w-0"><span className="block text-xs font-medium">{item.label}</span><span className="mt-0.5 block text-[10px] leading-4 opacity-75">{item.description}</span></span></button>; })}</div></div>)}</nav>;
}

export default function InsightsTab() {
  const [active, setActive] = React.useState<Destination>("overview");
  const [drawerOpen, setDrawerOpen] = React.useState(false);
  const selected = NAV_GROUPS.flatMap((group) => group.items).find((item) => item.id === active)!;
  const choose = (destination: Destination) => { setActive(destination); setDrawerOpen(false); };
  const content = active === "overview" ? <OverviewPanel />
    : active === "schema" ? <SchemaSearchPanel />
      : active === "draft" ? <QueryDraftPanel />
        : active === "health" ? <QueryHealthPanel />
          : active === "performance" ? <PerformancePanel />
            : active === "relationships" ? <RelationshipsPanel />
              : active === "templates" ? <TemplatesPanel />
                : active === "history" ? <HistoryPanel />
                  : active === "compare" ? <ObjectComparePanel />
                    : <DocumentationPanel />;

  return (
    <div className="relative flex h-full min-h-0 overflow-hidden bg-background">
      <aside className="hidden h-full w-72 shrink-0 overflow-y-auto border-r border-border bg-card/30 lg:block"><div className="sticky top-0 border-b border-border bg-card/95 px-4 py-4 backdrop-blur"><p className="text-sm font-semibold">Insights</p><p className="mt-1 text-[10px] text-muted-foreground">Explore one focused workspace at a time.</p></div><Navigation active={active} onSelect={choose} /></aside>
      {drawerOpen && <><button type="button" className="absolute inset-0 z-30 bg-black/50 lg:hidden" onClick={() => setDrawerOpen(false)} aria-label="Close Insights menu" /><aside className="absolute inset-y-0 left-0 z-40 w-[min(19rem,88vw)] overflow-y-auto border-r border-border bg-card shadow-2xl lg:hidden"><div className="sticky top-0 z-10 flex items-center border-b border-border bg-card/95 px-4 py-3"><span className="text-sm font-semibold">Insights</span><Button variant="ghost" size="sm" className="ml-auto h-8 w-8 p-0" onClick={() => setDrawerOpen(false)} aria-label="Close Insights menu"><PanelLeftClose className="h-4 w-4" /></Button></div><Navigation active={active} onSelect={choose} /></aside></>}
      <main className="flex min-w-0 flex-1 flex-col overflow-hidden"><div className="flex shrink-0 items-center gap-2 border-b border-border bg-card/30 px-3 py-2 lg:hidden"><Button variant="outline" size="sm" className="h-8" onClick={() => setDrawerOpen(true)} aria-expanded={drawerOpen}><Menu className="mr-2 h-4 w-4" />Features</Button><span className="truncate text-xs font-medium">{selected.label}</span></div><div className="min-h-0 flex-1 overflow-y-auto p-3 sm:p-5">{content}</div></main>
    </div>
  );
}
