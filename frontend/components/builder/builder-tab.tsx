"use client";

import * as React from "react";
import type { ImperativePanelHandle } from "react-resizable-panels";
import { DatabaseZap, Network, PanelBottom, PanelLeft, PanelRight } from "lucide-react";
import SchemaSidebar from "@/components/schema/schema-sidebar";
import QueryCanvas from "@/components/builder/query-canvas";
import QueryOptionsPanel from "@/components/builder/query-options-panel";
import SqlResultsPanel from "@/components/builder/sql-results-panel";
import SavedQueryActions from "@/components/builder/saved-query-actions";
import BuilderErrorBoundary from "@/components/builder/builder-error-boundary";
import DataChangesDialog from "@/components/builder/data-changes-dialog";
import {
  DailyWorkspaceChrome,
  DailyWorkspaceProvider,
} from "@/components/builder/daily-workspace";
import { ResizablePanelGroup, ResizablePanel, ResizableHandle } from "@/components/ui/resizable";
import { Button } from "@/components/ui/button";
import { useUiStore } from "@/stores/ui-store";
import { useConnectionStore } from "@/stores/connection-store";
import { cn } from "@/lib/utils";

function useToggle(ref: React.RefObject<ImperativePanelHandle | null>) {
  const [collapsed, setCollapsed] = React.useState(false);
  const toggle = React.useCallback(() => {
    const panel = ref.current;
    if (!panel) return;
    if (panel.isCollapsed()) panel.expand();
    else panel.collapse();
  }, [ref]);
  return { collapsed, setCollapsed, toggle };
}

function useDesktopWorkspace() {
  const [desktop, setDesktop] = React.useState(false);
  React.useEffect(() => {
    const query = window.matchMedia("(min-width: 1024px)");
    const update = () => setDesktop(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return desktop;
}

export default function BuilderTab({ safeMode = false }: { safeMode?: boolean }) {
  const setTab = useUiStore((state) => state.setTab);
  const sessionId = useConnectionStore((state) => state.sessionId);
  const desktop = useDesktopWorkspace();
  const [mobileView, setMobileView] = React.useState<"schema" | "canvas" | "options" | "sql">("canvas");
  const [dataChangesOpen, setDataChangesOpen] = React.useState(false);
  const sidebarRef = React.useRef<ImperativePanelHandle>(null);
  const optionsRef = React.useRef<ImperativePanelHandle>(null);
  const rightRef = React.useRef<ImperativePanelHandle>(null);
  const sidebar = useToggle(sidebarRef);
  const options = useToggle(optionsRef);
  const right = useToggle(rightRef);

  if (safeMode) {
    return (
      <BuilderErrorBoundary>
        <div className="flex h-full min-h-0 flex-col">
          <div className="shrink-0 border-b border-amber-500/30 bg-amber-500/10 px-4 py-2 text-xs text-amber-100">
            Safe Mode: SQL-only workspace with a 100-row limit. Visual graphs, data changes, layouts, and background prefetch are paused.
          </div>
          <div className="min-h-0 flex-1"><SqlResultsPanel /></div>
        </div>
      </BuilderErrorBoundary>
    );
  }

  return (
    <DailyWorkspaceProvider>
      <BuilderErrorBoundary>
        <div className="flex h-full min-h-0 flex-col">
        <DailyWorkspaceChrome />
        <div className="flex shrink-0 flex-wrap items-center gap-1 border-b border-border bg-card/40 px-2 py-1">
          {desktop ? (
            <>
              <Button variant="ghost" size="sm" onClick={sidebar.toggle} className={cn("h-6 gap-1 px-2 text-[11px]", sidebar.collapsed && "text-muted-foreground")} title="Toggle schema sidebar"><PanelLeft className="h-3.5 w-3.5" /> Schema</Button>
              <Button variant="ghost" size="sm" onClick={options.toggle} className={cn("h-6 gap-1 px-2 text-[11px]", options.collapsed && "text-muted-foreground")} title="Toggle query options panel"><PanelBottom className="h-3.5 w-3.5" /> Options</Button>
              <Button variant="ghost" size="sm" onClick={right.toggle} className={cn("h-6 gap-1 px-2 text-[11px]", right.collapsed && "text-muted-foreground")} title="Toggle SQL and results panel"><PanelRight className="h-3.5 w-3.5" /> SQL & Results</Button>
            </>
          ) : (
            <div className="flex min-w-0 flex-1 overflow-x-auto" role="navigation" aria-label="Query Builder workspace views">
              {([
                ["schema", "Schema", PanelLeft],
                ["canvas", "Canvas", Network],
                ["options", "Options", PanelBottom],
                ["sql", "SQL/Results", PanelRight],
              ] as const).map(([value, label, Icon]) => (
                <Button key={value} variant={mobileView === value ? "secondary" : "ghost"} size="sm" onClick={() => setMobileView(value)} aria-current={mobileView === value ? "page" : undefined} className="h-7 shrink-0 gap-1 px-2 text-[11px]"><Icon className="h-3.5 w-3.5" /> {label}</Button>
              ))}
            </div>
          )}
          <div className="mx-1 h-4 w-px bg-border" />
          <SavedQueryActions />
          <Button
            variant="outline"
            size="sm"
            disabled={!sessionId}
            onClick={() => setDataChangesOpen(true)}
            className="h-7 gap-1 px-2 text-[11px]"
            title={sessionId ? "Update or delete table records safely" : "Connect to a database first"}
          >
            <DatabaseZap className="h-3.5 w-3.5" /> Data changes
          </Button>
          <span className="ml-auto hidden text-[10px] text-muted-foreground xl:inline">Drag the dividers to resize panels</span>
        </div>

        <div className="min-h-0 flex-1">
          {!desktop ? (
            <div className="h-full min-h-0 w-full">
              {mobileView === "schema" && <SchemaSidebar onSelectProcedure={() => setTab("sp")} />}
              {mobileView === "canvas" && <QueryCanvas />}
              {mobileView === "options" && <div className="h-full overflow-auto bg-card/50" tabIndex={0} aria-label="Query options"><QueryOptionsPanel /></div>}
              {mobileView === "sql" && <SqlResultsPanel />}
            </div>
          ) : (
            <ResizablePanelGroup direction="horizontal" autoSaveId="vsb-builder-h">
              <ResizablePanel ref={sidebarRef} defaultSize={18} minSize={12} collapsible collapsedSize={0} onCollapse={() => sidebar.setCollapsed(true)} onExpand={() => sidebar.setCollapsed(false)}>
                <SchemaSidebar onSelectProcedure={() => setTab("sp")} />
              </ResizablePanel>
              <ResizableHandle withHandle />
              <ResizablePanel defaultSize={54} minSize={25}>
                <ResizablePanelGroup direction="vertical" autoSaveId="vsb-builder-center">
                  <ResizablePanel defaultSize={62} minSize={20}><QueryCanvas /></ResizablePanel>
                  <ResizableHandle withHandle />
                  <ResizablePanel ref={optionsRef} defaultSize={38} minSize={12} collapsible collapsedSize={0} onCollapse={() => options.setCollapsed(true)} onExpand={() => options.setCollapsed(false)}>
                    <div className="h-full overflow-auto bg-card/50" tabIndex={0} aria-label="Query options"><QueryOptionsPanel /></div>
                  </ResizablePanel>
                </ResizablePanelGroup>
              </ResizablePanel>
              <ResizableHandle withHandle />
              <ResizablePanel ref={rightRef} defaultSize={28} minSize={15} collapsible collapsedSize={0} onCollapse={() => right.setCollapsed(true)} onExpand={() => right.setCollapsed(false)}>
                <SqlResultsPanel />
              </ResizablePanel>
            </ResizablePanelGroup>
          )}
        </div>
        <DataChangesDialog open={dataChangesOpen} onOpenChange={setDataChangesOpen} />
        </div>
      </BuilderErrorBoundary>
    </DailyWorkspaceProvider>
  );
}
