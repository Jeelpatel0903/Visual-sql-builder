"use client";

import * as React from "react";
import {
  CheckCircle2,
  Database,
  Loader2,
  Plug,
  Save,
  Server,
  Trash2,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Checkbox } from "@/components/ui/checkbox";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { api, ApiError } from "@/lib/api";
import type {
  AuthType,
  ConnectionEnvironment,
  ConnectionParams,
  ConnectionProfile,
} from "@/lib/types";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaStore } from "@/stores/schema-store";

interface FormState {
  server: string;
  auth_type: AuthType;
  username: string;
  password: string;
  database: string;
  driver: string;
  trust_server_certificate: boolean;
  environment: ConnectionEnvironment;
}

const initialForm: FormState = {
  server: "",
  auth_type: "sql",
  username: "",
  password: "",
  database: "",
  driver: "",
  trust_server_certificate: true,
  environment: "unclassified",
};

function toParams(form: FormState): ConnectionParams {
  return {
    server: form.server.trim(),
    auth_type: form.auth_type,
    username: form.auth_type === "sql" ? form.username.trim() : undefined,
    password: form.auth_type === "sql" ? form.password : undefined,
    database: form.database || undefined,
    driver: form.driver.trim() || undefined,
    trust_server_certificate: form.trust_server_certificate,
    environment: form.environment,
  };
}

export default function ConnectionTab({
  onConnected,
}: {
  onConnected: () => void;
}) {
  const [form, setForm] = React.useState<FormState>(initialForm);
  const [databases, setDatabases] = React.useState<string[]>([]);
  const [testState, setTestState] = React.useState<{
    status: "idle" | "testing" | "ok" | "fail";
    message: string;
    version?: string | null;
  }>({ status: "idle", message: "" });
  const [connecting, setConnecting] = React.useState(false);
  const [connectError, setConnectError] = React.useState("");
  const [saveOpen, setSaveOpen] = React.useState(false);
  const [profileName, setProfileName] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [saveError, setSaveError] = React.useState("");
  const [profileBusy, setProfileBusy] = React.useState<string | null>(null);

  const { profiles, setProfiles, setSession } = useConnectionStore();
  const setSchema = useSchemaStore((s) => s.setSchema);
  const loadSchema = useSchemaStore((s) => s.loadSchema);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((f) => ({ ...f, [key]: value }));

  const loadProfiles = React.useCallback(async () => {
    try {
      setProfiles(await api.listProfiles());
    } catch {
      // backend not running yet — list stays empty
    }
  }, [setProfiles]);

  React.useEffect(() => {
    loadProfiles();
  }, [loadProfiles]);

  const canSubmit =
    form.server.trim().length > 0 &&
    (form.auth_type === "windows" || form.username.trim().length > 0);

  async function handleTest() {
    setTestState({ status: "testing", message: "" });
    setConnectError("");
    try {
      const result = await api.testConnection(toParams(form));
      if (result.success) {
        setDatabases(result.databases);
        setTestState({
          status: "ok",
          message: result.message,
          version: result.server_version,
        });
      } else {
        setTestState({ status: "fail", message: result.message });
      }
    } catch (e) {
      setTestState({
        status: "fail",
        message: e instanceof ApiError ? e.message : "Connection test failed.",
      });
    }
  }

  async function finishConnect(
    sessionId: string,
    server: string,
    database: string,
    environment: ConnectionEnvironment,
    accessibleDatabases: string[],
    contextGeneration = 1
  ) {
    setSession({ sessionId, server, database, environment, databases: accessibleDatabases, contextGeneration });
    try {
      await loadSchema(sessionId, { force: true });
    } catch {
      setSchema(null);
    }
    onConnected();
  }

  async function handleConnect() {
    setConnecting(true);
    setConnectError("");
    try {
      const result = await api.connect({ params: toParams(form) });
      if (result.success && result.session_id) {
        await finishConnect(
          result.session_id,
          result.server ?? form.server,
          result.database ?? form.database,
          result.environment ?? form.environment,
          result.databases,
          result.context_generation
        );
      } else {
        setConnectError(result.message || "Connection failed.");
      }
    } catch (e) {
      setConnectError(e instanceof ApiError ? e.message : "Connection failed.");
    } finally {
      setConnecting(false);
    }
  }

  async function handleConnectProfile(profile: ConnectionProfile) {
    setProfileBusy(profile.id);
    setConnectError("");
    try {
      const result = await api.connect({ profile_id: profile.id });
      if (result.success && result.session_id) {
        await finishConnect(
          result.session_id,
          result.server ?? profile.server,
          result.database ?? profile.database,
          result.environment ?? profile.environment,
          result.databases,
          result.context_generation
        );
      } else {
        setConnectError(result.message || "Connection failed.");
      }
    } catch (e) {
      setConnectError(e instanceof ApiError ? e.message : "Connection failed.");
    } finally {
      setProfileBusy(null);
    }
  }

  async function handleClassifyProfile(
    profile: ConnectionProfile,
    environment: ConnectionEnvironment
  ) {
    setProfileBusy(profile.id);
    setConnectError("");
    try {
      await api.updateProfile(profile.id, { environment });
      await loadProfiles();
    } catch (e) {
      setConnectError(e instanceof ApiError ? e.message : "Profile classification failed.");
    } finally {
      setProfileBusy(null);
    }
  }

  async function handleDeleteProfile(profile: ConnectionProfile) {
    setProfileBusy(profile.id);
    try {
      await api.deleteProfile(profile.id);
      await loadProfiles();
    } catch (e) {
      setConnectError(e instanceof ApiError ? e.message : "Delete failed.");
    } finally {
      setProfileBusy(null);
    }
  }

  async function handleSaveProfile() {
    if (!profileName.trim()) {
      setSaveError("Profile name is required.");
      return;
    }
    setSaving(true);
    setSaveError("");
    try {
      await api.createProfile({ ...toParams(form), name: profileName.trim() });
      setSaveOpen(false);
      setProfileName("");
      await loadProfiles();
    } catch (e) {
      setSaveError(e instanceof ApiError ? e.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mx-auto grid w-full max-w-5xl gap-6 p-6 lg:grid-cols-[1fr_360px]">
      {/* ------------------------------------------------ connection form */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Server className="h-4 w-4" />
            New Connection
          </CardTitle>
          <CardDescription>
            Connect to a Microsoft SQL Server instance.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="server">Server</Label>
            <Input
              id="server"
              placeholder="localhost\SQLEXPRESS or host,1433"
              value={form.server}
              onChange={(e) => set("server", e.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="auth">Authentication</Label>
            <Select
              id="auth"
              value={form.auth_type}
              onChange={(e) => set("auth_type", e.target.value as AuthType)}
            >
              <option value="sql">SQL Server Authentication</option>
              <option value="windows">Windows Authentication</option>
            </Select>
          </div>

          {form.auth_type === "sql" && (
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <Label htmlFor="username">Username</Label>
                <Input
                  id="username"
                  placeholder="sa"
                  value={form.username}
                  onChange={(e) => set("username", e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="password">Password</Label>
                <Input
                  id="password"
                  type="password"
                  value={form.password}
                  onChange={(e) => set("password", e.target.value)}
                />
              </div>
            </div>
          )}

          <div className="space-y-1.5">
            <Label htmlFor="database">Database</Label>
            {databases.length > 0 ? (
              <Select
                id="database"
                value={form.database}
                onChange={(e) => set("database", e.target.value)}
              >
                {databases.map((db) => (
                  <option key={db} value={db}>
                    {db}
                  </option>
                ))}
              </Select>
            ) : (
              <Input
                id="database"
                placeholder="Test the connection to list databases, or type a name"
                value={form.database}
                onChange={(e) => set("database", e.target.value)}
              />
            )}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="driver">ODBC Driver (optional)</Label>
            <Input
              id="driver"
              placeholder="ODBC Driver 17 for SQL Server (auto-detected if empty)"
              value={form.driver}
              onChange={(e) => set("driver", e.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="environment">Environment classification</Label>
            <Select
              id="environment"
              value={form.environment}
              onChange={(event) => set(
                "environment",
                event.target.value as ConnectionEnvironment
              )}
            >
              <option value="unclassified">Unclassified</option>
              <option value="development">Development</option>
              <option value="test">Test</option>
              <option value="staging">Staging</option>
              <option value="production">Production</option>
            </Select>
            <p className="text-xs text-muted-foreground">
              Classification applies the appropriate safety policy for this connection.
            </p>
          </div>

          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={form.trust_server_certificate}
              onChange={(e) => set("trust_server_certificate", e.target.checked)}
            />
            Trust server certificate
          </label>

          {testState.status === "ok" && (
            <div className="flex items-start gap-2 rounded-md border border-emerald-700/50 bg-emerald-950/40 p-3 text-sm text-emerald-300">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <p>{testState.message}</p>
                {testState.version && (
                  <p className="mt-1 text-xs text-emerald-400/80">
                    {testState.version}
                  </p>
                )}
              </div>
            </div>
          )}
          {testState.status === "fail" && (
            <div className="flex items-start gap-2 rounded-md border border-red-800/50 bg-red-950/40 p-3 text-sm text-red-300">
              <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <p className="break-all">{testState.message}</p>
            </div>
          )}
          {connectError && (
            <div className="flex items-start gap-2 rounded-md border border-red-800/50 bg-red-950/40 p-3 text-sm text-red-300">
              <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <p className="break-all">{connectError}</p>
            </div>
          )}

          <div className="flex flex-wrap gap-2 pt-2">
            <Button
              variant="outline"
              disabled={!canSubmit || testState.status === "testing"}
              onClick={handleTest}
              className="gap-1.5"
            >
              {testState.status === "testing" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Plug className="h-4 w-4" />
              )}
              Test Connection
            </Button>
            <Button
              variant="secondary"
              disabled={!canSubmit}
              onClick={() => {
                setSaveError("");
                setSaveOpen(true);
              }}
              className="gap-1.5"
            >
              <Save className="h-4 w-4" />
              Save Profile
            </Button>
            <Button
              disabled={!canSubmit || connecting}
              onClick={handleConnect}
              className="gap-1.5"
            >
              {connecting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Database className="h-4 w-4" />
              )}
              Connect
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* ------------------------------------------------- saved profiles */}
      <Card className="h-fit">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Save className="h-4 w-4" />
            Saved Connections
          </CardTitle>
          <CardDescription>
            Stored locally with encrypted credentials.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-2">
          {profiles.length === 0 && (
            <p className="text-sm text-muted-foreground">
              No saved connections yet.
            </p>
          )}
          {profiles.map((p) => (
            <div
              key={p.id}
              className="flex items-center justify-between gap-2 rounded-md border p-3"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">{p.name}</p>
                <p className="truncate text-xs text-muted-foreground">
                  {p.server}
                  {p.database ? ` / ${p.database}` : ""}
                </p>
                <Badge variant="outline" className="mt-1 text-[10px]">
                  {p.auth_type === "windows" ? "Windows auth" : `SQL: ${p.username}`}
                </Badge>
                <Select
                  aria-label={`Environment for ${p.name}`}
                  className="mt-2 h-7 text-[11px]"
                  value={p.environment}
                  disabled={profileBusy === p.id}
                  onChange={(event) => void handleClassifyProfile(
                    p,
                    event.target.value as ConnectionEnvironment
                  )}
                >
                  <option value="unclassified">Unclassified</option>
                  <option value="development">Development</option>
                  <option value="test">Test</option>
                  <option value="staging">Staging</option>
                  <option value="production">Production</option>
                </Select>
              </div>
              <div className="flex shrink-0 gap-1">
                <Button
                  size="sm"
                  disabled={profileBusy === p.id}
                  onClick={() => handleConnectProfile(p)}
                >
                  {profileBusy === p.id ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    "Connect"
                  )}
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  disabled={profileBusy === p.id}
                  onClick={() => handleDeleteProfile(p)}
                >
                  <Trash2 className="h-4 w-4 text-muted-foreground" />
                </Button>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>

      {/* ----------------------------------------------- save profile dlg */}
      <Dialog open={saveOpen} onOpenChange={setSaveOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Save connection profile</DialogTitle>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="profile-name">Profile name</Label>
            <Input
              id="profile-name"
              placeholder="e.g. Production / Reporting DB"
              value={profileName}
              onChange={(e) => setProfileName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleSaveProfile();
              }}
            />
            {saveError && <p className="text-sm text-red-400">{saveError}</p>}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setSaveOpen(false)}>
              Cancel
            </Button>
            <Button disabled={saving} onClick={handleSaveProfile} className="gap-1.5">
              {saving && <Loader2 className="h-4 w-4 animate-spin" />}
              Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
