"use client";

import * as React from "react";
import { api } from "@/lib/api";
import {
  configureObservability,
  enqueue,
  flushObservability,
  observabilitySessionId,
  recordActivity,
} from "@/lib/observability";
import { useConnectionStore } from "@/stores/connection-store";
import { useUiStore } from "@/stores/ui-store";
import type { ObservabilityPreferences } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { ShieldCheck } from "lucide-react";

const TAB_WORKSPACE = {
  connection: "connection",
  builder: "query_builder",
  sp: "sp_diagram",
  "sp-viewer": "sp_viewer",
  "sp-profiler": "sp_profiler",
  "sp-builder": "sp_builder",
  "schema-explorer": "schema_explorer",
  insights: "insights",
  "ai-assistant": "ai_assistant",
  "feature-settings": "feature_settings",
  "app-center": "app",
} as const;

function isObservabilityPreferences(value: unknown): value is ObservabilityPreferences {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<ObservabilityPreferences>;
  return typeof candidate.enabled === "boolean"
    && typeof candidate.notice_acknowledged === "boolean"
    && typeof candidate.idle_threshold_seconds === "number";
}

export default function AppTelemetry({
  onPreferences,
}: {
  onPreferences?: (preferences: ObservabilityPreferences | null) => void;
}) {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const tab = useUiStore((state) => state.tab);
  const [preferences, setPreferences] = React.useState<ObservabilityPreferences | null>(null);
  const lastInteraction = React.useRef(Date.now());
  const previousTab = React.useRef<string | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    if (!sessionId) {
      configureObservability(null, null);
      setPreferences(null);
      onPreferences?.(null);
      return;
    }
    void api.observabilityPreferences(sessionId).then((result) => {
      if (cancelled) return;
      // Older deployments and test doubles may not expose observability yet.
      // Treat an incomplete optional response as unavailable instead of
      // accidentally displaying consent UI or emitting data.
      if (!isObservabilityPreferences(result)) {
        configureObservability(sessionId, null);
        setPreferences(null);
        onPreferences?.(null);
        return;
      }
      setPreferences(result);
      configureObservability(sessionId, result);
      onPreferences?.(result);
      recordActivity("app_session_started", {
        workspace: "app",
        surface: window.vsbDesktop ? "desktop" : "web",
        app_version: window.vsbDesktop?.appVersion ?? "",
      });
      const interactiveMs = Math.max(0, performance.now());
      enqueue({
        kind: "performance",
        metric: "startup_interactive_ms",
        client_session_id: observabilitySessionId(),
        component: "frontend",
        value: interactiveMs,
        unit: "ms",
        outcome: "success",
      });
      if (window.vsbDesktop?.launchStartedAt) {
        enqueue({
          kind: "performance",
          metric: "startup_window_ms",
          client_session_id: observabilitySessionId(),
          component: "desktop_host",
          value: Math.max(0, Date.now() - window.vsbDesktop.launchStartedAt),
          unit: "ms",
          outcome: "success",
        });
      }
      const firstPaint = performance.getEntriesByType("paint").find(
        (entry) => entry.name === "first-contentful-paint"
      );
      if (firstPaint) {
        enqueue({
          kind: "performance",
          metric: "first_paint_ms",
          client_session_id: observabilitySessionId(),
          component: "frontend",
          value: firstPaint.startTime,
          unit: "ms",
          outcome: "observed",
        });
      }
    }).catch(() => {
      configureObservability(sessionId, null);
    });
    return () => {
      cancelled = true;
    };
  }, [onPreferences, sessionId]);

  React.useEffect(() => {
    if (!preferences?.enabled || previousTab.current === tab) return;
    previousTab.current = tab;
    recordActivity("feature_opened", {
      workspace: TAB_WORKSPACE[tab],
      outcome: "observed",
    });
  }, [preferences?.enabled, tab]);

  React.useEffect(() => {
    if (!sessionId || !preferences?.enabled) return;
    const markActive = () => { lastInteraction.current = Date.now(); };
    window.addEventListener("pointerdown", markActive, { passive: true });
    window.addEventListener("keydown", markActive);
    window.addEventListener("focus", markActive);
    const heartbeat = window.setInterval(() => {
      const active = document.visibilityState === "visible"
        && Date.now() - lastInteraction.current < preferences.idle_threshold_seconds * 1000;
      recordActivity("app_session_heartbeat", {
        workspace: "app",
        active_seconds: active ? 30 : 0,
        idle_seconds: active ? 0 : 30,
        surface: window.vsbDesktop ? "desktop" : "web",
        app_version: window.vsbDesktop?.appVersion ?? "",
      });
      void flushObservability();
    }, 30_000);
    const flushTimer = window.setInterval(() => void flushObservability(), 5_000);
    const onHidden = () => {
      if (document.visibilityState === "hidden") void flushObservability({ keepalive: true });
    };
    const onPageHide = () => {
      recordActivity("app_session_ended", {
        workspace: "app",
        surface: window.vsbDesktop ? "desktop" : "web",
        app_version: window.vsbDesktop?.appVersion ?? "",
      });
      void flushObservability({ keepalive: true });
    };
    document.addEventListener("visibilitychange", onHidden);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      window.clearInterval(heartbeat);
      window.clearInterval(flushTimer);
      document.removeEventListener("visibilitychange", onHidden);
      window.removeEventListener("pagehide", onPageHide);
      window.removeEventListener("pointerdown", markActive);
      window.removeEventListener("keydown", markActive);
      window.removeEventListener("focus", markActive);
      void flushObservability();
    };
  }, [preferences, sessionId]);

  React.useEffect(() => {
    if (!preferences?.enabled || typeof PerformanceObserver === "undefined") return;
    let observer: PerformanceObserver | null = null;
    try {
      observer = new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) {
          if (entry.duration < 50) continue;
          enqueue({
            kind: "performance",
            metric: "long_task_ms",
            client_session_id: observabilitySessionId(),
            component: "frontend",
            value: entry.duration,
            unit: "ms",
            outcome: "observed",
          });
        }
      });
      observer.observe({ entryTypes: ["longtask"] });
    } catch {
      observer = null;
    }
    const memoryTimer = window.setInterval(() => {
      const browserMemory = (performance as Performance & {
        memory?: { usedJSHeapSize: number };
      }).memory;
      if (browserMemory?.usedJSHeapSize) {
        enqueue({
          kind: "performance",
          metric: "heap_bytes",
          client_session_id: observabilitySessionId(),
          component: "frontend",
          value: browserMemory.usedJSHeapSize,
          unit: "bytes",
          outcome: "observed",
        });
      }
    }, 60_000);
    return () => {
      observer?.disconnect();
      window.clearInterval(memoryTimer);
    };
  }, [preferences?.enabled]);

  if (!sessionId || !preferences || preferences.notice_acknowledged) return null;
  const acknowledge = async (enabled: boolean) => {
    try {
      const updated = await api.updateObservabilityPreferences(sessionId, {
        enabled,
        notice_acknowledged: true,
        idle_threshold_seconds: preferences.idle_threshold_seconds,
      });
      setPreferences(updated);
      configureObservability(sessionId, updated);
      onPreferences?.(updated);
    } catch {
      // Keep the notice visible until the preference is safely persisted.
    }
  };
  return (
    <div className="fixed inset-x-3 bottom-3 z-[90] mx-auto flex max-w-3xl flex-wrap items-center gap-3 rounded-xl border border-sky-700/60 bg-card p-3 shadow-2xl" role="dialog" aria-label="Local analytics privacy notice">
      <ShieldCheck className="h-5 w-5 shrink-0 text-sky-400" />
      <p className="min-w-64 flex-1 text-xs text-muted-foreground">
        <strong className="text-foreground">Private local productivity analytics are enabled.</strong>{" "}
        They record workflow outcomes and performance—not SQL, credentials, values, filters, parameters, results, or crash memory.
      </p>
      <Button size="sm" onClick={() => void acknowledge(true)}>Keep enabled</Button>
      <Button variant="outline" size="sm" onClick={() => void acknowledge(false)}>Pause</Button>
    </div>
  );
}
