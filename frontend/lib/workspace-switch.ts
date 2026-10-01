export type WorkspaceDatabaseSwitchMode = "keep" | "close" | "rebind";

export interface WorkspaceDatabaseSwitchIntent {
  mode: WorkspaceDatabaseSwitchMode;
  sourceWorkspaceId: string | null;
  targetDatabase: string;
}

let flushHandler: (() => Promise<boolean>) | null = null;
let pendingIntent: WorkspaceDatabaseSwitchIntent | null = null;

export function registerWorkspaceFlush(
  handler: (() => Promise<boolean>) | null
) {
  flushHandler = handler;
}

export async function prepareWorkspaceDatabaseSwitch(
  mode: WorkspaceDatabaseSwitchMode,
  targetDatabase: string,
  sourceWorkspaceId: string | null,
): Promise<boolean> {
  if (flushHandler && !(await flushHandler())) return false;
  pendingIntent = { mode, targetDatabase, sourceWorkspaceId };
  return true;
}

export function consumeWorkspaceDatabaseSwitch(
  targetDatabase: string
): WorkspaceDatabaseSwitchIntent | null {
  if (
    !pendingIntent
    || pendingIntent.targetDatabase.localeCompare(
      targetDatabase, undefined, { sensitivity: "accent" }
    ) !== 0
  ) return null;
  const intent = pendingIntent;
  pendingIntent = null;
  return intent;
}

export function peekWorkspaceDatabaseSwitch(
  targetDatabase: string
): WorkspaceDatabaseSwitchIntent | null {
  if (
    !pendingIntent
    || pendingIntent.targetDatabase.localeCompare(
      targetDatabase, undefined, { sensitivity: "accent" }
    ) !== 0
  ) return null;
  return pendingIntent;
}

export function cancelWorkspaceDatabaseSwitch() {
  pendingIntent = null;
}
