"use client";

import * as React from "react";
import { ListTodo, Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { useConnectionStore } from "@/stores/connection-store";
import { recordActivity } from "@/lib/observability";

export default function BackgroundTaskIndicator({ onClick }: { onClick: () => void }) {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const [active, setActive] = React.useState<Array<{ id: string; progress: number }>>([]);
  const previousStatuses = React.useRef<Map<string, string>>(new Map());
  const initialized = React.useRef(false);
  React.useEffect(() => {
    if (!sessionId) {
      setActive([]);
      return;
    }
    let stopped = false;
    let timer: number | undefined;
    const poll = async () => {
      if (stopped) return;
      if (document.visibilityState === "hidden") {
        timer = window.setTimeout(() => void poll(), 5_000);
        return;
      }
      try {
        const result = await api.tasks(sessionId);
        if (stopped) return;
        if (initialized.current) {
          for (const task of result.items) {
            const previous = previousStatuses.current.get(task.id);
            if (previous && ["queued", "running", "cancelling"].includes(previous)
                && task.status === "completed") {
              recordActivity("background_task_completed", {
                workspace: "app",
                outcome: "success",
                correlation_id: task.correlation_id,
              });
              if (window.vsbDesktop && "Notification" in window
                  && Notification.permission === "granted") {
                new Notification("Background task completed", {
                  body: "Open App Center to review the result.",
                });
              }
            }
          }
        }
        previousStatuses.current = new Map(
          result.items.map((task) => [task.id, task.status])
        );
        initialized.current = true;
        const next = result.items.filter((task) => ["queued", "running", "cancelling"].includes(task.status));
        setActive(next);
        timer = window.setTimeout(() => void poll(), next.length ? 1_000 : 5_000);
      } catch {
        timer = window.setTimeout(() => void poll(), 5_000);
      }
    };
    void poll();
    return () => {
      stopped = true;
      initialized.current = false;
      previousStatuses.current.clear();
      if (timer) window.clearTimeout(timer);
    };
  }, [sessionId]);
  if (!sessionId || active.length === 0) return null;
  const progress = Math.round(active.reduce((total, task) => total + task.progress, 0) / active.length);
  return (
    <button type="button" onClick={onClick} className="inline-flex h-8 items-center gap-1.5 rounded-md border px-2 text-xs hover:bg-accent" title="Open Background Tasks">
      {active.some((task) => task.progress < 100) ? <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" /> : <ListTodo className="h-3.5 w-3.5" />}
      <span>{active.length} · {progress}%</span>
    </button>
  );
}
