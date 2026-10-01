"use client";

import type {
  CanvasState,
  ParameterPreset,
  QueryHistoryItem,
  QueryTemplate,
} from "@/lib/types";

const TEMPLATE_KEY = "vsb.queryTemplates.v1";
const HISTORY_KEY = "vsb.queryHistory.v1";
const PRESET_KEY = "vsb.parameterPresets.v1";
const SAFETY_KEY = "vsb.executionSafetyMode.v1";

function readJson<T>(key: string, fallback: T): T {
  if (typeof window === "undefined") return fallback;
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function writeJson<T>(key: string, value: T): boolean {
  if (typeof window === "undefined") return false;
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

export function loadQueryTemplates(): QueryTemplate[] {
  return readJson<QueryTemplate[]>(TEMPLATE_KEY, []);
}

export function saveQueryTemplate(name: string, canvas: CanvasState, sql: string): QueryTemplate {
  const now = new Date().toISOString();
  const item: QueryTemplate = {
    id: crypto.randomUUID(),
    name,
    canvas,
    sql,
    created_at: now,
    updated_at: now,
  };
  writeJson(TEMPLATE_KEY, [item, ...loadQueryTemplates()]);
  return item;
}

export function deleteQueryTemplate(id: string) {
  writeJson(
    TEMPLATE_KEY,
    loadQueryTemplates().filter((item) => item.id !== id)
  );
}

export function loadQueryHistory(): QueryHistoryItem[] {
  return readJson<QueryHistoryItem[]>(HISTORY_KEY, []);
}

export function addQueryHistory(item: Omit<QueryHistoryItem, "id" | "ran_at">) {
  const next: QueryHistoryItem = {
    ...item,
    id: crypto.randomUUID(),
    ran_at: new Date().toISOString(),
  };
  writeJson(HISTORY_KEY, [next, ...loadQueryHistory()].slice(0, 100));
}

export function clearQueryHistory() {
  writeJson(HISTORY_KEY, []);
}

export function getSafetyMode(): boolean {
  return readJson<boolean>(SAFETY_KEY, true);
}

export function setSafetyMode(enabled: boolean) {
  writeJson(SAFETY_KEY, enabled);
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("vsb:safety-mode", { detail: enabled }));
  }
}

function loadAllPresets(): Record<string, ParameterPreset[]> {
  return readJson<Record<string, ParameterPreset[]>>(PRESET_KEY, {});
}

export function loadParameterPresets(objectName: string): ParameterPreset[] {
  return loadAllPresets()[objectName] ?? [];
}

export function saveParameterPreset(
  objectName: string,
  name: string,
  values: Record<string, string | string[] | null>
): ParameterPreset {
  const all = loadAllPresets();
  const preset: ParameterPreset = {
    id: crypto.randomUUID(),
    object_name: objectName,
    name,
    values,
    created_at: new Date().toISOString(),
  };
  all[objectName] = [preset, ...(all[objectName] ?? [])];
  writeJson(PRESET_KEY, all);
  return preset;
}

export function deleteParameterPreset(objectName: string, id: string) {
  const all = loadAllPresets();
  all[objectName] = (all[objectName] ?? []).filter((item) => item.id !== id);
  writeJson(PRESET_KEY, all);
}
