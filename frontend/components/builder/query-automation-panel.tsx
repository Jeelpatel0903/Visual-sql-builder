"use client";

import * as React from "react";
import {
  CalendarClock,
  CheckCircle2,
  Loader2,
  Pause,
  Play,
  RefreshCw,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  AutomationDefinition,
  AutomationPreflight,
  AutomationRun,
  AutomationRuntimeCapabilities,
  ConnectionProfile,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useParameterStore } from "@/stores/parameter-store";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";

export default function QueryAutomationPanel() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const server = useConnectionStore((state) => state.server);
  const database = useConnectionStore((state) => state.database);
  const environment = useConnectionStore((state) => state.environment);
  const active = useWorkspaceIndexStore((state) =>
    state.workspaces.find((item) => item.id === state.activeId)
  );
  const definitions = useParameterStore((state) => state.definitions);
  const profileId = useParameterStore((state) => state.selectedProfileId);
  const profileRevision = useParameterStore(
    (state) => state.selectedProfileRevision
  );
  const profileDirty = useParameterStore(
    (state) => state.selectedProfileDirty
  );
  const [expanded, setExpanded] = React.useState(false);
  const [items, setItems] = React.useState<AutomationDefinition[]>([]);
  const [connections, setConnections] = React.useState<ConnectionProfile[]>([]);
  const [selectedId, setSelectedId] = React.useState("");
  const [capabilities, setCapabilities] =
    React.useState<AutomationRuntimeCapabilities | null>(null);
  const [preflight, setPreflight] =
    React.useState<AutomationPreflight | null>(null);
  const [runs, setRuns] = React.useState<AutomationRun[]>([]);
  const [outputFormat, setOutputFormat] =
    React.useState<AutomationDefinition["output_format"]>("csv");
  const [scheduleKind, setScheduleKind] =
    React.useState<"manual" | "interval">("manual");
  const [intervalMinutes, setIntervalMinutes] = React.useState(15);
  const [connectionId, setConnectionId] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState<string | null>(null);
  const selected = items.find((item) => item.id === selectedId) ?? null;

  const refresh = React.useCallback(async () => {
    if (!sessionId) return;
    const [nextItems, nextCapabilities, nextConnections] =
      await Promise.all([
        api.listAutomations(sessionId),
        api.automationCapabilities(sessionId),
        api.listProfiles(),
      ]);
    const matchingConnections = nextConnections.filter((profile) => (
      profile.server.localeCompare(
        server ?? "", undefined, { sensitivity: "accent" }
      ) === 0
      && profile.database.localeCompare(
        database ?? "", undefined, { sensitivity: "accent" }
      ) === 0
      && profile.environment === environment
    ));
    setItems(nextItems);
    setCapabilities(nextCapabilities);
    setConnections(matchingConnections);
    setConnectionId((current) => (
      matchingConnections.some((item) => item.id === current)
        ? current
        : matchingConnections[0]?.id ?? ""
    ));
    setSelectedId((current) => (
      nextItems.some((item) => item.id === current)
        ? current
        : nextItems[0]?.id ?? ""
    ));
  }, [database, environment, server, sessionId]);

  React.useEffect(() => {
    if (!expanded) return;
    setBusy(true);
    void refresh().catch((error) => setMessage(
      error instanceof ApiError
        ? error.message
        : "Automations could not be loaded."
    )).finally(() => setBusy(false));
  }, [expanded, refresh]);

  React.useEffect(() => {
    if (!sessionId || !selectedId || !expanded) {
      setRuns([]);
      return;
    }
    void api.automationRuns(sessionId, selectedId).then(setRuns).catch(
      () => setRuns([])
    );
  }, [expanded, selectedId, sessionId]);

  const create = async () => {
    if (!sessionId || !active || !connectionId) {
      setMessage(
        "Open a saved workspace and select a matching saved connection profile."
      );
      return;
    }
    if (
      definitions.length
      && (!profileId || profileRevision === null || profileDirty)
    ) {
      setMessage(
        "Save and select a clean, compatible parameter profile before automating this parameterized query."
      );
      return;
    }
    const name = window.prompt(
      "Automation name", `${active.name} export`
    )?.trim();
    if (!name) return;
    setBusy(true);
    try {
      const created = await api.createAutomation(sessionId, {
        name,
        query_artifact_id: active.id,
        query_revision: active.revision,
        parameter_profile_id: definitions.length ? profileId : null,
        parameter_profile_revision: definitions.length
          ? profileRevision
          : null,
        connection_profile_id: connectionId,
        expected_environment: environment,
        output_format: outputFormat,
        filename_template: "{task}_{run_time}",
        schedule: {
          kind: scheduleKind,
          timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
          run_at: null,
          interval_minutes: scheduleKind === "interval"
            ? intervalMinutes
            : null,
          misfire_policy: "skip",
          concurrency_policy: "forbid_overlap",
        },
        limits: {
          max_rows: 100_000,
          max_bytes: 100_000_000,
          timeout_seconds: 60,
          retention_days: 7,
        },
      });
      await refresh();
      setSelectedId(created.id);
      setMessage(
        "Draft created from exact workspace/profile revisions. Run preflight before enabling."
      );
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Automation creation failed."
      );
    } finally {
      setBusy(false);
    }
  };

  const check = async () => {
    if (!sessionId || !selected) return;
    setBusy(true);
    try {
      const result = await api.automationPreflight(
        sessionId, selected.id
      );
      setPreflight(result);
      setMessage(
        result.status === "ready"
          ? "Preflight verified the current frozen revisions and binding."
          : result.blockers[0] ?? "Preflight blocked."
      );
      await refresh();
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Preflight failed."
      );
    } finally {
      setBusy(false);
    }
  };

  const changeState = async (action: "enable" | "pause") => {
    if (!sessionId || !selected) return;
    setBusy(true);
    try {
      const updated = await api.setAutomationState(
        sessionId, selected.id, selected.revision, action
      );
      await refresh();
      setSelectedId(updated.id);
      setMessage(
        action === "enable"
          ? "Automation enabled under the current policy."
          : "Automation paused; no new scheduled run will dispatch."
      );
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "State change failed."
      );
    } finally {
      setBusy(false);
    }
  };

  const runNow = async () => {
    if (!sessionId || !selected) return;
    setBusy(true);
    try {
      const run = await api.runAutomation(
        sessionId,
        selected.id,
        selected.revision,
        `run-now-${crypto.randomUUID()}`
      );
      setRuns((current) => [run, ...current]);
      setMessage(
        "Run reserved. It will revalidate, execute, and atomically finalize a managed export."
      );
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Run reservation failed."
      );
    } finally {
      setBusy(false);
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
        <CalendarClock className="h-3 w-3" />
        Query automation
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
          {items.length}
        </Badge>
        <span className="ml-auto text-muted-foreground">
          {expanded ? "Hide" : "Show"}
        </span>
      </button>
      {expanded && (
        <div className="space-y-2 border-t border-border p-2 text-[10px]">
          <div className="flex flex-wrap items-center gap-1.5">
            <Select
              aria-label="Saved connection for automation"
              value={connectionId}
              onChange={(event) => setConnectionId(event.target.value)}
              className="h-6 rounded border border-border bg-background px-1"
            >
              <option value="">Matching saved connection</option>
              {connections.map((profile) => (
                <option key={profile.id} value={profile.id}>
                  {profile.name}
                </option>
              ))}
            </Select>
            <Select
              aria-label="Automation export format"
              value={outputFormat}
              onChange={(event) => setOutputFormat(
                event.target.value as AutomationDefinition["output_format"]
              )}
              className="h-6 rounded border border-border bg-background px-1"
            >
              {(["csv", "json", "markdown", "xlsx"] as const).map(
                (value) => <option key={value}>{value}</option>
              )}
            </Select>
            <Select
              aria-label="Automation schedule"
              value={scheduleKind}
              onChange={(event) => setScheduleKind(
                event.target.value as "manual" | "interval"
              )}
              className="h-6 rounded border border-border bg-background px-1"
            >
              <option value="manual">Run now only</option>
              <option value="interval">Recurring interval</option>
            </Select>
            {scheduleKind === "interval" && (
              <Input
                aria-label="Interval minutes"
                type="number"
                min={15}
                max={525600}
                value={intervalMinutes}
                onChange={(event) => setIntervalMinutes(
                  Math.max(15, Number(event.target.value))
                )}
                className="h-6 w-20"
              />
            )}
            <Button
              variant="outline"
              size="sm"
              className="h-6 text-[10px]"
              onClick={() => void create()}
              disabled={busy || !active}
            >
              Create draft
            </Button>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Select
              aria-label="Automation definition"
              value={selectedId}
              onChange={(event) => {
                setSelectedId(event.target.value);
                setPreflight(null);
              }}
              className="h-6 min-w-44 rounded border border-border bg-background px-1"
            >
              <option value="">Select automation</option>
              {items.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} · r{item.revision} · {item.status}
                </option>
              ))}
            </Select>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 text-[10px]"
              onClick={() => void check()}
              disabled={busy || !selected}
            >
              <CheckCircle2 className="h-3 w-3" /> Preflight
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 text-[10px]"
              onClick={() => void changeState(
                selected?.status === "enabled" ? "pause" : "enable"
              )}
              disabled={busy || !selected}
            >
              {selected?.status === "enabled"
                ? <Pause className="h-3 w-3" />
                : <Play className="h-3 w-3" />}
              {selected?.status === "enabled" ? "Pause" : "Enable"}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 text-[10px]"
              onClick={() => void runNow()}
              disabled={
                busy
                || !selected
                || capabilities?.run_now_available === false
              }
            >
              <Play className="h-3 w-3" /> Run now
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 text-[10px]"
              onClick={() => void refresh()}
              disabled={busy}
              aria-label="Refresh automations"
            >
              {busy
                ? <Loader2 className="h-3 w-3 animate-spin" />
                : <RefreshCw className="h-3 w-3" />}
            </Button>
          </div>
          {preflight && (
            <div className="rounded border border-border p-1.5">
              <strong>{preflight.status}</strong> · {preflight.schedule_summary}
              {preflight.blockers.map((item) => (
                <p key={item} className="text-red-300">{item}</p>
              ))}
            </div>
          )}
          {runs.slice(0, 5).map((run) => (
            <div key={run.id} className="flex gap-2 text-muted-foreground">
              <span>{run.status}</span>
              <span>{run.output_format}</span>
              <span>{run.row_count ?? "—"} rows</span>
              <span className="truncate">{run.output_filename ?? run.message}</span>
            </div>
          ))}
          {message && <p role="status">{message}</p>}
          <p className="text-muted-foreground">
            {capabilities?.limitations[0]
              ?? "Capabilities are loading."}
          </p>
        </div>
      )}
    </section>
  );
}
