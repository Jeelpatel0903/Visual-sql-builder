"use client";

import { create } from "zustand";
import {
  createSpBlock,
  defaultSpProcedure,
  type SpBlock,
  type SpBlockKind,
  type SpProcedure,
} from "@/components/sp-builder/blocks/block-types";

const LEGACY_SP_BUILDER_STORAGE_KEY = "vsb.spBuilderDraft.v1";

function cloneProcedure(procedure: SpProcedure): SpProcedure {
  return JSON.parse(JSON.stringify(procedure)) as SpProcedure;
}

function purgeLegacyDraft() {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(LEGACY_SP_BUILDER_STORAGE_KEY);
  } catch {
    // Browser storage may be unavailable; the in-memory editor still works.
  }
}

function findBlock(blocks: SpBlock[], id: string | null): SpBlock | null {
  if (!id) return null;
  for (const block of blocks) {
    if (block.id === id) return block;
    const child = findBlock(block.children ?? [], id);
    if (child) return child;
    const elseChild = findBlock(block.elseChildren ?? [], id);
    if (elseChild) return elseChild;
  }
  return null;
}

function updateBlock(blocks: SpBlock[], id: string, updater: (block: SpBlock) => SpBlock): SpBlock[] {
  return blocks.map((block) => {
    if (block.id === id) return updater(block);
    return {
      ...block,
      children: block.children ? updateBlock(block.children, id, updater) : block.children,
      elseChildren: block.elseChildren
        ? updateBlock(block.elseChildren, id, updater)
        : block.elseChildren,
    };
  });
}

function removeBlock(blocks: SpBlock[], id: string): SpBlock[] {
  return blocks
    .filter((block) => block.id !== id)
    .map((block) => ({
      ...block,
      children: block.children ? removeBlock(block.children, id) : block.children,
      elseChildren: block.elseChildren ? removeBlock(block.elseChildren, id) : block.elseChildren,
    }));
}

function moveBlock(blocks: SpBlock[], id: string, direction: -1 | 1): SpBlock[] {
  const index = blocks.findIndex((block) => block.id === id);
  if (index >= 0) {
    const target = index + direction;
    if (target < 0 || target >= blocks.length) return blocks;
    const next = [...blocks];
    const [item] = next.splice(index, 1);
    next.splice(target, 0, item);
    return next;
  }
  return blocks.map((block) => ({
    ...block,
    children: block.children ? moveBlock(block.children, id, direction) : block.children,
    elseChildren: block.elseChildren ? moveBlock(block.elseChildren, id, direction) : block.elseChildren,
  }));
}

function insertAdjacentBlock(
  blocks: SpBlock[],
  targetId: string,
  block: SpBlock,
  position: "before" | "after"
): { blocks: SpBlock[]; inserted: boolean } {
  const index = blocks.findIndex((item) => item.id === targetId);
  if (index >= 0) {
    const next = [...blocks];
    next.splice(position === "before" ? index : index + 1, 0, block);
    return { blocks: next, inserted: true };
  }

  let inserted = false;
  const next = blocks.map((item) => {
    if (inserted) return item;
    if (item.children) {
      const childResult = insertAdjacentBlock(item.children, targetId, block, position);
      if (childResult.inserted) {
        inserted = true;
        return { ...item, children: childResult.blocks };
      }
    }
    if (item.elseChildren) {
      const elseResult = insertAdjacentBlock(item.elseChildren, targetId, block, position);
      if (elseResult.inserted) {
        inserted = true;
        return { ...item, elseChildren: elseResult.blocks };
      }
    }
    return item;
  });

  return { blocks: next, inserted };
}

interface SpBuilderState {
  procedure: SpProcedure;
  selectedBlockId: string | null;
  hydrate: () => void;
  resetProcedure: () => void;
  replaceProcedure: (procedure: SpProcedure) => void;
  setProcedureMeta: (patch: Partial<Pick<SpProcedure, "schema" | "name">>) => void;
  addBlock: (kind: SpBlockKind, parentId?: string, branch?: "children" | "elseChildren") => void;
  addConfiguredBlock: (
    kind: SpBlockKind,
    props?: Record<string, string | number | boolean | null>,
    label?: string,
    targetId?: string | null,
    position?: "before" | "after"
  ) => void;
  insertBlock: (kind: SpBlockKind, targetId: string, position: "before" | "after") => void;
  selectBlock: (id: string | null) => void;
  updateBlockLabel: (id: string, label: string) => void;
  updateBlockProps: (id: string, props: Record<string, string | number | boolean | null>) => void;
  removeBlock: (id: string) => void;
  moveBlock: (id: string, direction: -1 | 1) => void;
  selectedBlock: () => SpBlock | null;
}

export const useSpBuilderStore = create<SpBuilderState>((set, get) => ({
  procedure: defaultSpProcedure(),
  selectedBlockId: null,

  hydrate: () => {
    purgeLegacyDraft();
    const procedure = defaultSpProcedure();
    set({ procedure, selectedBlockId: procedure.blocks[0]?.id ?? null });
  },

  resetProcedure: () => {
    const procedure = defaultSpProcedure();
    set({ procedure, selectedBlockId: procedure.blocks[0]?.id ?? null });
  },

  replaceProcedure: (procedure) => {
    set({ procedure, selectedBlockId: procedure.blocks[0]?.id ?? null });
  },

  setProcedureMeta: (patch) =>
    set((state) => {
      const procedure = { ...state.procedure, ...patch };
      return { procedure };
    }),

  addBlock: (kind, parentId, branch = "children") =>
    set((state) => {
      const block = createSpBlock(kind);
      let procedure: SpProcedure;
      if (parentId) {
        procedure = {
          ...state.procedure,
          blocks: updateBlock(state.procedure.blocks, parentId, (parent) => ({
            ...parent,
            [branch]: [...(parent[branch] ?? []), block],
          })),
        };
      } else {
        procedure = {
          ...state.procedure,
          blocks: [...state.procedure.blocks, block],
        };
      }
      return { procedure, selectedBlockId: block.id };
    }),

  addConfiguredBlock: (kind, props = {}, label, targetId, position = "after") =>
    set((state) => {
      const block = createSpBlock(kind);
      const configured: SpBlock = {
        ...block,
        label: label ?? block.label,
        props: { ...block.props, ...props },
      };

      let blocks = [...state.procedure.blocks, configured];
      if (targetId) {
        const result = insertAdjacentBlock(state.procedure.blocks, targetId, configured, position);
        blocks = result.inserted ? result.blocks : blocks;
      }

      const procedure = { ...state.procedure, blocks };
      return { procedure, selectedBlockId: configured.id };
    }),

  insertBlock: (kind, targetId, position) =>
    set((state) => {
      const block = createSpBlock(kind);
      const result = insertAdjacentBlock(state.procedure.blocks, targetId, block, position);
      const procedure = {
        ...state.procedure,
        blocks: result.inserted ? result.blocks : [...state.procedure.blocks, block],
      };
      return { procedure, selectedBlockId: block.id };
    }),

  selectBlock: (selectedBlockId) => set({ selectedBlockId }),

  updateBlockLabel: (id, label) =>
    set((state) => {
      const procedure = {
        ...state.procedure,
        blocks: updateBlock(state.procedure.blocks, id, (block) => ({ ...block, label })),
      };
      return { procedure };
    }),

  updateBlockProps: (id, props) =>
    set((state) => {
      const procedure = {
        ...state.procedure,
        blocks: updateBlock(state.procedure.blocks, id, (block) => ({
          ...block,
          props: { ...block.props, ...props },
        })),
      };
      return { procedure };
    }),

  removeBlock: (id) =>
    set((state) => {
      const procedure = {
        ...state.procedure,
        blocks: removeBlock(state.procedure.blocks, id),
      };
      return {
        procedure,
        selectedBlockId:
          state.selectedBlockId === id ? procedure.blocks[0]?.id ?? null : state.selectedBlockId,
      };
    }),

  moveBlock: (id, direction) =>
    set((state) => {
      const procedure = {
        ...state.procedure,
        blocks: moveBlock(state.procedure.blocks, id, direction),
      };
      return { procedure };
    }),

  selectedBlock: () => findBlock(cloneProcedure(get().procedure).blocks, get().selectedBlockId),
}));
