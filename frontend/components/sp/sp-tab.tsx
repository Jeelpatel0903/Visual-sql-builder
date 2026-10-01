"use client";

import * as React from "react";
import { ReactFlowProvider } from "reactflow";
import type { ImperativePanelHandle } from "react-resizable-panels";
import CodeMirror from "@uiw/react-codemirror";
import { sql as sqlLang } from "@codemirror/lang-sql";
import {
  BarChart3,
  Code2,
  Eye,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Play,
  RefreshCw,
  ListOrdered,
  Workflow,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import SpSidebar from "@/components/sp/sp-sidebar";
import SpDiagram from "@/components/sp/sp-diagram";
import SpErrorBoundary from "@/components/sp/sp-error-boundary";
import SpExecutePanel from "@/components/sp/sp-execute-panel";
import {
  ResizablePanelGroup,
  ResizablePanel,
  ResizableHandle,
} from "@/components/ui/resizable";
import { api } from "@/lib/api";
import type { SpFlowResponse, SpParam } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useConnectionStore } from "@/stores/connection-store";
import { useFeatureStore } from "@/stores/feature-store";
import { useSpStore } from "@/stores/sp-store";
import { useUiStore } from "@/stores/ui-store";
import { recordActivity } from "@/lib/observability";

const EMPTY_PARAMS: SpParam[] = [];

type RightTab = "source" | "run" | "timeline";

function isAbortError(error: unknown) {
  return error instanceof DOMException && error.name === "AbortError";
}

function normaliseFlow(flow: SpFlowResponse, fallbackName: string): SpFlowResponse {
  const seenNodes = new Set<string>();
  const nodes = (Array.isArray(flow.nodes) ? flow.nodes : []).filter((node) => {
    if (!node.id || seenNodes.has(node.id)) return false;
    seenNodes.add(node.id);
    return true;
  }).map((node) => ({
    ...node,
    label: typeof node.label === "string" ? node.label : "",
    detail: typeof node.detail === "string" ? node.detail : "",
    tables: Array.isArray(node.tables)
      ? node.tables.filter((table): table is string => typeof table === "string")
      : [],
  }));
  const nodeIds = new Set(nodes.map((node) => node.id));
  const seenEdges = new Set<string>();
  const edges = (Array.isArray(flow.edges) ? flow.edges : []).filter((edge) => {
    if (
      !edge.id ||
      seenEdges.has(edge.id) ||
      !nodeIds.has(edge.source) ||
      !nodeIds.has(edge.target)
    ) {
      return false;
    }
    seenEdges.add(edge.id);
    return true;
  });
  return {
    name: typeof flow.name === "string" && flow.name.trim()
      ? flow.name
      : fallbackName,
    params: Array.isArray(flow.params) ? flow.params : [],
    nodes,
    edges,
  };
}

function SpTabContent() {
  const sessionId = useConnectionStore((s) => s.sessionId);
  const database = useConnectionStore((s) => s.database);
  const profilerEnabled = useFeatureStore((state) => state.isTabEnabled("sp-profiler"));
  const theme = useUiStore((s) => s.theme);
  const selectedSp = useSpStore((s) => s.selectedSp);
  const selectedKind = useSpStore((s) => s.selectedKind);
  const source = useSpStore((s) => s.source);
  const editedSource = useSpStore((s) => s.editedSource);
  const flow = useSpStore((s) => s.flow);
  const loading = useSpStore((s) => s.loading);
  const error = useSpStore((s) => s.error);
  const setSource = useSpStore((s) => s.setSource);
  const setEditedSource = useSpStore((s) => s.setEditedSource);
  const setFlow = useSpStore((s) => s.setFlow);
  const setLoading = useSpStore((s) => s.setLoading);
  const setError = useSpStore((s) => s.setError);

  const sidebarRef = React.useRef<ImperativePanelHandle>(null);
  const sourceRef = React.useRef<ImperativePanelHandle>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState(false);
  const [sourceCollapsed, setSourceCollapsed] = React.useState(false);
  const [rightTab, setRightTab] = React.useState<RightTab>("source");
  const [reparseLoading, setReparseLoading] = React.useState(false);
  const [loadAttempt, retryLoad] = React.useReducer((n: number) => n + 1, 0);
  const [loadedScope, setLoadedScope] = React.useState<string | null>(null);
  const scope = JSON.stringify([sessionId, database, selectedKind, selectedSp]);
  const ready = loadedScope === scope && !!flow && !loading && !error;
  const loadSequence = React.useRef(0);
  const reparseSequence = React.useRef(0);
  const reparseController = React.useRef<AbortController | null>(null);

  React.useEffect(() => {
    if (!selectedSp || !sessionId) return;
    const sequence = ++loadSequence.current;
    const controller = new AbortController();
    const requestedSp = selectedSp;
    const requestedKind = selectedKind;
    const isCurrent = () => {
      const current = useSpStore.getState();
      return (
        sequence === loadSequence.current &&
        !controller.signal.aborted &&
        current.selectedSp === requestedSp &&
        current.selectedKind === requestedKind &&
        useConnectionStore.getState().sessionId === sessionId &&
        useConnectionStore.getState().database === database
      );
    };

    (async () => {
      const started = performance.now();
      setLoadedScope(null);
      setLoading(true);
      setError(null);
      setFlow(null);
      setSource(null);
      setEditedSource(null);
      try {
        const src =
          requestedKind === "view"
            ? await api.getViewSource(sessionId, requestedSp, controller.signal)
            : await api.getSpSource(sessionId, requestedSp, controller.signal);
        if (!isCurrent()) return;

        setSource(src.definition);
        const parsed =
          requestedKind === "view"
            ? await api.parseView(
                { name: requestedSp, source: src.definition },
                controller.signal
              )
            : await api.parseSp(
                { name: requestedSp, source: src.definition },
                controller.signal
              );
        if (!isCurrent()) return;
        setFlow(normaliseFlow(parsed, requestedSp));
        setLoadedScope(scope);
        recordActivity("sp_diagram_completed", {
          workspace: "sp_diagram",
          outcome: "success",
          object_name: requestedSp,
          workflow_key: `${requestedKind}:${requestedSp}`.slice(0, 128),
          duration_ms: performance.now() - started,
        });
      } catch (e) {
        if (!isAbortError(e) && isCurrent()) {
          setError(
            e instanceof Error
              ? e.message
              : requestedKind === "view"
                ? "Failed to load view."
                : "Failed to load procedure."
          );
        }
      } finally {
        if (isCurrent()) setLoading(false);
      }
    })();

    return () => {
      controller.abort();
    };
  }, [
    selectedSp,
    selectedKind,
    sessionId,
    database,
    scope,
    loadAttempt,
    setError,
    setFlow,
    setLoading,
    setSource,
    setEditedSource,
  ]);

  React.useEffect(() => {
    reparseSequence.current += 1;
    reparseController.current?.abort();
    reparseController.current = null;
    setReparseLoading(false);
    return () => {
      reparseSequence.current += 1;
      reparseController.current?.abort();
    };
  }, [selectedSp, selectedKind, sessionId, database]);

  React.useEffect(() => {
    if (selectedKind === "view" && rightTab === "run") {
      setRightTab("source");
    }
  }, [selectedKind, rightTab]);

  async function handleReparse() {
    const code = editedSource ?? source;
    if (!code || !selectedSp) return;
    reparseController.current?.abort();
    const controller = new AbortController();
    reparseController.current = controller;
    const sequence = ++reparseSequence.current;
    const requestedSp = selectedSp;
    const requestedKind = selectedKind;
    const isCurrent = () => {
      const current = useSpStore.getState();
      return (
        sequence === reparseSequence.current &&
        !controller.signal.aborted &&
        current.selectedSp === requestedSp &&
        current.selectedKind === requestedKind &&
        useConnectionStore.getState().sessionId === sessionId &&
        useConnectionStore.getState().database === database
      );
    };
    setReparseLoading(true);
    setError(null);
    try {
      const parsed =
        requestedKind === "view"
          ? await api.parseView(
              { name: requestedSp, source: code },
              controller.signal
            )
          : await api.parseSp(
              { name: requestedSp, source: code },
              controller.signal
            );
      if (isCurrent()) setFlow(normaliseFlow(parsed, requestedSp));
    } catch (e) {
      if (!isAbortError(e) && isCurrent()) {
        setError(e instanceof Error ? e.message : "Parse error.");
      }
    } finally {
      if (sequence === reparseSequence.current) {
        setReparseLoading(false);
        reparseController.current = null;
      }
    }
  }

  const toggleRightPanel = React.useCallback(() => {
    const panel = sourceRef.current;
    if (!panel) return;
    if (panel.isCollapsed()) panel.expand();
    else panel.collapse();
  }, []);

  const toggleSidebar = React.useCallback(() => {
    const panel = sidebarRef.current;
    if (!panel) return;
    if (panel.isCollapsed()) panel.expand();
    else panel.collapse();
  }, []);

  const displayedSource = editedSource ?? source ?? "";
  const isEdited = editedSource !== null && editedSource !== source;
  const params = ready ? flow!.params : EMPTY_PARAMS;
  const selectedLabel = selectedKind === "view" ? "View Diagram" : "SP Diagram";
  const HeaderIcon = selectedKind === "view" ? Eye : Workflow;

  return (
    <div className="h-full min-h-0">
      <ResizablePanelGroup direction="horizontal" autoSaveId="vsb-sp-h-v2">
        <ResizablePanel
          ref={sidebarRef}
          defaultSize={20}
          minSize={12}
          collapsible
          collapsedSize={0}
          onCollapse={() => setSidebarCollapsed(true)}
          onExpand={() => setSidebarCollapsed(false)}
        >
          <SpSidebar />
        </ResizablePanel>
        <ResizableHandle withHandle />

        <ResizablePanel defaultSize={54} minSize={25}>
          <div className="relative flex h-full min-w-0 flex-col">
            <div className="flex h-10 shrink-0 items-center gap-2 border-b px-3">
              <HeaderIcon
                className={cn(
                  "h-4 w-4",
                  selectedKind === "view" ? "text-sky-400" : "text-violet-400"
                )}
              />
              <span className="truncate text-sm font-medium">
                {selectedSp ?? selectedLabel}
              </span>
              {selectedSp && (
                <Badge variant="outline" className="text-[10px]">
                  {selectedKind === "view" ? "VIEW" : "SP"}
                </Badge>
              )}
              {flow && (
                <Badge variant="outline" className="text-[10px]">
                  {flow.nodes.length} steps
                </Badge>
              )}
              <div className="ml-auto flex items-center gap-1">
                {profilerEnabled && selectedSp && selectedKind === "procedure" && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 gap-1.5 px-2 text-xs"
                    onClick={() => {
                      const url = new URL(window.location.href);
                      url.searchParams.set("tab", "sp-profiler");
                      url.searchParams.set("object", selectedSp);
                      window.history.replaceState({}, "", url);
                      useUiStore.getState().setTab("sp-profiler");
                    }}
                    title="Open this procedure in Stored Procedure Profiler"
                  >
                    <BarChart3 className="h-3.5 w-3.5" /> Profile
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 gap-1.5 px-2 text-xs"
                  onClick={toggleSidebar}
                  title={sidebarCollapsed ? "Show SP/view list" : "Hide SP/view list"}
                >
                  {sidebarCollapsed ? (
                    <PanelLeftOpen className="h-4 w-4" />
                  ) : (
                    <PanelLeftClose className="h-4 w-4" />
                  )}
                  List
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  className="h-7 w-7"
                  onClick={toggleRightPanel}
                  title={sourceCollapsed ? "Show panel" : "Hide panel"}
                >
                  {sourceCollapsed ? (
                    <PanelRightOpen className="h-4 w-4" />
                  ) : (
                    <PanelRightClose className="h-4 w-4" />
                  )}
                </Button>
              </div>
            </div>

            <div className="min-h-0 flex-1">
              {!sessionId && <CenterMsg>Connect to a database first.</CenterMsg>}
              {sessionId && !selectedSp && (
                <CenterMsg>Select a stored procedure or view from the sidebar.</CenterMsg>
              )}
              {sessionId && selectedSp && loading && (
                <CenterMsg>
                  <Loader2 className="mr-2 inline h-4 w-4 animate-spin" />
                  Loading {selectedSp}...
                </CenterMsg>
              )}
              {sessionId && selectedSp && !loading && error && (
                <CenterMsg className="text-red-400">{error}<br /><Button className="mt-2" variant="outline" size="sm" onClick={retryLoad}>Retry loading</Button></CenterMsg>
              )}
              {sessionId && selectedSp && ready && flow && (
                <ReactFlowProvider>
                  <SpDiagram
                    flow={flow}
                    sessionId={sessionId}
                    objectName={selectedSp}
                    objectKind={selectedKind}
                  />
                </ReactFlowProvider>
              )}
            </div>
          </div>
        </ResizablePanel>
        <ResizableHandle withHandle />

        <ResizablePanel
          ref={sourceRef}
          defaultSize={28}
          minSize={18}
          collapsible
          collapsedSize={0}
          onCollapse={() => setSourceCollapsed(true)}
          onExpand={() => setSourceCollapsed(false)}
        >
          <div className="flex h-full min-h-0 flex-col bg-card/30">
            <div className="flex h-10 shrink-0 items-center gap-1 border-b px-2">
              <TabButton
                active={rightTab === "source"}
                onClick={() => setRightTab("source")}
                icon={<Code2 className="h-3.5 w-3.5" />}
                label="Source"
              />
              <TabButton
                active={rightTab === "run"}
                onClick={() => setRightTab("run")}
                icon={<Play className="h-3.5 w-3.5" />}
                label={`Run${params.length ? ` (${params.length} params)` : ""}`}
                disabled={selectedKind === "view"}
              />
              <TabButton
                active={rightTab === "timeline"}
                onClick={() => setRightTab("timeline")}
                icon={<ListOrdered className="h-3.5 w-3.5" />}
                label="Timeline"
              />
              {rightTab === "source" && source && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="ml-auto h-7 gap-1.5 text-xs"
                  onClick={handleReparse}
                  disabled={reparseLoading || !ready}
                  title="Re-parse modified source and refresh diagram"
                >
                  {reparseLoading ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5" />
                  )}
                  Re-parse
                </Button>
              )}
            </div>

            {rightTab === "source" && (
              <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                {isEdited && (
                  <div className="flex shrink-0 items-center gap-2 border-b bg-amber-900/20 px-3 py-1">
                    <span className="text-[11px] text-amber-300">
                      Modified - click Re-parse to update diagram
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="ml-auto h-6 px-2 text-[11px] text-amber-300"
                      onClick={() => setEditedSource(null)}
                    >
                      Reset
                    </Button>
                  </div>
                )}
                <div className="min-h-0 flex-1 overflow-auto">
                  <CodeMirror
                    value={displayedSource}
                    extensions={[sqlLang()]}
                    editable
                    theme={theme}
                    onChange={(val) => setEditedSource(val === source ? null : val)}
                    basicSetup={{
                      lineNumbers: true,
                      foldGutter: true,
                      highlightActiveLine: true,
                    }}
                    className="text-xs"
                  />
                </div>
              </div>
            )}

            {rightTab === "run" && (
              <ScrollArea className="min-h-0 flex-1">
                {selectedKind === "view" ? (
                  <p className="p-4 text-sm text-muted-foreground">
                    Views can be analyzed as diagrams, but they cannot be run as stored procedures.
                  </p>
                ) : !selectedSp ? (
                  <p className="p-4 text-sm text-muted-foreground">
                    Select a stored procedure first.
                  </p>
                ) : !sessionId ? (
                  <p className="p-4 text-sm text-muted-foreground">Connect to a database first.</p>
                ) : error ? (
                  <div role="alert" className="space-y-2 p-4 text-sm">
                    <p className="break-words text-red-400">{error}</p>
                    <Button variant="outline" size="sm" onClick={retryLoad}>Retry loading procedure</Button>
                  </div>
                ) : !ready ? (
                  <div role="status" aria-live="polite" className="flex items-center gap-2 p-4 text-sm text-muted-foreground">
                    <Loader2 aria-hidden="true" className="h-4 w-4 shrink-0 animate-spin" />
                    Loading procedure parameters...
                  </div>
                ) : (
                  <SpExecutePanel key={scope} params={params} spName={selectedSp} />
                )}
              </ScrollArea>
            )}

            {rightTab === "timeline" && (
              <ScrollArea className="min-h-0 flex-1">
                {!flow ? (
                  <p className="p-4 text-sm text-muted-foreground">
                    Select and parse a stored procedure or view first.
                  </p>
                ) : (
                  <div className="space-y-2 p-3">
                    {flow.nodes.map((node, index) => (
                      <div key={node.id} className="rounded-md border border-border bg-background/70 p-2">
                        <div className="flex items-center gap-2">
                          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary/15 text-[11px] font-semibold text-primary">
                            {index + 1}
                          </span>
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-semibold">{node.label}</p>
                            <p className="text-[10px] uppercase text-muted-foreground">{node.type}</p>
                          </div>
                        </div>
                        {node.tables.length > 0 && (
                          <p className="mt-2 text-[11px] text-muted-foreground">
                            Tables: {node.tables.join(", ")}
                          </p>
                        )}
                        {node.detail && (
                          <pre className="mt-2 max-h-28 overflow-auto whitespace-pre-wrap rounded bg-black/30 p-2 font-mono text-[10px] text-muted-foreground">
                            {node.detail}
                          </pre>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </ScrollArea>
            )}
          </div>
        </ResizablePanel>
      </ResizablePanelGroup>
    </div>
  );
}

export default function SpTab() {
  return (
    <SpErrorBoundary>
      <SpTabContent />
    </SpErrorBoundary>
  );
}

function CenterMsg({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex h-full items-center justify-center px-6 text-center text-sm text-muted-foreground",
        className
      )}
    >
      <span>{children}</span>
    </div>
  );
}

function TabButton({
  active,
  onClick,
  icon,
  label,
  disabled,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-colors",
        disabled && "cursor-not-allowed opacity-40",
        active
          ? "bg-accent text-accent-foreground"
          : "text-muted-foreground hover:bg-accent/50 hover:text-foreground"
      )}
    >
      {icon}
      {label}
    </button>
  );
}
