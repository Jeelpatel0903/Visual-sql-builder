"use client";

import * as React from "react";
import { createPortal } from "react-dom";
import { observeElementRect, useVirtualizer } from "@tanstack/react-virtual";
import { Check, ChevronDown, Loader2, Search, X } from "lucide-react";
import { cn } from "@/lib/utils";

export type SelectProps = Omit<React.SelectHTMLAttributes<HTMLSelectElement>, "size" | "multiple"> & {
  searchPlaceholder?: string;
  emptyMessage?: string;
  loading?: boolean;
  clearable?: boolean;
};

interface SelectOption {
  value: string;
  label: string;
  disabled: boolean;
  group?: string;
  index: number;
  searchValue: string;
}

function nodeText(node: React.ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(nodeText).join("");
  if (React.isValidElement<{ children?: React.ReactNode }>(node)) return nodeText(node.props.children);
  return "";
}

function optionsFromChildren(children: React.ReactNode): SelectOption[] {
  const output: SelectOption[] = [];
  const visit = (nodes: React.ReactNode, group?: string) => {
    React.Children.forEach(nodes, (child) => {
      if (!React.isValidElement(child)) return;
      if (child.type === React.Fragment) {
        visit((child.props as { children?: React.ReactNode }).children, group);
        return;
      }
      if (child.type === "optgroup") {
        const props = child.props as React.OptgroupHTMLAttributes<HTMLOptGroupElement>;
        visit(props.children, props.label);
        return;
      }
      if (child.type !== "option") return;
      const props = child.props as React.OptionHTMLAttributes<HTMLOptionElement>;
      const label = nodeText(props.children).trim();
      output.push({
        value: props.value == null ? label : String(props.value),
        label,
        disabled: Boolean(props.disabled),
        group,
        index: output.length,
        searchValue: normalized(label),
      });
    });
  };
  visit(children);
  return output;
}

function normalized(value: string) {
  return value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase().trim();
}

function fuzzyScore(value: string, wanted: string) {
  if (!wanted) return 1;
  if (value === wanted) return 1000;
  if (value.startsWith(wanted)) return 800 - value.length;
  const position = value.indexOf(wanted);
  if (position >= 0) return 600 - position - value.length / 100;
  let cursor = 0;
  let gaps = 0;
  for (const character of wanted) {
    const next = value.indexOf(character, cursor);
    if (next < 0) return -1;
    gaps += next - cursor;
    cursor = next + 1;
  }
  return 300 - gaps;
}

export const Select = React.forwardRef<HTMLSelectElement, SelectProps>(
  ({
    className,
    children,
    value,
    defaultValue,
    onChange,
    onBlur,
    onFocus,
    disabled,
    name,
    id,
    required,
    form,
    title,
    autoFocus,
    searchPlaceholder = "Search options…",
    emptyMessage = "No matching options",
    loading = false,
    clearable = false,
    ...ariaProps
  }, forwardedRef) => {
    const options = React.useMemo(() => optionsFromChildren(children), [children]);
    const isControlled = value !== undefined;
    const [internalValue, setInternalValue] = React.useState(() =>
      String(defaultValue ?? options[0]?.value ?? "")
    );
    const selectedValue = String(isControlled ? value ?? "" : internalValue);
    const selected = options.find((option) => option.value === selectedValue);
    const [open, setOpen] = React.useState(false);
    const [query, setQuery] = React.useState("");
    const [activeIndex, setActiveIndex] = React.useState(0);
    const [mounted, setMounted] = React.useState(false);
    const [position, setPosition] = React.useState({ top: 0, left: 0, width: 220, above: false });
    const triggerRef = React.useRef<HTMLButtonElement>(null);
    const popupRef = React.useRef<HTMLDivElement>(null);
    const searchRef = React.useRef<HTMLInputElement>(null);
    const listRef = React.useRef<HTMLDivElement>(null);
    const listboxId = `${React.useId().replace(/:/g, "")}-listbox`;

    React.useEffect(() => setMounted(true), []);
    React.useEffect(() => {
      if (!isControlled && !internalValue && defaultValue === undefined && options.length > 0) {
        setInternalValue(options[0].value);
      }
    }, [defaultValue, internalValue, isControlled, options]);

    const deferredQuery = React.useDeferredValue(query);
    const normalizedQuery = React.useMemo(
      () => normalized(query ? deferredQuery : ""),
      [deferredQuery, query]
    );
    const filtered = React.useMemo(() => {
      if (!normalizedQuery) return options;
      return options
        .map((option) => ({
          option,
          score: fuzzyScore(option.searchValue, normalizedQuery),
        }))
        .filter((item) => item.score >= 0)
        .sort((a, b) => b.score - a.score || a.option.index - b.option.index)
        .map((item) => item.option);
    }, [normalizedQuery, options]);
    const filteredLengthRef = React.useRef(filtered.length);
    filteredLengthRef.current = filtered.length;

    const updatePosition = React.useCallback(() => {
      const rect = triggerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const estimatedHeight = Math.min(320, 58 + Math.max(1, filteredLengthRef.current) * 32);
      const below = window.innerHeight - rect.bottom;
      const above = rect.top;
      const useAbove = below < Math.min(estimatedHeight, 220) && above > below;
      const width = Math.max(rect.width, 220);
      const left = Math.min(Math.max(8, rect.left), Math.max(8, window.innerWidth - width - 8));
      const next = {
        top: useAbove ? Math.max(8, rect.top - estimatedHeight - 4) : Math.min(window.innerHeight - 8, rect.bottom + 4),
        left,
        width: Math.min(width, window.innerWidth - 16),
        above: useAbove,
      };
      setPosition((current) =>
        current.top === next.top
          && current.left === next.left
          && current.width === next.width
          && current.above === next.above
          ? current
          : next
      );
    }, []);

    React.useLayoutEffect(() => {
      if (!open) return;
      updatePosition();
      const frame = requestAnimationFrame(() => searchRef.current?.focus());
      window.addEventListener("resize", updatePosition);
      window.addEventListener("scroll", updatePosition, true);
      return () => {
        cancelAnimationFrame(frame);
        window.removeEventListener("resize", updatePosition);
        window.removeEventListener("scroll", updatePosition, true);
      };
    }, [open, updatePosition]);
    React.useLayoutEffect(() => {
      if (open) updatePosition();
    }, [filtered.length, open, updatePosition]);

    React.useEffect(() => {
      if (!open) return;
      const close = (event: PointerEvent) => {
        const target = event.target as globalThis.Node;
        if (!triggerRef.current?.contains(target) && !popupRef.current?.contains(target)) {
          setOpen(false);
          setQuery("");
          onBlur?.({ target: triggerRef.current } as unknown as React.FocusEvent<HTMLSelectElement>);
        }
      };
      document.addEventListener("pointerdown", close);
      return () => document.removeEventListener("pointerdown", close);
    }, [open, onBlur]);

    React.useEffect(() => {
      const index = filtered.findIndex((option) => option.value === selectedValue && !option.disabled);
      setActiveIndex(index >= 0 ? index : Math.max(0, filtered.findIndex((option) => !option.disabled)));
    }, [filtered, selectedValue]);

    const commit = React.useCallback((next: string) => {
      const option = options.find((item) => item.value === next);
      if (option?.disabled) return;
      if (!isControlled) setInternalValue(next);
      const target = { value: next, name: name ?? "" } as HTMLSelectElement;
      onChange?.({ target, currentTarget: target } as React.ChangeEvent<HTMLSelectElement>);
      setOpen(false);
      setQuery("");
      requestAnimationFrame(() => triggerRef.current?.focus());
    }, [isControlled, name, onChange, options]);

    const optionVirtualizer = useVirtualizer({
      count: loading ? 0 : filtered.length,
      getScrollElement: () => listRef.current,
      observeElementRect: (instance, callback) =>
        observeElementRect(instance, (rect) => callback({
          width: rect.width || 220,
          height: rect.height || 256,
        })),
      estimateSize: (index) => {
        const option = filtered[index];
        const showGroup = Boolean(
          option?.group && (index === 0 || filtered[index - 1]?.group !== option.group)
        );
        return showGroup ? 52 : 32;
      },
      getItemKey: (index) => {
        const option = filtered[index];
        return option ? `${option.value}-${option.index}` : index;
      },
      overscan: 6,
      initialRect: { width: 220, height: 256 },
    });

    const move = React.useCallback((direction: 1 | -1) => {
      if (!filtered.length) return;
      let next = activeIndex;
      for (let count = 0; count < filtered.length; count += 1) {
        next = (next + direction + filtered.length) % filtered.length;
        if (!filtered[next].disabled) {
          setActiveIndex(next);
          optionVirtualizer.scrollToIndex(next, { align: "auto" });
          return;
        }
      }
    }, [activeIndex, filtered, optionVirtualizer]);

    const popup = open && mounted ? createPortal(
      <div
        ref={popupRef}
        className="fixed z-[100] overflow-hidden rounded-md border border-border bg-popover text-popover-foreground shadow-2xl"
        style={{ top: position.top, left: position.left, width: position.width }}
        data-side={position.above ? "top" : "bottom"}
      >
        <div className="relative border-b border-border p-1.5">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            ref={searchRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") { event.preventDefault(); move(1); }
              else if (event.key === "ArrowUp") { event.preventDefault(); move(-1); }
              else if (event.key === "Home") { event.preventDefault(); setActiveIndex(0); }
              else if (event.key === "End") { event.preventDefault(); setActiveIndex(Math.max(0, filtered.length - 1)); }
              else if (event.key === "Enter") {
                event.preventDefault();
                const option = filtered[activeIndex];
                if (option) commit(option.value);
              } else if (event.key === "Escape") {
                event.preventDefault(); setOpen(false); setQuery(""); triggerRef.current?.focus();
              } else if (event.key === "Tab") setOpen(false);
            }}
            placeholder={searchPlaceholder}
            role="combobox"
            aria-controls={listboxId}
            aria-expanded="true"
            aria-activedescendant={filtered[activeIndex] ? `${listboxId}-option-${activeIndex}` : undefined}
            className="h-8 w-full rounded border border-input bg-background pl-8 pr-7 text-xs outline-none focus:ring-1 focus:ring-ring"
          />
          {query && <button type="button" onClick={() => setQuery("")} className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground" aria-label="Clear search"><X className="h-3.5 w-3.5" /></button>}
        </div>
        <div
          ref={listRef}
          data-testid="select-options-scroll"
          id={listboxId}
          role="listbox"
          aria-label={ariaProps["aria-label"] ?? "Options"}
          className="max-h-64 overflow-y-auto overscroll-contain p-1"
        >
          {loading ? (
            <div className="flex items-center justify-center gap-2 px-3 py-6 text-xs text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Loading options…</div>
          ) : filtered.length === 0 ? (
            <p className="px-3 py-6 text-center text-xs text-muted-foreground">{emptyMessage}</p>
          ) : (
            <div className="relative w-full" style={{ height: optionVirtualizer.getTotalSize() }}>
              {optionVirtualizer.getVirtualItems().map((virtualItem) => {
                const option = filtered[virtualItem.index];
                if (!option) return null;
                const showGroup = Boolean(
                  option.group
                  && (virtualItem.index === 0 || filtered[virtualItem.index - 1]?.group !== option.group)
                );
                return (
                  <div
                    key={virtualItem.key}
                    className="absolute left-0 top-0 w-full"
                    style={{ transform: `translateY(${virtualItem.start}px)` }}
                  >
                    {showGroup && <div className="px-2 py-1 text-[9px] font-semibold uppercase tracking-wide text-muted-foreground">{option.group}</div>}
                    <button
                      id={`${listboxId}-option-${virtualItem.index}`}
                      type="button"
                      role="option"
                      aria-selected={option.value === selectedValue}
                      disabled={option.disabled}
                      onMouseEnter={() => setActiveIndex(virtualItem.index)}
                      onClick={() => commit(option.value)}
                      className={cn(
                        "flex h-8 w-full items-center rounded px-2 text-left text-xs outline-none",
                        virtualItem.index === activeIndex && "bg-accent text-accent-foreground",
                        option.disabled && "cursor-not-allowed opacity-50"
                      )}
                    >
                      <Check className={cn("mr-2 h-3.5 w-3.5 shrink-0", option.value === selectedValue ? "opacity-100" : "opacity-0")} />
                      <span className="min-w-0 flex-1 truncate" title={option.label}>{option.label || "(empty)"}</span>
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>,
      document.body
    ) : null;

    return (
      <div className="relative min-w-0">
        <select
          ref={forwardedRef}
          value={selectedValue}
          onChange={() => undefined}
          name={name}
          required={required}
          form={form}
          disabled={disabled}
          tabIndex={-1}
          aria-hidden="true"
          className="pointer-events-none absolute h-px w-px opacity-0"
        >
          <option value={selectedValue}>{selected?.label ?? ""}</option>
        </select>
        <button
          ref={triggerRef}
          type="button"
          id={id}
          role="combobox"
          aria-controls={listboxId}
          aria-expanded={open}
          aria-haspopup="listbox"
          aria-label={ariaProps["aria-label"]}
          aria-describedby={ariaProps["aria-describedby"]}
          disabled={disabled}
          title={title}
          autoFocus={autoFocus}
          onFocus={(event) => onFocus?.(event as unknown as React.FocusEvent<HTMLSelectElement>)}
          onClick={() => { setOpen((current) => !current); setQuery(""); }}
          onKeyDown={(event) => {
            if (open && (event.key === "Enter" || event.key === " ")) {
              event.preventDefault();
              const option = filtered[activeIndex];
              if (option) commit(option.value);
            } else if (open && event.key === "ArrowDown") {
              event.preventDefault(); move(1);
            } else if (open && event.key === "ArrowUp") {
              event.preventDefault(); move(-1);
            } else if (open && event.key === "Escape") {
              event.preventDefault(); setOpen(false); setQuery("");
            } else if (["ArrowDown", "ArrowUp", "Enter", " "].includes(event.key)) {
              event.preventDefault(); setOpen(true); setQuery("");
            } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
              setOpen(true); setQuery(event.key);
            }
          }}
          className={cn(
            "flex h-9 w-full items-center rounded-md border border-input bg-transparent px-3 py-1 text-left text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50",
            className
          )}
        >
          <span className={cn("min-w-0 flex-1 truncate", !selected && "text-muted-foreground")}>
            {selected?.label || "Select an option"}
          </span>
          {clearable && selectedValue && !disabled ? (
            <span
              role="button"
              aria-label="Clear selection"
              tabIndex={-1}
              onClick={(event) => { event.stopPropagation(); commit(""); }}
              className="mr-1 rounded text-muted-foreground hover:text-foreground"
            ><X className="h-3.5 w-3.5" /></span>
          ) : null}
          <ChevronDown className={cn("h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} />
        </button>
        {popup}
      </div>
    );
  }
);
Select.displayName = "Select";
