"use client";

import { create } from "zustand";
import type { SpExecuteResponse, SpFlowResponse } from "@/lib/types";

export type DiagramObjectKind = "procedure" | "view";

interface SpState {
  selectedSp: string | null; // "schema.name"
  selectedKind: DiagramObjectKind;
  source: string | null;
  editedSource: string | null; // user-modified source (null = use original)
  flow: SpFlowResponse | null;
  loading: boolean;
  error: string | null;

  // execute state
  execLoading: boolean;
  execResult: SpExecuteResponse | null;

  setSelectedSp: (name: string | null, kind?: DiagramObjectKind) => void;
  setSource: (source: string | null) => void;
  setEditedSource: (source: string | null) => void;
  setFlow: (flow: SpFlowResponse | null) => void;
  setLoading: (loading: boolean) => void;
  setError: (error: string | null) => void;
  setExecLoading: (loading: boolean) => void;
  setExecResult: (result: SpExecuteResponse | null) => void;
  reset: () => void;
}

export const useSpStore = create<SpState>((set) => ({
  selectedSp: null,
  selectedKind: "procedure",
  source: null,
  editedSource: null,
  flow: null,
  loading: false,
  error: null,
  execLoading: false,
  execResult: null,
  setSelectedSp: (selectedSp, selectedKind = "procedure") =>
    set((state) => {
      const changed =
        state.selectedSp !== selectedSp || state.selectedKind !== selectedKind;
      return changed
        ? {
            selectedSp,
            selectedKind,
            source: null,
            editedSource: null,
            flow: null,
            loading: false,
            error: null,
            execLoading: false,
            execResult: null,
          }
        : state;
    }),
  setSource: (source) => set((state) => Object.is(state.source, source) ? state : { source }),
  setEditedSource: (editedSource) => set((state) => Object.is(state.editedSource, editedSource) ? state : { editedSource }),
  setFlow: (flow) => set((state) => Object.is(state.flow, flow) ? state : { flow }),
  setLoading: (loading) => set((state) => Object.is(state.loading, loading) ? state : { loading }),
  setError: (error) => set((state) => Object.is(state.error, error) ? state : { error }),
  setExecLoading: (execLoading) => set((state) => Object.is(state.execLoading, execLoading) ? state : { execLoading }),
  setExecResult: (execResult) => set((state) => Object.is(state.execResult, execResult) ? state : { execResult }),
  reset: () =>
    set({
      selectedSp: null,
      selectedKind: "procedure",
      source: null,
      editedSource: null,
      flow: null,
      loading: false,
      error: null,
      execLoading: false,
      execResult: null,
    }),
}));
