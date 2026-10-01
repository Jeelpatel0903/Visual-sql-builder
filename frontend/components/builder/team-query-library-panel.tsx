"use client";

import * as React from "react";
import {
  Check, Download, FolderPlus, GitFork, Loader2, MessageSquare,
  RotateCcw, Send, ShieldCheck, Trash2, Upload, UserPlus, Users,
} from "lucide-react";
import { api, ApiError, downloadTeamQueryBundle } from "@/lib/api";
import type {
  TeamFolder,
  TeamLibraryCapability,
  TeamLibraryTeam,
  TeamQueryArtifact,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";

export default function TeamQueryLibraryPanel() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const active = useWorkspaceIndexStore((state) =>
    state.workspaces.find((item) => item.id === state.activeId)
  );
  const [expanded, setExpanded] = React.useState(false);
  const [capability, setCapability] = React.useState<TeamLibraryCapability | null>(null);
  const [teams, setTeams] = React.useState<TeamLibraryTeam[]>([]);
  const [teamId, setTeamId] = React.useState("");
  const [artifacts, setArtifacts] = React.useState<TeamQueryArtifact[]>([]);
  const [folders, setFolders] = React.useState<TeamFolder[]>([]);
  const [folderId, setFolderId] = React.useState("");
  const [search, setSearch] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState<string | null>(null);
  const [showDeletedTeams, setShowDeletedTeams] = React.useState(false);
  const selectedTeam = teams.find((team) => team.id === teamId) ?? null;

  const refreshTeams = React.useCallback(async () => {
    if (!sessionId) return;
    const [nextCapability, nextTeams] = await Promise.all([
      api.teamLibraryCapability(sessionId),
      api.listTeams(sessionId, showDeletedTeams),
    ]);
    setCapability(nextCapability);
    setTeams(nextTeams);
    setTeamId((current) => nextTeams.some((team) => team.id === current)
      ? current : nextTeams[0]?.id ?? "");
  }, [sessionId, showDeletedTeams]);

  const refreshArtifacts = React.useCallback(async () => {
    if (!sessionId || !teamId || selectedTeam?.deleted_at) {
      setArtifacts([]);
      setFolders([]);
      return;
    }
    const [nextArtifacts, nextFolders] = await Promise.all([
      api.listTeamArtifacts(sessionId, teamId, {
        q: search || undefined,
        folder_id: folderId || undefined,
      }),
      api.listTeamFolders(sessionId, teamId),
    ]);
    setArtifacts(nextArtifacts);
    setFolders(nextFolders);
  }, [folderId, search, selectedTeam?.deleted_at, sessionId, teamId]);

  React.useEffect(() => {
    if (!expanded) return;
    setBusy(true);
    void refreshTeams().catch((error) => setMessage(
      error instanceof ApiError ? error.message : "Team Library could not be loaded."
    )).finally(() => setBusy(false));
  }, [expanded, refreshTeams]);

  React.useEffect(() => {
    if (expanded) void refreshArtifacts().catch((error) => setMessage(
      error instanceof Error ? error.message : "Artifacts could not be loaded."
    ));
  }, [expanded, refreshArtifacts]);

  React.useEffect(() => {
    const openArtifact = (event: Event) => {
      const detail = (event as CustomEvent<{
        teamId?: string;
        artifactId?: string;
      }>).detail;
      if (!detail?.teamId) return;
      setExpanded(true);
      setTeamId(detail.teamId);
      setSearch("");
      setFolderId("");
      if (detail.artifactId) {
        window.setTimeout(() => {
          document.getElementById(
            `team-artifact-${detail.artifactId}`
          )?.scrollIntoView({ block: "nearest" });
        }, 100);
      }
    };
    window.addEventListener("vsb:open-team-artifact", openArtifact);
    return () => window.removeEventListener(
      "vsb:open-team-artifact", openArtifact
    );
  }, []);

  const createTeam = async () => {
    if (!sessionId) return;
    const name = window.prompt("Team name")?.trim();
    if (!name) return;
    setBusy(true);
    try {
      const team = await api.createTeam(sessionId, {
        name,
        description: "",
        independent_approval: true,
        required_reviewer_count: 1,
      });
      await refreshTeams();
      setTeamId(team.id);
      setMessage("Team created. Add an independent reviewer before approving owner-authored work.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Team creation failed.");
    } finally {
      setBusy(false);
    }
  };

  const shareActive = async () => {
    if (!sessionId || !teamId || !active) return;
    const name = window.prompt("Team artifact name", active.name)?.trim();
    if (!name) return;
    setBusy(true);
    try {
      await api.createTeamArtifact(sessionId, teamId, {
        name,
        description: "",
        workspace_id: active.id,
        workspace_revision: active.revision,
        tags: [],
        folder_id: folderId || null,
      });
      await refreshArtifacts();
      setMessage("Encrypted team draft created from the exact revision. Personal values, results, history, credentials, and UI state were excluded.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Artifact creation failed.");
    } finally {
      setBusy(false);
    }
  };

  const setTeamDeleted = async (deleted: boolean) => {
    if (!sessionId || !selectedTeam || selectedTeam.actor_role !== "owner") {
      return;
    }
    if (
      deleted
      && window.prompt(
        `Type the team name to soft-delete it: ${selectedTeam.name}`
      ) !== selectedTeam.name
    ) {
      setMessage("Team deletion was not confirmed.");
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      await api.setTeamDeleted(
        sessionId,
        selectedTeam.id,
        selectedTeam.membership_version,
        deleted
      );
      if (deleted) setShowDeletedTeams(true);
      await refreshTeams();
      setMessage(deleted
        ? "Team soft-deleted. Encrypted content remains recoverable until the operator retention window expires."
        : "Team restored in its archived state.");
    } catch (error) {
      setMessage(error instanceof Error
        ? error.message
        : "The team lifecycle change failed.");
    } finally {
      setBusy(false);
    }
  };

  const createFolder = async () => {
    if (!sessionId || !teamId) return;
    const name = window.prompt("Folder name")?.trim();
    if (!name) return;
    setBusy(true);
    try {
      const folder = await api.createTeamFolder(sessionId, teamId, {
        name,
        parent_id: folderId || null,
      });
      await refreshArtifacts();
      setFolderId(folder.id);
      setMessage("Folder created.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Folder creation failed.");
    } finally {
      setBusy(false);
    }
  };

  const createInvite = async () => {
    if (!sessionId || !teamId) return;
    const displayName = window.prompt("Invitee display name")?.trim();
    if (!displayName) return;
    setBusy(true);
    try {
      const invite = await api.createTeamInvite(sessionId, teamId, {
        display_name: displayName,
        role: "viewer",
        expires_in_hours: 72,
      });
      setMessage(`One-time invite token (copy now): ${invite.token}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Invite creation failed.");
    } finally {
      setBusy(false);
    }
  };

  const importBundle = async (file: File) => {
    if (!sessionId || !teamId) return;
    if (file.size > 20 * 1024 * 1024) {
      setMessage("Bundle exceeds the 20 MB limit.");
      return;
    }
    setBusy(true);
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      let binary = "";
      for (let offset = 0; offset < bytes.length; offset += 0x8000) {
        binary += String.fromCharCode(
          ...bytes.subarray(offset, offset + 0x8000)
        );
      }
      await api.importTeamBundle(sessionId, teamId, {
        bundle_base64: window.btoa(binary),
        folder_id: folderId || null,
      });
      await refreshArtifacts();
      setMessage("Bundle validated and imported as a draft. It was not run or published.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Bundle import failed.");
    } finally {
      setBusy(false);
    }
  };

  const comment = async (artifact: TeamQueryArtifact) => {
    if (!sessionId || !teamId) return;
    const body = window.prompt(
      `Comment on ${artifact.name} r${artifact.revision}`
    )?.trim();
    if (!body) return;
    setBusy(true);
    try {
      await api.createTeamComment(sessionId, teamId, artifact.id, {
        revision: artifact.revision,
        body,
        target_kind: "artifact",
      });
      setMessage("Encrypted revision-bound comment added.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Comment failed.");
    } finally {
      setBusy(false);
    }
  };

  const act = async (
    artifact: TeamQueryArtifact,
    action: "submit" | "approve" | "publish" | "fork"
  ) => {
    if (!sessionId || !teamId) return;
    setBusy(true);
    try {
      if (action === "submit") {
        await api.submitTeamArtifact(sessionId, teamId, artifact.id, artifact.revision);
      } else if (action === "approve") {
        await api.reviewTeamArtifact(
          sessionId, teamId, artifact.id, artifact.revision, "approved"
        );
      } else if (action === "publish") {
        await api.publishTeamArtifact(
          sessionId, teamId, artifact.id, artifact.revision
        );
      } else {
        const fork = await api.forkTeamArtifact(sessionId, teamId, artifact.id);
        window.dispatchEvent(new CustomEvent("vsb:open-workspace", {
          detail: { workspaceId: fork.workspace_id },
        }));
        setMessage("Personal non-running copy created. Apply and validate it before Run.");
      }
      await refreshArtifacts();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Team action failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="shrink-0 border-b border-border bg-card/40">
      <button
        type="button"
        className="flex w-full items-center gap-2 px-2 py-1 text-left text-[11px] font-medium"
        onClick={() => setExpanded((value) => !value)}
        aria-expanded={expanded}
      >
        <Users className="h-3 w-3" /> Team Query Library
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">{artifacts.length}</Badge>
        <span className="ml-auto text-muted-foreground">{expanded ? "Hide" : "Show"}</span>
      </button>
      {expanded && (
        <div className="space-y-2 border-t border-border p-2 text-[10px]">
          {!capability?.actions_available && (
            <p className="text-amber-300">{capability?.reason ?? "Checking attributable identity…"}</p>
          )}
          <div className="flex flex-wrap items-center gap-1.5">
            <Select
              aria-label="Team"
              value={teamId}
              onChange={(event) => setTeamId(event.target.value)}
              className="h-6 min-w-40 rounded border border-border bg-background px-1"
            >
              <option value="">Select team</option>
              {teams.map((team) => (
                <option key={team.id} value={team.id}>
                  {team.name} · {team.actor_role}{team.deleted_at ? " · deleted" : ""}
                </option>
              ))}
            </Select>
            <label className="inline-flex items-center gap-1">
              <input
                type="checkbox"
                checked={showDeletedTeams}
                onChange={(event) => setShowDeletedTeams(
                  event.target.checked
                )}
              />
              Show deleted teams
            </label>
            <Button variant="outline" size="sm" className="h-6 text-[10px]" onClick={() => void createTeam()} disabled={busy || !capability?.actions_available}>Create team</Button>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 text-[10px]"
              onClick={() => void shareActive()}
              disabled={busy || !active || !selectedTeam || Boolean(selectedTeam.deleted_at) || !["owner", "editor"].includes(selectedTeam.actor_role)}
            >
              <Send className="h-3 w-3" /> Share exact revision
            </Button>
            <input
              aria-label="Search team artifacts"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              disabled={Boolean(selectedTeam?.deleted_at)}
              placeholder="Search team queries"
              className="h-6 w-40 rounded border border-border bg-background px-2"
            />
            <Select
              aria-label="Team folder"
              value={folderId}
              onChange={(event) => setFolderId(event.target.value)}
              disabled={Boolean(selectedTeam?.deleted_at)}
              className="h-6 rounded border border-border bg-background px-1"
            >
              <option value="">All folders</option>
              {folders.map((folder) => (
                <option key={folder.id} value={folder.id}>
                  {"· ".repeat(folder.depth)}{folder.name}
                </option>
              ))}
            </Select>
            {!selectedTeam?.deleted_at && ["owner", "maintainer"].includes(selectedTeam?.actor_role ?? "") && (
              <Button
                variant="ghost"
                size="sm"
                className="h-6 text-[10px]"
                onClick={() => void createFolder()}
                disabled={busy}
              >
                <FolderPlus className="h-3 w-3" /> Folder
              </Button>
            )}
            {!selectedTeam?.deleted_at && selectedTeam?.actor_role === "owner" && (
              <Button
                variant="ghost"
                size="sm"
                className="h-6 text-[10px]"
                onClick={() => void createInvite()}
                disabled={busy}
              >
                <UserPlus className="h-3 w-3" /> Invite
              </Button>
            )}
            {selectedTeam?.actor_role === "owner" && (
              <Button
                variant="ghost"
                size="sm"
                className="h-6 text-[10px]"
                onClick={() => void setTeamDeleted(
                  !selectedTeam.deleted_at
                )}
                disabled={busy}
              >
                {selectedTeam.deleted_at
                  ? <><RotateCcw className="h-3 w-3" /> Restore team</>
                  : <><Trash2 className="h-3 w-3" /> Delete team</>}
              </Button>
            )}
            {!selectedTeam?.deleted_at && ["owner", "editor"].includes(selectedTeam?.actor_role ?? "") && (
              <label className="inline-flex h-6 cursor-pointer items-center gap-1 rounded px-2 text-[10px] hover:bg-accent">
                <Upload className="h-3 w-3" /> Import
                <input
                  type="file"
                  accept=".vsbq,.zip,application/zip"
                  className="sr-only"
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    if (file) void importBundle(file);
                    event.currentTarget.value = "";
                  }}
                />
              </label>
            )}
          </div>
          {artifacts.map((artifact) => (
            <div id={`team-artifact-${artifact.id}`} key={artifact.id} className="flex flex-wrap items-center gap-1.5 rounded border border-border px-2 py-1">
              <strong>{artifact.name}</strong>
              <Badge variant="outline" className="text-[9px]">r{artifact.revision} · {artifact.status}</Badge>
              <span className="ml-auto flex gap-1">
                {["owner", "editor", "reviewer"].includes(selectedTeam?.actor_role ?? "") && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-5 text-[9px]"
                    onClick={() => void comment(artifact)}
                  >
                    <MessageSquare className="h-3 w-3" /> Comment
                  </Button>
                )}
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-5 text-[9px]"
                  onClick={() => {
                    if (!sessionId || !teamId) return;
                    void downloadTeamQueryBundle(
                      sessionId, teamId, artifact.id, artifact.revision
                    ).catch((error) => setMessage(
                      error instanceof Error ? error.message : "Export failed."
                    ));
                  }}
                >
                  <Download className="h-3 w-3" /> Bundle
                </Button>
                {artifact.status === "draft" && ["owner", "editor"].includes(selectedTeam?.actor_role ?? "") && (
                  <Button variant="ghost" size="sm" className="h-5 text-[9px]" onClick={() => void act(artifact, "submit")}><ShieldCheck className="h-3 w-3" /> Submit</Button>
                )}
                {artifact.status === "in_review" && ["owner", "reviewer"].includes(selectedTeam?.actor_role ?? "") && (
                  <Button variant="ghost" size="sm" className="h-5 text-[9px]" onClick={() => void act(artifact, "approve")}><Check className="h-3 w-3" /> Approve</Button>
                )}
                {artifact.status === "approved" && ["owner", "maintainer"].includes(selectedTeam?.actor_role ?? "") && (
                  <Button variant="ghost" size="sm" className="h-5 text-[9px]" onClick={() => void act(artifact, "publish")}>Publish</Button>
                )}
                {artifact.status === "published" && (
                  <Button variant="ghost" size="sm" className="h-5 text-[9px]" onClick={() => void act(artifact, "fork")}><GitFork className="h-3 w-3" /> Personal copy</Button>
                )}
              </span>
            </div>
          ))}
          {busy && <Loader2 className="h-3 w-3 animate-spin" />}
          {message && <p role="status">{message}</p>}
          <p className="text-muted-foreground">Approval is process evidence only. Recipients must rebind, Apply, and validate under their own SQL permissions.</p>
        </div>
      )}
    </section>
  );
}
