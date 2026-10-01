import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { TeamLibraryTeam } from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import TeamQueryLibraryPanel from "./team-query-library-panel";

const team: TeamLibraryTeam = {
  id: "team-test",
  name: "Operations",
  description: "",
  independent_approval: true,
  required_reviewer_count: 1,
  membership_version: 4,
  actor_role: "owner",
  archived: false,
  deleted_at: null,
  created_at: "2026-07-30T08:00:00Z",
  updated_at: "2026-07-30T08:00:00Z",
};

describe("TeamQueryLibraryPanel lifecycle safety", () => {
  beforeEach(() => {
    useConnectionStore.setState({
      sessionId: "session-test",
      server: "sql.example.test",
      database: "Sales",
      environment: "test",
    });
    vi.spyOn(api, "teamLibraryCapability").mockResolvedValue({
      deployment_enabled: true,
      identity_available: true,
      identity_mode: "unique_sql_principal",
      actor_key: "owner",
      actor_display_name: "Alice",
      actions_available: true,
      limitations: [],
    });
    vi.spyOn(api, "listTeams").mockResolvedValue([team]);
    vi.spyOn(api, "listTeamArtifacts").mockResolvedValue([]);
    vi.spyOn(api, "listTeamFolders").mockResolvedValue([]);
  });

  afterEach(() => {
    cleanup();
    useConnectionStore.setState({ sessionId: null });
    vi.restoreAllMocks();
  });

  it("requires the exact team name before soft deletion", async () => {
    const user = userEvent.setup();
    const lifecycle = vi.spyOn(api, "setTeamDeleted").mockResolvedValue({
      ...team,
      archived: true,
      deleted_at: "2026-07-30T08:05:00Z",
    });
    vi.spyOn(window, "prompt")
      .mockReturnValueOnce("wrong")
      .mockReturnValueOnce(team.name);

    render(<TeamQueryLibraryPanel />);
    await user.click(screen.getByRole("button", {
      name: /Team Query Library/i,
    }));
    const remove = await screen.findByRole("button", {
      name: "Delete team",
    });
    await user.click(remove);
    expect(lifecycle).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent(
      "deletion was not confirmed"
    );

    await user.click(remove);
    await waitFor(() => expect(lifecycle).toHaveBeenCalledWith(
      "session-test",
      team.id,
      team.membership_version,
      true
    ));
  });
});
