"use client";

import { api, setApiMetricSink, type ApiMetric } from "@/lib/api";
import type {
  ActivityEventInput,
  ActivityEventType,
  ObservabilityEventInput,
  ObservabilityPreferences,
} from "@/lib/types";

const clientSessionId =
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `session-${Date.now()}-${Math.random().toString(16).slice(2)}`;

let activeSessionId: string | null = null;
let preferences: ObservabilityPreferences | null = null;
let queue: ObservabilityEventInput[] = [];
let flushing = false;

export function observabilitySessionId() {
  return clientSessionId;
}

export function configureObservability(
  sessionId: string | null,
  nextPreferences: ObservabilityPreferences | null
) {
  activeSessionId = sessionId;
  preferences = nextPreferences;
  if (!sessionId || !nextPreferences?.enabled) {
    setApiMetricSink(null);
    queue = [];
    return;
  }
  setApiMetricSink((metric) => recordApiMetric(metric));
}

function recordApiMetric(metric: ApiMetric) {
  enqueue({
    kind: "performance",
    metric: "api_latency_ms",
    client_session_id: clientSessionId,
    component: "backend",
    value: metric.durationMs,
    unit: "ms",
    outcome: metric.success ? "success" : "failure",
    route_template: metric.routeTemplate,
    response_size_bucket: metric.responseSizeBucket,
    correlation_id: metric.correlationId,
  });
}

export function enqueue(event: ObservabilityEventInput) {
  if (!activeSessionId || !preferences?.enabled) return;
  queue.push({ ...event, occurred_at: event.occurred_at ?? new Date().toISOString() });
  if (queue.length >= 10) void flushObservability();
}

export function recordActivity(
  eventType: ActivityEventType,
  input: Partial<Omit<ActivityEventInput, "kind" | "event_type" | "client_session_id">> = {}
) {
  enqueue({
    kind: "activity",
    event_type: eventType,
    client_session_id: clientSessionId,
    workspace: input.workspace ?? "app",
    outcome: input.outcome ?? "observed",
    ...input,
  });
}

export async function flushObservability(options?: { keepalive?: boolean }) {
  if (!activeSessionId || !preferences?.enabled || queue.length === 0 || flushing) return;
  const sessionId = activeSessionId;
  const events = queue.splice(0, 100);
  flushing = true;
  try {
    if (options?.keepalive) {
      // The normal API wrapper cannot request keepalive, but all privacy and
      // authorization headers remain identical.
      const base = (window.vsbDesktop?.apiBaseUrl ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
      await fetch(`${base}/api/observability/events`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Database-Session": sessionId,
        },
        body: JSON.stringify({ events }),
        keepalive: true,
      });
    } else {
      await api.recordObservabilityEvents(sessionId, events);
    }
  } catch {
    // Keep one bounded retry batch. Old telemetry never blocks current work.
    queue = [...events, ...queue].slice(-100);
  } finally {
    flushing = false;
  }
}
