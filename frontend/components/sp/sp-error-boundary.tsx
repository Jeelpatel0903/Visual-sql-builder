"use client";

import * as React from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useSpStore } from "@/stores/sp-store";

interface State {
  error: Error | null;
}

export default class SpErrorBoundary extends React.Component<
  React.PropsWithChildren,
  State
> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error("SP Diagram rendering failed", error, info.componentStack);
  }

  private recover = () => {
    useSpStore.getState().reset();
    this.setState({ error: null });
  };

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="flex h-full items-center justify-center bg-background p-6">
        <div
          role="alert"
          className="max-w-lg rounded-lg border border-red-900 bg-red-950/30 p-5 text-center"
        >
          <AlertTriangle className="mx-auto mb-3 h-8 w-8 text-red-400" />
          <h2 className="font-semibold">SP Diagram could not render this object</h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Your database connection is preserved. Reset only this workspace,
            then select the procedure again.
          </p>
          <p className="mt-2 break-words text-xs text-red-300">
            {this.state.error.message || "Unexpected diagram rendering error."}
          </p>
          <Button className="mt-4" onClick={this.recover}>
            <RotateCcw className="h-4 w-4" />
            Reset SP Diagram
          </Button>
        </div>
      </div>
    );
  }
}
