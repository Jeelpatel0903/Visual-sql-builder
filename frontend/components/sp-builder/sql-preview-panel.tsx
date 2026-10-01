"use client";

import * as React from "react";
import CodeMirror from "@uiw/react-codemirror";
import { sql as sqlLang } from "@codemirror/lang-sql";
import { AlertTriangle, Check, Copy, Download, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import type { SpValidationIssue } from "@/components/sp-builder/validation/sp-validator";
import { cn } from "@/lib/utils";
import { generateProcedureSql } from "@/lib/sp-codegen";
import { useSpBuilderStore } from "@/stores/sp-builder-store";
import { useUiStore } from "@/stores/ui-store";

function downloadSql(name: string, sql: string) {
  try {
    const blob = new Blob([sql], { type: "application/sql" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${name.replace(/[^\w.-]+/g, "_")}.sql`;
    link.click();
    URL.revokeObjectURL(url);
  } catch {
    // Keep the SQL preview usable when downloads are blocked.
  }
}

export default function SqlPreviewPanel({ issues }: { issues: SpValidationIssue[] }) {
  const procedure = useSpBuilderStore((state) => state.procedure);
  const theme = useUiStore((state) => state.theme);
  const resetProcedure = useSpBuilderStore((state) => state.resetProcedure);
  const [copied, setCopied] = React.useState(false);
  const generatedSql = React.useMemo(() => generateProcedureSql(procedure), [procedure]);
  const errorCount = issues.filter((issue) => issue.severity === "error").length;
  const warningCount = issues.filter((issue) => issue.severity === "warning").length;

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(generatedSql);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border p-2">
        <Badge variant={errorCount ? "destructive" : warningCount ? "secondary" : "success"}>
          {errorCount} errors / {warningCount} warnings
        </Badge>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="ml-auto h-7 gap-1.5 text-xs"
          onClick={handleCopy}
        >
          {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
          Copy
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-7 gap-1.5 text-xs"
          onClick={() => downloadSql(`${procedure.schema}.${procedure.name}`, generatedSql)}
        >
          <Download className="h-3.5 w-3.5" />
          .sql
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-7 gap-1.5 text-xs text-red-300"
          onClick={() => {
            if (window.confirm("Reset the SP builder draft?")) resetProcedure();
          }}
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Reset
        </Button>
      </div>

      {issues.length > 0 && (
        <div className="max-h-36 shrink-0 overflow-auto border-b border-border bg-card/30 p-2">
          {issues.map((issue) => (
            <p
              key={`${issue.blockId}-${issue.title}-${issue.message}`}
              className={cn(
                "mb-1 flex items-start gap-1 text-[11px]",
                issue.severity === "error" ? "text-red-300" : "text-amber-300"
              )}
            >
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
              <span>
                <span className="font-semibold">{issue.title}: </span>
                {issue.message}
              </span>
            </p>
          ))}
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto">
        <CodeMirror
          value={generatedSql}
          extensions={[sqlLang()]}
          editable={false}
          theme={theme}
          basicSetup={{
            lineNumbers: true,
            foldGutter: true,
            highlightActiveLine: false,
          }}
          className="min-h-full text-xs"
        />
      </div>
    </div>
  );
}
