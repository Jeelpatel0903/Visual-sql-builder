import { describe, expect, it } from "vitest";
import type { AiProviderProfile } from "@/lib/types";
import { selectAiProviderProfileId } from "./ai-provider-selection";

function profile(
  id: string,
  credentialSource: AiProviderProfile["credential_source"]
): AiProviderProfile {
  return {
    id,
    name: id,
    provider: "openai",
    endpoint: "https://api.openai.com/v1",
    deployment: "",
    api_version: "",
    credential_source: credentialSource,
    environment_managed: id.startsWith("env-"),
    can_override: true,
    key_suffix: credentialSource === "missing" ? "" : "1234",
    manual_model_ids: [],
    tested_manual_model_ids: [],
    test_status: "untested",
    test_message: "",
  };
}

describe("AI provider profile selection", () => {
  it("selects a newly created credential profile over the missing environment placeholder", () => {
    const profiles = [profile("env-openai", "missing"), profile("user-openai", "user")];
    expect(selectAiProviderProfileId(profiles, "env-openai", "user-openai")).toBe("user-openai");
  });

  it("automatically leaves a missing placeholder for the first configured profile", () => {
    const profiles = [profile("env-openai", "missing"), profile("user-openai", "user")];
    expect(selectAiProviderProfileId(profiles, "env-openai")).toBe("user-openai");
  });

  it("keeps the current configured profile during ordinary catalog refreshes", () => {
    const profiles = [profile("user-openai", "user"), profile("user-other", "user")];
    expect(selectAiProviderProfileId(profiles, "user-other")).toBe("user-other");
  });
});
