"use client";

import * as React from "react";
import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useCanvasStore } from "@/stores/canvas-store";

interface State {
  failed: boolean;
}

export default class BuilderErrorBoundary extends React.Component<
  React.PropsWithChildren,
  State
> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error) {
    console.error("Query Builder rendering failed", error);
  }

  private recover = () => {
    useCanvasStore.getState().clearCanvas();
    this.setState({ failed: false });
  };

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="flex h-full items-center justify-center p-6">
        <div className="max-w-md rounded-lg border border-red-900 bg-red-950/30 p-5 text-center">
          <AlertTriangle className="mx-auto mb-3 h-8 w-8 text-red-400" />
          <h2 className="font-semibold">The Query Builder workspace could not render</h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Your database session is still connected. Reset only the current builder workspace and continue.
          </p>
          <Button className="mt-4" onClick={this.recover}>Reset Query Builder</Button>
        </div>
      </div>
    );
  }
}
