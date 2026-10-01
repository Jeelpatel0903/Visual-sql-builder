import type { AiProviderProfile } from "@/lib/types";

export function selectAiProviderProfileId(
  profiles: AiProviderProfile[],
  currentProfileId: string,
  preferredProfileId?: string
): string {
  if (preferredProfileId && profiles.some((profile) => profile.id === preferredProfileId)) {
    return preferredProfileId;
  }
  const current = profiles.find((profile) => profile.id === currentProfileId);
  if (current && current.credential_source !== "missing") {
    return currentProfileId;
  }
  return profiles.find((profile) => profile.credential_source !== "missing")?.id
    ?? profiles[0]?.id
    ?? "";
}
