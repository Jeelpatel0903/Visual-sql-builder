"use client";

import * as React from "react";
import {
  Archive,
  CheckCircle2,
  Copy,
  Download,
  FlaskConical,
  Loader2,
  Plus,
  RefreshCw,
  Save,
  ShieldCheck,
  Square,
  Trash2,
} from "lucide-react";

import { api, downloadRegressionExport } from "@/lib/api";
import type {
  ProfilerCaptureTier,
  RegressionAssertion,
  RegressionCase,
  RegressionPreflight,
  RegressionRun,
  RegressionRunDetail,
  RegressionSuiteCreate,
  RegressionSuiteDetail,
  RegressionSuiteSummary,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

const TERMINAL = new Set(["passed", "failed", "partial", "cancelled", "interrupted"]);

type EditableCase = {
  id?: string | null;
  name: string;
  tags: string;
  timeout: number;
  tier: ProfilerCaptureTier;
  parameters: string;
  assertions: string;
};

function blankCase(index = 1): EditableCase {
  return {
    name: `Case ${index}`,
    tags: "",
    timeout: 300,
    tier: "auto",
    parameters: "[]",
    assertions: JSON.stringify(
      [
        {
          kind: "result_set_count",
          result_set: 0,
          expected: 1,
          columns: [],
          ordered: true,
          required: true,
        },
      ],
      null,
      2
    ),
  };
}

function parseCases(cases: EditableCase[]): RegressionCase[] {
  return cases.map((item) => {
    const parameters = JSON.parse(item.parameters) as RegressionCase["parameters"];
    const assertions = JSON.parse(item.assertions) as RegressionAssertion[];
    if (!Array.isArray(parameters) || !Array.isArray(assertions)) {
      throw new Error("Case parameters and assertions must be JSON arrays.");
    }
    return {
      id: item.id,
      name: item.name,
      tags: item.tags.split(",").map((value) => value.trim()).filter(Boolean),
      timeout_seconds: item.timeout,
      requested_tier: item.tier,
      parameters,
      assertions: assertions.map((assertion) => ({
        ...assertion,
        result_set: assertion.result_set ?? 0,
        columns: assertion.columns ?? [],
        ordered: assertion.ordered ?? true,
        required: assertion.required ?? true,
      })),
    };
  });
}

function editableCases(cases: RegressionCase[]): EditableCase[] {
  return cases.map((item) => ({
    id: item.id,
    name: item.name,
    tags: item.tags.join(", "),
    timeout: item.timeout_seconds,
    tier: item.requested_tier,
    parameters: JSON.stringify(item.parameters, null, 2),
    assertions: JSON.stringify(item.assertions, null, 2),
  }));
}

export default function SpRegressionPanel() {
  const { sessionId, server, database, environment } = useConnectionStore();
  const schema = useSchemaStore((state) => state.schema);
  const procedures = schema?.procedures ?? [];
  const [suites, setSuites] = React.useState<RegressionSuiteSummary[]>([]);
  const [selected, setSelected] = React.useState<RegressionSuiteDetail | null>(null);
  const [runs, setRuns] = React.useState<RegressionRun[]>([]);
  const [run, setRun] = React.useState<RegressionRunDetail | null>(null);
  const [preflight, setPreflight] = React.useState<RegressionPreflight | null>(null);
  const [confirmation, setConfirmation] = React.useState("");
  const [editing, setEditing] = React.useState(false);
  const [name, setName] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [sourceKind, setSourceKind] = React.useState<"catalog" | "draft">("catalog");
  const [objectName, setObjectName] = React.useState("");
  const [draftSource, setDraftSource] = React.useState("");
  const [cases, setCases] = React.useState<EditableCase[]>([blankCase()]);
  const [failFast, setFailFast] = React.useState(true);
  const [minimumCoverage, setMinimumCoverage] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState("");

  const load = React.useCallback(async () => {
    if (!sessionId) return;
    const [suiteItems, runItems] = await Promise.all([
      api.regressionSuites(sessionId),
      api.regressionRuns(sessionId),
    ]);
    setSuites(suiteItems);
    setRuns(runItems);
  }, [sessionId]);

  React.useEffect(() => {
    void load().catch((error) => setMessage(error instanceof Error ? error.message : "Regression suites could not be loaded."));
  }, [load]);

  React.useEffect(() => {
    if (!sessionId || !run || TERMINAL.has(run.status)) return;
    const timer = window.setInterval(() => {
      void api.regressionRun(sessionId, run.id).then(setRun).catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [run, sessionId]);

  function beginCreate() {
    setSelected(null);
    setName("");
    setDescription("");
    setSourceKind("catalog");
    setObjectName("");
    setDraftSource("");
    setCases([blankCase()]);
    setFailFast(true);
    setMinimumCoverage("");
    setEditing(true);
    setPreflight(null);
  }

  function beginEdit(value: RegressionSuiteDetail) {
    setName(value.name);
    setDescription(value.description);
    setSourceKind(value.source.kind);
    setObjectName(value.source.object_name ?? "");
    setDraftSource(value.source.sql ?? "");
    setCases(editableCases(value.cases));
    setFailFast(value.fail_fast);
    setMinimumCoverage(value.thresholds.minimum_observed_coverage?.toString() ?? "");
    setEditing(true);
  }

  async function selectSuite(id: string) {
    if (!sessionId) return;
    setBusy(true);
    try {
      const [detail, history] = await Promise.all([
        api.regressionSuite(sessionId, id),
        api.regressionRuns(sessionId, id),
      ]);
      setSelected(detail);
      setRuns(history);
      setEditing(false);
      setPreflight(null);
      setRun(null);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Suite could not be opened.");
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!sessionId) return;
    setBusy(true);
    setMessage("");
    try {
      const body: RegressionSuiteCreate = {
        name,
        description,
        source: sourceKind === "catalog"
          ? { kind: "catalog", object_name: objectName }
          : { kind: "draft", sql: draftSource, filename: "regression-draft.sql" },
        cases: parseCases(cases),
        fail_fast: failFast,
        thresholds: {
          minimum_observed_coverage: minimumCoverage ? Number(minimumCoverage) : null,
          elapsed_percent: null,
          cpu_percent: null,
          logical_reads_percent: null,
          require_metrics: false,
          fail_on_plan_change: false,
        },
      };
      const value = selected
        ? await api.updateRegressionSuite(sessionId, selected.id, {
            ...body,
            expected_revision: selected.revision,
          })
        : await api.createRegressionSuite(sessionId, body);
      setSelected(value);
      setEditing(false);
      await load();
      setMessage(`Suite revision ${value.revision} saved with encrypted case values.`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Suite could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function runPreflight() {
    if (!sessionId || !selected) return;
    setBusy(true);
    try {
      const value = await api.regressionPreflight(sessionId, selected.id);
      setPreflight(value);
      setConfirmation("");
      setMessage(value.safe_to_run ? "Preflight passed. Sign the exact revision to run." : "Preflight found blocking diagnostics.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Preflight could not run.");
    } finally {
      setBusy(false);
    }
  }

  async function startRun() {
    if (!sessionId || !preflight) return;
    setBusy(true);
    try {
      const approval = await api.confirmRegression(
        sessionId, preflight.preflight_id, confirmation
      );
      const created = await api.createRegressionRun(
        sessionId, preflight.preflight_id, approval.token
      );
      setRun(await api.regressionRun(sessionId, created.id));
      setMessage("Sequential rollback-first execution started.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Regression run could not start.");
    } finally {
      setBusy(false);
    }
  }

  if (!sessionId) {
    return <div className="p-8 text-sm text-muted-foreground">Connect to a classified non-production database to use regression suites.</div>;
  }

  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      <div className={`flex items-center gap-2 border-b px-4 py-2 text-xs ${
        environment === "production" ? "bg-red-500/10 text-red-700" : "bg-emerald-500/10 text-emerald-700"
      }`}>
        <ShieldCheck className="h-4 w-4" />
        <strong>{environment.toUpperCase()}</strong>
        <span>{server} / {database}</span>
        <span className="ml-auto">Production and commit execution are impossible on this surface.</span>
      </div>
      <div className="grid min-h-0 flex-1 lg:grid-cols-[320px_minmax(0,1fr)]">
        <aside className="min-h-0 overflow-auto border-r bg-card/40 p-3">
          <div className="flex items-center gap-2">
            <FlaskConical className="h-4 w-4 text-primary" />
            <h1 className="font-semibold">SP Regression suites</h1>
            <Button size="sm" variant="outline" className="ml-auto" onClick={beginCreate}>
              <Plus className="h-3.5 w-3.5" /> New
            </Button>
          </div>
          <p className="mt-2 text-[11px] text-muted-foreground">
            Encrypted parameter cases, deterministic preflight, observed coverage, and immutable baselines.
          </p>
          <div className="mt-4 space-y-2">
            {suites.map((item) => (
              <button
                type="button"
                key={item.id}
                onClick={() => void selectSuite(item.id)}
                className={`w-full rounded-lg border p-3 text-left text-xs hover:bg-accent/50 ${selected?.id === item.id ? "border-primary bg-primary/5" : ""}`}
              >
                <strong className="block truncate">{item.name}</strong>
                <span className="mt-1 block text-[10px] text-muted-foreground">
                  rev {item.revision} · {item.case_count} cases · {item.status}
                </span>
              </button>
            ))}
            {!suites.length && <p className="rounded-lg border border-dashed p-6 text-center text-xs text-muted-foreground">No suites yet.</p>}
          </div>
        </aside>

        <main className="min-h-0 overflow-auto p-4">
          {editing ? (
            <section className="mx-auto max-w-5xl space-y-4">
              <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold">{selected ? "Edit suite" : "New suite"}</h2>
                <Button className="ml-auto" onClick={() => void save()} disabled={busy || !name.trim()}>
                  {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save immutable revision
                </Button>
              </div>
              <div className="grid gap-3 rounded-lg border bg-card p-4 md:grid-cols-2">
                <div><Label>Name</Label><Input value={name} onChange={(event) => setName(event.target.value)} /></div>
                <div><Label>Minimum observed coverage % (optional)</Label><Input type="number" min={0} max={100} value={minimumCoverage} onChange={(event) => setMinimumCoverage(event.target.value)} /></div>
                <div className="md:col-span-2"><Label>Description</Label><Textarea value={description} onChange={(event) => setDescription(event.target.value)} /></div>
                <div><Label>Source</Label><Select value={sourceKind} onChange={(event) => setSourceKind(event.target.value as "catalog" | "draft")}><option value="catalog">Deployed procedure</option><option value="draft">Encrypted draft</option></Select></div>
                {sourceKind === "catalog" ? (
                  <div><Label>Procedure</Label><Select value={objectName} onChange={(event) => setObjectName(event.target.value)}><option value="">Select procedure</option>{procedures.map((procedure) => { const value = `${procedure.schema}.${procedure.name}`; return <option key={value} value={value}>{value}</option>; })}</Select></div>
                ) : (
                  <div className="md:col-span-2"><Label>Draft definition</Label><Textarea className="min-h-40 font-mono" value={draftSource} onChange={(event) => setDraftSource(event.target.value)} /></div>
                )}
                <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={failFast} onChange={(event) => setFailFast(event.target.checked)} /> Halt after the first failed or unresolved case</label>
              </div>

              {cases.map((item, index) => (
                <section key={index} className="space-y-3 rounded-lg border bg-card p-4">
                  <div className="flex items-center gap-2">
                    <strong className="text-sm">Case {index + 1}</strong>
                    <Button size="sm" variant="ghost" className="ml-auto" disabled={cases.length === 1} onClick={() => setCases((current) => current.filter((_, position) => position !== index))}><Trash2 className="h-3.5 w-3.5" /></Button>
                  </div>
                  <div className="grid gap-3 md:grid-cols-3">
                    <div><Label>Case name</Label><Input value={item.name} onChange={(event) => setCases((current) => current.map((value, position) => position === index ? { ...value, name: event.target.value } : value))} /></div>
                    <div><Label>Capture tier</Label><Select value={item.tier} onChange={(event) => setCases((current) => current.map((value, position) => position === index ? { ...value, tier: event.target.value as ProfilerCaptureTier } : value))}>{["auto", "basic", "plan", "observed", "full"].map((tier) => <option key={tier}>{tier}</option>)}</Select></div>
                    <div><Label>Timeout seconds</Label><Input type="number" min={1} max={300} value={item.timeout} onChange={(event) => setCases((current) => current.map((value, position) => position === index ? { ...value, timeout: Number(event.target.value) } : value))} /></div>
                    <div className="md:col-span-3"><Label>Tags (comma separated)</Label><Input value={item.tags} onChange={(event) => setCases((current) => current.map((value, position) => position === index ? { ...value, tags: event.target.value } : value))} /></div>
                    <div><Label>Typed parameters JSON</Label><Textarea className="min-h-48 font-mono text-[11px]" value={item.parameters} onChange={(event) => setCases((current) => current.map((value, position) => position === index ? { ...value, parameters: event.target.value } : value))} /></div>
                    <div className="md:col-span-2"><Label>Assertions JSON</Label><Textarea className="min-h-48 font-mono text-[11px]" value={item.assertions} onChange={(event) => setCases((current) => current.map((value, position) => position === index ? { ...value, assertions: event.target.value } : value))} /></div>
                  </div>
                  <p className="text-[10px] text-muted-foreground">Value assertions are policy-gated and evaluated only in memory. Raw result values are never retained or exported.</p>
                </section>
              ))}
              <Button variant="outline" onClick={() => setCases((current) => [...current, blankCase(current.length + 1)])}><Plus className="h-4 w-4" /> Add case</Button>
            </section>
          ) : selected ? (
            <div className="mx-auto max-w-6xl space-y-4">
              <section className="rounded-lg border bg-card p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-lg font-semibold">{selected.name}</h2>
                  <Badge variant="outline">revision {selected.revision}</Badge>
                  <Badge variant="secondary">{selected.status}</Badge>
                  <Button size="sm" variant="outline" className="ml-auto" onClick={() => beginEdit(selected)}><Save className="h-3.5 w-3.5" /> Edit</Button>
                  <Button size="sm" variant="outline" onClick={() => sessionId && void api.duplicateRegressionSuite(sessionId, selected.id, `${selected.name} copy`).then((value) => { void load(); void selectSuite(value.id); })}><Copy className="h-3.5 w-3.5" /> Duplicate</Button>
                  <Button size="sm" variant="outline" onClick={() => sessionId && void api.setRegressionSuiteStatus(sessionId, selected.id, selected.revision, "archived").then(setSelected)}><Archive className="h-3.5 w-3.5" /> Archive</Button>
                  <Button size="sm" variant="destructive" onClick={() => sessionId && window.confirm("Delete this encrypted suite and non-baseline history?") && void api.deleteRegressionSuite(sessionId, selected.id, selected.revision).then(() => { setSelected(null); void load(); })}><Trash2 className="h-3.5 w-3.5" /></Button>
                </div>
                <p className="mt-2 text-xs text-muted-foreground">{selected.object_name} · {selected.case_count} sequential cases</p>
                <div className="mt-4 flex flex-wrap gap-2">
                  <Button onClick={() => void runPreflight()} disabled={busy || environment === "production" || environment === "unclassified"}>
                    {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />} Run aggregate preflight
                  </Button>
                  <Button variant="outline" onClick={() => void load()}><RefreshCw className="h-4 w-4" /> Refresh</Button>
                </div>
              </section>

              {preflight && (
                <section className={`rounded-lg border p-4 ${preflight.safe_to_run ? "border-emerald-500/40 bg-emerald-500/5" : "border-red-500/40 bg-red-500/5"}`}>
                  <h3 className="flex items-center gap-2 text-sm font-semibold">
                    {preflight.safe_to_run && <CheckCircle2 className="h-4 w-4 text-emerald-600" />}
                    Preflight {preflight.safe_to_run ? "passed" : "blocked"}
                  </h3>
                  <p className="mt-2 text-xs">{preflight.rollback_notice}</p>
                  <div className="mt-3 grid gap-2 md:grid-cols-2">
                    {preflight.cases.map((item) => (
                      <div key={item.case_id} className="rounded border bg-background/70 p-3 text-xs">
                        <strong>{item.case_name}</strong>
                        <span className="ml-2">{item.safe_to_run ? "ready" : "blocked"} · {item.resolved_tier}</span>
                        {item.diagnostics.map((diagnostic, index) => <p key={index} className="mt-1 text-[10px] text-muted-foreground">{String(diagnostic.code)}: {String(diagnostic.message)}</p>)}
                      </div>
                    ))}
                  </div>
                  {preflight.safe_to_run && (
                    <div className="mt-4">
                      <Label>Type exactly: <code>{preflight.confirmation_phrase}</code></Label>
                      <div className="mt-1 flex gap-2"><Input value={confirmation} onChange={(event) => setConfirmation(event.target.value)} /><Button onClick={() => void startRun()} disabled={busy || confirmation !== preflight.confirmation_phrase}><FlaskConical className="h-4 w-4" /> Run suite</Button></div>
                    </div>
                  )}
                </section>
              )}

              {run && (
                <section className="rounded-lg border bg-card p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-semibold">Run {run.id.slice(0, 8)}</h3>
                    <Badge variant={run.status === "passed" ? "success" : "outline"}>{run.status}</Badge>
                    <span className="text-xs">{Math.round(run.progress * 100)}%</span>
                    {!TERMINAL.has(run.status) && <Button size="sm" variant="destructive" className="ml-auto" onClick={() => sessionId && void api.cancelRegressionRun(sessionId, run.id)}><Square className="h-3.5 w-3.5" /> Cancel</Button>}
                  </div>
                  <div className="mt-3 h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary" style={{ width: `${run.progress * 100}%` }} /></div>
                  <p className="mt-2 text-xs">{run.message}</p>
                  <div className="mt-3 grid grid-cols-2 gap-2 text-xs md:grid-cols-5">
                    <span>Passed {run.passed_cases}</span><span>Failed {run.failed_cases}</span><span>Partial {run.partial_cases}</span><span>Assertions {run.assertion_failures}</span><span>Observed coverage {run.observed_coverage == null ? "unavailable" : `${run.observed_coverage.toFixed(1)}%`}</span>
                  </div>
                  {TERMINAL.has(run.status) && (
                    <div className="mt-4 flex flex-wrap gap-2">
                      {(["json", "junit", "html", "csv"] as const).map((format) => <Button key={format} size="sm" variant="outline" onClick={() => void downloadRegressionExport(sessionId, run.id, format)}><Download className="h-3.5 w-3.5" /> {format}</Button>)}
                      {run.cases.map((item) => {
                        const caseId = String(item.case_id ?? "");
                        return <Button key={caseId} size="sm" variant="outline" onClick={() => void api.createRegressionBaseline(sessionId, selected.id, run.id, caseId).then(() => setMessage("Immutable exact-revision baseline accepted."))}>Baseline case {Number(item.case_ordinal) + 1}</Button>;
                      })}
                    </div>
                  )}
                  <p className="mt-3 text-[10px] text-muted-foreground">Observed coverage is not path-completeness proof. Single-run performance comparisons are noisy. No raw rows or parameter/expected values appear in reports.</p>
                </section>
              )}

              <section className="rounded-lg border bg-card">
                <div className="border-b p-3 text-sm font-semibold">Run history</div>
                {runs.filter((item) => item.suite_id === selected.id).map((item) => (
                  <button type="button" key={item.id} onClick={() => sessionId && void api.regressionRun(sessionId, item.id).then(setRun)} className="grid w-full grid-cols-[1fr_100px_100px] border-b p-3 text-left text-xs hover:bg-accent/40">
                    <span>{new Date(item.created_at).toLocaleString()}</span><span>{item.status}</span><span>{item.observed_coverage == null ? "coverage n/a" : `${item.observed_coverage.toFixed(1)}%`}</span>
                  </button>
                ))}
              </section>
            </div>
          ) : (
            <div className="mx-auto mt-20 max-w-lg rounded-lg border border-dashed p-10 text-center text-sm text-muted-foreground">Select a suite or create a new encrypted rollback-first regression suite.</div>
          )}
          {message && <p role="status" className="sticky bottom-2 mx-auto mt-4 max-w-3xl rounded-lg border bg-background p-3 text-xs shadow">{message}</p>}
        </main>
      </div>
    </div>
  );
}
