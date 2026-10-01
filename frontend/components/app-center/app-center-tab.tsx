"use client";

import * as React from "react";
import {
  BarChart3,
  Bot,
  CheckCircle2,
  Clock3,
  Download,
  FileClock,
  Gauge,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Trash2,
  Wrench,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { configureObservability } from "@/lib/observability";
import type {
  ActivityItem,
  BackgroundTask,
  ObservabilityPreferences,
  ProductivitySummary,
  AiUsageSummary,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useUiStore } from "@/stores/ui-store";
import { useFeatureStore } from "@/stores/feature-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";

type Section =
  | "overview"
  | "productivity"
  | "activity"
  | "tasks"
  | "ai-usage"
  | "privacy"
  | "updates";

const BASELINE_LABELS: Record<string, string> = {
  query_completed: "First verified visual query",
  saved_query_reused: "Saved query reused",
  sp_diagram_completed: "SP Diagram generated",
  sp_viewer_completed: "SP Viewer analysis",
  schema_impact_completed: "Schema impact investigation",
  tables_bulk_added: "Each additional bulk-added table",
  mutation_completed: "Safe data change",
  schema_export_completed: "Schema documentation export",
};

function duration(seconds = 0) {
  const rounded = Math.max(0, Math.round(seconds));
  const hours = Math.floor(rounded / 3600);
  const minutes = Math.floor((rounded % 3600) / 60);
  if (hours) return `${hours}h ${minutes}m`;
  if (minutes) return `${minutes}m`;
  return `${rounded}s`;
}

function dateTime(value: string) {
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(value));
  } catch {
    return value;
  }
}

function statusVariant(status: string): "success" | "destructive" | "outline" | "secondary" {
  if (status === "healthy" || status === "completed" || status === "success") return "success";
  if (status === "unavailable" || status === "failed" || status === "failure") return "destructive";
  return status === "degraded" || status === "cancelled" ? "outline" : "secondary";
}

export default function AppCenterTab() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const database = useConnectionStore((state) => state.database);
  const setTab = useUiStore((state) => state.setTab);
  const aiEnabled = useFeatureStore((state) => state.features.some(
    (feature) => feature.key === "ai_assistant" && feature.enabled && feature.available
  ));
  const [section, setSection] = React.useState<Section>("overview");
  const [days, setDays] = React.useState(7);
  const [customFrom, setCustomFrom] = React.useState("");
  const [customTo, setCustomTo] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [preferences, setPreferences] = React.useState<ObservabilityPreferences | null>(null);
  const [productivity, setProductivity] = React.useState<ProductivitySummary | null>(null);
  const [activity, setActivity] = React.useState<ActivityItem[]>([]);
  const [tasks, setTasks] = React.useState<BackgroundTask[]>([]);
  const [aiUsage, setAiUsage] = React.useState<AiUsageSummary | null>(null);
  const [baselineDraft, setBaselineDraft] = React.useState<Record<string, number>>({});
  const [saving, setSaving] = React.useState(false);

  React.useEffect(() => {
    setPreferences(null);
    setProductivity(null);
    setActivity([]);
    setTasks([]);
    setAiUsage(null);
    setSaving(false);
  }, [sessionId]);

  async function runAction(action: () => Promise<void>) {
    try {
      await action();
    } catch (cause) {
      if (useConnectionStore.getState().sessionId === sessionId) {
        setError(cause instanceof Error ? cause.message : "The action could not be completed.");
      }
    }
  }

  const loadController = React.useRef<AbortController | null>(null);
  const load = React.useCallback(async () => {
    loadController.current?.abort();
    const controller = new AbortController();
    loadController.current = controller;
    const isCurrent = () => !controller.signal.aborted && loadController.current === controller
      && useConnectionStore.getState().sessionId === sessionId;
    setLoading(true);
    setError(null);
    try {
      if (!sessionId) {
        setPreferences(null);
        setProductivity(null);
        setActivity([]);
        setTasks([]);
        return;
      }
      const dateFrom = days === 0 && customFrom
        ? new Date(`${customFrom}T00:00:00`).toISOString()
        : undefined;
      const dateTo = days === 0 && customTo
        ? new Date(`${customTo}T23:59:59.999`).toISOString()
        : undefined;
      if (days === 0 && (!dateFrom || !dateTo)) {
        setLoading(false);
        return;
      }
      const periodDays = days || 7;
      const [prefs, summary, recent, taskResult] = await Promise.all([
        api.observabilityPreferences(sessionId, controller.signal),
        api.productivitySummary(sessionId, periodDays, dateFrom, dateTo, controller.signal),
        api.activity(sessionId, periodDays, undefined, dateFrom, dateTo, controller.signal),
        api.tasks(sessionId, controller.signal),
      ]);
      if (!isCurrent()) return;
      setPreferences(prefs);
      setProductivity(summary);
      setBaselineDraft(summary.baselines);
      setActivity(recent.items);
      setTasks(taskResult.items);
      configureObservability(sessionId, prefs);
    } catch (cause) {
      if (!isCurrent()) return;
      const suffix = cause instanceof ApiError && cause.correlationId
        ? ` Reference: ${cause.correlationId}.`
        : "";
      setError((cause instanceof Error ? cause.message : "App Center could not load.") + suffix);
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [customFrom, customTo, days, sessionId]);

  React.useEffect(() => {
    void load();
    return () => loadController.current?.abort();
  }, [load]);

  React.useEffect(() => {
    if (!sessionId || !aiEnabled) {
      setAiUsage(null);
      return;
    }
    const controller = new AbortController();
    setAiUsage(null);
    void api.aiUsage(sessionId, 30, controller.signal).then((usage) => {
      if (!controller.signal.aborted && useConnectionStore.getState().sessionId === sessionId) setAiUsage(usage);
    }).catch(() => { if (!controller.signal.aborted) setAiUsage(null); });
    return () => controller.abort();
  }, [aiEnabled, sessionId]);

  React.useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;
    let timer: number | undefined;
    const poll = async () => {
      if (cancelled) return;
      if (document.visibilityState === "hidden") {
        timer = window.setTimeout(() => void poll(), 5_000);
        return;
      }
      try {
        const result = await api.tasks(sessionId);
        if (cancelled) return;
        setTasks(result.items);
        const active = result.items.some((task) => ["queued", "running", "cancelling"].includes(task.status));
        timer = window.setTimeout(() => void poll(), active ? 1_000 : 5_000);
      } catch {
        if (cancelled) return;
        timer = window.setTimeout(() => void poll(), 5_000);
      }
    };
    void poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [sessionId]);

  const updatePreferences = async (patch: Partial<ObservabilityPreferences>) => {
    if (!sessionId || !preferences) return;
    setSaving(true);
    try {
      const updated = await api.updateObservabilityPreferences(sessionId, {
        enabled: patch.enabled ?? preferences.enabled,
        notice_acknowledged: patch.notice_acknowledged ?? preferences.notice_acknowledged,
        idle_threshold_seconds: patch.idle_threshold_seconds ?? preferences.idle_threshold_seconds,
      });
      setPreferences(updated);
      configureObservability(sessionId, updated);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Privacy settings could not be saved.");
    } finally {
      setSaving(false);
    }
  };

  const saveBaselines = async () => {
    if (!sessionId) return;
    setSaving(true);
    try {
      const response = await api.updateProductivityBaselines(sessionId, baselineDraft);
      setBaselineDraft(response.baselines);
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Baselines could not be saved.");
    } finally {
      setSaving(false);
    }
  };

  const downloadMyData = async () => {
    if (!sessionId) return;
    try {
      const exported = await api.exportObservabilityData(sessionId);
      const blob = new Blob([JSON.stringify(exported, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "visual-sql-builder-my-data.json";
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Your analytics data could not be exported.");
    }
  };

  return (
    <div className="h-full overflow-auto bg-background">
      <div className="mx-auto w-full max-w-7xl space-y-4 p-4 lg:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Gauge className="h-5 w-5 text-primary" />
              <h1 className="text-lg font-semibold">App Center</h1>
            </div>
            <p className="mt-1 text-sm text-muted-foreground">
              Productivity, activity, background work, privacy and updates in one place.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Select
              className="h-8 rounded-md border bg-background px-2 text-xs"
              aria-label="Dashboard period"
              value={days}
              onChange={(event) => setDays(Number(event.target.value))}
            >
              <option value={1}>Today</option>
              <option value={7}>Last 7 days</option>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
              <option value={0}>Custom dates</option>
            </Select>
            {days === 0 && (
              <>
                <Input
                  type="date"
                  value={customFrom}
                  onChange={(event) => setCustomFrom(event.target.value)}
                  aria-label="Dashboard start date"
                  className="h-8 w-36 text-xs"
                />
                <Input
                  type="date"
                  value={customTo}
                  min={customFrom || undefined}
                  onChange={(event) => setCustomTo(event.target.value)}
                  aria-label="Dashboard end date"
                  className="h-8 w-36 text-xs"
                />
              </>
            )}
            <Button variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
              <RefreshCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} /> Refresh
            </Button>
          </div>
        </div>

        {error && (
          <div className="flex items-start justify-between gap-3 rounded-md border border-red-900 bg-red-950/30 p-3 text-xs text-red-300">
            <span>{error}</span>
            <button type="button" onClick={() => setError(null)} aria-label="Dismiss">×</button>
          </div>
        )}
        {preferences && !preferences.notice_acknowledged && (
          <div className="rounded-lg border border-sky-800 bg-sky-950/30 p-4">
            <div className="flex items-start gap-3">
              <ShieldCheck className="mt-0.5 h-5 w-5 text-sky-400" />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold">Private, local productivity analytics</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Metrics stay in this backend installation. SQL, credentials, parameters,
                  result rows and data-change values are never collected as telemetry.
                  AI prompts and attached SQL/metadata are transmitted only to the provider you explicitly select.
                </p>
                <div className="mt-3 flex gap-2">
                  <Button size="sm" onClick={() => void updatePreferences({ notice_acknowledged: true })} disabled={saving}>
                    Keep enabled
                  </Button>
                  <Button variant="outline" size="sm" onClick={() => void updatePreferences({ enabled: false, notice_acknowledged: true })} disabled={saving}>
                    Pause analytics
                  </Button>
                </div>
              </div>
            </div>
          </div>
        )}

        <Tabs value={section} onValueChange={(value) => setSection(value as Section)}>
          <TabsList className="h-auto max-w-full flex-wrap justify-start gap-0.5 p-1">
            {([
              ["overview", "Overview", Gauge],
              ["productivity", "Productivity", BarChart3],
              ["activity", "Activity", FileClock],
              ["tasks", "Tasks", Wrench],
              ["ai-usage", "AI Usage", Bot],
              ["privacy", "Privacy", ShieldCheck],
              ["updates", "Updates", Download],
            ] as const).map(([value, label, Icon]) => (
              <TabsTrigger key={value} value={value} className="gap-1.5 text-xs">
                <Icon className="h-3.5 w-3.5" /> {label}
              </TabsTrigger>
            ))}
          </TabsList>

          <TabsContent value="overview" className="pt-4">
            {!sessionId ? (
              <ConnectionRequired onConnect={() => setTab("connection")} />
            ) : loading && !productivity ? (
              <Loading />
            ) : (
              <Overview productivity={productivity} tasks={tasks} />
            )}
          </TabsContent>

          <TabsContent value="productivity" className="pt-4">
            {!sessionId ? <ConnectionRequired onConnect={() => setTab("connection")} /> : (
              <div className="grid gap-4 lg:grid-cols-[1fr_390px]">
                <ProductivityPanel summary={productivity} />
                <Card>
                  <CardHeader>
                    <CardTitle className="text-sm">Estimated-time baselines</CardTitle>
                    <CardDescription className="text-xs">
                      Savings = baseline minus measured active workflow time. Values are estimates.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {Object.entries(baselineDraft).map(([key, value]) => (
                      <label key={key} className="grid grid-cols-[1fr_90px] items-center gap-3 text-xs">
                        <span>{BASELINE_LABELS[key] ?? key}</span>
                        <span className="flex items-center gap-1">
                          <Input
                            type="number"
                            min={0}
                            max={86400}
                            value={value}
                            onChange={(event) => setBaselineDraft((current) => ({
                              ...current,
                              [key]: Number(event.target.value),
                            }))}
                            className="h-8"
                          />
                          <span className="text-muted-foreground">s</span>
                        </span>
                      </label>
                    ))}
                    <div className="flex gap-2 pt-2">
                      <Button size="sm" onClick={() => void saveBaselines()} disabled={saving}>Save baselines</Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setBaselineDraft(
                          productivity?.default_baselines
                          ?? productivity?.baselines
                          ?? {}
                        )}
                      >
                        <RotateCcw className="h-3.5 w-3.5" /> Reset defaults
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              </div>
            )}
          </TabsContent>

          <TabsContent value="activity" className="pt-4">
            {!sessionId ? <ConnectionRequired onConnect={() => setTab("connection")} /> : (
              <ActivityTimeline items={activity} />
            )}
          </TabsContent>

          <TabsContent value="tasks" className="pt-4">
            {!sessionId ? <ConnectionRequired onConnect={() => setTab("connection")} /> : (
              <TaskList
                items={tasks}
                onCancel={(id) => runAction(async () => {
                  if (!sessionId) return;
                  await api.cancelTask(sessionId, id);
                  if (useConnectionStore.getState().sessionId === sessionId) await load();
                })}
              />
            )}
          </TabsContent>

          <TabsContent value="ai-usage" className="pt-4">
            {!sessionId ? <ConnectionRequired onConnect={() => setTab("connection")} /> : !aiEnabled ? (
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm">AI Assistant is not enabled</CardTitle>
                  <CardDescription>Enable the principal feature in Feature Settings after the deployment policy makes it available.</CardDescription>
                </CardHeader>
                <CardContent><Button size="sm" onClick={() => setTab("feature-settings")}>Open Feature Settings</Button></CardContent>
              </Card>
            ) : <AiUsagePanel summary={aiUsage} onRefresh={() => runAction(async () => { const usage = await api.aiUsage(sessionId, 30); if (useConnectionStore.getState().sessionId === sessionId) setAiUsage(usage); })} />}
          </TabsContent>

          <TabsContent value="privacy" className="pt-4">
            {!sessionId || !preferences ? <ConnectionRequired onConnect={() => setTab("connection")} /> : (
              <PrivacyPanel
                preferences={preferences}
                saving={saving}
                onChange={updatePreferences}
                onExport={downloadMyData}
                onDelete={() => runAction(async () => {
                  if (!window.confirm("Delete your local productivity, activity and performance history? Security audits and saved work will remain.")) return;
                  await api.deleteObservabilityData(sessionId);
                  if (useConnectionStore.getState().sessionId === sessionId) await load();
                })}
              />
            )}
          </TabsContent>

          <TabsContent value="updates" className="pt-4">
            <UpdatesPanel />
          </TabsContent>
        </Tabs>
        {database && <p className="text-right text-[10px] text-muted-foreground">Current database: {database}</p>}
      </div>
    </div>
  );
}

function Loading() {
  return <div className="flex min-h-48 items-center justify-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading App Center…</div>;
}

function ConnectionRequired({ onConnect }: { onConnect: () => void }) {
  return (
    <Card className="mx-auto max-w-lg">
      <CardHeader>
        <CardTitle className="text-sm">Connect to see your private dashboard</CardTitle>
        <CardDescription>Productivity and activity are isolated by SQL Server principal.</CardDescription>
      </CardHeader>
      <CardContent><Button size="sm" onClick={onConnect}><Play className="h-3.5 w-3.5" /> Open Connection</Button></CardContent>
    </Card>
  );
}

function MetricCard({ label, value, hint, icon: Icon }: { label: string; value: string; hint: string; icon: React.ElementType }) {
  return <Card><CardContent className="flex items-start gap-3 p-4"><span className="rounded-md bg-primary/10 p-2 text-primary"><Icon className="h-4 w-4" /></span><span><span className="block text-lg font-semibold">{value}</span><span className="block text-xs font-medium">{label}</span><span className="mt-1 block text-[10px] text-muted-foreground">{hint}</span></span></CardContent></Card>;
}

function Overview({ productivity, tasks }: { productivity: ProductivitySummary | null; tasks: BackgroundTask[] }) {
  const totals = productivity?.totals;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <MetricCard label="Active time" value={duration(totals?.active_seconds ?? 0)} hint="Idle time is excluded" icon={Clock3} />
        <MetricCard label="Estimated time saved" value={duration(totals?.estimated_saved_seconds ?? 0)} hint="Based on editable workflow baselines" icon={Gauge} />
        <MetricCard label="Completed workflows" value={String(totals?.workflows ?? 0)} hint={`${totals?.successes ?? 0} successful outcomes`} icon={CheckCircle2} />
      </div>
      <div>
        <Card>
          <CardHeader><CardTitle className="text-sm">Work in progress</CardTitle><CardDescription>Tasks never include data-changing operations.</CardDescription></CardHeader>
          <CardContent className="space-y-2">
            {tasks.filter((item) => ["queued", "running", "cancelling"].includes(item.status)).slice(0, 5).map((item) => <div key={item.id} className="rounded-md border p-3"><div className="flex justify-between text-xs"><span>{item.kind}</span><span>{item.progress}%</span></div><div className="mt-2 h-1.5 rounded bg-muted"><div className="h-full rounded bg-primary" style={{ width: `${item.progress}%` }} /></div><p className="mt-1 text-[10px] text-muted-foreground">{item.stage}</p></div>)}
            {!tasks.some((item) => ["queued", "running", "cancelling"].includes(item.status)) && <p className="py-8 text-center text-xs text-muted-foreground">No background tasks are running.</p>}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function ProductivityPanel({ summary }: { summary: ProductivitySummary | null }) {
  if (!summary) return <Loading />;
  const max = Math.max(1, ...summary.daily.map((item) => item.active_seconds));
  return <Card><CardHeader><CardTitle className="text-sm">Daily active time</CardTitle><CardDescription>Five-minute inactivity is excluded from active work.</CardDescription></CardHeader><CardContent><div className="flex h-48 items-end gap-2">{summary.daily.map((item) => <div key={item.day} className="flex min-w-0 flex-1 flex-col items-center gap-1"><span className="text-[9px] text-muted-foreground">{duration(item.active_seconds)}</span><div className="w-full rounded-t bg-primary/80" style={{ height: `${Math.max(3, item.active_seconds / max * 140)}px` }} title={`${item.day}: ${duration(item.active_seconds)}`} /><span className="max-w-full truncate text-[9px] text-muted-foreground">{item.day.slice(5)}</span></div>)}</div><div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4"><MetricSmall label="Success" value={summary.totals.successes} /><MetricSmall label="Failed" value={summary.totals.failures} /><MetricSmall label="Cancelled" value={summary.totals.cancelled} /><MetricSmall label="Sessions" value={summary.totals.sessions} /></div></CardContent></Card>;
}

function MetricSmall({ label, value }: { label: string; value: number }) {
  return <div className="rounded-md border p-3 text-center"><span className="block text-lg font-semibold">{value}</span><span className="text-[10px] text-muted-foreground">{label}</span></div>;
}

function ActivityTimeline({ items }: { items: ActivityItem[] }) {
  return <Card><CardHeader><CardTitle className="text-sm">Activity Timeline</CardTitle><CardDescription>High-level outcomes only—never SQL text, values or result rows.</CardDescription></CardHeader><CardContent className="space-y-2">{items.map((item) => <div key={item.id} className="grid gap-2 rounded-md border p-3 sm:grid-cols-[150px_1fr_auto]"><span className="text-[10px] text-muted-foreground">{dateTime(item.occurred_at)}</span><span className="min-w-0"><span className="block text-xs font-medium">{item.event_type.replaceAll("_", " ")}</span><span className="block truncate text-[10px] text-muted-foreground">{[item.database_name, item.object_name, item.correlation_id && `Ref ${item.correlation_id}`].filter(Boolean).join(" · ") || item.workspace}</span></span><span className="flex items-center gap-2"><Badge variant={statusVariant(item.outcome)}>{item.outcome}</Badge>{item.estimated_saved_seconds > 0 && <span className="text-[10px] text-emerald-400">≈ {duration(item.estimated_saved_seconds)} saved</span>}</span></div>)}{items.length === 0 && <p className="py-12 text-center text-xs text-muted-foreground">No recorded activity in this period.</p>}</CardContent></Card>;
}

function TaskList({ items, onCancel }: { items: BackgroundTask[]; onCancel: (id: string) => Promise<void> }) {
  return <Card><CardHeader><CardTitle className="text-sm">Background Tasks</CardTitle><CardDescription>Long-running, read-only or export work can be monitored and cancelled.</CardDescription></CardHeader><CardContent className="space-y-2">{items.map((item) => <div key={item.id} className="rounded-md border p-3"><div className="flex items-center gap-2"><span className="min-w-0 flex-1 text-xs font-medium">{item.kind}</span><Badge variant={statusVariant(item.status)}>{item.status}</Badge>{["queued", "running"].includes(item.status) && <Button variant="outline" size="sm" className="h-7" onClick={() => void onCancel(item.id)}>Cancel</Button>}</div><div className="mt-2 h-1.5 rounded bg-muted"><div className="h-full rounded bg-primary" style={{ width: `${item.progress}%` }} /></div><div className="mt-1 flex justify-between gap-3 text-[10px] text-muted-foreground"><span>{item.stage}</span><span className="whitespace-nowrap">{duration(item.elapsed_seconds)} elapsed{item.estimated_remaining_seconds != null ? ` · about ${duration(item.estimated_remaining_seconds)} left` : ""}</span></div></div>)}{items.length === 0 && <p className="py-12 text-center text-xs text-muted-foreground">No tasks have been recorded.</p>}</CardContent></Card>;
}

function AiUsagePanel({ summary, onRefresh }: { summary: AiUsageSummary | null; onRefresh: () => Promise<void> }) {
  if (!summary) return <Loading />;
  const minutePercent = Math.min(100, summary.quota.minute_used / Math.max(1, summary.quota.minute_limit) * 100);
  const dailyPercent = Math.min(100, summary.quota.daily_used / Math.max(1, summary.quota.daily_limit) * 100);
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-xs text-muted-foreground">Private, local usage metadata for the last 30 days. Currency cost is not estimated.</p>
        <Button variant="outline" size="sm" onClick={() => void onRefresh()}><RefreshCw className="h-3.5 w-3.5" /> Refresh</Button>
      </div>
      <div className="grid gap-3 sm:grid-cols-4">
        <MetricCard label="Requests" value={String(summary.requests)} hint={`${summary.successful} completed successfully`} icon={Bot} />
        <MetricCard label="Input tokens" value={summary.input_tokens.toLocaleString()} hint="Reported by providers when available" icon={BarChart3} />
        <MetricCard label="Output tokens" value={summary.output_tokens.toLocaleString()} hint="Reported by providers when available" icon={FileClock} />
        <MetricCard label="Average latency" value={`${Math.round(summary.average_latency_ms)} ms`} hint={`${summary.failed} failed or cancelled`} icon={Clock3} />
      </div>
      <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
        <Card>
          <CardHeader><CardTitle className="text-sm">Local quota status</CardTitle><CardDescription>Operator-configured safeguards; provider quotas may be different.</CardDescription></CardHeader>
          <CardContent className="space-y-4 text-xs">
            <div><div className="mb-1 flex justify-between"><span>Per minute</span><span>{summary.quota.minute_used} / {summary.quota.minute_limit}</span></div><div className="h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary" style={{ width: `${minutePercent}%` }} /></div></div>
            <div><div className="mb-1 flex justify-between"><span>Per day</span><span>{summary.quota.daily_used} / {summary.quota.daily_limit}</span></div><div className="h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary" style={{ width: `${dailyPercent}%` }} /></div></div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle className="text-sm">Provider and model usage</CardTitle><CardDescription>Counts, tokens, latency, and failures only—never prompts, SQL, or responses.</CardDescription></CardHeader>
          <CardContent className="overflow-auto">
            <table className="w-full min-w-[600px] text-left text-xs">
              <thead className="border-b text-[10px] uppercase text-muted-foreground"><tr><th className="py-2">Provider / model</th><th>Requests</th><th>Input</th><th>Output</th><th>Latency</th><th>Failures</th></tr></thead>
              <tbody>{summary.by_provider_model.map((item) => <tr key={`${item.provider}:${item.model_id}`} className="border-b last:border-0"><td className="py-2"><span className="block font-medium">{item.model_id}</span><span className="text-[10px] text-muted-foreground">{item.provider}</span></td><td>{item.requests}</td><td>{item.input_tokens.toLocaleString()}</td><td>{item.output_tokens.toLocaleString()}</td><td>{Math.round(item.average_latency_ms)} ms</td><td>{item.failures}</td></tr>)}</tbody>
            </table>
            {summary.by_provider_model.length === 0 && <p className="py-8 text-center text-xs text-muted-foreground">No AI requests recorded.</p>}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function PrivacyPanel({
  preferences,
  saving,
  onChange,
  onExport,
  onDelete,
}: {
  preferences: ObservabilityPreferences;
  saving: boolean;
  onChange: (patch: Partial<ObservabilityPreferences>) => Promise<void>;
  onExport: () => Promise<void>;
  onDelete: () => Promise<void>;
}) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle className="text-sm">Local analytics</CardTitle><CardDescription>Stored separately for your SQL Server principal.</CardDescription></CardHeader>
        <CardContent className="space-y-4">
          <div className="flex items-center justify-between rounded-md border p-3">
            <span><span className="block text-xs font-medium">Productivity and performance tracking</span><span className="text-[10px] text-muted-foreground">Local product telemetry is not uploaded to a cloud analytics service. AI prompts and explicitly attached SQL/metadata are separately transmitted to the AI provider you select.</span></span>
            <Button size="sm" variant={preferences.enabled ? "outline" : "default"} disabled={saving} onClick={() => void onChange({ enabled: !preferences.enabled, notice_acknowledged: true })}>{preferences.enabled ? "Pause" : "Enable"}</Button>
          </div>
          <label className="block text-xs">
            <span className="mb-1 block font-medium">Idle after</span>
            <Select value={preferences.idle_threshold_seconds} onChange={(event) => void onChange({ idle_threshold_seconds: Number(event.target.value) })} className="h-8">
              <option value={300}>5 minutes</option><option value={600}>10 minutes</option><option value={900}>15 minutes</option>
            </Select>
          </label>
          <p className="text-[10px] text-muted-foreground">Detailed events: {preferences.raw_retention_days} days · Daily totals: {preferences.aggregate_retention_days} days</p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle className="text-sm">Data controls</CardTitle><CardDescription>Deleting analytics does not delete saved queries, connection profiles or security audits.</CardDescription></CardHeader>
        <CardContent className="space-y-3">
          <Button variant="outline" size="sm" onClick={() => void onExport()}>
            <Download className="h-3.5 w-3.5" /> Export my analytics
          </Button>
          <Button variant="destructive" size="sm" onClick={() => void onDelete()}><Trash2 className="h-3.5 w-3.5" /> Delete my analytics history</Button>
          <div className="rounded-md border border-emerald-900 bg-emerald-950/20 p-3 text-[10px] text-emerald-300"><ShieldCheck className="mb-2 h-4 w-4" />SQL, credentials, filters, parameters, mutation values, result rows and crash memory are excluded.</div>
        </CardContent>
      </Card>
    </div>
  );
}

function UpdatesPanel() {
  const desktop = typeof window !== "undefined" ? window.vsbDesktop : undefined;
  const [status, setStatus] = React.useState<Record<string, unknown>>({});
  React.useEffect(() => {
    if (!desktop) return;
    void desktop.getUpdateStatus?.().then(setStatus).catch(() => undefined);
    return desktop.onUpdateStatus?.(setStatus);
  }, [desktop]);
  if (!desktop) {
    return <Card className="max-w-2xl"><CardHeader><CardTitle className="text-sm">Application updates</CardTitle><CardDescription>Updates are managed by the web deployment operator.</CardDescription></CardHeader><CardContent><div className="rounded-md border p-3 text-xs text-muted-foreground">This browser client is updated when the hosted application is deployed.</div></CardContent></Card>;
  }
  const ready = status.state === "ready";
  const portableAvailable = status.state === "available" && status.portable === true;
  return (
    <Card className="max-w-2xl">
      <CardHeader><CardTitle className="text-sm">Application updates</CardTitle><CardDescription>Windows application {desktop.appVersion}</CardDescription></CardHeader>
      <CardContent className="space-y-3">
        <div className="rounded-md border p-3 text-xs">
          <div className="flex items-center justify-between gap-3"><p className="font-medium">Signed background updates</p><Badge variant={status.state === "error" ? "destructive" : ready ? "success" : "secondary"}>{String(status.state || "unknown")}</Badge></div>
          <p className="mt-1 text-muted-foreground">{String(status.message || "Checks start after the UI is interactive. Downloaded installer updates are applied on exit.")}</p>
          {typeof status.percent === "number" && <div className="mt-2 h-1.5 overflow-hidden rounded bg-muted"><div className="h-full bg-primary" style={{ width: `${status.percent}%` }} /></div>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" disabled={!desktop.checkForUpdates || ["checking", "downloading"].includes(String(status.state))} onClick={() => void desktop.checkForUpdates?.()}><RefreshCw className="h-3.5 w-3.5" /> Check for updates</Button>
          {ready && <Button size="sm" onClick={() => void desktop.installUpdate?.()}><RotateCcw className="h-3.5 w-3.5" /> Restart to update</Button>}
          {portableAvailable && <Button size="sm" onClick={() => void desktop.openUpdateDownload?.()}><Download className="h-3.5 w-3.5" /> Open signed download</Button>}
        </div>
        <p className="text-[10px] text-muted-foreground">An update never forces a restart during active work and never replays a query or mutation.</p>
      </CardContent>
    </Card>
  );
}
