"use client";

import { create } from "zustand";
import { useFeatureStore } from "@/stores/feature-store";

export type AppTab =
  | "connection"
  | "builder"
  | "sp"
  | "sp-viewer"
  | "sp-profiler"
  | "sp-builder"
  | "schema-explorer"
  | "insights"
  | "ai-assistant"
  | "feature-settings"
  | "app-center";
export type AppTheme = "light" | "dark";

interface UiState {
  tab: AppTab;
  theme: AppTheme;
  setTab: (tab: AppTab) => void;
  setTheme: (theme: AppTheme) => void;
}

export const useUiStore = create<UiState>((set) => ({
  tab: "connection",
  theme: "light",
  setTab: (tab) => set({
    tab: (
      tab === "builder"
      && typeof window !== "undefined"
      && Boolean(window.vsbDesktop?.isSafeMode)
    ) || useFeatureStore.getState().isTabEnabled(tab)
      ? tab
      : "feature-settings",
  }),
  setTheme: (theme) => set({ theme }),
}));
