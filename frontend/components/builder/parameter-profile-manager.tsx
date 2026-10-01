"use client";

import * as React from "react";
import { Copy, Loader2, Save, Trash2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  ParameterProfileDetail,
  ParameterProfileSummary,
} from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useParameterStore } from "@/stores/parameter-store";
import { useWorkspaceIndexStore } from "@/stores/workspace-index-store";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";

export default function ParameterProfileManager() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const definitions = useParameterStore((state) => state.definitions);
  const values = useParameterStore((state) => state.values);
  const selectedProfileId = useParameterStore(
    (state) => state.selectedProfileId
  );
  const selectedProfileRevision = useParameterStore(
    (state) => state.selectedProfileRevision
  );
  const selectedProfileDirty = useParameterStore(
    (state) => state.selectedProfileDirty
  );
  const activeWorkspaceId = useWorkspaceIndexStore(
    (state) => state.activeId
  );
  const activeWorkspace = useWorkspaceIndexStore((state) =>
    state.workspaces.find((item) => item.id === state.activeId)
  );
  const documentHash = useCanvasStore(
    (state) => state.document?.source_hash ?? ""
  );
  const sql = useCanvasStore((state) => state.sql);
  const consistencyMode = useCanvasStore(
    (state) => state.consistencyMode
  );
  const queryArtifactId = activeWorkspaceId
    ?? (documentHash ? `source:${documentHash}` : null);
  const [profiles, setProfiles] = React.useState<ParameterProfileSummary[]>([]);
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState<string | null>(null);

  const refresh = React.useCallback(async (signal?: AbortSignal) => {
    if (!sessionId || !queryArtifactId) {
      setProfiles([]);
      return;
    }
    const response = await api.listParameterProfiles(
      sessionId, queryArtifactId, signal
    );
    setProfiles(response);
  }, [queryArtifactId, sessionId]);

  React.useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal).catch((error) => {
      if (controller.signal.aborted) return;
      setMessage(
        error instanceof ApiError
          ? error.message
          : "Parameter profiles could not be loaded."
      );
    });
    return () => controller.abort();
  }, [refresh]);

  const load = React.useCallback(async (
    profileId: string,
    options: { quiet?: boolean } = {}
  ) => {
    if (!sessionId) return;
    setBusy(true);
    try {
      const [profile, compatibility] = await Promise.all([
        api.getParameterProfile(sessionId, profileId),
        api.parameterProfileCompatibility(
          sessionId, profileId, definitions
        ),
      ]);
      if (compatibility.status !== "compatible") {
        useParameterStore.getState().setProfileReference(profile.id);
        setMessage(compatibility.message);
        return;
      }
      useParameterStore.getState().selectProfile(
        profile.id, profile.revision, profile.values
      );
      setMessage(
        options.quiet
          ? null
          : `Loaded encrypted profile “${profile.name}”.`
      );
    } catch (error) {
      useParameterStore.getState().clearSelectedProfile();
      setMessage(
        error instanceof ApiError
          ? error.message
          : "The parameter profile could not be loaded."
      );
    } finally {
      setBusy(false);
    }
  }, [definitions, sessionId]);

  React.useEffect(() => {
    if (selectedProfileId && selectedProfileRevision === null && !busy) {
      void load(selectedProfileId, { quiet: true });
    }
  }, [busy, load, selectedProfileId, selectedProfileRevision]);

  const validatedFingerprint = React.useCallback(async () => {
    if (!sessionId || !sql) {
      throw new Error("Apply the query before saving a profile.");
    }
    const validation = await api.validateQueryParameters(sessionId, {
      sql,
      consistency_mode: consistencyMode,
      definitions,
      values,
    });
    return validation.definition_fingerprint;
  }, [consistencyMode, definitions, sessionId, sql, values]);

  const saveCreated = React.useCallback(async (
    profile: ParameterProfileDetail,
    successMessage: string
  ) => {
    useParameterStore.getState().selectProfile(
      profile.id, profile.revision, profile.values
    );
    await refresh();
    setMessage(successMessage);
  }, [refresh]);

  const create = async () => {
    if (!sessionId || !queryArtifactId) return;
    const name = window.prompt("Profile name", "Run profile")?.trim();
    if (!name) return;
    setBusy(true);
    try {
      const fingerprint = await validatedFingerprint();
      const profile = await api.createParameterProfile(sessionId, {
        name,
        query_artifact_id: queryArtifactId,
        query_revision: activeWorkspace?.revision ?? null,
        definition_fingerprint: fingerprint,
        definitions,
        values,
      });
      await saveCreated(profile, `Saved encrypted profile “${profile.name}”.`);
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Profile creation failed."
      );
    } finally {
      setBusy(false);
    }
  };

  const update = async () => {
    if (
      !sessionId
      || !selectedProfileId
      || selectedProfileRevision === null
    ) return;
    const current = profiles.find((item) => item.id === selectedProfileId);
    if (!current) return;
    setBusy(true);
    try {
      const fingerprint = await validatedFingerprint();
      const profile = await api.updateParameterProfile(
        sessionId,
        selectedProfileId,
        {
          expected_revision: selectedProfileRevision,
          name: current.name,
          query_revision: activeWorkspace?.revision ?? null,
          definition_fingerprint: fingerprint,
          definitions,
          values,
        }
      );
      await saveCreated(profile, `Updated encrypted profile “${profile.name}”.`);
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Profile update failed."
      );
    } finally {
      setBusy(false);
    }
  };

  const duplicate = async () => {
    if (!sessionId || !selectedProfileId) return;
    const selected = profiles.find((item) => item.id === selectedProfileId);
    const name = window.prompt(
      "Duplicate profile name",
      `${selected?.name ?? "Profile"} copy`
    )?.trim();
    if (!name) return;
    setBusy(true);
    try {
      const response = await api.duplicateParameterProfile(
        sessionId, selectedProfileId, name
      );
      await saveCreated(
        response.profile,
        response.cleared_sensitive_parameters.length
          ? `Duplicated profile. Re-enter sensitive values: ${response.cleared_sensitive_parameters.join(", ")}.`
          : `Duplicated encrypted profile “${response.profile.name}”.`
      );
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Profile duplication failed."
      );
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (
      !sessionId
      || !selectedProfileId
      || selectedProfileRevision === null
    ) return;
    const selected = profiles.find((item) => item.id === selectedProfileId);
    if (!window.confirm(
      `Delete personal profile “${selected?.name ?? "selected profile"}”?`
    )) return;
    setBusy(true);
    try {
      await api.deleteParameterProfile(
        sessionId, selectedProfileId, selectedProfileRevision
      );
      useParameterStore.getState().clearSelectedProfile();
      await refresh();
      setMessage("The encrypted personal profile was deleted.");
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Profile deletion failed."
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
      <Select
        aria-label="Personal parameter profile"
        className="h-6 min-w-32 max-w-52 rounded border border-border bg-background px-1 text-[10px]"
        value={selectedProfileId ?? ""}
        disabled={busy || !queryArtifactId}
        onChange={(event) => {
          if (!event.target.value) {
            useParameterStore.getState().clearSelectedProfile();
            return;
          }
          void load(event.target.value);
        }}
      >
        <option value="">Transient values</option>
        {profiles.map((profile) => (
          <option key={profile.id} value={profile.id}>
            {profile.name}
            {profile.id === selectedProfileId && selectedProfileDirty
              ? " (edited)"
              : ""}
            {profile.missing_required_count
              ? ` (${profile.missing_required_count} missing)`
              : ""}
          </option>
        ))}
      </Select>
      <Button
        variant="outline"
        size="sm"
        className="h-6 px-2 text-[10px]"
        onClick={() => void create()}
        disabled={busy || !queryArtifactId}
      >
        {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Save className="h-3 w-3" />}
        Save new
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 px-1.5 text-[10px]"
        onClick={() => void update()}
        disabled={busy || selectedProfileRevision === null}
      >
        Update
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 px-1.5 text-[10px]"
        onClick={() => void duplicate()}
        disabled={busy || !selectedProfileId}
        title="Sensitive values are cleared in duplicates"
      >
        <Copy className="h-3 w-3" /> Duplicate
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 px-1.5 text-[10px] text-destructive"
        onClick={() => void remove()}
        disabled={busy || selectedProfileRevision === null}
      >
        <Trash2 className="h-3 w-3" /> Delete
      </Button>
      {message && (
        <span className="min-w-0 flex-1 truncate text-[10px] text-muted-foreground" role="status">
          {message}
        </span>
      )}
    </div>
  );
}
