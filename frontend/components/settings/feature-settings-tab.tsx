"use client";

import * as React from "react";
import { CheckCircle2, Loader2, LockKeyhole, Settings2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { useConnectionStore } from "@/stores/connection-store";
import { useFeatureStore } from "@/stores/feature-store";
import type { FeatureKey } from "@/lib/types";
import ProfilerSettingsPanel from "@/components/settings/profiler-settings-panel";

export default function FeatureSettingsTab() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const { user, features, saving, error, save } = useFeatureStore();
  const [draft, setDraft] = React.useState<Partial<Record<FeatureKey, boolean>>>({});
  const [saved, setSaved] = React.useState(false);

  React.useEffect(() => {
    setDraft(Object.fromEntries(features.map((feature) => [feature.key, feature.enabled])));
  }, [features]);

  async function handleSave() {
    if (!sessionId) return;
    setSaved(false);
    try {
      await save(sessionId, draft);
      setSaved(true);
    } catch {
      // The store exposes the actionable API error.
    }
  }

  const changed = features.some(
    (feature) => Boolean(draft[feature.key]) !== feature.enabled
  );
  const profilerFeature = features.find((feature) => feature.key === "sp_profiler");

  return (
    <div className="h-full overflow-auto bg-background p-4 sm:p-8">
      <div className="mx-auto max-w-3xl">
        <div className="mb-6 flex items-start gap-3">
          <div className="rounded-lg border bg-card p-2"><Settings2 className="h-5 w-5 text-primary" /></div>
          <div>
            <h1 className="text-xl font-semibold">Feature Settings</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Choose which workspaces are visible and accessible for this database principal.
            </p>
            {user && <p className="mt-1 font-mono text-xs text-muted-foreground">{user.display_name} · {user.server}</p>}
          </div>
        </div>

        <div className="mb-3 grid gap-2 sm:grid-cols-2">
          {["Connection", "Feature Settings"].map((label) => (
            <div key={label} className="flex items-center gap-3 rounded-lg border bg-card px-4 py-3">
              <LockKeyhole className="h-4 w-4 text-muted-foreground" />
              <span className="text-sm font-medium">{label}</span>
              <Badge variant="secondary" className="ml-auto text-[10px]">Required</Badge>
            </div>
          ))}
        </div>

        <div className="overflow-hidden rounded-lg border bg-card">
          {features.map((feature, index) => (
            <label
              key={feature.key}
              className={`flex items-center gap-4 px-4 py-3 ${index > 0 ? "border-t" : ""} ${!feature.available ? "opacity-60" : "cursor-pointer hover:bg-accent/40"}`}
            >
              <input
                type="checkbox"
                checked={Boolean(draft[feature.key])}
                disabled={!sessionId || !feature.available || saving}
                onChange={(event) => {
                  setSaved(false);
                  setDraft((current) => ({ ...current, [feature.key]: event.target.checked }));
                }}
                className="h-4 w-4 accent-primary"
              />
              <div className="min-w-0">
                <p className="text-sm font-medium">{feature.label}</p>
                <p className="text-xs text-muted-foreground">
                  {feature.available
                    ? feature.default_enabled ? "Enabled by default" : "Disabled by default"
                    : feature.unavailable_reason || "Unavailable in this deployment"}
                </p>
              </div>
              {!feature.available && <Badge variant="outline" className="ml-auto text-[10px]">Unavailable</Badge>}
            </label>
          ))}
        </div>

        {!sessionId && (
          <p className="mt-3 rounded-md border border-amber-800 bg-amber-950/30 p-3 text-xs text-amber-200">
            Connect to SQL Server before changing principal-specific settings.
          </p>
        )}
        {error && <p className="mt-3 rounded-md border border-red-900 bg-red-950/30 p-3 text-xs text-red-300">{error}</p>}
        <div className="mt-4 flex items-center justify-end gap-3">
          {saved && <span className="flex items-center gap-1 text-xs text-emerald-400"><CheckCircle2 className="h-3.5 w-3.5" /> Saved</span>}
          <Button onClick={() => void handleSave()} disabled={!sessionId || !changed || saving}>
            {saving && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
            Save settings
          </Button>
        </div>
        {profilerFeature && (
          <ProfilerSettingsPanel available={profilerFeature.available} />
        )}
      </div>
    </div>
  );
}
