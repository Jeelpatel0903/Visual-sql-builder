import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type {
  AccuracyPreflightResponse,
  AccuracyRun,
  QueryDocumentV2,
  QueryDocumentValidateResponse,
} from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import QueryAccuracyPanel from "./query-accuracy-panel";

const source = "SELECT Id FROM sales.Orders";
const sourceHash = "f".repeat(64);
const phrase = "OBSERVE EXACT FFFFFFFFFFFF ON Sales";
const capturedAt = "2026-07-30T08:00:00Z";
const binding = {
  installation_id: "install-test",
  principal_key: "principal-test",
  server_key: "server-test",
  database_key: "database-test",
  server_name: "sql01.example.test",
  database_name: "Sales",
  permission_fingerprint: null,
  catalog_stamp: "catalog-test",
  environment: "test" as const,
};

const document: QueryDocumentV2 = {
  source_hash: sourceHash,
  statement_type: "SelectStatement",
  read_only: true,
  lossless: true,
  supports_visual_projection_edits: true,
  nodes: [],
  projections: [],
  joins: [],
  clauses: [],
  parameters: [],
};

const validation: QueryDocumentValidateResponse = {
  analyzer_version: "query-document-test-v2",
  success: true,
  source_hash: sourceHash,
  document,
  diagnostics: [],
  status: "verified",
  server_validated: true,
  output_columns: [{
    ordinal: 1,
    name: "Id",
    data_type: "int",
    is_nullable: false,
    source_schema: "sales",
    source_table: "Orders",
    source_column: "Id",
  }],
};

const preflight: AccuracyPreflightResponse = {
  preflight_id: "accuracy-preflight-test",
  gate_state: "passed_supported_checks",
  source_hash: sourceHash,
  consistency_mode: "exact",
  binding,
  context_generation: 2,
  analyzer_version: "query-document-test-v2",
  evidence: [],
  checks: [{
    code: "grain_key_coverage",
    status: "passed_supported",
    evidence_ids: [],
    limitations: ["Static key coverage is scoped."],
  }],
  joins: [],
  findings: [],
  coverage: {
    mode: "static",
    requested_checks: 1,
    passed_supported_checks: 1,
    warning_checks: 0,
    unresolved_checks: 0,
    classified_joins: 0,
    total_joins: 0,
    population_known: false,
  },
  runtime_observation: {
    supported: true,
    modes: ["static", "exact"],
    required_permissions: ["SELECT"],
    estimated_probe_count: 1,
    timeout_seconds: 17,
    reason: "One provider-owned aggregate-only exact grain probe is ready.",
    confirmation_required: true,
    confirmation_phrase: phrase,
  },
  limitations: [],
  created_at: capturedAt,
  expires_at: "2026-07-30T08:05:00Z",
};

const finished: AccuracyRun = {
  id: "accuracy-run-test",
  preflight_id: preflight.preflight_id,
  status: "succeeded",
  gate_state: "warning",
  source_hash: sourceHash,
  binding,
  context_generation: 2,
  grain_ordinals: [1],
  metrics: [{
    code: "duplicate_grain_groups",
    value: 2,
    unit: "groups",
    evidence_status: "observed_exact",
    limitations: [],
  }],
  coverage: {
    mode: "observed_exact",
    tested_rows: 10,
    population_known: true,
    completed_without_timeout: true,
    consistency_mode: "exact",
    captured_at: capturedAt,
  },
  no_row_values_returned: true,
  message: "Duplicate grain groups were observed.",
  error_code: "",
  created_at: capturedAt,
  completed_at: capturedAt,
  expires_at: "2026-07-30T08:15:00Z",
};

describe("QueryAccuracyPanel exact observation", () => {
  beforeEach(() => {
    useCanvasStore.getState().clearCanvas();
    useCanvasStore.setState({
      sql: source,
      draftSql: source,
      sqlDirty: false,
      consistencyMode: "exact",
      document,
      validation,
    });
    useConnectionStore.setState({
      sessionId: "session-test",
      server: "sql01.example.test",
      database: "Sales",
      environment: "test",
      contextGeneration: 2,
    });
  });

  afterEach(() => {
    cleanup();
    useCanvasStore.getState().clearCanvas();
    useConnectionStore.setState({ sessionId: null });
    vi.restoreAllMocks();
  });

  it("does not execute until the exact phrase is entered and shows only aggregates", async () => {
    const user = userEvent.setup();
    const preflightCall = vi.spyOn(api, "queryAccuracyPreflight")
      .mockResolvedValue(preflight);
    const confirmCall = vi.spyOn(api, "queryAccuracyConfirm")
      .mockResolvedValue({
        token: "confirmation-token-that-is-long-enough",
        expires_at: "2026-07-30T08:02:00Z",
      });
    const createCall = vi.spyOn(api, "queryAccuracyCreateRun")
      .mockResolvedValue(finished);

    render(<QueryAccuracyPanel />);
    await user.click(screen.getByRole("button", { name: /Query Accuracy Gate/i }));
    await user.click(screen.getByRole("combobox", { name: "Accuracy evidence mode" }));
    await user.click(screen.getByRole("option", { name: "Exact covered-grain observation" }));
    await user.click(screen.getByRole("checkbox", { name: "expected grain" }));
    await user.click(screen.getByRole("button", { name: "Preflight exact observation" }));

    await waitFor(() => expect(preflightCall).toHaveBeenCalledTimes(1));
    expect(preflightCall.mock.calls[0][1].intent).toMatchObject({
      expected_grain_ordinals: [1],
      observation_mode: "exact",
    });
    expect(confirmCall).not.toHaveBeenCalled();
    expect(createCall).not.toHaveBeenCalled();
    expect(screen.getByText(phrase)).toBeInTheDocument();
    const start = screen.getByRole("button", { name: "Confirm and observe" });
    expect(start).toBeDisabled();

    await user.type(
      screen.getByRole("textbox", {
        name: "Exact observation confirmation phrase",
      }),
      phrase
    );
    expect(start).toBeEnabled();
    await user.click(start);

    await waitFor(() => expect(createCall).toHaveBeenCalledTimes(1));
    expect(confirmCall).toHaveBeenCalledWith(
      "session-test",
      { preflight_id: preflight.preflight_id, phrase }
    );
    expect(createCall.mock.calls[0][1]).toMatchObject({
      preflight_id: preflight.preflight_id,
      confirmation_token: "confirmation-token-that-is-long-enough",
      source_hash: sourceHash,
      intent: {
        expected_grain_ordinals: [1],
        observation_mode: "exact",
      },
    });
    expect(await screen.findByText("2 groups")).toBeInTheDocument();
    expect(screen.getByText(/No row values were returned/)).toBeInTheDocument();
    expect(screen.queryByText(source)).not.toBeInTheDocument();
  });

  it("clears an exact preflight when the validated source identity changes", async () => {
    vi.spyOn(api, "queryAccuracyPreflight").mockResolvedValue(preflight);
    const user = userEvent.setup();
    render(<QueryAccuracyPanel />);
    await user.click(screen.getByRole("button", { name: /Query Accuracy Gate/i }));
    await user.click(screen.getByRole("button", { name: "Run static preflight" }));
    expect(await screen.findByText("static/catalog evidence")).toBeInTheDocument();

    act(() => useCanvasStore.setState({
      document: { ...document, source_hash: "e".repeat(64) },
    }));
    await waitFor(() => expect(
      screen.queryByText("static/catalog evidence")
    ).not.toBeInTheDocument());
  });
});
