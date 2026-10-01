import type { WorkspacePayloadV1 } from "@/lib/types";
import {
  serializeCanvasWorkspace,
  useCanvasStore,
} from "@/stores/canvas-store";
import { useParameterStore } from "@/stores/parameter-store";

export async function sha256Hex(value: string): Promise<string> {
  const bytes = new TextEncoder().encode(value);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest))
    .map((item) => item.toString(16).padStart(2, "0"))
    .join("");
}

export function newIdempotencyKey(prefix: string): string {
  return `${prefix}-${crypto.randomUUID()}`;
}

export function currentWorkspacePayload(): WorkspacePayloadV1 {
  const state = useCanvasStore.getState();
  const snapshot = serializeCanvasWorkspace();
  const source = state.draftSql;
  return {
    payload_version: 1,
    sql: source,
    consistency_mode: state.consistencyMode,
    document: {
      analyzer_version: state.document ? "scriptdom-current" : "",
      source_hash: state.document?.source_hash ?? "",
    },
    canvas: {
      version: 3,
      state: snapshot.state as unknown as Record<string, unknown>,
      positions: snapshot.positions as unknown as Record<string, unknown>,
    },
    editor: {
      anchor: source.length,
      head: source.length,
      folds: [],
    },
    active_parameter_profile_id:
      useParameterStore.getState().selectedProfileId,
    parameter_definitions: useParameterStore.getState().definitions,
    ui: {
      panel_sizes: {},
      mobile_view: "canvas",
    },
  };
}

export function emptyWorkspacePayload(): WorkspacePayloadV1 {
  return {
    payload_version: 1,
    sql: "",
    consistency_mode: "client_nolock",
    document: { analyzer_version: "", source_hash: "" },
    canvas: { version: 3, state: {}, positions: {} },
    editor: { anchor: 0, head: 0, folds: [] },
    active_parameter_profile_id: null,
    parameter_definitions: [],
    ui: { panel_sizes: {}, mobile_view: "canvas" },
  };
}

export function workspaceMutationFingerprint(): string {
  const state = useCanvasStore.getState();
  const snapshot = serializeCanvasWorkspace();
  // This fingerprint remains memory-only. It detects changes without placing
  // SQL or canvas content in browser storage, telemetry, or URLs.
  return JSON.stringify({
    sql: state.draftSql,
    consistency: state.consistencyMode,
    canvas: snapshot,
    parameterDefinitions: useParameterStore.getState().definitions,
    activeParameterProfileId:
      useParameterStore.getState().selectedProfileId,
  });
}
