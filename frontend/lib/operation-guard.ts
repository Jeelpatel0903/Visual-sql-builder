"use client";

type CriticalOperation = "query" | "mutation" | "non_cancellable_task";

const active = new Map<CriticalOperation, number>();

export function beginCriticalOperation(operation: CriticalOperation) {
  active.set(operation, (active.get(operation) ?? 0) + 1);
  let ended = false;
  return () => {
    if (ended) return;
    ended = true;
    const remaining = Math.max(0, (active.get(operation) ?? 1) - 1);
    if (remaining) active.set(operation, remaining);
    else active.delete(operation);
  };
}

export function activeCriticalOperations() {
  return [...active.entries()]
    .filter(([, count]) => count > 0)
    .map(([operation]) => operation);
}
