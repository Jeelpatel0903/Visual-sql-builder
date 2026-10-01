"use client";

import * as React from "react";
import { Gauge, Loader2, Save, ShieldCheck, UserRoundCog } from "lucide-react";
import { api } from "@/lib/api";
import type {
  ProfilerRoleAssignment,
  ProfilerSettings,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";

const TOGGLES: Array<[keyof ProfilerSettings, string]> = [
  ["collect_actual_plans", "Actual execution plans when authorized"],
  ["collect_waits", "Wait and blocking sampling when authorized"],
  ["automatic_bottlenecks", "Deterministic bottleneck findings"],
  ["mask_sql_text", "Mask statement text in detailed history"],
];

export default function ProfilerSettingsPanel({
  available,
}: {
  available: boolean;
}) {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const [settings, setSettings] = React.useState<ProfilerSettings | null>(null);
  const [roles, setRoles] = React.useState<ProfilerRoleAssignment[] | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [message, setMessage] = React.useState("");
  const [principal, setPrincipal] = React.useState("");
  const [displayName, setDisplayName] = React.useState("");
  const [role, setRole] = React.useState<ProfilerRoleAssignment["role"]>("profiler_user");

  React.useEffect(() => {
    if (!sessionId || !available) return;
    setLoading(true);
    void api.profilerSettings(sessionId)
      .then(setSettings)
      .catch((error) => setMessage(error instanceof Error ? error.message : "Profiler settings unavailable."))
      .finally(() => setLoading(false));
  }, [available, sessionId]);

  async function save() {
    if (!sessionId || !settings) return;
    setSaving(true);
    setMessage("");
    try {
      setSettings(await api.updateProfilerSettings(sessionId, settings));
      setMessage("Profiler settings saved within deployment ceilings.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Profiler settings could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  async function loadRoles() {
    if (!sessionId) return;
    setMessage("");
    try {
      setRoles(await api.profilerRoles(sessionId));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Administrator role assignments are unavailable.");
    }
  }

  async function assignRole() {
    if (!sessionId || !principal.trim() || !displayName.trim()) return;
    setMessage("");
    try {
      await api.assignProfilerRole(sessionId, {
        principal_key: principal.trim(),
        display_name: displayName.trim(),
        role,
      });
      setPrincipal("");
      setDisplayName("");
      setRoles(await api.profilerRoles(sessionId));
      setMessage("Profiler role assignment saved.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Role assignment failed.");
    }
  }

  if (!available) {
    return (
      <section className="mt-5 rounded-lg border bg-card p-4 opacity-70">
        <h2 className="flex items-center gap-2 text-sm font-semibold"><Gauge className="h-4 w-4" /> Profiler deployment settings</h2>
        <p className="mt-2 text-xs text-muted-foreground">
          The profiler is disabled by deployment policy. Set both backend and frontend rollout flags before principal settings become active.
        </p>
      </section>
    );
  }

  return (
    <section className="mt-5 rounded-lg border bg-card">
      <div className="border-b p-4">
        <h2 className="flex items-center gap-2 text-sm font-semibold"><Gauge className="h-4 w-4 text-primary" /> Profiler settings</h2>
        <p className="mt-1 text-xs text-muted-foreground">
          User preferences cannot grant SQL Server permissions or exceed deployment ceilings.
        </p>
      </div>
      {loading || !settings ? (
        <div className="flex h-28 items-center justify-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading profiler policy…
        </div>
      ) : (
        <div className="space-y-4 p-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1 text-xs">
              <span>Preferred capture tier</span>
              <Select value={settings.preferred_tier} onChange={(event) => setSettings({
                ...settings,
                preferred_tier: event.target.value as ProfilerSettings["preferred_tier"],
              })}>
                <option value="auto">Auto</option><option value="basic">Basic</option>
                <option value="plan">Plan</option><option value="observed">Observed</option><option value="full">Full</option>
              </Select>
            </label>
            <label className="space-y-1 text-xs">
              <span>Execution timeout (seconds)</span>
              <Input type="number" min={1} value={settings.max_execution_seconds} onChange={(event) => setSettings({
                ...settings,
                max_execution_seconds: Number(event.target.value),
              })} />
            </label>
            <label className="space-y-1 text-xs">
              <span>Sample interval (ms)</span>
              <Input type="number" min={100} value={settings.sample_interval_ms} onChange={(event) => setSettings({
                ...settings,
                sample_interval_ms: Number(event.target.value),
              })} />
            </label>
            <label className="space-y-1 text-xs">
              <span>Retention (days)</span>
              <Input type="number" min={1} value={settings.retention_days} onChange={(event) => setSettings({
                ...settings,
                retention_days: Number(event.target.value),
              })} />
            </label>
            <label className="space-y-1 text-xs">
              <span>History runs</span>
              <Input type="number" min={1} value={settings.max_history_runs} onChange={(event) => setSettings({
                ...settings,
                max_history_runs: Number(event.target.value),
              })} />
            </label>
            <label className="space-y-1 text-xs">
              <span>Captured operations</span>
              <Input type="number" min={100} value={settings.max_captured_statements} onChange={(event) => setSettings({
                ...settings,
                max_captured_statements: Number(event.target.value),
              })} />
            </label>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {TOGGLES.map(([key, label]) => (
              <label key={key} className="flex items-center gap-2 rounded border p-2 text-xs">
                <input
                  type="checkbox"
                  className="accent-primary"
                  checked={Boolean(settings[key])}
                  onChange={(event) => setSettings({ ...settings, [key]: event.target.checked })}
                />
                {label}
              </label>
            ))}
          </div>
          <p className="rounded border border-primary/20 bg-primary/5 p-2 text-[11px] text-muted-foreground">
            Parameter masking, row counting without value retention, and rollback-first execution are enforced safety controls.
          </p>
          <div className="flex justify-end">
            <Button size="sm" disabled={saving} onClick={() => void save()}>
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />} Save profiler settings
            </Button>
          </div>

          <details className="border-t pt-3">
            <summary className="cursor-pointer text-xs font-semibold">
              Administrator role assignments
            </summary>
            <p className="mt-2 text-[10px] text-muted-foreground">
              Assign roles only to SQL-login SID principal keys shown by the application. Bootstrap administrators come from PROFILER_ADMIN_PRINCIPALS.
            </p>
            <Button size="sm" variant="outline" className="mt-2" onClick={() => void loadRoles()}>
              <UserRoundCog className="h-3.5 w-3.5" /> Load assignments
            </Button>
            {roles && (
              <>
                <div className="mt-2 max-h-40 overflow-auto rounded border">
                  {roles.length === 0 ? (
                    <p className="p-3 text-xs text-muted-foreground">No explicit assignments.</p>
                  ) : roles.map((item) => (
                    <div key={item.principal_key} className="flex items-center gap-2 border-b p-2 text-xs">
                      <span className="min-w-0 flex-1 truncate">{item.display_name}</span>
                      <Badge variant="outline">{item.role}</Badge>
                    </div>
                  ))}
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  <label className="space-y-1 text-xs"><Label>Principal key</Label><Input value={principal} onChange={(event) => setPrincipal(event.target.value)} /></label>
                  <label className="space-y-1 text-xs"><Label>Display name</Label><Input value={displayName} onChange={(event) => setDisplayName(event.target.value)} /></label>
                  <Select value={role} onChange={(event) => setRole(event.target.value as typeof role)}>
                    <option value="profiler_user">Profiler user</option>
                    <option value="profiler_operator">Profiler operator</option>
                    <option value="profiler_admin">Profiler admin</option>
                  </Select>
                  <Button variant="outline" onClick={() => void assignRole()}>
                    <ShieldCheck className="h-3.5 w-3.5" /> Save role
                  </Button>
                </div>
              </>
            )}
          </details>
          {message && <p className="rounded border p-2 text-xs">{message}</p>}
        </div>
      )}
    </section>
  );
}
