"use client";

import { create } from "zustand";
import type {
  QueryParameterDefinition,
  QueryParameterReference,
  QueryParameterValue,
} from "@/lib/types";

function canonicalName(name: string): string {
  return name.trim().replace(/^@/, "").toLocaleLowerCase();
}

function defaultDefinition(reference: QueryParameterReference): QueryParameterDefinition {
  return {
    id: crypto.randomUUID(),
    name: reference.name.startsWith("@") ? reference.name : `@${reference.name}`,
    type: {
      sql_name: "nvarchar",
      length: 4000,
      precision: null,
      scale: null,
    },
    nullable: false,
    required: true,
    sensitive: false,
    description: "",
    is_list: false,
    definition_revision: 1,
  };
}

interface ParameterState {
  definitions: QueryParameterDefinition[];
  values: Record<string, QueryParameterValue>;
  selectedProfileId: string | null;
  selectedProfileRevision: number | null;
  selectedProfileDirty: boolean;
  validationMessage: string | null;
  syncReferences: (references: QueryParameterReference[]) => void;
  replaceDefinitions: (definitions: QueryParameterDefinition[]) => void;
  updateDefinition: (
    id: string,
    patch: Partial<QueryParameterDefinition>
  ) => void;
  setValue: (name: string, value: QueryParameterValue) => void;
  selectProfile: (
    profileId: string,
    revision: number,
    values: Record<string, QueryParameterValue>
  ) => void;
  setProfileReference: (profileId: string | null) => void;
  clearSelectedProfile: () => void;
  clearTransientValues: () => void;
  setValidationMessage: (message: string | null) => void;
  reset: () => void;
}

export const useParameterStore = create<ParameterState>((set) => ({
  definitions: [],
  values: {},
  selectedProfileId: null,
  selectedProfileRevision: null,
  selectedProfileDirty: false,
  validationMessage: null,
  syncReferences: (references) => set((state) => {
    const external = references.filter((item) => item.external);
    const byName = new Map(
      state.definitions.map((item) => [canonicalName(item.name), item])
    );
    const definitions = external.map((reference) => (
      byName.get(reference.canonical_name) ?? defaultDefinition(reference)
    ));
    const retained = new Set(definitions.map((item) => canonicalName(item.name)));
    return {
      definitions,
      values: Object.fromEntries(
        Object.entries(state.values).filter(([name]) => retained.has(name))
      ),
      selectedProfileDirty: Boolean(state.selectedProfileId),
    };
  }),
  replaceDefinitions: (definitions) => set({
    definitions: definitions.map((item) => ({
      ...item,
      type: { ...item.type },
    })),
    values: {},
    selectedProfileId: null,
    selectedProfileRevision: null,
    selectedProfileDirty: false,
    validationMessage: null,
  }),
  updateDefinition: (id, patch) => set((state) => ({
    definitions: state.definitions.map((item) => item.id === id
      ? {
        ...item,
        ...patch,
        type: patch.type ? { ...patch.type } : item.type,
        definition_revision: item.definition_revision + 1,
      }
      : item),
    selectedProfileDirty: Boolean(state.selectedProfileId),
    validationMessage: null,
  })),
  setValue: (name, value) => set((state) => ({
    values: {
      ...state.values,
      [canonicalName(name)]: value,
    },
    selectedProfileDirty: Boolean(state.selectedProfileId),
    validationMessage: null,
  })),
  selectProfile: (profileId, revision, values) => set({
    selectedProfileId: profileId,
    selectedProfileRevision: revision,
    selectedProfileDirty: false,
    values: Object.fromEntries(
      Object.entries(values).map(([name, value]) => [
        canonicalName(name),
        { ...value },
      ])
    ),
    validationMessage: null,
  }),
  setProfileReference: (selectedProfileId) => set({
    selectedProfileId,
    selectedProfileRevision: null,
    selectedProfileDirty: false,
    values: {},
  }),
  clearSelectedProfile: () => set({
    selectedProfileId: null,
    selectedProfileRevision: null,
    selectedProfileDirty: false,
  }),
  clearTransientValues: () => set({
    values: {},
    selectedProfileRevision: null,
    selectedProfileDirty: false,
    validationMessage: "Parameter values were cleared because the database context changed.",
  }),
  setValidationMessage: (validationMessage) => set({ validationMessage }),
  reset: () => set({
    definitions: [],
    values: {},
    selectedProfileId: null,
    selectedProfileRevision: null,
    selectedProfileDirty: false,
    validationMessage: null,
  }),
}));

export { canonicalName as canonicalParameterName };
