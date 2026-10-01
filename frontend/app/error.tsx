"use client";

import * as React from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

export default function ApplicationError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  React.useEffect(() => {
    console.error("Visual SQL Builder client rendering error", error);
  }, [error]);

  return (
    <main className="flex h-screen items-center justify-center bg-background p-6 text-foreground">
      <section
        role="alert"
        className="w-full max-w-lg rounded-lg border border-red-900 bg-red-950/30 p-6 text-center"
      >
        <AlertTriangle className="mx-auto mb-3 h-9 w-9 text-red-400" />
        <h1 className="text-lg font-semibold">The current workspace hit a rendering error</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Try restoring the interface first. If the same component fails again,
          reload the application; saved profiles and local history are not deleted.
        </p>
        <p className="mt-3 break-words text-xs text-red-300">
          {error.message || "Unexpected client-side error."}
        </p>
        <div className="mt-5 flex flex-wrap justify-center gap-2">
          <button
            type="button"
            onClick={reset}
            className="inline-flex h-9 items-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
          >
            <RefreshCw className="h-4 w-4" />
            Restore interface
          </button>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="inline-flex h-9 items-center rounded-md border border-input bg-background px-4 text-sm font-medium"
          >
            Reload application
          </button>
        </div>
      </section>
    </main>
  );
}
