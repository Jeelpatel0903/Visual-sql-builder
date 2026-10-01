"use client";

import * as React from "react";
import { Plus, Save, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  deleteParameterPreset,
  loadParameterPresets,
  saveParameterPreset,
} from "@/lib/feature-storage";
import type { ParameterPreset } from "@/lib/types";

export type ParameterEditorValue = string | string[] | null;

export interface ParameterEditorItem {
  name: string;
  dataType: string;
  defaultValue?: string | null;
  isOutput?: boolean;
  required?: boolean;
  editor?: "auto" | "list" | "json";
  jsonPlaceholder?: string;
  detail?: string;
}

function splitListValues(raw: string): string[] {
  const values = raw
    .split(/[\s,;\r\n]+/)
    .map((value) => value.trim())
    .filter(Boolean);
  return values.length > 0 ? values : [""];
}

function cleanListValues(values: string[]): string[] {
  return values.map((value) => value.trim()).filter(Boolean);
}

function isNullDefault(value?: string | null): boolean {
  return value == null || value.trim().toUpperCase() === "NULL";
}

function isListParameter(parameter: ParameterEditorItem): boolean {
  if (parameter.editor) return parameter.editor === "list";
  const dataType = parameter.dataType.toLowerCase();
  const name = parameter.name.toLowerCase();
  return (
    dataType.includes("readonly")
    || dataType.includes("xml")
    || dataType.includes("json")
    || dataType.includes("list")
    || dataType.includes("varchar(max)")
    || dataType.includes("nvarchar(max)")
    || dataType.includes("text")
    || dataType.includes("table")
    || name.includes("idlist")
    || name.endsWith("ids")
  );
}

function isBooleanType(dataType: string): boolean {
  return dataType.toLowerCase().includes("bit");
}

function isNumericType(dataType: string): boolean {
  return /\b(bigint|int|smallint|tinyint|decimal|numeric|float|real|money)\b/i.test(
    dataType
  );
}

export function parameterDefaultValue(
  parameter: ParameterEditorItem
): ParameterEditorValue {
  if (isListParameter(parameter)) {
    return isNullDefault(parameter.defaultValue)
      ? [""]
      : splitListValues(String(parameter.defaultValue));
  }
  return isNullDefault(parameter.defaultValue)
    ? ""
    : String(parameter.defaultValue);
}

export function initialParameterValues(
  parameters: ParameterEditorItem[]
): Record<string, ParameterEditorValue> {
  return Object.fromEntries(
    parameters.map((parameter) => [
      parameter.name,
      parameterDefaultValue(parameter),
    ])
  );
}

export function serialiseParameterValues(
  parameters: ParameterEditorItem[],
  values: Record<string, ParameterEditorValue>
): Record<string, string | string[] | null> {
  const result: Record<string, string | string[] | null> = {};
  for (const parameter of parameters) {
    if (!Object.prototype.hasOwnProperty.call(values, parameter.name)) continue;
    const value = values[parameter.name];
    result[parameter.name] = Array.isArray(value)
      ? cleanListValues(value)
      : value === ""
        ? null
        : value;
  }
  return result;
}

function ListValueEditor({
  value,
  onChange,
}: {
  value: ParameterEditorValue;
  onChange: (value: string[]) => void;
}) {
  const rows = Array.isArray(value)
    ? value
    : splitListValues(String(value ?? ""));

  function updateRow(index: number, next: string) {
    onChange(rows.map((row, rowIndex) => rowIndex === index ? next : row));
  }

  function addRow() {
    onChange([...rows, ""]);
  }

  function removeRow(index: number) {
    const next = rows.filter((_, rowIndex) => rowIndex !== index);
    onChange(next.length ? next : [""]);
  }

  function handlePaste(
    event: React.ClipboardEvent<HTMLInputElement>,
    index: number
  ) {
    const parts = splitListValues(event.clipboardData.getData("text"));
    if (parts.length <= 1) return;
    event.preventDefault();
    onChange([...rows.slice(0, index), ...parts, ...rows.slice(index + 1)]);
  }

  return (
    <div className="space-y-2 rounded-md border border-border bg-card/50 p-2">
      <div className="grid gap-2 sm:grid-cols-2">
        {rows.map((row, index) => (
          <div key={index} className="flex items-center gap-1.5">
            <Input
              aria-label={`List value ${index + 1}`}
              value={row}
              onChange={(event) => updateRow(index, event.target.value)}
              onPaste={(event) => handlePaste(event, index)}
              placeholder={`Value ${index + 1}`}
              className="h-8 font-mono text-sm"
            />
            <Button
              type="button"
              size="icon"
              variant="ghost"
              className="h-8 w-8 shrink-0"
              onClick={() => removeRow(index)}
              title="Remove value"
            >
              <Trash2 className="h-3.5 w-3.5 text-muted-foreground" />
            </Button>
          </div>
        ))}
      </div>
      <Button
        type="button"
        size="sm"
        variant="outline"
        className="h-7 gap-1.5 text-xs"
        onClick={addRow}
      >
        <Plus className="h-3.5 w-3.5" />
        Add value
      </Button>
    </div>
  );
}

export default function SpParameterEditor({
  parameters,
  objectName,
  values,
  onValuesChange,
  showPresets = true,
}: {
  parameters: ParameterEditorItem[];
  objectName: string;
  values: Record<string, ParameterEditorValue>;
  onValuesChange: (values: Record<string, ParameterEditorValue>) => void;
  showPresets?: boolean;
}) {
  const [presets, setPresets] = React.useState<ParameterPreset[]>([]);

  React.useEffect(() => {
    setPresets(showPresets && objectName ? loadParameterPresets(objectName) : []);
  }, [objectName, showPresets]);

  function setValue(name: string, value: ParameterEditorValue) {
    onValuesChange({ ...values, [name]: value });
  }

  function handleSavePreset() {
    const name = window.prompt("Preset name", "Current values");
    if (!name?.trim() || !objectName) return;
    saveParameterPreset(
      objectName,
      name.trim(),
      serialiseParameterValues(parameters, values)
    );
    setPresets(loadParameterPresets(objectName));
  }

  function handleLoadPreset(preset: ParameterPreset) {
    onValuesChange({ ...values, ...preset.values });
  }

  function handleDeletePreset(id: string) {
    deleteParameterPreset(objectName, id);
    setPresets(loadParameterPresets(objectName));
  }

  const inputParameters = parameters.filter((parameter) => !parameter.isOutput);
  const outputParameters = parameters.filter((parameter) => parameter.isOutput);

  return (
    <div className="space-y-3">
      {showPresets && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-card/50 p-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-7 gap-1.5 text-xs"
            onClick={handleSavePreset}
            disabled={!objectName}
          >
            <Save className="h-3.5 w-3.5" />
            Save preset
          </Button>
          {presets.length > 0 && (
            <Select
              aria-label="Load parameter preset"
              className="h-7 min-w-0 flex-1 rounded-md border border-input bg-background px-2 text-xs"
              value=""
              onChange={(event) => {
                const preset = presets.find(
                  (item) => item.id === event.target.value
                );
                if (preset) handleLoadPreset(preset);
              }}
            >
              <option value="">Load parameter preset...</option>
              {presets.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.name}
                </option>
              ))}
            </Select>
          )}
          {presets[0] && (
            <Button
              type="button"
              size="icon"
              variant="ghost"
              className="h-7 w-7"
              onClick={() => handleDeletePreset(presets[0].id)}
              title={`Delete latest preset: ${presets[0].name}`}
            >
              <Trash2 className="h-3.5 w-3.5 text-muted-foreground" />
            </Button>
          )}
        </div>
      )}

      {inputParameters.length === 0 && (
        <p className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">
          No input parameters.
        </p>
      )}

      {inputParameters.map((parameter) => (
        <div
          key={parameter.name}
          className="space-y-1.5 rounded-md border border-border p-2"
        >
          <Label className="flex flex-wrap items-center gap-1.5 text-xs font-medium">
            <span className="font-mono text-violet-400">{parameter.name}</span>
            <span className="text-muted-foreground">{parameter.dataType}</span>
            {isListParameter(parameter) && (
              <Badge variant="outline" className="py-0 text-[10px]">list</Badge>
            )}
            {parameter.editor === "json" && (
              <Badge variant="outline" className="py-0 text-[10px]">table</Badge>
            )}
            {parameter.required && (
              <Badge variant="outline" className="py-0 text-[10px]">required</Badge>
            )}
            {parameter.defaultValue != null && (
              <Badge variant="outline" className="py-0 text-[10px]">
                default: {parameter.defaultValue}
              </Badge>
            )}
          </Label>

          {parameter.editor === "json" ? (
            <Textarea
              aria-label={`Value for ${parameter.name}`}
              className="min-h-24 font-mono text-[11px]"
              placeholder={parameter.jsonPlaceholder ?? '[{"Column": "value"}]'}
              value={String(values[parameter.name] ?? "")}
              onChange={(event) => setValue(parameter.name, event.target.value)}
            />
          ) : isListParameter(parameter) ? (
            <ListValueEditor
              value={values[parameter.name] ?? [""]}
              onChange={(next) => setValue(parameter.name, next)}
            />
          ) : isBooleanType(parameter.dataType) ? (
            <label className="flex h-9 items-center gap-2 rounded-md border border-input px-3 text-sm">
              <input
                aria-label={`Value for ${parameter.name}`}
                type="checkbox"
                checked={
                  values[parameter.name] === "1"
                  || values[parameter.name] === "true"
                }
                onChange={(event) => setValue(
                  parameter.name,
                  event.target.checked ? "1" : "0"
                )}
                className="h-4 w-4 accent-primary"
              />
              True / false
            </label>
          ) : (
            <Input
              aria-label={`Value for ${parameter.name}`}
              type={isNumericType(parameter.dataType) ? "number" : "text"}
              inputMode={isNumericType(parameter.dataType) ? "numeric" : undefined}
              value={String(values[parameter.name] ?? "")}
              onChange={(event) => setValue(parameter.name, event.target.value)}
              placeholder={
                parameter.defaultValue != null
                  ? String(parameter.defaultValue)
                  : "NULL"
              }
              className="h-8 font-mono text-sm"
            />
          )}
          {parameter.detail && (
            <p className="text-[10px] text-muted-foreground">{parameter.detail}</p>
          )}
        </div>
      ))}

      {outputParameters.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Output params: {outputParameters.map((parameter) => parameter.name).join(", ")}
        </p>
      )}
    </div>
  );
}
