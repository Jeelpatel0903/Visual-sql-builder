import { beforeEach, describe, expect, it } from "vitest";
import { useParameterStore } from "./parameter-store";

describe("parameter store profile state", () => {
  beforeEach(() => useParameterStore.getState().reset());

  it("marks an edited loaded profile dirty without losing its revision", () => {
    useParameterStore.getState().selectProfile(
      "profile-1",
      7,
      { status: { state: "value", value: "Open" } }
    );

    useParameterStore.getState().setValue(
      "@Status", { state: "value", value: "Closed" }
    );

    const state = useParameterStore.getState();
    expect(state.selectedProfileId).toBe("profile-1");
    expect(state.selectedProfileRevision).toBe(7);
    expect(state.selectedProfileDirty).toBe(true);
    expect(state.values.status.value).toBe("Closed");
  });

  it("clears all runtime values and requires revalidation on context change", () => {
    useParameterStore.getState().selectProfile(
      "profile-1",
      7,
      { secret: { state: "value", value: "classified" } }
    );

    useParameterStore.getState().clearTransientValues();

    const state = useParameterStore.getState();
    expect(state.values).toEqual({});
    expect(state.selectedProfileId).toBe("profile-1");
    expect(state.selectedProfileRevision).toBeNull();
    expect(state.validationMessage).toContain("database context changed");
  });
});
