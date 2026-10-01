"use client";

import * as React from "react";
import { Minus, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { ProfileOperation } from "@/lib/types";

const ROW_HEIGHT = 25;
const VIEW_HEIGHT = 300;

function operationDepth(
  operation: ProfileOperation,
  byId: Map<string, ProfileOperation>
) {
  let depth = 0;
  let parent = operation.parent_id ? byId.get(operation.parent_id) : undefined;
  while (parent && depth < 10) {
    depth += 1;
    parent = parent.parent_id ? byId.get(parent.parent_id) : undefined;
  }
  return depth;
}

export default function ProfilerTimeline({
  operations,
  selectedId,
  onSelect,
}: {
  operations: ProfileOperation[];
  selectedId: string | null;
  onSelect: (operation: ProfileOperation) => void;
}) {
  const canvasRef = React.useRef<HTMLCanvasElement | null>(null);
  const viewportRef = React.useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = React.useState(900);
  const [scrollTop, setScrollTop] = React.useState(0);
  const [zoom, setZoom] = React.useState(1);
  const [pan, setPan] = React.useState(0);
  const [tablePage, setTablePage] = React.useState(0);
  const tablePageSize = 500;
  const total = Math.max(
    1,
    ...operations.map((operation) =>
      operation.start_offset_ms + operation.duration_ms
    )
  );
  const byId = React.useMemo(
    () => new Map(operations.map((operation) => [operation.id, operation])),
    [operations]
  );

  React.useEffect(() => {
    const element = viewportRef.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      setWidth(Math.max(500, Math.floor(entry.contentRect.width)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.floor(width * ratio);
    canvas.height = Math.floor(VIEW_HEIGHT * ratio);
    const context = canvas.getContext("2d");
    if (!context) return;
    context.scale(ratio, ratio);
    context.clearRect(0, 0, width, VIEW_HEIGHT);
    context.font = "11px ui-monospace, SFMono-Regular, Menlo, monospace";
    context.textBaseline = "middle";
    const labelWidth = Math.min(250, Math.max(150, width * 0.26));
    const timelineWidth = Math.max(1, width - labelWidth - 16);
    const visibleDuration = total / zoom;
    const maxPan = Math.max(0, total - visibleDuration);
    const startTime = Math.min(maxPan, Math.max(0, pan));
    const first = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT));
    const last = Math.min(
      operations.length,
      Math.ceil((scrollTop + VIEW_HEIGHT) / ROW_HEIGHT) + 1
    );

    context.fillStyle = "rgba(127,127,127,.08)";
    context.fillRect(0, 0, labelWidth, VIEW_HEIGHT);
    context.strokeStyle = "rgba(127,127,127,.2)";
    context.beginPath();
    context.moveTo(labelWidth, 0);
    context.lineTo(labelWidth, VIEW_HEIGHT);
    context.stroke();

    for (let tick = 0; tick <= 4; tick += 1) {
      const x = labelWidth + timelineWidth * tick / 4;
      context.strokeStyle = "rgba(127,127,127,.14)";
      context.beginPath();
      context.moveTo(x, 0);
      context.lineTo(x, VIEW_HEIGHT);
      context.stroke();
      context.fillStyle = "rgba(127,127,127,.75)";
      context.fillText(
        `${(startTime + visibleDuration * tick / 4).toFixed(1)} ms`,
        x + 3,
        9
      );
    }

    operations.slice(first, last).forEach((operation, visibleIndex) => {
      const index = first + visibleIndex;
      const y = index * ROW_HEIGHT - scrollTop;
      const depth = operationDepth(operation, byId);
      if (operation.id === selectedId) {
        context.fillStyle = "rgba(59,130,246,.16)";
        context.fillRect(0, y, width, ROW_HEIGHT - 1);
      }
      context.fillStyle = "rgba(210,215,225,.94)";
      const label = `${"  ".repeat(depth)}${operation.label}`;
      context.fillText(
        label.length > 34 ? `${label.slice(0, 33)}…` : label,
        8,
        y + ROW_HEIGHT / 2
      );

      const start = operation.start_offset_ms;
      const end = start + Math.max(operation.duration_ms, 0.1);
      if (end < startTime || start > startTime + visibleDuration) return;
      const x = labelWidth
        + ((Math.max(start, startTime) - startTime) / visibleDuration) * timelineWidth;
      const barWidth = Math.max(
        2,
        ((Math.min(end, startTime + visibleDuration) - Math.max(start, startTime))
          / visibleDuration) * timelineWidth
      );
      context.fillStyle = operation.status === "not_observed"
        ? "rgba(148,163,184,.45)"
        : operation.warning
          ? "rgba(245,158,11,.86)"
          : operation.error
            ? "rgba(239,68,68,.86)"
            : "rgba(14,165,233,.82)";
      context.fillRect(x, y + 5, barWidth, ROW_HEIGHT - 10);
      if (barWidth > 46) {
        context.fillStyle = "rgba(255,255,255,.95)";
        context.fillText(`${operation.duration_ms.toFixed(2)} ms`, x + 4, y + ROW_HEIGHT / 2);
      }
    });
  }, [byId, operations, pan, scrollTop, selectedId, total, width, zoom]);

  function selectIndex(index: number) {
    const operation = operations[index];
    if (!operation) return;
    onSelect(operation);
    const viewport = viewportRef.current;
    if (!viewport) return;
    if (index * ROW_HEIGHT < viewport.scrollTop) {
      viewport.scrollTop = index * ROW_HEIGHT;
    } else if ((index + 1) * ROW_HEIGHT > viewport.scrollTop + VIEW_HEIGHT) {
      viewport.scrollTop = (index + 1) * ROW_HEIGHT - VIEW_HEIGHT;
    }
  }

  const selectedIndex = operations.findIndex((item) => item.id === selectedId);
  const visibleDuration = total / zoom;
  const maxPan = Math.max(0, total - visibleDuration);
  const tablePageCount = Math.max(1, Math.ceil(operations.length / tablePageSize));
  const accessibleOperations = operations.slice(
    tablePage * tablePageSize,
    (tablePage + 1) * tablePageSize
  );

  React.useEffect(() => {
    setTablePage((value) => Math.min(value, tablePageCount - 1));
  }, [tablePageCount]);

  return (
    <section aria-label="Execution timeline" className="rounded-lg border bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
        <div>
          <h3 className="text-sm font-semibold">Execution waterfall</h3>
          <p className="text-[11px] text-muted-foreground">
            Exclusive elapsed contribution; nested and parallel durations are not summed.
          </p>
        </div>
        <div className="ml-auto flex items-center gap-1">
          <Button
            size="icon"
            variant="ghost"
            className="h-7 w-7"
            aria-label="Zoom out timeline"
            onClick={() => setZoom((value) => Math.max(1, value / 1.5))}
          >
            <Minus className="h-3.5 w-3.5" />
          </Button>
          <span className="w-12 text-center text-[11px]">{zoom.toFixed(1)}×</span>
          <Button
            size="icon"
            variant="ghost"
            className="h-7 w-7"
            aria-label="Zoom in timeline"
            onClick={() => setZoom((value) => Math.min(24, value * 1.5))}
          >
            <Plus className="h-3.5 w-3.5" />
          </Button>
        </div>
        {maxPan > 0 && (
          <label className="flex basis-full items-center gap-2 text-[10px] text-muted-foreground">
            Pan
            <input
              aria-label="Pan timeline"
              className="h-1 flex-1 accent-primary"
              type="range"
              min={0}
              max={maxPan}
              step={Math.max(0.01, maxPan / 500)}
              value={Math.min(pan, maxPan)}
              onChange={(event) => setPan(Number(event.target.value))}
            />
          </label>
        )}
      </div>
      {operations.length === 0 ? (
        <div className="flex h-52 items-center justify-center text-sm text-muted-foreground">
          Runtime operations will appear when capture data is available.
        </div>
      ) : (
        <>
          <div
            ref={viewportRef}
            role="application"
            aria-label="Virtualized profiler timeline. Use arrow keys to move between operations."
            tabIndex={0}
            className="relative overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-primary"
            style={{ height: VIEW_HEIGHT }}
            onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                selectIndex(Math.min(operations.length - 1, Math.max(0, selectedIndex + 1)));
              } else if (event.key === "ArrowUp") {
                event.preventDefault();
                selectIndex(Math.max(0, selectedIndex < 0 ? 0 : selectedIndex - 1));
              } else if (event.key === "Home") {
                event.preventDefault();
                selectIndex(0);
              } else if (event.key === "End") {
                event.preventDefault();
                selectIndex(operations.length - 1);
              }
            }}
            onClick={(event) => {
              const rect = event.currentTarget.getBoundingClientRect();
              selectIndex(Math.floor((event.clientY - rect.top + scrollTop) / ROW_HEIGHT));
            }}
          >
            <div style={{ height: Math.max(VIEW_HEIGHT, operations.length * ROW_HEIGHT) }} />
            <canvas
              ref={canvasRef}
              className="pointer-events-none absolute left-0"
              style={{ top: scrollTop, width, height: VIEW_HEIGHT }}
            />
          </div>
          <details className="border-t">
            <summary className="cursor-pointer px-3 py-2 text-xs font-medium">
              Accessible table equivalent
            </summary>
            <div className="flex items-center justify-end gap-2 border-t px-3 py-2 text-[11px] text-muted-foreground">
              <span>Page {tablePage + 1} of {tablePageCount}</span>
              <Button
                size="sm"
                variant="outline"
                disabled={tablePage === 0}
                onClick={() => setTablePage((value) => Math.max(0, value - 1))}
              >
                Previous
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={tablePage + 1 >= tablePageCount}
                onClick={() => setTablePage((value) => Math.min(tablePageCount - 1, value + 1))}
              >
                Next
              </Button>
            </div>
            <div className="max-h-72 overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-card">
                  <tr>
                    <th className="px-3 py-2">Sequence</th>
                    <th className="px-3 py-2">Statement</th>
                    <th className="px-3 py-2">Start</th>
                    <th className="px-3 py-2">Duration</th>
                    <th className="px-3 py-2">Provenance</th>
                  </tr>
                </thead>
                <tbody>
                  {accessibleOperations.map((operation) => (
                    <tr
                      key={operation.id}
                      className="cursor-pointer border-t hover:bg-accent/40"
                      onClick={() => onSelect(operation)}
                    >
                      <td className="px-3 py-2">{operation.sequence}</td>
                      <td className="max-w-96 truncate px-3 py-2">{operation.label}</td>
                      <td className="px-3 py-2">{operation.start_offset_ms.toFixed(2)} ms</td>
                      <td className="px-3 py-2">{operation.duration_ms.toFixed(2)} ms</td>
                      <td className="px-3 py-2">
                        {operation.metrics.elapsed_time?.provenance ?? "measured"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  );
}
