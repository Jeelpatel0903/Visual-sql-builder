"use client";

import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Eye, Loader2, RefreshCw, Search, Workflow } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import { useSpStore, type DiagramObjectKind } from "@/stores/sp-store";

function objectKey(schema: string, name: string) {
  return `${schema}.${name}`;
}

function DiagramRow({
  kind,
  fullName,
  active,
  onClick,
}: {
  kind: DiagramObjectKind;
  fullName: string;
  active: boolean;
  onClick: () => void;
}) {
  const [schema, ...rest] = fullName.split(".");
  const name = rest.join(".");
  const Icon = kind === "view" ? Eye : Workflow;

  return (
    <button
      onClick={onClick}
      className={cn(
        "flex h-7 w-full items-center gap-1.5 rounded-md px-1.5 text-left text-sm hover:bg-accent",
        active && "bg-accent"
      )}
      title={fullName}
    >
      <Icon
        className={cn(
          "h-3.5 w-3.5 shrink-0",
          kind === "view" ? "text-sky-400" : "text-violet-400"
        )}
      />
      <span className="truncate">
        <span className="text-muted-foreground">{schema}.</span>
        {name}
      </span>
    </button>
  );
}

export default function SpSidebar() {
  const [query, setQuery] = React.useState("");
  const [refreshing, setRefreshing] = React.useState(false);
  const listRef = React.useRef<HTMLDivElement>(null);
  const deferredQuery = React.useDeferredValue(query);

  const sessionId = useConnectionStore((s) => s.sessionId);
  const { schema, loading, error, loadSchema } =
    useSchemaStore();
  const { selectedSp, selectedKind, setSelectedSp } = useSpStore();

  async function refresh() {
    if (!sessionId) return;
    setRefreshing(true);
    try {
      await loadSchema(sessionId, { force: true });
    } catch {
      // The shared schema store exposes the actionable error state.
    } finally {
      setRefreshing(false);
    }
  }

  // Auto-load schema when SP tab is opened with an active session but no schema yet
  React.useEffect(() => {
    if (sessionId && !schema && !loading) {
      void loadSchema(sessionId).catch(() => undefined);
    }
  }, [sessionId, schema, loading, loadSchema]);

  const q = deferredQuery.trim().toLowerCase();
  const views = React.useMemo(() => {
    const all = (schema?.tables ?? []).filter((t) => t.type === "view");
    if (!q) return all;
    return all.filter((v) => objectKey(v.schema, v.name).toLowerCase().includes(q));
  }, [schema, q]);

  const procedures = React.useMemo(() => {
    const all = schema?.procedures ?? [];
    if (!q) return all;
    return all.filter((p) => objectKey(p.schema, p.name).toLowerCase().includes(q));
  }, [schema, q]);
  const listItems = React.useMemo(() => {
    const items: Array<
      | { type: "header"; key: string; label: string; count: number }
      | { type: "empty"; key: string; label: string }
      | { type: "object"; key: string; objectKind: DiagramObjectKind; fullName: string }
    > = [{
      type: "header",
      key: "views-header",
      label: "Views",
      count: views.length,
    }];
    if (views.length === 0) {
      items.push({ type: "empty", key: "views-empty", label: "No views found." });
    } else {
      for (const view of views) {
        const fullName = objectKey(view.schema, view.name);
        items.push({
          type: "object",
          key: `view:${fullName}`,
          objectKind: "view",
          fullName,
        });
      }
    }
    items.push({
      type: "header",
      key: "procedures-header",
      label: "Stored Procedures",
      count: procedures.length,
    });
    if (procedures.length === 0) {
      items.push({ type: "empty", key: "procedures-empty", label: "No procedures found." });
    } else {
      for (const procedure of procedures) {
        const fullName = objectKey(procedure.schema, procedure.name);
        items.push({
          type: "object",
          key: `procedure:${fullName}`,
          objectKind: "procedure",
          fullName,
        });
      }
    }
    return items;
  }, [procedures, views]);
  const listVirtualizer = useVirtualizer({
    count: schema ? listItems.length : 0,
    getScrollElement: () => listRef.current,
    estimateSize: (index) => listItems[index]?.type === "header" ? 32 : 28,
    getItemKey: (index) => listItems[index]?.key ?? index,
    overscan: 8,
    initialRect: { width: 300, height: 640 },
  });

  return (
    <aside className="flex h-full w-full min-w-0 flex-col bg-card/30">
      <div className="flex items-center gap-2 border-b p-2">
        <div className="relative flex-1">
          <Search className="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search SPs and views..."
            className="h-8 pl-7 text-sm"
          />
        </div>
        <Button
          size="icon"
          variant="ghost"
          className="h-8 w-8 shrink-0"
          onClick={refresh}
          disabled={!sessionId || refreshing}
          title="Refresh"
        >
          <RefreshCw className={cn("h-3.5 w-3.5", refreshing && "animate-spin")} />
        </Button>
      </div>

      <div
        ref={listRef}
        data-testid="sp-object-list"
        className="min-h-0 flex-1 overflow-y-auto p-2"
      >
        {!sessionId && (
          <p className="p-2 text-sm text-muted-foreground">
            Connect to a database first.
          </p>
        )}

        {sessionId && loading && (
          <div className="flex items-center gap-2 p-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading...
          </div>
        )}

        {sessionId && !loading && error && (
          <div className="p-2">
            <p className="break-words text-sm text-red-400">{error}</p>
            <button
              onClick={refresh}
              className="mt-2 text-xs text-primary underline-offset-2 hover:underline"
            >
              Try again
            </button>
          </div>
        )}

        {sessionId && !loading && !error && !schema && (
          <div className="p-3 text-center">
            <p className="text-xs text-muted-foreground">Schema not loaded yet.</p>
            <button
              onClick={refresh}
              className="mt-2 text-xs text-primary underline-offset-2 hover:underline"
            >
              Load stored procedures
            </button>
          </div>
        )}

        {sessionId && !loading && schema && (
          <div
            className="relative w-full"
            style={{ height: listVirtualizer.getTotalSize() }}
          >
            {listVirtualizer.getVirtualItems().map((virtualRow) => {
              const item = listItems[virtualRow.index];
              if (!item) return null;
              return (
                <div
                  key={virtualRow.key}
                  className="absolute left-0 top-0 w-full"
                  style={{
                    height: virtualRow.size,
                    transform: `translateY(${virtualRow.start}px)`,
                  }}
                >
                  {item.type === "header" ? (
                    <p className="flex h-full items-center px-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                      {item.label} ({item.count})
                    </p>
                  ) : item.type === "empty" ? (
                    <p className="flex h-full items-center px-1.5 text-xs text-muted-foreground">
                      {item.label}
                    </p>
                  ) : (
                    <DiagramRow
                      kind={item.objectKind}
                      fullName={item.fullName}
                      active={selectedKind === item.objectKind && selectedSp === item.fullName}
                      onClick={() => setSelectedSp(item.fullName, item.objectKind)}
                    />
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {schema && (
        <div className="flex items-center justify-between border-t px-3 py-1.5">
          <span className="truncate text-[11px] text-muted-foreground">
            {schema.database}
          </span>
          <Badge variant="outline" className="text-[10px]">
            {views.length} views / {schema.procedures.length} SPs
          </Badge>
        </div>
      )}
    </aside>
  );
}
