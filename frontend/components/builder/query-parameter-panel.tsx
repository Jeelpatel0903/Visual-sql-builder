"use client";

import * as React from "react";
import { AlertTriangle, Braces, CheckCircle2, Loader2, MapPin } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  QueryParameterDefinition,
  QueryParameterSqlName,
} from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import {
  canonicalParameterName,
  useParameterStore,
} from "@/stores/parameter-store";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import ParameterProfileManager from "@/components/builder/parameter-profile-manager";

const SQL_TYPES: QueryParameterSqlName[] = [
  "nvarchar", "varchar", "nchar", "char",
  "tinyint", "smallint", "int", "bigint",
  "decimal", "numeric", "money", "smallmoney",
  "real", "float", "bit",
  "date", "time", "smalldatetime", "datetime", "datetime2",
  "datetimeoffset", "uniqueidentifier", "varbinary", "binary",
];

function nextType(
  definition: QueryParameterDefinition,
  sqlName: QueryParameterSqlName
) {
  const sized = ["varchar", "nvarchar", "char", "nchar", "binary", "varbinary"];
  const exact = ["decimal", "numeric"];
  return {
    ...definition.type,
    sql_name: sqlName,
    length: sized.includes(sqlName)
      ? (definition.type.length ?? (sqlName.startsWith("n") ? 4000 : 8000))
      : null,
    precision: exact.includes(sqlName) ? (definition.type.precision ?? 18) : null,
    scale: exact.includes(sqlName) ? (definition.type.scale ?? 2) : null,
  };
}

export default function QueryParameterPanel() {
  const document = useCanvasStore((state) => state.document);
  const sql = useCanvasStore((state) => state.sql);
  const sqlDirty = useCanvasStore((state) => state.sqlDirty);
  const consistencyMode = useCanvasStore((state) => state.consistencyMode);
  const sessionId = useConnectionStore((state) => state.sessionId);
  const contextGeneration = useConnectionStore((state) => state.contextGeneration);
  const definitions = useParameterStore((state) => state.definitions);
  const values = useParameterStore((state) => state.values);
  const validationMessage = useParameterStore((state) => state.validationMessage);
  const [expanded, setExpanded] = React.useState(true);
  const [validating, setValidating] = React.useState(false);
  const priorGeneration = React.useRef(contextGeneration);
  const references = React.useMemo(
    () => document?.parameters.filter((item) => item.external) ?? [],
    [document?.parameters]
  );

  React.useEffect(() => {
    useParameterStore.getState().syncReferences(references);
  }, [references]);

  React.useEffect(() => {
    if (priorGeneration.current !== contextGeneration) {
      useParameterStore.getState().clearTransientValues();
      priorGeneration.current = contextGeneration;
    }
  }, [contextGeneration]);

  if (references.length === 0) return null;

  const validate = async () => {
    if (!sessionId || !sql || sqlDirty) {
      useParameterStore.getState().setValidationMessage(
        "Apply the current SQL before validating parameter definitions."
      );
      return;
    }
    setValidating(true);
    try {
      const response = await api.validateQueryParameters(sessionId, {
        sql,
        definitions,
        values,
        consistency_mode: consistencyMode,
      });
      useParameterStore.getState().setValidationMessage(
        response.success
          ? `Database verified ${response.marker_count} positional binding(s). Runtime values remain memory-only.`
          : response.diagnostics[0]?.message || "Parameter validation is unresolved."
      );
    } catch (error) {
      useParameterStore.getState().setValidationMessage(
        error instanceof ApiError ? error.message : "Parameter validation failed."
      );
    } finally {
      setValidating(false);
    }
  };

  return (
    <section className="shrink-0 border-b border-border bg-card/40" aria-label="Typed query parameters">
      <button
        type="button"
        className="flex w-full items-center gap-2 px-2 py-1 text-left text-[11px] font-medium"
        onClick={() => setExpanded((value) => !value)}
        aria-expanded={expanded}
      >
        <Braces className="h-3 w-3" />
        Typed parameters
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">{references.length}</Badge>
        <span className="ml-auto text-muted-foreground">{expanded ? "Hide" : "Show"}</span>
      </button>
      {expanded && (
        <div className="max-h-64 overflow-auto border-t border-border">
          {definitions.map((definition) => {
            const canonical = canonicalParameterName(definition.name);
            const submitted = values[canonical] ?? { state: "unset" as const };
            const reference = references.find(
              (item) => item.canonical_name === canonical
            );
            const isSized = ["varchar", "nvarchar", "char", "nchar", "binary", "varbinary"].includes(definition.type.sql_name);
            const isExact = ["decimal", "numeric"].includes(definition.type.sql_name);
            return (
              <div key={definition.id} className="grid items-center gap-1 border-b border-border/60 px-2 py-1.5 text-[11px] last:border-0 md:grid-cols-[minmax(100px,0.7fr)_minmax(100px,0.8fr)_minmax(120px,1.3fr)_auto]">
                <div className="min-w-0">
                  <p className="truncate font-mono font-semibold">{definition.name}</p>
                  <button
                    type="button"
                    className="flex items-center gap-1 text-[10px] text-muted-foreground hover:text-foreground"
                    onClick={() => {
                      const span = reference?.occurrences[0]?.span;
                      if (span) window.dispatchEvent(new CustomEvent(
                        "vsb:navigate-sql-span",
                        { detail: { start: span.start_offset, length: span.length } }
                      ));
                    }}
                  >
                    <MapPin className="h-2.5 w-2.5" />
                    {reference?.occurrences.length ?? 0} use(s) · {reference?.contexts.join(", ")}
                  </button>
                </div>
                <div className="flex min-w-0 gap-1">
                  <Select
                    aria-label={`${definition.name} SQL type`}
                    className="h-6 min-w-0 flex-1 rounded border border-border bg-background px-1"
                    value={definition.type.sql_name}
                    onChange={(event) => useParameterStore.getState().updateDefinition(
                      definition.id,
                      {
                        type: nextType(
                          definition,
                          event.target.value as QueryParameterSqlName
                        ),
                      }
                    )}
                  >
                    {SQL_TYPES.map((name) => <option key={name} value={name}>{name}</option>)}
                  </Select>
                  {isSized && (
                    <Input
                      aria-label={`${definition.name} length`}
                      type="number"
                      min={1}
                      max={8000}
                      value={definition.type.length ?? ""}
                      onChange={(event) => useParameterStore.getState().updateDefinition(
                        definition.id,
                        { type: { ...definition.type, length: Number(event.target.value) } }
                      )}
                      className="h-6 w-16 px-1"
                    />
                  )}
                  {isExact && (
                    <>
                      <Input
                        aria-label={`${definition.name} precision`}
                        type="number"
                        min={1}
                        max={38}
                        value={definition.type.precision ?? ""}
                        onChange={(event) => useParameterStore.getState().updateDefinition(
                          definition.id,
                          { type: { ...definition.type, precision: Number(event.target.value) } }
                        )}
                        className="h-6 w-12 px-1"
                      />
                      <Input
                        aria-label={`${definition.name} scale`}
                        type="number"
                        min={0}
                        max={38}
                        value={definition.type.scale ?? ""}
                        onChange={(event) => useParameterStore.getState().updateDefinition(
                          definition.id,
                          { type: { ...definition.type, scale: Number(event.target.value) } }
                        )}
                        className="h-6 w-12 px-1"
                      />
                    </>
                  )}
                </div>
                <div className="flex min-w-0 items-center gap-1">
                  <Input
                    aria-label={`${definition.name} value`}
                    type={definition.sensitive ? "password" : "text"}
                    autoComplete="off"
                    value={
                      submitted.state === "value"
                        ? definition.is_list
                          ? (Array.isArray(submitted.value) ? submitted.value.join("\n") : "")
                          : String(submitted.value ?? "")
                        : ""
                    }
                    placeholder={
                      submitted.state === "null"
                        ? "NULL"
                        : definition.is_list
                          ? "one value per line"
                          : "unset"
                    }
                    disabled={submitted.state === "null"}
                    onChange={(event) => useParameterStore.getState().setValue(
                      definition.name,
                      {
                        state: "value",
                        value: definition.is_list
                          ? event.target.value.split(/\r?\n/)
                          : event.target.value,
                      }
                    )}
                    className="h-6 min-w-0 flex-1"
                  />
                  {definition.nullable && (
                    <label className="flex items-center gap-1 whitespace-nowrap text-[10px]">
                      <input
                        type="checkbox"
                        checked={submitted.state === "null"}
                        onChange={(event) => useParameterStore.getState().setValue(
                          definition.name,
                          event.target.checked
                            ? { state: "null" }
                            : { state: "unset" }
                        )}
                      />
                      NULL
                    </label>
                  )}
                </div>
                <div className="flex items-center justify-end gap-2 whitespace-nowrap text-[10px]">
                  <label><input type="checkbox" checked={definition.is_list} onChange={(event) => useParameterStore.getState().updateDefinition(definition.id, { is_list: event.target.checked })} /> list</label>
                  <label><input type="checkbox" checked={definition.sensitive} onChange={(event) => useParameterStore.getState().updateDefinition(definition.id, { sensitive: event.target.checked })} /> sensitive</label>
                  <label><input type="checkbox" checked={definition.nullable} onChange={(event) => useParameterStore.getState().updateDefinition(definition.id, { nullable: event.target.checked })} /> nullable</label>
                </div>
              </div>
            );
          })}
          <div className="flex items-center gap-2 border-t border-border px-2 py-1.5">
            <Button variant="outline" size="sm" className="h-6 gap-1 text-[11px]" onClick={() => void validate()} disabled={validating || sqlDirty || !sessionId}>
              {validating ? <Loader2 className="h-3 w-3 animate-spin" /> : <CheckCircle2 className="h-3 w-3" />}
              Validate definitions
            </Button>
            {validationMessage && (
              <p className="flex items-center gap-1 text-[10px] text-muted-foreground" role="status">
                <AlertTriangle className="h-3 w-3" />{validationMessage}
              </p>
            )}
            <ParameterProfileManager />
            <span className="ml-auto text-[10px] text-muted-foreground">
              Transient values stay memory-only; saved personal values are encrypted and always ODBC-bound.
            </span>
          </div>
        </div>
      )}
    </section>
  );
}
