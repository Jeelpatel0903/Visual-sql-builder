import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AiGroundingSummary,
  AiModel,
  AiProviderProfile,
  AiReadQueryProposal,
} from "@/lib/types";

const apiMock = vi.hoisted(() => ({
  createAiProviderProfile: vi.fn(),
  aiModels: vi.fn(),
  updateAiPreferences: vi.fn(),
  testAiProviderProfile: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  api: apiMock,
  streamAiReadRun: vi.fn(),
  streamAiRun: vi.fn(),
}));

import {
  AssistantMessageContent,
  GroundingCard,
  isAiSendDisabled,
  isStreamCreatedConversation,
  ProviderSetupDialog,
  ReadApprovalDialog,
  ReadResultCard,
} from "./ai-assistant-tab";

const profile: AiProviderProfile = {
  id: "user-openai",
  name: "OpenAI override",
  provider: "openai",
  endpoint: "https://api.openai.com/v1",
  deployment: "",
  api_version: "",
  credential_source: "user",
  environment_managed: false,
  can_override: true,
  key_suffix: "1234",
  manual_model_ids: [],
  tested_manual_model_ids: [],
  test_status: "untested",
  test_message: "",
};

const models: AiModel[] = [
  {
    id: "gpt-4o",
    display_name: "gpt-4o",
    provider: "openai",
    profile_id: profile.id,
    text: true,
    streaming: true,
    structured_output: true,
    reasoning: true,
    source: "catalog",
    tested: true,
  },
  {
    id: "gpt-4-turbo",
    display_name: "gpt-4-turbo",
    provider: "openai",
    profile_id: profile.id,
    text: true,
    streaming: true,
    structured_output: true,
    reasoning: true,
    source: "catalog",
    tested: true,
  },
];

describe("AI provider onboarding", () => {
  beforeEach(() => {
    apiMock.createAiProviderProfile.mockReset().mockResolvedValue(profile);
    apiMock.aiModels.mockReset().mockResolvedValue(models);
    apiMock.updateAiPreferences.mockReset().mockResolvedValue({
      default_profile_id: profile.id,
      default_model_id: models[0].id,
    });
    apiMock.testAiProviderProfile.mockReset().mockResolvedValue({
      success: true,
      message: "Grounded protocol passed.",
      profile,
    });
  });

  it("saves credentials, discovers the live model catalog, and persists a default", async () => {
    const user = userEvent.setup();
    const onConfigured = vi.fn(async () => undefined);
    render(
      <ProviderSetupDialog
        open
        onOpenChange={vi.fn()}
        provider="openai"
        sessionId="session"
        environmentCredentialAvailable={false}
        onConfigured={onConfigured}
      />
    );

    await user.type(screen.getByLabelText("API key or token"), "sk-test");
    await user.click(screen.getByRole("button", { name: "Save key & discover models" }));

    expect(await screen.findByText("2 compatible models available to this key")).toBeInTheDocument();
    expect(screen.getAllByText("gpt-4o").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "Test selected model" }));
    expect(await screen.findByText("Grounded protocol passed.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use this model" }));

    await waitFor(() => expect(apiMock.updateAiPreferences).toHaveBeenCalledWith(
      "session",
      {
        default_profile_id: profile.id,
        default_model_id: "gpt-4o",
      }
    ));
    expect(onConfigured).toHaveBeenCalledWith(
      profile,
      expect.objectContaining({ id: "gpt-4o", grounded_ready: true }),
      expect.arrayContaining([
        expect.objectContaining({ id: "gpt-4o", grounded_ready: true }),
        expect.objectContaining({ id: "gpt-4-turbo" }),
      ]),
    );
  });
});

describe("grounded AI evidence and confirmed reads", () => {
  it("keeps Send available for an untested selected model so first send can verify it", () => {
    expect(isAiSendDisabled({
      prompt: "Explain dbo.Orders",
      profileId: "profile",
      modelId: "gpt-4o",
      running: false,
      testingModel: false,
    })).toBe(false);
  });

  it("preserves the first streamed response instead of reloading partial history", () => {
    expect(isStreamCreatedConversation("new-chat", "new-chat")).toBe(true);
    expect(isStreamCreatedConversation("existing-chat", null)).toBe(false);
  });

  it("renders requested grounded table and point formats as structured UI", () => {
    const { rerender } = render(
      <AssistantMessageContent
        content={"| # | Information | Verification |\n|---:|---|---|\n| 1 | dbo.Orders | catalog verified |"}
      />
    );
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "dbo.Orders" })).toBeInTheDocument();
    rerender(
      <AssistantMessageContent content={"- First verified point\n- Second verified point"} />
    );
    expect(screen.getByRole("list")).toBeInTheDocument();
    expect(screen.getByText("Second verified point")).toBeInTheDocument();
  });

  it("renders backend-assigned claim status and numbered database evidence", () => {
    const grounding: AiGroundingSummary = {
      database: "Sales",
      snapshot_id: "snapshot-1234567890",
      fresh: true,
      refreshed: true,
      capabilities: {},
      permissions: {},
      resolved_objects: [{
        id: "orders",
        kind: "table",
        qualified_name: "Sales.dbo.Orders",
        column_count: 3,
      }],
      evidence: [{
        id: "object:orders",
        status: "catalog_verified",
        title: "Table Sales.dbo.Orders",
        detail: "Visible in the current catalogue.",
        snapshot_id: "snapshot-1234567890",
        object_id: "orders",
        qualified_name: "Sales.dbo.Orders",
        source: "catalog",
      }],
      claims: [{
        text: "Sales.dbo.Orders is visible to this database principal.",
        status: "catalog_verified",
        evidence_ids: ["object:orders"],
      }],
      tool_calls: 2,
      character_count: 500,
      truncation: [],
      warnings: [],
    };
    render(<GroundingCard grounding={grounding} />);
    expect(screen.getByText("Evidence-bound answer")).toBeInTheDocument();
    expect(screen.getByText("Sales.dbo.Orders is visible to this database principal.")).toBeInTheDocument();
    expect(screen.getAllByText("catalog verified").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "[1]" })).toBeInTheDocument();
  });

  it("requires an explicit mode and blocks provider sharing for sensitive output", async () => {
    const user = userEvent.setup();
    const onExecute = vi.fn();
    const proposal: AiReadQueryProposal = {
      kind: "read_query",
      proposal_id: "proposal",
      approval_token: "approval-token-long-enough",
      candidate_sql: "SELECT Salary FROM dbo.Payroll",
      snapshot_id: "snapshot-1",
      expires_at: "2099-01-01T00:00:00Z",
      validation_status: "verified",
      diagnostics: [],
      output_columns: [],
      accessed_objects: ["Sales.dbo.Payroll"],
      sensitive_result: true,
      sharing_allowed: false,
      estimated_plan: { available: false },
      limits: {
        timeout_seconds: 15,
        max_rows: 200,
        max_result_bytes: 1_000_000,
        provider_share_rows: 50,
        provider_share_bytes: 100_000,
      },
    };
    render(
      <ReadApprovalDialog
        proposal={proposal}
        running={false}
        onClose={vi.fn()}
        onExecute={onExecute}
      />
    );
    expect(screen.getByText(/sensitive or classified output column/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /share bounded result/i })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /display locally/i }));
    expect(onExecute).toHaveBeenCalledWith("local_only");
  });

  it("labels confirmed rows as ephemeral and lets the user clear them", async () => {
    const user = userEvent.setup();
    const onClear = vi.fn();
    render(
      <ReadResultCard
        result={{
          run_id: "run",
          columns: ["OrderId", "Status"],
          rows: [[1, "Open"], [2, null]],
          row_count: 2,
          truncated: false,
          elapsed_ms: 20,
          sharing: "local_only",
          shared_with_provider: false,
        }}
        onClear={onClear}
      />
    );
    expect(screen.getByText("Ephemeral confirmed result")).toBeInTheDocument();
    expect(screen.getByText("NULL")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear from memory" }));
    expect(onClear).toHaveBeenCalledOnce();
  });
});
