"use client";

import * as React from "react";
import { Code2, Loader2, Settings2, Upload, Workflow } from "lucide-react";
import BlockPalette from "@/components/sp-builder/block-palette";
import SpCanvas from "@/components/sp-builder/sp-canvas";
import BlockConfigPanel from "@/components/sp-builder/block-config-panel";
import SqlPreviewPanel from "@/components/sp-builder/sql-preview-panel";
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { validateSpProcedure } from "@/components/sp-builder/validation/sp-validator";
import { api } from "@/lib/api";
import { procedureFromFlow } from "@/lib/sp-builder-import";
import { useSpBuilderStore } from "@/stores/sp-builder-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { cn } from "@/lib/utils";
import type { SpBlockKind } from "@/components/sp-builder/blocks/block-types";

type RightTab = "config" | "sql";
type BlockProps = Record<string, string | number | boolean | null>;

export default function SpBuilderTab() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const database = useConnectionStore((state) => state.database);
  const schema = useSchemaStore((state) => state.schema);
  const procedure = useSpBuilderStore((state) => state.procedure);
  const selectedBlockId = useSpBuilderStore((state) => state.selectedBlockId);
  const hydrate = useSpBuilderStore((state) => state.hydrate);
  const addBlock = useSpBuilderStore((state) => state.addBlock);
  const insertBlock = useSpBuilderStore((state) => state.insertBlock);
  const addConfiguredBlock = useSpBuilderStore((state) => state.addConfiguredBlock);
  const replaceProcedure = useSpBuilderStore((state) => state.replaceProcedure);
  const [rightTab, setRightTab] = React.useState<RightTab>("config");
  const [importTarget, setImportTarget] = React.useState("");
  const [importing, setImporting] = React.useState(false);
  const [importError, setImportError] = React.useState<string | null>(null);
  const hydrated = React.useRef(false);
  const importController = React.useRef<AbortController | null>(null);
  React.useEffect(() => {
    setImporting(false);
    setImportError(null);
    return () => {
      importController.current?.abort();
      importController.current = null;
    };
  }, [sessionId, database, importTarget]);

  React.useEffect(() => {
    if (hydrated.current) return;
    hydrated.current = true;
    hydrate();
  }, [hydrate]);

  const procedureOptions = React.useMemo(
    () =>
      [...(schema?.procedures ?? [])]
        .sort((a, b) => `${a.schema}.${a.name}`.localeCompare(`${b.schema}.${b.name}`))
        .map((item) => ({
          label: `${item.schema}.${item.name}`,
          value: `${item.schema}.${item.name}`,
        })),
    [schema?.procedures]
  );

  React.useEffect(() => {
    if (procedureOptions.length === 0) {
      if (importTarget) setImportTarget("");
      return;
    }
    if (!procedureOptions.some((option) => option.value === importTarget)) {
      setImportTarget(procedureOptions[0].value);
    }
  }, [importTarget, procedureOptions]);

  const issues = React.useMemo(() => validateSpProcedure(procedure), [procedure]);
  const errorCount = issues.filter((issue) => issue.severity === "error").length;
  const warningCount = issues.length - errorCount;

  const addNearSelection = React.useCallback(
    (kind: SpBlockKind) => {
      if (selectedBlockId) insertBlock(kind, selectedBlockId, "after");
      else addBlock(kind);
    },
    [addBlock, insertBlock, selectedBlockId]
  );

  const addConfiguredNearSelection = React.useCallback(
    (kind: SpBlockKind, props: BlockProps, label?: string) => {
      addConfiguredBlock(kind, props, label, selectedBlockId, "after");
    },
    [addConfiguredBlock, selectedBlockId]
  );

  async function importStoredProcedure() {
    if (!sessionId || !importTarget) {
      setImportError("Connect DB and select SP first.");
      return;
    }
    if (importController.current) return;
    const controller = new AbortController();
    importController.current = controller;
    const isCurrent = () => !controller.signal.aborted
      && importController.current === controller
      && useConnectionStore.getState().sessionId === sessionId
      && useConnectionStore.getState().database === database;
    setImporting(true);
    setImportError(null);
    try {
      const source = await api.getSpSource(sessionId, importTarget, controller.signal, "sp_builder");
      if (!isCurrent()) return;
      const flow = await api.parseSp({ name: importTarget, source: source.definition }, controller.signal);
      if (!isCurrent()) return;
      replaceProcedure(procedureFromFlow(importTarget, flow));
      setRightTab("config");
    } catch (error) {
      if (!isCurrent()) return;
      setImportError(error instanceof Error ? error.message : "Failed to import SP.");
    } finally {
      if (isCurrent()) {
        setImporting(false);
        importController.current = null;
      }
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-border bg-card/60 px-3">
        <Workflow className="h-4 w-4 text-primary" />
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold">
            SP Builder: {procedure.schema}.{procedure.name}
          </p>
          <div className="mt-0.5 flex items-center gap-1.5">
            <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
              {procedure.blocks.length} blocks
            </Badge>
            <Badge
              variant={errorCount ? "destructive" : warningCount ? "secondary" : "success"}
              className="px-1.5 py-0 text-[10px]"
            >
              {errorCount} errors / {warningCount} warnings
            </Badge>
          </div>
        </div>
        <div className="ml-auto flex min-w-0 items-center gap-2">
          {importError && (
            <span className="max-w-72 truncate text-[11px] text-red-500" title={importError}>
              {importError}
            </span>
          )}
          <Select
            value={importTarget}
            onChange={(event) => setImportTarget(event.target.value)}
            className="h-8 w-72 text-xs"
            disabled={!sessionId || procedureOptions.length === 0 || importing}
            title="Stored procedure to reverse engineer"
          >
            {procedureOptions.length === 0 ? (
              <option value="">No stored procedures loaded</option>
            ) : (
              procedureOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))
            )}
          </Select>
          <Button
            type="button"
            size="sm"
            className="h-8 gap-1.5 text-xs"
            onClick={importStoredProcedure}
            disabled={!sessionId || !importTarget || importing}
            title="Reverse engineer selected SP into editable blocks"
          >
            {importing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
            Import SP
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1">
        <ResizablePanelGroup direction="horizontal" autoSaveId="vsb-sp-builder-h-v1">
          <ResizablePanel defaultSize={20} minSize={14}>
            <BlockPalette onAdd={addNearSelection} onAddConfigured={addConfiguredNearSelection} />
          </ResizablePanel>
          <ResizableHandle withHandle />

          <ResizablePanel defaultSize={52} minSize={28}>
            <SpCanvas issues={issues} />
          </ResizablePanel>
          <ResizableHandle withHandle />

          <ResizablePanel defaultSize={28} minSize={18}>
            <div className="flex h-full min-h-0 flex-col bg-card/30">
              <div className="flex h-10 shrink-0 items-center gap-1 border-b border-border px-2">
                <RightTabButton
                  active={rightTab === "config"}
                  onClick={() => setRightTab("config")}
                  icon={<Settings2 className="h-3.5 w-3.5" />}
                  label="Block Config"
                />
                <RightTabButton
                  active={rightTab === "sql"}
                  onClick={() => setRightTab("sql")}
                  icon={<Code2 className="h-3.5 w-3.5" />}
                  label="SQL Preview"
                />
              </div>
              <div className="min-h-0 flex-1">
                {rightTab === "config" ? (
                  <BlockConfigPanel issues={issues} />
                ) : (
                  <SqlPreviewPanel issues={issues} />
                )}
              </div>
            </div>
          </ResizablePanel>
        </ResizablePanelGroup>
      </div>
    </div>
  );
}

function RightTabButton({
  active,
  onClick,
  icon,
  label,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs transition-colors",
        active ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:bg-accent"
      )}
    >
      {icon}
      {label}
    </button>
  );
}
