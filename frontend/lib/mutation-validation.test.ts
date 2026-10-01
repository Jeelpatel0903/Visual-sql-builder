import { describe, expect, it } from "vitest";
import type { DataMutationColumn } from "@/lib/types";
import {
  validateMutationFilters,
  validateMutationValue,
} from "./mutation-validation";

const column = (
  name: string,
  dataType: string,
  patch: Partial<DataMutationColumn> = {}
): DataMutationColumn => ({
  name,
  data_type: dataType,
  is_nullable: false,
  max_length: null,
  numeric_precision: null,
  numeric_scale: null,
  is_identity: false,
  is_computed: false,
  is_generated: false,
  is_rowversion: false,
  editable: true,
  ...patch,
});

describe("data mutation validation", () => {
  it("validates SQL Server scalar constraints before preview", () => {
    expect(validateMutationValue("123", column("Count", "int"))).toBeNull();
    expect(validateMutationValue("12.345", column("Amount", "decimal", {
      numeric_precision: 5,
      numeric_scale: 2,
    }))).toContain("decimal places");
    expect(validateMutationValue("abcd", column("Code", "varchar", {
      max_length: 3,
    }))).toContain("maximum length");
    expect(validateMutationValue("maybe", column("Enabled", "bit"))).toContain("bit");
    expect(validateMutationValue("not-a-uuid", column("Id", "uniqueidentifier"))).toContain("uniqueidentifier");
    expect(validateMutationValue("0xABC", column("Payload", "varbinary"))).toContain("hexadecimal");
    expect(validateMutationValue("256", column("Tiny", "tinyint"))).toContain("range");
    expect(validateMutationValue("0xCAFE", column("Payload", "varbinary", {
      max_length: 1,
    }))).toContain("bytes");
    expect(validateMutationValue("2026-02-31", column("OnDate", "date"))).not.toBeNull();
  });

  it("requires complete validated predicates and validates every IN value", () => {
    const count = column("Count", "int");
    expect(validateMutationFilters([], [count])).toContain("Unrestricted");
    expect(validateMutationFilters([
      { column: "Count", operator: "BETWEEN", value: "1", value2: "", conjunction: "AND" },
    ], [count])).toContain("two values");
    expect(validateMutationFilters([
      { column: "Count", operator: "IN", value: "1, invalid", conjunction: "AND" },
    ], [count])).toContain("int");
    expect(validateMutationFilters([
      { column: "Count", operator: ">=", value: "10", conjunction: "AND" },
    ], [count])).toBeNull();
  });
});
