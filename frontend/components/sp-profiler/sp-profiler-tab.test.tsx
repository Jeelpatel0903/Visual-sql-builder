import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type {
  ProfileOperation,
  ProfilerPreflightResult,
  ProfilerRun,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";
import SpProfilerTab from "./sp-profiler-tab";
import ProfilerTimeline from "./profiler-timeline";

function preflight(safe: boolean): ProfilerPreflightResult {
  return {
    preflight_id: safe ? "ready" : "needs-parameter",
    expires_at: "2099-01-01T00:00:00Z",
    request_hash: "hash",
    object_name: "dbo.ProfileMe",
    source_kind: "catalog",
    definition_hash: "a".repeat(64),
    database: "Sales",
    server: "sql01",
    environment: "test",
    safe_to_run: safe,
    rollback_available: true,
    confirmation_required: false,
    resolved_tier: "plan",
    capabilities: {
      engine: "sqlserver",
      edition: "Developer Edition",
      product_version: "16.0",
      engine_edition: 3,
      platform: "sqlserver",
      highest_tier: "plan",
      actual_plans: { available: true, reason: "" },
      live_profiles: { available: false, reason: "permission" },
      extended_events: { available: false, reason: "permission" },
      execute_draft: { available: true, reason: "" },
      limitations: [],
    },
    parameters: [{
      name: "@TenantId",
      data_type: "int",
      has_default: false,
      is_output: false,
      is_readonly: false,
      required: true,
      table_columns: [],
    }],
    statements: [],
    offset_map: [],
    diagnostics: safe ? [] : [{
      code: "MISSING_PARAMETER",
      severity: "error",
      message: "Required parameter @TenantId is missing.",
      remediation: "Enter a value.",
    }],
  };
}

const operation: ProfileOperation = {
  id: "operation-1",
  run_id: "run-1",
  sequence: 1,
  statement_id: "stmt-1",
  kind: "query",
  label: "SELECT Orders",
  sql_text: "SELECT * FROM dbo.Orders",
  span: {
    start_line: 1,
    start_column: 1,
    end_line: 1,
    end_column: 25,
    start_offset: 0,
    length: 24,
  },
  start_offset_ms: 2,
  duration_ms: 8,
  exclusive_ms: 8,
  percent_total: 80,
  execution_count: 1,
  status: "completed",
  metrics: {
    duration: {
      value: 8,
      unit: "ms",
      provenance: "measured",
      scope: "statement",
    },
  },
};

function metric(value: number, unit: string) {
  return {
    value,
    unit,
    provenance: "measured" as const,
    scope: "run",
  };
}

const completedRun: ProfilerRun = {
  id: "run-1",
  status: "completed",
  object_name: "dbo.ProfileMe",
  source_kind: "catalog",
  definition_hash: "a".repeat(64),
  server: "sql01",
  database: "Sales",
  environment: "test",
  execution_mode: "rollback",
  requested_tier: "auto",
  capture_tier: "plan",
  partial: false,
  progress: 1,
  phase: "complete",
  message: "Profile complete",
  error_code: "",
  created_at: "2026-07-28T10:00:00Z",
  started_at: "2026-07-28T10:00:00Z",
  completed_at: "2026-07-28T10:00:01Z",
  total_elapsed: metric(125, "ms"),
  cpu_time: metric(80, "ms"),
  wait_time: metric(20, "ms"),
  logical_reads: metric(450, "pages"),
  physical_reads: metric(0, "pages"),
  writes: metric(0, "pages"),
  memory: metric(512, "KiB"),
  rows_returned: metric(10, "rows"),
  rows_affected: metric(0, "rows"),
  statement_count: 1,
  warning_count: 0,
  error_count: 0,
  most_expensive_operation: "SELECT Orders",
  server_execution_ms: 120,
  client_drain_ms: 5,
  transaction_outcome: "rolled_back",
  unattributed_ms: 0,
  overhead: {},
  capabilities: {},
  notes: "",
  labels: [],
};

describe("Stored Procedure Profiler workspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useConnectionStore.setState({
      sessionId: "session-one",
      server: "sql01",
      database: "Sales",
      environment: "test",
      databases: ["Sales"],
      sessionHydrated: true,
      needsResume: false,
    });
    useSchemaStore.setState({
      schema: {
        database: "Sales",
        tables: [],
        foreign_keys: [],
        procedures: [{ schema: "dbo", name: "ProfileMe" }],
      },
      schemaSessionId: "session-one",
    });
    vi.spyOn(api, "profilerHistory").mockResolvedValue({
      items: [],
      total: 0,
      next_cursor: null,
    });
  });

  afterEach(() => cleanup());

  it("renders safely before the procedure catalogue has loaded", async () => {
    useSchemaStore.setState({ schema: null, schemaSessionId: null });

    render(<SpProfilerTab />);

    expect(screen.getByText("Stored Procedure Profiler")).toBeInTheDocument();
    expect(screen.getByLabelText("Catalog stored procedure")).toBeInTheDocument();
    expect(screen.getByText(/parameters load automatically/)).toBeInTheDocument();
    expect(await screen.findByText(/Choose a procedure on the left/)).toBeInTheDocument();
  });

  it("uses parser/catalog parameter metadata before enabling a run", async () => {
    const preflightRequest = vi.spyOn(api, "profilerPreflight")
      .mockResolvedValueOnce(preflight(false))
      .mockResolvedValueOnce(preflight(true));
    vi.spyOn(api, "createProfilerRun").mockResolvedValue(completedRun);
    render(<SpProfilerTab />);

    fireEvent.click(screen.getByLabelText("Catalog stored procedure"));
    fireEvent.click(await screen.findByRole("option", { name: "dbo.ProfileMe" }));

    expect(await screen.findByText("This procedure needs attention")).toBeInTheDocument();
    expect(screen.getByText("MISSING_PARAMETER")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Value for @TenantId"), {
      target: { value: "42" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run and show profile" }));

    expect(await screen.findByRole("button", { name: "Overview" })).toBeInTheDocument();
    expect(preflightRequest.mock.calls[1][1].parameters).toEqual([
      { name: "@TenantId", value: 42 },
    ]);
  });

  it("blocks profiling visibly for an unclassified connection", async () => {
    useConnectionStore.setState({ environment: "unclassified" });
    render(<SpProfilerTab />);

    expect(screen.getByText("UNCLASSIFIED")).toBeInTheDocument();
    expect(screen.getByText(/Classify the connection/)).toBeInTheDocument();
    expect(screen.getByText(/parameters load automatically/)).toBeInTheDocument();
  });

  it("starts from one primary action and opens a plain-language overview", async () => {
    vi.spyOn(api, "profilerPreflight")
      .mockResolvedValueOnce(preflight(false))
      .mockResolvedValueOnce(preflight(true));
    vi.spyOn(api, "createProfilerRun").mockResolvedValue(completedRun);
    render(<SpProfilerTab />);

    fireEvent.click(screen.getByLabelText("Catalog stored procedure"));
    fireEvent.click(await screen.findByRole("option", { name: "dbo.ProfileMe" }));
    fireEvent.change(await screen.findByLabelText("Value for @TenantId"), {
      target: { value: "42" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run and show profile" }));

    expect(await screen.findByRole("button", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page"
    );
    expect(screen.getByText("Total time")).toBeInTheDocument();
    expect(screen.getByText("Time breakdown")).toBeInTheDocument();
    expect(screen.getByText("No important bottleneck was detected")).toBeInTheDocument();
    expect(screen.getAllByText("Profile complete").length).toBeGreaterThan(0);
  });

  it("offers keyboard navigation and an accessible table for the canvas timeline", () => {
    const context = {
      scale: vi.fn(),
      clearRect: vi.fn(),
      fillRect: vi.fn(),
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      stroke: vi.fn(),
      fillText: vi.fn(),
      set font(_value: string) {},
      set textBaseline(_value: string) {},
      set fillStyle(_value: string) {},
      set strokeStyle(_value: string) {},
    };
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(
      context as unknown as CanvasRenderingContext2D
    );
    const selected = vi.fn();
    render(
      <ProfilerTimeline
        operations={[operation]}
        selectedId={null}
        onSelect={selected}
      />
    );

    fireEvent.keyDown(
      screen.getByRole("application", { name: /Virtualized profiler timeline/ }),
      { key: "ArrowDown" }
    );
    expect(selected).toHaveBeenCalledWith(operation);
    fireEvent.click(screen.getByText("Accessible table equivalent"));
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("SELECT Orders")).toBeInTheDocument();
  });
});
