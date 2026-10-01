"use client";

import * as React from "react";
import CodeMirror from "@uiw/react-codemirror";
import { sql } from "@codemirror/lang-sql";
import { StateField } from "@codemirror/state";
import {
  Decoration,
  EditorView,
  type DecorationSet,
} from "@codemirror/view";
import type { ProfileOperation } from "@/lib/types";

function timingExtension(source: string, operations: ProfileOperation[]) {
  const maxDuration = Math.max(
    1,
    ...operations.map((operation) => operation.duration_ms)
  );
  const ranges = operations.flatMap((operation) => {
    const span = operation.span;
    if (!span || span.length <= 0 || span.start_offset >= source.length) return [];
    const from = Math.max(0, span.start_offset);
    const to = Math.min(source.length, from + span.length);
    if (to <= from) return [];
    const ratio = Math.max(0.05, Math.min(1, operation.duration_ms / maxDuration));
    const className = ratio > 0.66
      ? "sp-profiler-source-hot"
      : ratio > 0.25
        ? "sp-profiler-source-warm"
        : "sp-profiler-source-cool";
    return [
      Decoration.mark({
        class: className,
        attributes: {
          title: `${operation.duration_ms.toFixed(2)} ms · ${operation.execution_count} occurrence(s)`,
          "data-statement-id": operation.statement_id ?? "",
        },
      }).range(from, to),
    ];
  });
  const field = StateField.define<DecorationSet>({
    create: () => Decoration.set(ranges, true),
    update: (value) => value,
    provide: (value) => EditorView.decorations.from(value),
  });
  return field;
}

export default function ProfilerSourceView({
  source,
  operations,
  selected,
  onSelect,
}: {
  source: string;
  operations: ProfileOperation[];
  selected: ProfileOperation | null;
  onSelect: (operation: ProfileOperation) => void;
}) {
  const editorRef = React.useRef<EditorView | null>(null);
  const extension = React.useMemo(
    () => timingExtension(source, operations),
    [operations, source]
  );

  React.useEffect(() => {
    const span = selected?.span;
    const editor = editorRef.current;
    if (!editor || !span || span.start_offset > source.length) return;
    const from = Math.max(0, Math.min(source.length, span.start_offset));
    const to = Math.max(from, Math.min(source.length, from + span.length));
    editor.dispatch({
      selection: { anchor: from, head: to },
      effects: EditorView.scrollIntoView(from, { y: "center" }),
    });
  }, [selected, source.length]);

  return (
    <section aria-label="Profiled source" className="overflow-hidden rounded-lg border bg-card">
      <div className="flex flex-wrap items-center gap-3 border-b px-3 py-2">
        <div>
          <h3 className="text-sm font-semibold">Source heatmap</h3>
          <p className="text-[11px] text-muted-foreground">
            Timing color is relative within this run; structural-only nodes stay uncolored.
          </p>
        </div>
        <div className="ml-auto flex items-center gap-3 text-[10px] text-muted-foreground">
          <span><i className="mr-1 inline-block h-2 w-4 rounded bg-sky-500/20" />Cool</span>
          <span><i className="mr-1 inline-block h-2 w-4 rounded bg-amber-500/25" />Warm</span>
          <span><i className="mr-1 inline-block h-2 w-4 rounded bg-red-500/30" />Hot</span>
        </div>
      </div>
      {source ? (
        <CodeMirror
          value={source}
          height="410px"
          readOnly
          editable={false}
          extensions={[sql(), extension]}
          onCreateEditor={(view) => {
            editorRef.current = view;
          }}
          onUpdate={(update) => {
            if (!update.selectionSet) return;
            const offset = update.state.selection.main.head;
            const operation = operations
              .filter((item) => item.span)
              .sort((left, right) => (left.span?.length ?? 0) - (right.span?.length ?? 0))
              .find((item) => {
                const start = item.span?.start_offset ?? -1;
                return offset >= start && offset <= start + (item.span?.length ?? 0);
              });
            if (operation && operation.id !== selected?.id) onSelect(operation);
          }}
          basicSetup={{
            foldGutter: true,
            lineNumbers: true,
            highlightActiveLine: true,
            highlightSelectionMatches: false,
          }}
          className="text-xs"
        />
      ) : (
        <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
          Source is unavailable for this run.
        </div>
      )}
    </section>
  );
}
