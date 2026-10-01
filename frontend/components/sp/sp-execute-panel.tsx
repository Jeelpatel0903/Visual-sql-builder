"use client";

import * as React from "react";
import {
  BarChart3,
  CheckCircle2,
  Loader2,
  Play,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api } from "@/lib/api";
import { getSafetyMode } from "@/lib/feature-storage";
import type { SpExecuteResponse, SpParam } from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useFeatureStore } from "@/stores/feature-store";
import { useSpStore } from "@/stores/sp-store";
import { useUiStore } from "@/stores/ui-store";
import { setProfilerHandoff } from "@/lib/sp-profiler-handoff";
import SpParameterEditor, {
  initialParameterValues,
  serialiseParameterValues,
  type ParameterEditorItem,
  type ParameterEditorValue,
} from "@/components/sp/sp-parameter-editor";

interface Props {
  params: SpParam[];
  spName: string;
}

export default function SpExecutePanel({ params, spName }: Props) {
  const sessionId = useConnectionStore((s) => s.sessionId);
  const database = useConnectionStore((s) => s.database);
  const profilerEnabled = useFeatureStore((state) => state.isTabEnabled("sp-profiler"));
  const execLoading = useSpStore((s) => s.execLoading);
  const execResult = useSpStore((s) => s.execResult);
  const setExecLoading = useSpStore((s) => s.setExecLoading);
  const setExecResult = useSpStore((s) => s.setExecResult);
  const runSequence = React.useRef(0);
  const controllerRef = React.useRef<AbortController | null>(null);
  const [runError, setRunError] = React.useState<string | null>(null);
  const [stoppedWaiting, setStoppedWaiting] = React.useState(false);

  // Serialize every editor-relevant field; fresh equivalent arrays must not reset input.
  const paramSignature = JSON.stringify(params.map((p) => ({
    name: p.name, dataType: p.data_type, defaultValue: p.default, isOutput: p.is_output,
  })));
  const editorParameters = React.useMemo<ParameterEditorItem[]>(
    () => JSON.parse(paramSignature) as ParameterEditorItem[], [paramSignature]
  );
  const [values, setValues] = React.useState<Record<string, ParameterEditorValue>>(() =>
    initialParameterValues(editorParameters)
  );

  React.useEffect(() => {
    runSequence.current += 1;
    setValues(initialParameterValues(editorParameters));
    setExecLoading(false);
    setExecResult(null);
    setRunError(null);
    setStoppedWaiting(false);
    return () => {
      runSequence.current += 1;
      controllerRef.current?.abort();
      controllerRef.current = null;
      setExecLoading(false);
    };
  }, [editorParameters, sessionId, database, setExecLoading, setExecResult, spName]);

  function stopWaiting() {
    runSequence.current += 1;
    controllerRef.current?.abort();
    controllerRef.current = null;
    setExecLoading(false);
    setStoppedWaiting(true);
  }

  async function handleRun() {
    if (!sessionId || controllerRef.current || useSpStore.getState().execLoading) return;
    if (getSafetyMode() && !/^dbo\.sp[_\s]?get|^dbo\.usp[_\s]?get|\.sp[_\s]?get|\.usp[_\s]?get/i.test(spName)) {
      if (!window.confirm("Execution safety mode is on. This procedure name does not look read-only. Continue?")) return;
    }
    const sequence = ++runSequence.current;
    const controller = new AbortController();
    controllerRef.current = controller;
    const isCurrent = () => {
      const current = useSpStore.getState();
      const connection = useConnectionStore.getState();
      return sequence === runSequence.current && !controller.signal.aborted
        && current.selectedSp === spName && current.selectedKind === "procedure"
        && connection.sessionId === sessionId && connection.database === database;
    };
    setExecLoading(true);
    setExecResult(null);
    setRunError(null);
    setStoppedWaiting(false);
    try {
      const result = await api.executeSp({
        session_id: sessionId, name: spName,
        params: serialiseParameterValues(editorParameters, values),
      }, controller.signal);
      if (isCurrent()) setExecResult(result);
    } catch (error) {
      if (isCurrent()) setRunError(error instanceof Error ? error.message : "The stored procedure could not be executed.");
    } finally {
      if (isCurrent()) setExecLoading(false);
      if (controllerRef.current === controller) controllerRef.current = null;
    }
  }

  return (
    <div data-testid="sp-run-panel" className="flex h-full min-h-0 flex-col gap-3 p-3">
      <fieldset disabled={execLoading} className="min-w-0">
        <SpParameterEditor
          parameters={editorParameters}
          objectName={spName}
          values={values}
          onValuesChange={(next) => {
            setValues(next);
            setExecResult(null);
          }}
        />
      </fieldset>
      <div className="flex flex-wrap gap-2">
        <Button
          onClick={handleRun}
          disabled={!sessionId || execLoading}
          className="flex-1"
          size="sm"
        >
          {execLoading ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          ) : (
            <Play className="mr-2 h-4 w-4" />
          )}
          Run Procedure
        </Button>
        {profilerEnabled && (
          <Button
            variant="outline"
            size="sm"
            disabled={!sessionId || execLoading}
            onClick={() => {
              setProfilerHandoff({
                objectName: spName,
                parameters: serialiseParameterValues(editorParameters, values),
              });
              const url = new URL(window.location.href);
              url.searchParams.set("tab", "sp-profiler");
              url.searchParams.set("object", spName);
              window.history.replaceState({}, "", url);
              useUiStore.getState().setTab("sp-profiler");
            }}
          >
            <BarChart3 className="h-4 w-4" /> Profile safely
          </Button>
        )}
      </div>

      {execLoading && (
        <div role="status" aria-live="polite" className="space-y-2 text-sm">
          <p>Waiting for procedure results...</p>
          <Button variant="outline" size="sm" onClick={stopWaiting}>Stop waiting</Button>
          <p className="text-xs text-muted-foreground">Stopping the wait does not stop or roll back the database operation.</p>
        </div>
      )}
      {stoppedWaiting && <p role="status" className="text-xs text-muted-foreground">Stopped waiting. The database operation may still be running. Check its status before running it again.</p>}
      {runError && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-md border border-red-500/40 bg-red-900/20 p-3 text-sm text-red-300"
        >
          <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Execution failed</p>
            <p className="mt-1 break-words text-xs">{runError}</p>
          </div>
        </div>
      )}
      {execResult && <ExecuteResult result={execResult} />}
    </div>
  );
}

function ExecuteResult({ result }: { result: SpExecuteResponse }) {
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const virtualizer = useVirtualizer({
    count: result.rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 36,
    overscan: 8,
    initialRect: { width: 600, height: 288 },
  });
  const virtualRows = virtualizer.getVirtualItems();
  const top = virtualRows[0]?.start ?? 0;
  const bottom = virtualizer.getTotalSize() - (virtualRows.at(-1)?.end ?? 0);
  if (!result.success) {
    return (
      <div role="alert" className="flex items-start gap-2 rounded-md border border-red-500/40 bg-red-900/20 p-3 text-sm text-red-300">
        <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
        <div>
          <p className="font-semibold">Execution failed</p>
          <pre className="mt-1 whitespace-pre-wrap break-words text-xs">
            {result.message}
          </pre>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex items-center gap-2 text-sm text-green-700 dark:text-green-400">
        <CheckCircle2 className="h-4 w-4" />
        <span>{result.message}</span>
      </div>

      <p className="text-xs text-muted-foreground">First result set - {result.rows.length.toLocaleString()} displayed rows</p>
      {result.truncated && <p role="status" className="text-xs text-amber-700 dark:text-amber-400">Results truncated: showing the first 2,000 rows.</p>}
      {result.messages.map((message, index) => <pre key={index} className="whitespace-pre-wrap break-words text-xs">{message}</pre>)}
      {result.columns.length > 0 ? (
        <div ref={scrollRef} tabIndex={0} role="region" aria-label="Procedure results" className="max-h-72 overflow-auto rounded-md border">
          <table className="w-full caption-bottom text-sm">
            <TableHeader className="sticky top-0 z-10 bg-card">
              <TableRow>
                {result.columns.map((col, index) => (
                  <TableHead key={index} className="text-xs font-semibold">
                    {col}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {top > 0 && <TableRow aria-hidden="true"><TableCell colSpan={result.columns.length} style={{ height: top, padding: 0 }} /></TableRow>}
              {virtualRows.map((item) => (
                <TableRow key={item.key} data-index={item.index} ref={virtualizer.measureElement}>
                  {result.columns.map((_, ci) => {
                    const cell = result.rows[item.index][ci];
                    return <TableCell key={ci} className="max-w-96 break-words text-xs">
                      {cell == null ? <span className="text-muted-foreground">NULL</span> : String(cell)}
                    </TableCell>;
                  })}
                </TableRow>
              ))}
              {bottom > 0 && <TableRow aria-hidden="true"><TableCell colSpan={result.columns.length} style={{ height: bottom, padding: 0 }} /></TableRow>}
              {result.rows.length === 0 && <TableRow><TableCell colSpan={result.columns.length}>No rows returned.</TableCell></TableRow>}
            </TableBody>
          </table>
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          Procedure executed. No rows returned.
        </p>
      )}
    </div>
  );
}
