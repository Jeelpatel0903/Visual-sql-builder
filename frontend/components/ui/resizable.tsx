"use client";

import * as React from "react";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import { GripVertical, GripHorizontal } from "lucide-react";
import { cn } from "@/lib/utils";

const ResizablePanelGroup = ({
  className,
  ...props
}: React.ComponentProps<typeof PanelGroup>) => (
  <PanelGroup
    className={cn(
      "flex h-full w-full data-[panel-group-direction=vertical]:flex-col",
      className
    )}
    {...props}
  />
);

const ResizablePanel = Panel;

const ResizableHandle = ({
  withHandle,
  className,
  ...props
}: React.ComponentProps<typeof PanelResizeHandle> & {
  withHandle?: boolean;
}) => (
  <PanelResizeHandle
    className={cn(
      "group relative flex w-px items-center justify-center bg-border transition-colors hover:bg-primary/60 data-[resize-handle-state=drag]:bg-primary",
      "after:absolute after:inset-y-0 after:-left-1 after:-right-1 after:z-10",
      "data-[panel-group-direction=vertical]:h-px data-[panel-group-direction=vertical]:w-full",
      "data-[panel-group-direction=vertical]:after:inset-x-0 data-[panel-group-direction=vertical]:after:-top-1 data-[panel-group-direction=vertical]:after:-bottom-1 data-[panel-group-direction=vertical]:after:left-0 data-[panel-group-direction=vertical]:after:right-0",
      className
    )}
    {...props}
  >
    {withHandle && (
      <div className="z-20 flex h-5 w-3 items-center justify-center rounded-sm border bg-card shadow-sm group-data-[panel-group-direction=vertical]:h-3 group-data-[panel-group-direction=vertical]:w-5">
        <GripVertical className="h-3 w-3 text-muted-foreground group-data-[panel-group-direction=vertical]:hidden" />
        <GripHorizontal className="hidden h-3 w-3 text-muted-foreground group-data-[panel-group-direction=vertical]:block" />
      </div>
    )}
  </PanelResizeHandle>
);

export { ResizablePanelGroup, ResizablePanel, ResizableHandle };
