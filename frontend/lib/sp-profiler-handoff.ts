type ProfilerHandoff = {
  objectName: string;
  parameters: Record<string, unknown>;
};

let pending: ProfilerHandoff | null = null;

export function setProfilerHandoff(value: ProfilerHandoff) {
  pending = value;
}

export function consumeProfilerHandoff(objectName: string) {
  if (!pending || pending.objectName !== objectName) return null;
  const value = pending;
  pending = null;
  return value;
}
