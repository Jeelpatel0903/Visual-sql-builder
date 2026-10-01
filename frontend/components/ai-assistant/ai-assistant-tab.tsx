"use client";

import * as React from "react";
import {
  Bot,
  Check,
  ChevronRight,
  CircleStop,
  Clock3,
  Code2,
  Database,
  FileText,
  GitBranch,
  KeyRound,
  Loader2,
  LockKeyhole,
  Menu,
  MessageSquarePlus,
  PanelRight,
  Play,
  Plus,
  RefreshCw,
  Search,
  Send,
  Settings2,
  ShieldCheck,
  Sparkles,
  Table2,
  Trash2,
  TriangleAlert,
  X,
} from "lucide-react";
import { api, streamAiReadRun, streamAiRun } from "@/lib/api";
import { selectAiProviderProfileId } from "@/lib/ai-provider-selection";
import type {
  AiArtifact,
  AiClarificationArtifact,
  AiContextPreview,
  AiContextSelection,
  AiConversation,
  AiGraphArtifact,
  AiGroundingSummary,
  AiMessage,
  AiModel,
  AiProviderKind,
  AiProviderProfile,
  AiReadQueryProposal,
  AiReadRunResult,
  AiSqlArtifact,
  AiStreamEvent,
  AiTaskKind,
  ExplorerGraph,
} from "@/lib/types";
import { useCanvasStore } from "@/stores/canvas-store";
import { useConnectionStore } from "@/stores/connection-store";
import { useSchemaExplorerStore } from "@/stores/schema-explorer-store";
import { useUiStore } from "@/stores/ui-store";
import { SchemaGraph } from "@/components/schema-explorer/schema-graph";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";


const TASKS: Array<{
  id: AiTaskKind;
  title: string;
  description: string;
  prompt: string;
}> = [
  { id: "create_query", title: "Create a query", description: "Generate one read-only T-SQL SELECT.", prompt: "Create a read-only query that " },
  { id: "explain_sql", title: "Explain current SQL", description: "Walk through the selected query.", prompt: "Explain the current SQL, including joins, filters, and output shape." },
  { id: "fix_sql", title: "Fix diagnostics", description: "Repair parser or database errors.", prompt: "Fix the current SQL using the attached diagnostics. Preserve its intent." },
  { id: "optimize_sql", title: "Optimize a query", description: "Improve a SELECT without running it.", prompt: "Optimize the current query and explain each safe change." },
  { id: "schema_question", title: "Ask about schema", description: "Tables, columns, keys, indexes, and relationships.", prompt: "Using only the attached database metadata, " },
  { id: "document_object", title: "Document an object", description: "Explain a procedure or view definition.", prompt: "Document the selected procedure or view for another developer." },
  { id: "analyze_output", title: "Analyze output shape", description: "Columns, types, nullability, and lineage—never rows.", prompt: "Analyze the current query's output columns, types, nullability, and lineage." },
];

const PROVIDER_LABELS: Record<AiProviderKind, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  gemini: "Google Gemini",
  github_models: "GitHub Models",
  meta: "Meta Model API",
  azure_openai: "Microsoft Foundry / Azure",
  openai_compatible: "Custom OpenAI-compatible",
};
const MODEL_AUTO_REFRESH_MS = 10 * 60 * 1000;

function shortDate(value: string) {
  const date = new Date(value);
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return "Today";
  if (date.toDateString() === yesterday.toDateString()) return "Yesterday";
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" }).format(date);
}

function suffix(profile: AiProviderProfile) {
  return profile.key_suffix ? `•••• ${profile.key_suffix}` : "No key configured";
}

function newLocalMessage(role: "user" | "assistant", content: string): AiMessage {
  return {
    id: `local-${crypto.randomUUID()}`,
    conversation_id: "",
    role,
    content,
    artifacts: [],
    created_at: new Date().toISOString(),
  };
}

function isSqlArtifact(artifact: AiArtifact): artifact is AiSqlArtifact {
  return artifact.kind === "sql"
    || (!artifact.kind && "candidate_sql" in artifact && !("proposal_id" in artifact));
}

function artifactIdentity(artifact: AiArtifact): string {
  if (artifact.kind === "graph") return `graph:${artifact.snapshot_id}:${artifact.root_id}`;
  if (artifact.kind === "clarification") return `clarification:${artifact.question}`;
  if (artifact.kind === "read_query") return `read:${artifact.proposal_id}`;
  return `sql:${artifact.candidate_sql}`;
}

export function isAiSendDisabled({
  prompt,
  profileId,
  modelId,
  running,
  testingModel,
}: {
  prompt: string;
  profileId: string;
  modelId: string;
  running: boolean;
  testingModel: boolean;
}) {
  return !prompt.trim() || !profileId || !modelId || running || testingModel;
}

export function isStreamCreatedConversation(
  conversationId: string | null,
  streamedConversationId: string | null,
) {
  return Boolean(
    conversationId
    && streamedConversationId
    && conversationId === streamedConversationId
  );
}

export default function AiAssistantTab() {
  const sessionId = useConnectionStore((state) => state.sessionId);
  const setTab = useUiStore((state) => state.setTab);
  const canvas = useCanvasStore();
  const [profiles, setProfiles] = React.useState<AiProviderProfile[]>([]);
  const [profileId, setProfileId] = React.useState("");
  const [models, setModels] = React.useState<AiModel[]>([]);
  const [modelId, setModelId] = React.useState("");
  const [conversations, setConversations] = React.useState<AiConversation[]>([]);
  const [conversationId, setConversationId] = React.useState<string | null>(null);
  const [messages, setMessages] = React.useState<AiMessage[]>([]);
  const [task, setTask] = React.useState<AiTaskKind>("create_query");
  const [prompt, setPrompt] = React.useState("");
  const [search, setSearch] = React.useState("");
  const [context, setContext] = React.useState<AiContextPreview | null>(null);
  const [status, setStatus] = React.useState("Ready");
  const [loading, setLoading] = React.useState(true);
  const [running, setRunning] = React.useState(false);
  const [testingModel, setTestingModel] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [runId, setRunId] = React.useState<string | null>(null);
  const [runKind, setRunKind] = React.useState<"assistant" | "read">("assistant");
  const [usage, setUsage] = React.useState<Record<string, number> | null>(null);
  const [pendingProposal, setPendingProposal] = React.useState<AiReadQueryProposal | null>(null);
  const [readResult, setReadResult] = React.useState<AiReadRunResult | null>(null);
  const [setupOpen, setSetupOpen] = React.useState(false);
  const [providerDirectoryOpen, setProviderDirectoryOpen] = React.useState(false);
  const [setupProvider, setSetupProvider] = React.useState<AiProviderKind>("openai");
  const [leftOpen, setLeftOpen] = React.useState(false);
  const [rightOpen, setRightOpen] = React.useState(false);
  const [attachedObjects, setAttachedObjects] = React.useState<string[]>([]);
  const [excludedObjects, setExcludedObjects] = React.useState<string[]>([]);
  const abortRef = React.useRef<AbortController | null>(null);
  const streamCreatedConversationRef = React.useRef<string | null>(null);
  const modelRequestRef = React.useRef(0);
  const messageEndRef = React.useRef<HTMLDivElement | null>(null);

  const selectedProfile = profiles.find((item) => item.id === profileId) ?? null;
  const availableModels = models.filter((item) => item.source === "catalog" || item.tested);
  const selectedModel = models.find((item) => item.id === modelId) ?? null;

  const selection = React.useMemo<AiContextSelection>(() => ({
    selected_objects: [
      ...canvas.nodes
        .map((node) => `${node.schema}.${node.table}`)
        .filter((value) => !excludedObjects.includes(value)),
      ...attachedObjects,
    ].filter((value, index, values) => values.indexOf(value) === index).slice(0, 30),
    current_sql: (canvas.draftSql || canvas.sql).trim(),
    current_object_name: "",
    diagnostics: [
      ...canvas.documentDiagnostics.map((item) => `${item.code}: ${item.message}`),
      ...(canvas.validation?.diagnostics ?? []).map((item) => `${item.code}: ${item.message}`),
    ].slice(0, 50),
  }), [attachedObjects, canvas.documentDiagnostics, canvas.draftSql, canvas.nodes, canvas.sql, canvas.validation?.diagnostics, excludedObjects]);

  const profileLoadController = React.useRef<AbortController | null>(null);
  const conversationLoadController = React.useRef<AbortController | null>(null);
  const loadProfiles = React.useCallback(async (preferredProfileId?: string) => {
    if (!sessionId) return;
    profileLoadController.current?.abort();
    const controller = new AbortController();
    profileLoadController.current = controller;
    const items = await api.aiProviderProfiles(sessionId, controller.signal);
    if (controller.signal.aborted || useConnectionStore.getState().sessionId !== sessionId) return;
    setProfiles(items);
    setProfileId((current) => selectAiProviderProfileId(items, current, preferredProfileId));
  }, [sessionId]);

  const loadConversations = React.useCallback(async () => {
    if (!sessionId) return;
    conversationLoadController.current?.abort();
    const controller = new AbortController();
    conversationLoadController.current = controller;
    const items = await api.aiConversations(sessionId, search, controller.signal);
    if (!controller.signal.aborted && useConnectionStore.getState().sessionId === sessionId) setConversations(items);
  }, [search, sessionId]);

  React.useEffect(() => {
    if (!sessionId) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    Promise.all([loadProfiles(), loadConversations()])
      .catch((cause) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "AI Assistant could not be loaded.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
      profileLoadController.current?.abort();
      conversationLoadController.current?.abort();
    };
  }, [loadConversations, loadProfiles, sessionId]);

  const refreshModels = React.useCallback(async ({
    force = false,
    promptForCredential = false,
  }: {
    force?: boolean;
    promptForCredential?: boolean;
  } = {}) => {
    const requestId = ++modelRequestRef.current;
    if (!sessionId || !profileId) {
      setModels([]);
      setModelId("");
      return;
    }
    const profile = profiles.find((item) => item.id === profileId);
    if (!profile || profile.credential_source === "missing") {
      setModels([]);
      setModelId("");
      setStatus("Configure an API key to load models");
      if (profile && promptForCredential) {
        setError(`Configure a ${PROVIDER_LABELS[profile.provider]} API key before loading its model catalog.`);
        setSetupProvider(profile.provider);
        setSetupOpen(true);
      }
      return;
    }
    setError(null);
    setStatus(force ? "Refreshing model catalog…" : "Discovering models…");
    try {
      const items = await api.aiModels(sessionId, profileId, force);
      if (requestId !== modelRequestRef.current) return;
      setModels(items);
      const selectable = items.filter((item) => item.source === "catalog" || item.tested);
      setModelId((current) => selectable.some((item) => item.id === current)
        ? current
        : selectable[0]?.id ?? "");
      if (selectable.length === 0) {
        setStatus("No compatible models reported");
        setError("This provider did not report a compatible text model. Add and test a manual model ID if the endpoint supports one.");
      } else {
        setStatus(`${selectable.length} model${selectable.length === 1 ? "" : "s"} ready`);
      }
    } catch (cause) {
      if (requestId !== modelRequestRef.current) return;
      setModels([]);
      setModelId("");
      setError(cause instanceof Error ? cause.message : "Models could not be discovered.");
      setStatus("Provider needs attention");
    }
  }, [profileId, profiles, sessionId]);

  React.useEffect(() => {
    void refreshModels();
    return () => {
      modelRequestRef.current += 1;
    };
  }, [refreshModels]);

  React.useEffect(() => {
    const profile = profiles.find((item) => item.id === profileId);
    if (!profile || profile.credential_source === "missing") return;
    const timer = window.setInterval(() => {
      void refreshModels({ force: true });
    }, MODEL_AUTO_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [profileId, profiles, refreshModels]);

  const chooseModel = React.useCallback((nextModelId: string) => {
    setModelId(nextModelId);
    if (!sessionId || !profileId || !nextModelId) return;
    void api.updateAiPreferences(sessionId, {
      default_profile_id: profileId,
      default_model_id: nextModelId,
    }).catch((cause) => {
      setError(cause instanceof Error ? cause.message : "Default model could not be saved.");
    });
  }, [profileId, sessionId]);

  const verifyModelForGrounding = React.useCallback(async (
    requestedModelId = modelId,
    requestedProfileId = profileId,
  ): Promise<boolean> => {
    if (!sessionId || !requestedProfileId || !requestedModelId) {
      setError("Select a provider profile and model before sending.");
      return false;
    }
    setTestingModel(true);
    setError(null);
    setStatus("Verifying selected model for grounded database answers…");
    try {
      await api.testAiProviderProfile(
        sessionId,
        requestedProfileId,
        requestedModelId,
      );
      const refreshedModels = await api.aiModels(
        sessionId,
        requestedProfileId,
        true,
      );
      setModels(refreshedModels);
      await loadProfiles(requestedProfileId);
      const ready = refreshedModels.some(
        (item) => item.id === requestedModelId && item.grounded_ready,
      );
      if (!ready) {
        setError(
          "The provider responded, but this model did not pass the grounded database action-protocol test. Select another model or test the provider configuration.",
        );
        setStatus("Model is not compatible with grounded mode");
        return false;
      }
      setStatus("Model verified—starting request");
      return true;
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "The selected model could not be verified for grounded database answers.",
      );
      setStatus("Model verification failed");
      await loadProfiles(requestedProfileId).catch(() => undefined);
      return false;
    } finally {
      setTestingModel(false);
    }
  }, [loadProfiles, modelId, profileId, sessionId]);

  React.useEffect(() => {
    if (!sessionId) {
      setContext(null);
      return;
    }
    let cancelled = false;
    // Resolve the active database as soon as the workspace opens. This is a
    // local backend preview only; it does not call the selected AI provider.
    void api.aiContextPreview(sessionId, {
      prompt: "",
      task: "schema_question",
      selection: {
        selected_objects: [],
        current_sql: "",
        current_object_name: "",
        diagnostics: [],
      },
      consistency_mode: "client_nolock",
    }).then((preview) => {
      if (!cancelled) setContext(preview);
    }).catch(() => {
      // The manual Preview action remains available and reports a detailed
      // error if the database is temporarily reconnecting.
    });
    return () => { cancelled = true; };
  }, [sessionId]);

  React.useEffect(() => {
    setReadResult(null);
    setPendingProposal(null);
    if (!sessionId || !conversationId) {
      setMessages([]);
      return;
    }
    if (isStreamCreatedConversation(
      conversationId,
      streamCreatedConversationRef.current,
    )) {
      // The local user/assistant placeholders are already receiving this
      // stream. Reloading the newly created conversation here would fetch the
      // persisted user message before the assistant message exists and erase
      // the live response placeholder.
      streamCreatedConversationRef.current = null;
      return;
    }
    let cancelled = false;
    api.aiMessages(sessionId, conversationId)
      .then((items) => { if (!cancelled) setMessages(items); })
      .catch((cause) => { if (!cancelled) setError(cause instanceof Error ? cause.message : "Conversation could not be opened."); });
    return () => { cancelled = true; };
  }, [conversationId, sessionId]);

  React.useEffect(() => {
    messageEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, running]);

  React.useEffect(() => {
    if (!readResult) return;
    const timer = window.setTimeout(() => setReadResult(null), 5 * 60 * 1000);
    return () => window.clearTimeout(timer);
  }, [readResult]);

  React.useEffect(() => {
    const timer = window.setTimeout(() => void loadConversations().catch(() => undefined), 250);
    return () => window.clearTimeout(timer);
  }, [loadConversations]);

  const previewContext = async () => {
    if (!sessionId) return;
    setError(null);
    setStatus("Previewing context…");
    try {
      setContext(await api.aiContextPreview(sessionId, {
        prompt,
        task,
        selection,
        consistency_mode: canvas.consistencyMode,
      }));
      setRightOpen(true);
      setStatus("Context ready");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Context could not be prepared.");
      setStatus("Context unavailable");
    }
  };

  const handleStreamEvent = (event: AiStreamEvent) => {
    if (event.type === "started") {
      setRunId(event.run_id);
      const id = String(event.data.conversation_id || "");
      if (id) {
        if (id !== conversationId) streamCreatedConversationRef.current = id;
        setConversationId(id);
      }
    } else if (event.type === "status") {
      setStatus(String(event.data.message || "Working..."));
      if (event.data.context) setContext(event.data.context as unknown as AiContextPreview);
    } else if (event.type === "grounding") {
      const grounding = event.data.summary as unknown as AiGroundingSummary;
      if (event.data.context) setContext(event.data.context as unknown as AiContextPreview);
      setMessages((current) => {
        const items = [...current];
        const last = items.at(-1);
        if (last?.role === "assistant") items[items.length - 1] = { ...last, grounding };
        return items;
      });
    } else if (event.type === "content_delta") {
      const delta = String(event.data.delta || "");
      setMessages((current) => {
        const items = [...current];
        const last = items.at(-1);
        if (last?.id.startsWith("stream-")) {
          items[items.length - 1] = { ...last, content: last.content + delta };
        }
        return items;
      });
    } else if (event.type === "artifact") {
      const artifact = event.data.artifact as unknown as AiArtifact;
      setMessages((current) => {
        const items = [...current];
        const last = items.at(-1);
        if (last?.role === "assistant") {
          const artifacts = [...(last.artifacts ?? [])];
          if (!artifacts.some((item) => artifactIdentity(item) === artifactIdentity(artifact))) {
            artifacts.push(artifact);
          }
          items[items.length - 1] = {
            ...last,
            artifacts,
            artifact: isSqlArtifact(artifact) ? artifact : last.artifact,
          };
        }
        return items;
      });
    } else if (event.type === "approval_required") {
      setPendingProposal(event.data.proposal as unknown as AiReadQueryProposal);
    } else if (event.type === "read_result") {
      setReadResult(event.data.result as unknown as AiReadRunResult);
    } else if (event.type === "usage") {
      setUsage(event.data as Record<string, number>);
    } else if (event.type === "error") {
      const code = String(event.data.code || "AI_ERROR");
      const message = String(event.data.message || "The AI request failed.");
      setError(`${code}: ${message}`);
      setStatus(code === "CANCELLED" ? "Stopped" : "Request blocked");
    } else if (event.type === "completed") {
      setStatus("Completed");
    }
  };

  const send = async () => {
    if (!sessionId || !prompt.trim() || !profileId || !modelId || running || testingModel) return;
    if (!selectedModel) {
      setError("The selected model is no longer available. Refresh the live model catalog and select a model.");
      return;
    }
    const requestedProfileId = profileId;
    const requestedModelId = modelId;
    if (
      !selectedModel.grounded_ready
      && !await verifyModelForGrounding(requestedModelId, requestedProfileId)
    ) return;
    const text = prompt.trim();
    setPrompt("");
    setError(null);
    setUsage(null);
    setRunning(true);
    setRunKind("assistant");
    setStatus("Starting…");
    const assistant: AiMessage = {
      ...newLocalMessage("assistant", ""),
      id: `stream-${crypto.randomUUID()}`,
    };
    setMessages((current) => [...current, newLocalMessage("user", text), assistant]);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamAiRun(sessionId, {
        conversation_id: conversationId,
        profile_id: requestedProfileId,
        model_id: requestedModelId,
        prompt: text,
        task,
        selection,
        consistency_mode: canvas.consistencyMode,
      }, handleStreamEvent, controller.signal);
      await loadConversations();
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === "AbortError")) {
        setError(cause instanceof Error ? cause.message : "The AI request failed.");
        setStatus("Request failed");
      }
    } finally {
      setRunning(false);
      setRunId(null);
      abortRef.current = null;
    }
  };

  const stop = async () => {
    if (sessionId && runId) {
      if (runKind === "read") {
        await api.cancelAiReadRun(sessionId, runId).catch(() => undefined);
      } else {
        await api.cancelAiRun(sessionId, runId).catch(() => undefined);
      }
    }
    abortRef.current?.abort();
    setRunning(false);
    setStatus("Stopped");
  };

  const executeReadProposal = async (
    proposal: AiReadQueryProposal,
    sharing: "local_only" | "share_non_sensitive"
  ) => {
    if (!sessionId || !conversationId || running) return;
    setPendingProposal(null);
    setReadResult(null);
    setError(null);
    setUsage(null);
    setRunning(true);
    setRunKind("read");
    setStatus("Confirming read-only query…");
    if (sharing === "share_non_sensitive") {
      setMessages((current) => [
        ...current,
        { ...newLocalMessage("assistant", ""), id: `stream-read-${crypto.randomUUID()}` },
      ]);
    }
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamAiReadRun(sessionId, {
        proposal_id: proposal.proposal_id,
        approval_token: proposal.approval_token,
        conversation_id: conversationId,
        candidate_sql: proposal.candidate_sql,
        sharing,
      }, handleStreamEvent, controller.signal);
      if (sharing === "share_non_sensitive") await loadConversations();
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === "AbortError")) {
        setError(cause instanceof Error ? cause.message : "The confirmed read query failed.");
        setStatus("Read query failed");
      }
    } finally {
      setRunning(false);
      setRunId(null);
      abortRef.current = null;
    }
  };

  const openArtifact = (artifact: AiSqlArtifact) => {
    if (!["valid", "verified"].includes(artifact.validation_status)) return;
    const current = (canvas.draftSql || canvas.sql).trim();
    if (
      (current || canvas.nodes.length > 0)
      && !window.confirm(
        "Replace the current Query Builder draft? Existing results will be marked stale. Nothing will be applied, validated, or run automatically."
      )
    ) return;
    canvas.stageExternalSqlDraft(artifact.candidate_sql);
    setTab("builder");
  };

  const chooseClarification = (candidate: AiClarificationArtifact["candidates"][number]) => {
    if (candidate.kind === "database_navigation") {
      setTab("connection");
      return;
    }
    const qualifiedName = candidate.qualified_name;
    setExcludedObjects((current) => current.filter((item) => item !== qualifiedName));
    setAttachedObjects((current) => current.includes(qualifiedName) ? current : [...current, qualifiedName]);
    setPrompt(`Using the verified object ${qualifiedName}, ${prompt.trim() || "answer my previous database question."}`);
  };

  const refreshGroundingCatalog = async () => {
    if (!sessionId) return;
    setError(null);
    setStatus("Refreshing permission-scoped catalogue…");
    try {
      await api.refreshAiCatalog(sessionId);
      await previewContext();
      setStatus("Catalogue refreshed");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The database catalogue could not be refreshed.");
      setStatus("Catalogue refresh failed");
    }
  };

  if (!sessionId) {
    return (
      <div className="flex h-full items-center justify-center bg-muted/10 p-6">
        <Card className="max-w-lg">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base"><Bot className="h-5 w-5 text-primary" /> Connect before using AI Assistant</CardTitle>
            <CardDescription>Schema grounding and principal-isolated history require an active database session.</CardDescription>
          </CardHeader>
          <CardContent><Button onClick={() => setTab("connection")}>Open Connection</Button></CardContent>
        </Card>
      </div>
    );
  }

  if (loading) {
    return <div className="flex h-full items-center justify-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Preparing AI Assistant…</div>;
  }

  return (
    <div className="relative flex h-full min-h-0 bg-muted/10">
      <ConversationPanel
        className="hidden w-72 shrink-0 border-r bg-background lg:flex"
        conversations={conversations}
        selected={conversationId}
        search={search}
        onSearch={setSearch}
        onNew={() => { setConversationId(null); setMessages([]); setPrompt(""); }}
        onSelect={setConversationId}
        onDelete={async (id) => {
          if (!window.confirm("Delete this encrypted conversation?")) return;
          await api.deleteAiConversation(sessionId, id);
          if (conversationId === id) {
            setConversationId(null);
            setMessages([]);
          }
          await loadConversations();
        }}
        onRename={async (item) => {
          const title = window.prompt("Rename conversation", item.title)?.trim();
          if (!title) return;
          await api.renameAiConversation(sessionId, item.id, title);
          await loadConversations();
        }}
        onClear={async () => {
          if (!window.confirm("Clear all encrypted AI history for this database? Provider profiles will remain.")) return;
          await api.clearAiHistory(sessionId);
          setConversationId(null);
          setMessages([]);
          await loadConversations();
        }}
        onTask={(item) => { setTask(item.id); setPrompt(item.prompt); }}
      />

      <main className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-12 shrink-0 items-center gap-2 border-b bg-background px-3">
          <Button variant="ghost" size="sm" className="lg:hidden" onClick={() => setLeftOpen(true)} aria-label="Open conversations"><Menu className="h-4 w-4" /></Button>
          <span className="flex min-w-0 flex-1 items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" />
            <span className="truncate text-sm font-semibold">
              {conversations.find((item) => item.id === conversationId)?.title || "New AI conversation"}
            </span>
            <Badge variant="outline" className="hidden text-[9px] sm:inline-flex">Read-only copilot</Badge>
          </span>
          <span className="hidden text-[10px] text-muted-foreground sm:inline">{status}</span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setProviderDirectoryOpen(true)}
            aria-label="Open AI providers"
          >
            <KeyRound className="h-4 w-4" />
            <span className="hidden sm:inline">Providers</span>
          </Button>
          <Button variant="ghost" size="sm" className="xl:hidden" onClick={() => setRightOpen(true)} aria-label="Open AI context"><PanelRight className="h-4 w-4" /></Button>
        </div>

        {error && (
          <div className="flex shrink-0 items-start gap-2 border-b border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive" role="alert">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="min-w-0 flex-1">{error}</span>
            <button onClick={() => setError(null)} aria-label="Dismiss error"><X className="h-3.5 w-3.5" /></button>
          </div>
        )}

        <div className="min-h-0 flex-1 overflow-auto">
          {messages.length === 0 ? (
            <Welcome
              profiles={profiles}
              onTask={(item) => { setTask(item.id); setPrompt(item.prompt); }}
              onSetup={(provider) => {
                setSetupProvider(provider);
                setSetupOpen(true);
              }}
            />
          ) : (
            <div className="mx-auto max-w-4xl space-y-5 px-4 py-6">
              {messages.map((message) => (
                <MessageBubble
                  key={message.id}
                  message={message}
                  sessionId={sessionId}
                  onOpenArtifact={openArtifact}
                  onClarify={chooseClarification}
                  onApproveRead={setPendingProposal}
                />
              ))}
              {readResult && (
                <ReadResultCard result={readResult} onClear={() => setReadResult(null)} />
              )}
              {running && messages.at(-1)?.content === "" && (
                <div className="flex items-center gap-2 text-xs text-muted-foreground" aria-live="polite">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" /> {status}
                </div>
              )}
              <div ref={messageEndRef} />
            </div>
          )}
        </div>

        <div className="shrink-0 border-t bg-background p-3">
          <div className="mx-auto max-w-4xl">
            <div className="mb-2 flex flex-wrap items-center gap-2 text-[10px] text-muted-foreground">
              <Badge variant="secondary">{TASKS.find((item) => item.id === task)?.title}</Badge>
              <span>{selection.selected_objects.length} objects attached</span>
              {selection.current_sql && <span>Current SQL attached</span>}
              <button className="underline underline-offset-2" onClick={() => void previewContext()}>Preview exactly what will be sent</button>
              <span>Use /graph only when you want a visual map</span>
              <span className="ml-auto">Rows are sent only after separate per-run consent</span>
            </div>
            <div className="flex items-end gap-2 rounded-xl border bg-card p-2 shadow-sm focus-within:ring-1 focus-within:ring-ring">
              <Textarea
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void send();
                  }
                }}
                placeholder="Ask about your schema or create, explain, fix, or optimize one read-only SELECT…"
                className="max-h-44 min-h-16 resize-none border-0 shadow-none focus-visible:ring-0"
                disabled={running}
                aria-label="AI prompt"
              />
              {running ? (
                <Button variant="destructive" size="sm" onClick={() => void stop()}><CircleStop className="h-4 w-4" /> Stop</Button>
              ) : (
                <Button
                  size="sm"
                  onClick={() => void send()}
                  disabled={isAiSendDisabled({
                    prompt,
                    profileId,
                    modelId,
                    running,
                    testingModel,
                  })}
                >
                  {testingModel
                    ? <Loader2 className="h-4 w-4 animate-spin" />
                    : <Send className="h-4 w-4" />}
                  {testingModel
                    ? "Verifying…"
                    : selectedModel?.grounded_ready
                      ? "Send"
                      : "Verify & Send"}
                </Button>
              )}
            </div>
            {selectedModel && !selectedModel.grounded_ready && (
              <p className="mt-1 text-center text-[10px] text-amber-600">
                First send automatically verifies this model once, then starts your request.
              </p>
            )}
            <p className="mt-1 text-center text-[9px] text-muted-foreground">
              AI can be wrong. Candidates still require Apply, Validate, and Run in Query Builder.
              {usage && ` ${usage.input_tokens ?? 0} input / ${usage.output_tokens ?? 0} output tokens.`}
            </p>
          </div>
        </div>
      </main>

      <ContextPanel
        className="hidden w-80 shrink-0 border-l bg-background xl:flex"
        profiles={profiles}
        profileId={profileId}
        onProfile={setProfileId}
        models={availableModels}
        modelId={modelId}
        onModel={chooseModel}
        selectedProfile={selectedProfile}
        selectedModel={selectedModel}
        context={context}
        status={status}
        onRefreshCatalog={refreshGroundingCatalog}
        onRefreshModels={() => refreshModels({ force: true, promptForCredential: true })}
        onTest={async (manualModel) => {
          await verifyModelForGrounding(manualModel || modelId, profileId);
        }}
        onSetup={(provider) => { setSetupProvider(provider); setSetupOpen(true); }}
        onDelete={async () => {
          if (!selectedProfile || selectedProfile.environment_managed) return;
          if (!window.confirm("Remove this encrypted provider override? The environment default will be restored if available.")) return;
          await api.deleteAiProviderProfile(sessionId, selectedProfile.id);
          await loadProfiles();
        }}
        onClearCredential={async () => {
          if (!selectedProfile || selectedProfile.environment_managed) return;
          await api.updateAiProviderProfile(sessionId, selectedProfile.id, { clear_api_key: true });
          await loadProfiles();
        }}
        onAddManual={async (model) => {
          if (!selectedProfile || selectedProfile.environment_managed || !model.trim()) return;
          await api.updateAiProviderProfile(sessionId, selectedProfile.id, {
            manual_model_ids: [...selectedProfile.manual_model_ids, model.trim()],
          });
          await loadProfiles();
          await refreshModels({ force: true });
        }}
        selectedObjects={selection.selected_objects}
        onAttachObject={(value) => {
          setExcludedObjects((current) => current.filter((item) => item !== value));
          setAttachedObjects((current) => current.includes(value) ? current : [...current, value]);
        }}
        onRemoveObject={(value) => {
          setAttachedObjects((current) => current.filter((item) => item !== value));
          setExcludedObjects((current) => current.includes(value) ? current : [...current, value]);
        }}
        onPreview={() => void previewContext()}
      />

      <MobilePanel open={leftOpen} side="left" onClose={() => setLeftOpen(false)}>
        <ConversationPanel
          className="flex h-full w-[min(88vw,320px)] border-r bg-background"
          conversations={conversations}
          selected={conversationId}
          search={search}
          onSearch={setSearch}
          onNew={() => { setConversationId(null); setMessages([]); setLeftOpen(false); }}
          onSelect={(id) => { setConversationId(id); setLeftOpen(false); }}
          onDelete={async (id) => {
            await api.deleteAiConversation(sessionId, id);
            await loadConversations();
          }}
          onRename={async (item) => {
            const title = window.prompt("Rename conversation", item.title)?.trim();
            if (!title) return;
            await api.renameAiConversation(sessionId, item.id, title);
            await loadConversations();
          }}
          onClear={async () => {
            if (!window.confirm("Clear all encrypted AI history for this database?")) return;
            await api.clearAiHistory(sessionId);
            setConversationId(null);
            setMessages([]);
            await loadConversations();
          }}
          onTask={(item) => { setTask(item.id); setPrompt(item.prompt); setLeftOpen(false); }}
        />
      </MobilePanel>
      <MobilePanel open={rightOpen} side="right" onClose={() => setRightOpen(false)}>
        <ContextPanel
          className="flex h-full w-[min(92vw,360px)] border-l bg-background"
          profiles={profiles}
          profileId={profileId}
          onProfile={setProfileId}
          models={availableModels}
          modelId={modelId}
          onModel={chooseModel}
          selectedProfile={selectedProfile}
          selectedModel={selectedModel}
          context={context}
          status={status}
          onRefreshCatalog={refreshGroundingCatalog}
          onRefreshModels={() => refreshModels({ force: true, promptForCredential: true })}
          onTest={async (manualModel) => {
            await verifyModelForGrounding(manualModel || modelId, profileId);
          }}
          onSetup={(provider) => { setSetupProvider(provider); setSetupOpen(true); }}
          onDelete={async () => {
            if (selectedProfile && !selectedProfile.environment_managed) {
              await api.deleteAiProviderProfile(sessionId, selectedProfile.id);
              await loadProfiles();
            }
          }}
          onClearCredential={async () => {
            if (!selectedProfile || selectedProfile.environment_managed) return;
            await api.updateAiProviderProfile(sessionId, selectedProfile.id, { clear_api_key: true });
            await loadProfiles();
          }}
          onAddManual={async (model) => {
            if (!selectedProfile || selectedProfile.environment_managed) return;
            await api.updateAiProviderProfile(sessionId, selectedProfile.id, { manual_model_ids: [...selectedProfile.manual_model_ids, model] });
            await loadProfiles();
          }}
          selectedObjects={selection.selected_objects}
          onAttachObject={(value) => {
            setExcludedObjects((current) => current.filter((item) => item !== value));
            setAttachedObjects((current) => current.includes(value) ? current : [...current, value]);
          }}
          onRemoveObject={(value) => {
            setAttachedObjects((current) => current.filter((item) => item !== value));
            setExcludedObjects((current) => current.includes(value) ? current : [...current, value]);
          }}
          onPreview={() => void previewContext()}
        />
      </MobilePanel>

      <Dialog
        open={providerDirectoryOpen}
        onOpenChange={setProviderDirectoryOpen}
        containerClassName="max-w-5xl px-4"
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <KeyRound className="h-5 w-5" /> AI providers
            </DialogTitle>
            <p className="text-xs text-muted-foreground">
              Configure environment-backed credentials or encrypted principal overrides.
            </p>
          </DialogHeader>
          <ProviderOnboarding
            profiles={profiles}
            onSetup={(provider) => {
              setProviderDirectoryOpen(false);
              setSetupProvider(provider);
              setSetupOpen(true);
            }}
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setProviderDirectoryOpen(false)}>
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ReadApprovalDialog
        proposal={pendingProposal}
        running={running}
        onClose={() => setPendingProposal(null)}
        onExecute={(sharing) => {
          if (pendingProposal) void executeReadProposal(pendingProposal, sharing);
        }}
      />

      <ProviderSetupDialog
        open={setupOpen}
        onOpenChange={setSetupOpen}
        provider={setupProvider}
        environmentCredentialAvailable={profiles.some(
          (item) => item.provider === setupProvider
            && item.environment_managed
            && item.credential_source === "environment"
        )}
        onConfigured={async (profile, selectedModel, catalog) => {
          await loadProfiles(profile.id);
          setProfileId(profile.id);
          setModels(catalog);
          setModelId(selectedModel.id);
          setStatus(`${catalog.length} model${catalog.length === 1 ? "" : "s"} ready`);
          setSetupOpen(false);
        }}
        sessionId={sessionId}
      />
    </div>
  );
}

function ConversationPanel({
  className,
  conversations,
  selected,
  search,
  onSearch,
  onNew,
  onSelect,
  onDelete,
  onRename,
  onClear,
  onTask,
}: {
  className?: string;
  conversations: AiConversation[];
  selected: string | null;
  search: string;
  onSearch: (value: string) => void;
  onNew: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => Promise<void>;
  onRename: (item: AiConversation) => Promise<void>;
  onClear: () => Promise<void>;
  onTask: (task: typeof TASKS[number]) => void;
}) {
  const grouped = conversations.reduce<Record<string, AiConversation[]>>((result, item) => {
    (result[shortDate(item.updated_at)] ??= []).push(item);
    return result;
  }, {});
  return (
    <aside className={cn("min-h-0 flex-col", className)} aria-label="AI conversations">
      <div className="space-y-2 border-b p-3">
        <Button className="w-full justify-start" size="sm" onClick={onNew}><MessageSquarePlus className="h-4 w-4" /> New conversation</Button>
        <label className="relative block">
          <Search className="absolute left-2 top-2 h-3.5 w-3.5 text-muted-foreground" />
          <Input value={search} onChange={(event) => onSearch(event.target.value)} placeholder="Search history" className="h-8 pl-7 text-xs" />
        </label>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-2">
        <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">Task templates</p>
        <div className="mb-3 space-y-0.5">
          {TASKS.slice(0, 4).map((item) => (
            <button key={item.id} onClick={() => onTask(item)} className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs hover:bg-muted">
              <Sparkles className="h-3 w-3 text-primary" /> <span className="truncate">{item.title}</span>
            </button>
          ))}
        </div>
        {Object.entries(grouped).map(([label, items]) => (
          <section key={label} className="mb-3">
            <h3 className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{label}</h3>
            {items.map((item) => (
              <div key={item.id} className={cn("group flex items-center rounded-md", selected === item.id && "bg-primary/10 text-primary")}>
                <button onClick={() => onSelect(item.id)} className="min-w-0 flex-1 px-2 py-2 text-left">
                  <span className="block truncate text-xs font-medium">{item.title}</span>
                  <span className="block text-[9px] text-muted-foreground">{item.message_count} messages</span>
                </button>
                <button className="mr-1 rounded p-1 opacity-0 hover:bg-destructive/10 hover:text-destructive group-hover:opacity-100 focus:opacity-100" onClick={() => void onDelete(item.id)} aria-label={`Delete ${item.title}`}>
                  <Trash2 className="h-3 w-3" />
                </button>
                <button className="mr-1 rounded p-1 opacity-0 hover:bg-muted group-hover:opacity-100 focus:opacity-100" onClick={() => void onRename(item)} aria-label={`Rename ${item.title}`}>
                  <FileText className="h-3 w-3" />
                </button>
              </div>
            ))}
          </section>
        ))}
        {conversations.length === 0 && <p className="px-2 py-8 text-center text-[10px] text-muted-foreground">No conversations in this database yet.</p>}
      </div>
      <div className="border-t p-3 text-[9px] text-muted-foreground">
        <p><Clock3 className="mr-1 inline h-3 w-3" /> Encrypted history is retained for 30 days.</p>
        {conversations.length > 0 && <button className="mt-2 text-destructive underline underline-offset-2" onClick={() => void onClear()}>Clear all history</button>}
      </div>
    </aside>
  );
}

function Welcome({
  profiles,
  onTask,
  onSetup,
}: {
  profiles: AiProviderProfile[];
  onTask: (task: typeof TASKS[number]) => void;
  onSetup: (provider: AiProviderKind) => void;
}) {
  const configured = profiles.some((item) => item.credential_source !== "missing");
  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <div className="mb-7 text-center">
        <span className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary"><Sparkles className="h-5 w-5" /></span>
        <h1 className="text-xl font-semibold">Ask your database, safely</h1>
        <p className="mx-auto mt-2 max-w-xl text-xs text-muted-foreground">
          Create, explain, repair, and optimize read-only T-SQL using trusted metadata.
          AI suggestions are never executed automatically.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {TASKS.map((item) => (
          <button key={item.id} onClick={() => onTask(item)} className="rounded-lg border bg-card p-4 text-left transition hover:-translate-y-0.5 hover:border-primary/50 hover:shadow-sm">
            <span className="mb-2 flex items-center justify-between"><Sparkles className="h-4 w-4 text-primary" /><ChevronRight className="h-3.5 w-3.5 text-muted-foreground" /></span>
            <span className="block text-sm font-semibold">{item.title}</span>
            <span className="mt-1 block text-[10px] text-muted-foreground">{item.description}</span>
          </button>
        ))}
      </div>
      <div className="hidden" aria-hidden="true">
        <div className="mb-3 flex items-end justify-between">
          <div><h2 className="flex items-center gap-2 text-sm font-semibold"><KeyRound className="h-4 w-4" /> Provider onboarding</h2><p className="mt-1 text-[10px] text-muted-foreground">Environment credentials are read-only. Encrypted principal overrides take precedence and can be cleared later.</p></div>
          {configured && <Badge variant="success"><Check className="mr-1 h-3 w-3" /> Provider ready</Badge>}
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {profiles.filter((profile) => profile.environment_managed).map((profile) => (
            <Card key={profile.id} className={cn(profile.credential_source !== "missing" && "border-emerald-500/30")}>
              <CardHeader className="p-4 pb-2">
                <div className="flex items-center justify-between gap-2"><CardTitle className="truncate text-xs">{profile.name}</CardTitle><Badge variant={profile.credential_source === "missing" ? "outline" : "success"}>{profile.credential_source}</Badge></div>
                <CardDescription className="truncate text-[9px]" title={profile.endpoint}>{profile.endpoint || "Provider default endpoint"}</CardDescription>
              </CardHeader>
              <CardContent className="p-4 pt-1 text-[10px]">
                <p className="text-muted-foreground">{suffix(profile)}</p>
                <div className="mt-2 flex items-center justify-between"><Badge variant={profile.test_status === "passed" ? "success" : profile.test_status === "failed" ? "destructive" : "outline"}>{profile.test_status}</Badge><Button size="sm" variant="outline" className="h-7 text-[10px]" onClick={() => onSetup(profile.provider)}>{profile.credential_source === "missing" ? "Configure" : "Override"}</Button></div>
                {profile.provider === "github_models" && <p className="mt-2 text-[9px] text-muted-foreground">Free, rate-limited prototyping where available—not unlimited production inference.</p>}
              </CardContent>
            </Card>
          ))}
          <Card className="border-dashed">
            <CardHeader className="p-4 pb-2"><CardTitle className="text-xs">Custom OpenAI-compatible</CardTitle><CardDescription className="text-[9px]">Ollama, LM Studio, Groq, Together, OpenRouter, Mistral-compatible, and approved future hosts.</CardDescription></CardHeader>
            <CardContent className="p-4 pt-1"><Button size="sm" variant="outline" className="h-7 text-[10px]" onClick={() => onSetup("openai_compatible")}>Add approved endpoint</Button></CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}

function ProviderOnboarding({
  profiles,
  onSetup,
}: {
  profiles: AiProviderProfile[];
  onSetup: (provider: AiProviderKind) => void;
}) {
  const configured = profiles.some((item) => item.credential_source !== "missing");
  return (
    <div>
      <div className="mb-3 flex items-end justify-between gap-3">
        <p className="text-[10px] text-muted-foreground">
          Environment credentials are read-only. Encrypted principal overrides take precedence and can be cleared later.
        </p>
        {configured && <Badge variant="success"><Check className="mr-1 h-3 w-3" /> Provider ready</Badge>}
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {profiles.filter((profile) => profile.environment_managed).map((profile) => (
          <Card key={profile.id} className={cn(profile.credential_source !== "missing" && "border-emerald-500/30")}>
            <CardHeader className="p-4 pb-2">
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="truncate text-xs">{profile.name}</CardTitle>
                <Badge variant={profile.credential_source === "missing" ? "outline" : "success"}>{profile.credential_source}</Badge>
              </div>
              <CardDescription className="truncate text-[9px]" title={profile.endpoint}>
                {profile.endpoint || "Provider default endpoint"}
              </CardDescription>
            </CardHeader>
            <CardContent className="p-4 pt-1 text-[10px]">
              <p className="text-muted-foreground">{suffix(profile)}</p>
              <div className="mt-2 flex items-center justify-between">
                <Badge variant={profile.test_status === "passed" ? "success" : profile.test_status === "failed" ? "destructive" : "outline"}>{profile.test_status}</Badge>
                <Button size="sm" variant="outline" className="h-7 text-[10px]" onClick={() => onSetup(profile.provider)}>
                  {profile.credential_source === "missing" ? "Configure" : "Override"}
                </Button>
              </div>
              {profile.provider === "github_models" && (
                <p className="mt-2 text-[9px] text-muted-foreground">
                  Free, rate-limited prototyping where available—not unlimited production inference.
                </p>
              )}
            </CardContent>
          </Card>
        ))}
        <Card className="border-dashed">
          <CardHeader className="p-4 pb-2">
            <CardTitle className="text-xs">Custom OpenAI-compatible</CardTitle>
            <CardDescription className="text-[9px]">
              Ollama, LM Studio, Groq, Together, OpenRouter, Mistral-compatible, and approved future hosts.
            </CardDescription>
          </CardHeader>
          <CardContent className="p-4 pt-1">
            <Button size="sm" variant="outline" className="h-7 text-[10px]" onClick={() => onSetup("openai_compatible")}>
              Add approved endpoint
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function tableCells(line: string) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|")
    .map((cell) => cell.trim());
}

export function AssistantMessageContent({ content }: { content: string }) {
  const lines = content.split(/\r?\n/).filter((line) => line.trim());
  const isTable = (
    lines.length >= 2
    && lines[0].trim().startsWith("|")
    && /^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*$/.test(lines[1])
  );
  if (isTable) {
    const headers = tableCells(lines[0]);
    const rows = lines.slice(2).filter((line) => line.includes("|")).map(tableCells);
    return (
      <div className="my-2 max-w-full overflow-auto rounded-md border">
        <table className="w-full min-w-[520px] text-left text-xs">
          <thead className="bg-muted/70">
            <tr>{headers.map((header, index) => <th key={`${header}-${index}`} className="border-b px-3 py-2 font-semibold">{header}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={rowIndex} className="border-b last:border-b-0">
                {headers.map((_, cellIndex) => <td key={cellIndex} className="px-3 py-2 align-top">{row[cellIndex] ?? ""}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (lines.length > 0 && lines.every((line) => /^\s*[-*]\s+/.test(line))) {
    return (
      <ul className="list-disc space-y-1 pl-5 text-sm leading-6">
        {lines.map((line, index) => <li key={index}>{line.replace(/^\s*[-*]\s+/, "")}</li>)}
      </ul>
    );
  }
  if (lines.length > 0 && lines.every((line) => /^\s*\d+[.)]\s+/.test(line))) {
    return (
      <ol className="list-decimal space-y-1 pl-5 text-sm leading-6">
        {lines.map((line, index) => <li key={index}>{line.replace(/^\s*\d+[.)]\s+/, "")}</li>)}
      </ol>
    );
  }
  return <p className="whitespace-pre-wrap text-sm leading-6">{content}</p>;
}

function MessageBubble({
  message,
  sessionId,
  onOpenArtifact,
  onClarify,
  onApproveRead,
}: {
  message: AiMessage;
  sessionId: string;
  onOpenArtifact: (artifact: AiSqlArtifact) => void;
  onClarify: (candidate: AiClarificationArtifact["candidates"][number]) => void;
  onApproveRead: (proposal: AiReadQueryProposal) => void;
}) {
  const artifacts = message.artifacts?.length
    ? message.artifacts
    : message.artifact
      ? [message.artifact]
      : [];
  return (
    <article className={cn("flex gap-3", message.role === "user" && "justify-end")}>
      {message.role === "assistant" && <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary"><Bot className="h-4 w-4" /></span>}
      <div className={cn("min-w-0 max-w-[88%]", message.role === "user" && "rounded-2xl rounded-br-sm bg-primary px-4 py-2.5 text-primary-foreground")}>
        {message.role === "assistant"
          ? <AssistantMessageContent content={message.content} />
          : <p className="whitespace-pre-wrap text-sm leading-6">{message.content}</p>}
        {message.grounding && <GroundingCard grounding={message.grounding} />}
        {artifacts.map((artifact) => {
          if (isSqlArtifact(artifact)) {
            return <ArtifactCard key={artifactIdentity(artifact)} artifact={artifact} onOpen={() => onOpenArtifact(artifact)} />;
          }
          if (artifact.kind === "graph") {
            return <GraphArtifactCard key={artifactIdentity(artifact)} artifact={artifact} sessionId={sessionId} />;
          }
          if (artifact.kind === "clarification") {
            return <ClarificationCard key={artifactIdentity(artifact)} artifact={artifact} onChoose={onClarify} />;
          }
          return <ReadProposalCard key={artifactIdentity(artifact)} proposal={artifact} onApprove={() => onApproveRead(artifact)} />;
        })}
      </div>
    </article>
  );
}

function evidenceStatusLabel(status: AiGroundingSummary["evidence"][number]["status"]) {
  return status.replaceAll("_", " ");
}

function EvidenceStatusBadge({ status }: { status: AiGroundingSummary["evidence"][number]["status"] }) {
  const variant = status === "database_verified" || status === "catalog_verified"
    ? "success"
    : status === "unresolved"
      ? "destructive"
      : "secondary";
  return <Badge variant={variant} className="shrink-0 capitalize">{evidenceStatusLabel(status)}</Badge>;
}

export function GroundingCard({ grounding }: { grounding: AiGroundingSummary }) {
  const setTab = useUiStore((state) => state.setTab);
  const setQuery = useSchemaExplorerStore((state) => state.setQuery);
  const setSelectedIds = useSchemaExplorerStore((state) => state.setSelectedIds);
  const evidenceById = React.useMemo(
    () => new Map(grounding.evidence.map((item, index) => [item.id, { item, index: index + 1 }])),
    [grounding.evidence]
  );
  const openEvidence = (id: string) => {
    const target = evidenceById.get(id)?.item;
    if (!target) return;
    if (target.qualified_name) setQuery(target.qualified_name);
    setSelectedIds([target.column_id || target.object_id].filter(Boolean) as string[]);
    setTab("schema-explorer");
  };
  return (
    <Card className="mt-3 border-emerald-500/25">
      <CardHeader className="p-3 pb-2">
        <div className="flex flex-wrap items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-emerald-500" />
          <CardTitle className="text-xs">Evidence-bound answer</CardTitle>
          <Badge variant={grounding.fresh ? "success" : "destructive"}>{grounding.fresh ? "Fresh snapshot" : "Not fresh"}</Badge>
          <span className="ml-auto font-mono text-[9px] text-muted-foreground" title={grounding.snapshot_id}>
            {grounding.snapshot_id ? grounding.snapshot_id.slice(0, 12) : "no snapshot"}
          </span>
        </div>
        <CardDescription className="text-[9px]">
          {grounding.resolved_objects.length} resolved objects · {grounding.evidence.length} evidence records · {grounding.tool_calls} investigation tools
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 p-3 pt-0">
        {grounding.claims.length > 0 && (
          <ol className="space-y-2 text-[10px]">
            {grounding.claims.map((claim, index) => (
              <li key={`${claim.text}-${index}`} className="rounded-md border bg-muted/20 p-2">
                <div className="flex items-start gap-2">
                  <EvidenceStatusBadge status={claim.status} />
                  <span className="min-w-0 flex-1">{claim.text}</span>
                </div>
                <div className="mt-1 flex flex-wrap gap-1">
                  {claim.evidence_ids.map((id) => (
                    <button
                      key={id}
                      type="button"
                      className="rounded bg-primary/10 px-1.5 py-0.5 font-mono text-[9px] text-primary hover:bg-primary/20"
                      title={evidenceById.get(id)?.item.title || id}
                      onClick={() => openEvidence(id)}
                    >
                      [{evidenceById.get(id)?.index ?? "?"}]
                    </button>
                  ))}
                </div>
              </li>
            ))}
          </ol>
        )}
        <details>
          <summary className="cursor-pointer text-[10px] font-medium">
            Database evidence ({grounding.evidence.length})
          </summary>
          <div className="mt-2 space-y-2">
            {grounding.evidence.map((item, index) => (
              <button
                key={item.id}
                type="button"
                className="flex w-full items-start gap-2 rounded-md border p-2 text-left text-[10px] hover:bg-muted/30"
                onClick={() => openEvidence(item.id)}
              >
                <span className="font-mono text-primary">[{index + 1}]</span>
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{item.title}</span>
                  <span className="block text-muted-foreground">{item.detail}</span>
                </span>
                <EvidenceStatusBadge status={item.status} />
              </button>
            ))}
          </div>
        </details>
        {[...grounding.warnings, ...grounding.truncation].map((warning, index) => (
          <p key={`${warning}-${index}`} className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-[9px] text-amber-700 dark:text-amber-300">
            {warning}
          </p>
        ))}
      </CardContent>
    </Card>
  );
}

function graphFromArtifact(artifact: AiGraphArtifact): ExplorerGraph {
  return {
    root_id: artifact.root_id,
    nodes: artifact.nodes,
    edges: artifact.edges,
    snapshot_id: artifact.snapshot_id,
    depth: 1,
    partial: artifact.partial,
    warnings: artifact.warnings,
    cache: {} as ExplorerGraph["cache"],
    permissions: {} as ExplorerGraph["permissions"],
  };
}

function mergeExplorerGraph(left: ExplorerGraph, right: ExplorerGraph): ExplorerGraph {
  const nodes = new Map(left.nodes.map((item) => [item.id, item]));
  const edges = new Map(left.edges.map((item) => [item.id, item]));
  right.nodes.forEach((item) => nodes.set(item.id, item));
  right.edges.forEach((item) => edges.set(item.id, item));
  return {
    ...left,
    ...right,
    root_id: left.root_id,
    nodes: [...nodes.values()],
    edges: [...edges.values()],
    partial: right.partial,
  };
}

function GraphArtifactCard({ artifact, sessionId }: { artifact: AiGraphArtifact; sessionId: string }) {
  const setTab = useUiStore((state) => state.setTab);
  const setExplorerGraph = useSchemaExplorerStore((state) => state.setGraph);
  const setSelectedIds = useSchemaExplorerStore((state) => state.setSelectedIds);
  const [graph, setGraph] = React.useState<ExplorerGraph>(() => graphFromArtifact(artifact));
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState("");
  React.useEffect(() => setGraph(graphFromArtifact(artifact)), [artifact]);

  const expand = async (id: string) => {
    setLoading(true);
    setError("");
    try {
      const expanded = await api.expandAiGraph(sessionId, {
        node_id: id,
        direction: "both",
        include_dependencies: true,
      });
      setGraph((current) => mergeExplorerGraph(current, expanded));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "This graph branch could not be expanded.");
    } finally {
      setLoading(false);
    }
  };
  const openFull = (selectedId = graph.root_id) => {
    setExplorerGraph(graph);
    setSelectedIds([selectedId]);
    setTab("schema-explorer");
  };
  return (
    <Card className="mt-4 overflow-hidden">
      <CardHeader className="border-b bg-muted/30 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <GitBranch className="h-4 w-4 text-primary" />
          <CardTitle className="min-w-0 flex-1 text-xs">{artifact.title}</CardTitle>
          <Badge variant="outline">{graph.nodes.length} nodes</Badge>
          <Button size="sm" variant="outline" className="h-7" onClick={() => openFull()}>Open in Schema Explorer</Button>
        </div>
        <CardDescription className="text-[9px]">
          Relationship and dependency directions come from snapshot {artifact.snapshot_id.slice(0, 12)}.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        <div className="h-[360px] min-w-0">
          <SchemaGraph
            graph={graph}
            loading={loading}
            onSelectObject={openFull}
            onSelectColumn={openFull}
            onSelectEdge={() => undefined}
            onExpand={(id) => void expand(id)}
          />
        </div>
        <div className="flex items-center gap-2 border-t p-2">
          <Button size="sm" variant="outline" className="h-7 text-[10px]" disabled={loading} onClick={() => void expand(graph.root_id)}>
            {loading ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plus className="h-3 w-3" />} Expand branch
          </Button>
          {graph.partial && <span className="text-[9px] text-amber-600">Progressive graph: more nodes are available.</span>}
          {error && <span className="text-[9px] text-destructive">{error}</span>}
        </div>
      </CardContent>
    </Card>
  );
}

function ClarificationCard({
  artifact,
  onChoose,
}: {
  artifact: AiClarificationArtifact;
  onChoose: (candidate: AiClarificationArtifact["candidates"][number]) => void;
}) {
  return (
    <Card className="mt-4 border-amber-500/30">
      <CardHeader className="p-3 pb-2">
        <CardTitle className="flex items-center gap-2 text-xs"><TriangleAlert className="h-4 w-4 text-amber-500" /> Clarification required</CardTitle>
        <CardDescription className="text-[10px]">{artifact.question}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 p-3 pt-0 sm:grid-cols-2">
        {artifact.candidates.map((candidate) => (
          <button
            type="button"
            key={`${candidate.id}:${candidate.qualified_name}`}
            className="rounded-md border p-2 text-left text-[10px] hover:border-primary hover:bg-primary/5"
            onClick={() => onChoose(candidate)}
          >
            <span className="block font-medium">{candidate.qualified_name}</span>
            <span className="capitalize text-muted-foreground">
              {candidate.kind === "database_navigation" ? "Open database connection" : candidate.kind}
            </span>
          </button>
        ))}
      </CardContent>
    </Card>
  );
}

function ReadProposalCard({ proposal, onApprove }: { proposal: AiReadQueryProposal; onApprove: () => void }) {
  const valid = ["valid", "verified"].includes(proposal.validation_status);
  return (
    <Card className="mt-4 border-blue-500/30">
      <CardHeader className="p-3 pb-2">
        <div className="flex flex-wrap items-center gap-2">
          <LockKeyhole className="h-4 w-4 text-blue-500" />
          <CardTitle className="min-w-0 flex-1 text-xs">Confirmed data read required</CardTitle>
          <Badge variant={valid ? "success" : "destructive"}>{proposal.validation_status}</Badge>
          <Button size="sm" className="h-7" disabled={!valid} onClick={onApprove}><Play className="h-3.5 w-3.5" /> Review & execute</Button>
        </div>
        <CardDescription className="text-[9px]">
          The query has not run. Approval is one-time, scope-bound, and expires at {new Date(proposal.expires_at).toLocaleTimeString()}.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-3 pt-0">
        <pre className="max-h-48 overflow-auto rounded bg-slate-950 p-3 text-[10px] text-slate-100">{proposal.candidate_sql}</pre>
        <div className="mt-2 flex flex-wrap gap-1">
          {proposal.accessed_objects.map((item) => <Badge key={item} variant="outline">{item}</Badge>)}
          <Badge variant="outline">{proposal.limits.timeout_seconds}s timeout</Badge>
          <Badge variant="outline">{proposal.limits.max_rows} rows local</Badge>
          {proposal.sensitive_result && <Badge variant="destructive">Provider sharing blocked</Badge>}
        </div>
      </CardContent>
    </Card>
  );
}

export function ReadApprovalDialog({
  proposal,
  running,
  onClose,
  onExecute,
}: {
  proposal: AiReadQueryProposal | null;
  running: boolean;
  onClose: () => void;
  onExecute: (sharing: "local_only" | "share_non_sensitive") => void;
}) {
  const expired = proposal ? new Date(proposal.expires_at).getTime() <= Date.now() : false;
  const executable = Boolean(proposal && !expired && ["valid", "verified"].includes(proposal.validation_status));
  return (
    <Dialog open={Boolean(proposal)} onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-h-[90vh] max-w-3xl overflow-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><LockKeyhole className="h-5 w-5 text-primary" /> Confirm one read-only database query</DialogTitle>
        </DialogHeader>
        {proposal && (
          <div className="space-y-3 text-xs">
            <p className="rounded border border-blue-500/30 bg-blue-500/10 p-2">
              Nothing executes until you choose one option below. This approval is bound to your principal, session, conversation, current catalogue snapshot, and exact SQL hash.
            </p>
            <pre className="max-h-64 overflow-auto rounded bg-slate-950 p-3 text-[11px] leading-5 text-slate-100">{proposal.candidate_sql}</pre>
            <div className="grid gap-2 sm:grid-cols-2">
              <ContextRow label="Snapshot" value={proposal.snapshot_id.slice(0, 16)} />
              <ContextRow label="Expires" value={new Date(proposal.expires_at).toLocaleString()} />
              <ContextRow label="Local cap" value={`${proposal.limits.max_rows} rows / ${Math.round(proposal.limits.max_result_bytes / 1024)} KB`} />
              <ContextRow label="Provider cap" value={`${proposal.limits.provider_share_rows} rows / ${Math.round(proposal.limits.provider_share_bytes / 1024)} KB`} />
              <ContextRow label="Timeout" value={`${proposal.limits.timeout_seconds} seconds`} />
              <ContextRow label="Scan operators" value={String(proposal.estimated_plan.scan_operators ?? "unavailable")} />
            </div>
            {proposal.estimated_plan.warning && <p className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-amber-700 dark:text-amber-300">{proposal.estimated_plan.warning}</p>}
            {proposal.sensitive_result && <p className="rounded border border-destructive/30 bg-destructive/10 p-2 text-destructive">A sensitive or classified output column was detected. The result can only be displayed locally.</p>}
            {expired && <p className="text-destructive">This one-time approval has expired. Ask the assistant to generate a fresh proposal.</p>}
          </div>
        )}
        <DialogFooter className="flex-wrap">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button variant="secondary" disabled={!executable || running} onClick={() => onExecute("local_only")}>
            <Table2 className="h-4 w-4" /> Execute & display locally
          </Button>
          <Button disabled={!executable || running || !proposal?.sharing_allowed || proposal.sensitive_result} onClick={() => onExecute("share_non_sensitive")}>
            <Sparkles className="h-4 w-4" /> Execute & share bounded result
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ReadResultCard({ result, onClear }: { result: AiReadRunResult; onClear: () => void }) {
  return (
    <Card className="border-blue-500/30">
      <CardHeader className="border-b bg-muted/30 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <Table2 className="h-4 w-4 text-blue-500" />
          <CardTitle className="min-w-0 flex-1 text-xs">Ephemeral confirmed result</CardTitle>
          <Badge variant="success">{result.row_count} rows</Badge>
          <Badge variant={result.shared_with_provider ? "secondary" : "outline"}>
            {result.shared_with_provider ? "Bounded result shared" : "Local only"}
          </Badge>
          <Button variant="ghost" size="sm" className="h-7" onClick={onClear}>Clear from memory</Button>
        </div>
        <CardDescription className="text-[9px]">This result is not stored in conversation history, SQLite, logs, telemetry, or support bundles.</CardDescription>
      </CardHeader>
      <CardContent className="max-h-80 overflow-auto p-0">
        <table className="min-w-full text-left text-[10px]">
          <thead className="sticky top-0 bg-card">
            <tr>{result.columns.map((column, index) => <th key={`${column}-${index}`} className="whitespace-nowrap border-b border-r px-2 py-1.5 font-medium">{column}</th>)}</tr>
          </thead>
          <tbody>
            {result.rows.map((row, rowIndex) => (
              <tr key={rowIndex} className="odd:bg-muted/20">
                {row.map((value, columnIndex) => <td key={columnIndex} className="max-w-80 truncate border-b border-r px-2 py-1.5" title={String(value ?? "NULL")}>{value === null ? <span className="italic text-muted-foreground">NULL</span> : String(value)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
        {result.truncated && <p className="p-2 text-[9px] text-amber-600">Result truncated: {result.truncation_reason || "configured safety limit"}.</p>}
      </CardContent>
    </Card>
  );
}

function ArtifactCard({ artifact, onOpen }: { artifact: AiSqlArtifact; onOpen: () => void }) {
  const valid = ["valid", "verified"].includes(artifact.validation_status);
  const [view, setView] = React.useState("candidate");
  return (
    <Card className="mt-4 overflow-hidden">
      <CardHeader className="border-b bg-muted/30 p-3">
        <div className="flex items-center gap-2">
          <Code2 className="h-4 w-4 text-primary" />
          <CardTitle className="min-w-0 flex-1 text-xs">T-SQL candidate</CardTitle>
          <Badge variant={valid ? "success" : "destructive"}>{artifact.validation_status}</Badge>
          <Button size="sm" className="h-7" disabled={!valid} onClick={onOpen}>Open in Query Builder</Button>
        </div>
        <CardDescription className="text-[9px]">Stages an unapplied draft. It does not Apply, Validate, or Run.</CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        <Tabs value={view} onValueChange={setView}>
          <TabsList className="m-2 h-8">
            <TabsTrigger value="candidate" className="text-[10px]">Candidate</TabsTrigger>
            <TabsTrigger value="diff" className="text-[10px]">Diff</TabsTrigger>
            <TabsTrigger value="diagnostics" className="text-[10px]">Diagnostics</TabsTrigger>
            <TabsTrigger value="assumptions" className="text-[10px]">Assumptions</TabsTrigger>
            <TabsTrigger value="evidence" className="text-[10px]">Evidence</TabsTrigger>
          </TabsList>
          <TabsContent value="candidate" className="m-0"><pre className="max-h-80 overflow-auto bg-slate-950 p-4 text-[11px] leading-5 text-slate-100">{artifact.candidate_sql}</pre></TabsContent>
          <TabsContent value="diff" className="m-0"><pre className="max-h-80 overflow-auto bg-slate-950 p-4 text-[11px] leading-5 text-slate-100">{artifact.diff || "No original SQL was attached."}</pre></TabsContent>
          <TabsContent value="diagnostics" className="m-0 space-y-2 p-3">
            {artifact.diagnostics.map((item, index) => <div key={`${item.code}-${index}`} className="rounded-md border p-2 text-[10px]"><div className="flex gap-2"><Badge variant={item.blocking ? "destructive" : "outline"}>{item.code}</Badge><span>{item.message}</span></div>{item.remediation && <p className="mt-1 text-muted-foreground">{item.remediation}</p>}</div>)}
            {artifact.diagnostics.length === 0 && <p className="text-[10px] text-muted-foreground">No diagnostics.</p>}
          </TabsContent>
          <TabsContent value="assumptions" className="m-0 p-3"><ul className="list-disc space-y-1 pl-5 text-[10px]">{artifact.assumptions.map((item, index) => <li key={index}>{item}</li>)}</ul></TabsContent>
          <TabsContent value="evidence" className="m-0 space-y-2 p-3">{artifact.evidence.map((item, index) => <div key={index} className="flex items-start gap-2 text-[10px]"><EvidenceBadge label={item.label} /><span className="pt-0.5 text-muted-foreground">{item.detail}</span></div>)}</TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  );
}

function EvidenceBadge({ label }: { label: AiSqlArtifact["evidence"][number]["label"] }) {
  const variant = label === "Database validated" ? "success" : label === "Unresolved" ? "destructive" : "secondary";
  return <Badge variant={variant} className="shrink-0">{label}</Badge>;
}

function ContextPanel({
  className,
  profiles,
  profileId,
  onProfile,
  models,
  modelId,
  onModel,
  selectedProfile,
  selectedModel,
  context,
  status,
  onRefreshCatalog,
  onRefreshModels,
  onTest,
  onSetup,
  onDelete,
  onClearCredential,
  onAddManual,
  selectedObjects,
  onAttachObject,
  onRemoveObject,
  onPreview,
}: {
  className?: string;
  profiles: AiProviderProfile[];
  profileId: string;
  onProfile: (value: string) => void;
  models: AiModel[];
  modelId: string;
  onModel: (value: string) => void;
  selectedProfile: AiProviderProfile | null;
  selectedModel: AiModel | null;
  context: AiContextPreview | null;
  status: string;
  onRefreshCatalog: () => Promise<void>;
  onRefreshModels: () => Promise<void>;
  onTest: (manualModel?: string) => Promise<void>;
  onSetup: (provider: AiProviderKind) => void;
  onDelete: () => Promise<void>;
  onClearCredential: () => Promise<void>;
  onAddManual: (model: string) => Promise<void>;
  selectedObjects: string[];
  onAttachObject: (value: string) => void;
  onRemoveObject: (value: string) => void;
  onPreview: () => void;
}) {
  const [manual, setManual] = React.useState("");
  const [objectName, setObjectName] = React.useState("");
  return (
    <aside className={cn("min-h-0 flex-col overflow-auto", className)} aria-label="AI provider and context">
      <div className="space-y-4 p-4">
        <section>
          <h2 className="mb-2 flex items-center gap-2 text-xs font-semibold"><Settings2 className="h-3.5 w-3.5" /> Provider and model</h2>
          <label className="block text-[10px] text-muted-foreground">
            Provider profile
            <Select value={profileId} onChange={(event) => onProfile(event.target.value)} className="mt-1 h-8 text-xs">
              {profiles.map((item) => <option key={item.id} value={item.id}>{item.name}{item.credential_source === "missing" ? " — setup required" : ""}</option>)}
            </Select>
          </label>
          {selectedProfile && (
            <div className="mt-2 rounded-md border p-2 text-[10px]">
              <div className="flex items-center gap-1.5">
                <Badge variant={selectedProfile.environment_managed ? "secondary" : "outline"}>
                  {selectedProfile.environment_managed ? "Environment managed" : "Principal override"}
                </Badge>
                {selectedProfile.credential_source === "missing" && <Badge variant="destructive">API key required</Badge>}
                <Badge variant={selectedProfile.test_status === "passed" ? "success" : selectedProfile.test_status === "failed" ? "destructive" : "outline"}>{selectedProfile.test_status}</Badge>
              </div>
              <p className="mt-2 text-muted-foreground">{suffix(selectedProfile)}</p>
              {selectedProfile.endpoint && <p className="mt-1 truncate text-muted-foreground" title={selectedProfile.endpoint}>{selectedProfile.endpoint}</p>}
              <div className="mt-2 flex flex-wrap gap-1">
                <Button variant="outline" size="sm" className="h-6 text-[9px]" onClick={() => void onTest()} disabled={selectedProfile.credential_source === "missing"}>Test</Button>
                <Button variant="outline" size="sm" className="h-6 text-[9px]" onClick={() => onSetup(selectedProfile.provider)}>{selectedProfile.credential_source === "missing" ? "Configure key" : selectedProfile.environment_managed ? "Override" : "Add profile"}</Button>
                {!selectedProfile.environment_managed && selectedProfile.credential_source === "user" && <Button variant="ghost" size="sm" className="h-6 text-[9px]" onClick={() => void onClearCredential()}>Use environment key</Button>}
                {!selectedProfile.environment_managed && <Button variant="ghost" size="sm" className="h-6 text-[9px] text-destructive" onClick={() => void onDelete()}>Remove</Button>}
              </div>
            </div>
          )}
          <label className="mt-2 block text-[10px] text-muted-foreground">
            Model
            <span className="mt-1 flex gap-1">
              <Select value={modelId} onChange={(event) => onModel(event.target.value)} className="h-8 min-w-0 flex-1 text-xs" disabled={models.length === 0}>
                <option value="">Select a model</option>
                {models.map((item) => <option key={item.id} value={item.id}>{item.display_name}{item.source === "manual" ? " (manual)" : ""}{item.grounded_ready ? "" : " — test required"}</option>)}
              </Select>
              <Button
                variant="outline"
                size="sm"
                className="h-8 px-2"
                onClick={() => void onRefreshModels()}
                disabled={!selectedProfile || selectedProfile.credential_source === "missing"}
                aria-label="Refresh model catalog"
                title={selectedProfile?.credential_source === "missing" ? "Configure an API key first" : "Refresh model catalog"}
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </span>
          </label>
          {selectedProfile?.credential_source === "missing" && (
            <p className="mt-1 text-[10px] text-amber-400">
              Configure a provider key to discover its available models.
            </p>
          )}
          {selectedProfile && selectedProfile.credential_source !== "missing" && (
            <p className="mt-1 text-[10px] text-muted-foreground">
              Live catalog: {models.length} model{models.length === 1 ? "" : "s"} · refreshes automatically every 10 minutes
            </p>
          )}
          {selectedModel && <div className="mt-2 flex flex-wrap gap-1"><Badge variant="outline">Streaming</Badge>{selectedModel.structured_output && <Badge variant="outline">Native structured output</Badge>}{selectedModel.reasoning && <Badge variant="outline">Reasoning</Badge>}<Badge variant={selectedModel.grounded_ready ? "success" : "destructive"}>{selectedModel.grounded_ready ? "Grounded ready" : "Grounding test required"}</Badge></div>}
          {selectedProfile && !selectedProfile.environment_managed && (
            <div className="mt-2">
              <div className="flex gap-1">
                <Input value={manual} onChange={(event) => setManual(event.target.value)} placeholder="Manual model ID" className="h-7 text-[10px]" />
                <Button variant="outline" size="sm" className="h-7 px-2" onClick={async () => { await onAddManual(manual); setManual(""); }} disabled={!manual.trim()}><Plus className="h-3 w-3" /></Button>
              </div>
              {selectedProfile.manual_model_ids.filter((item) => !selectedProfile.tested_manual_model_ids.includes(item)).map((item) => (
                <div key={item} className="mt-1 flex items-center justify-between rounded border px-2 py-1 text-[9px]"><span className="truncate">{item}</span><button className="text-primary underline" onClick={() => void onTest(item)}>Test to enable</button></div>
              ))}
            </div>
          )}
          {selectedProfile?.provider === "github_models" && <p className="mt-2 text-[9px] text-muted-foreground">GitHub Models is useful for free, rate-limited prototyping where available; it is not unlimited production inference.</p>}
        </section>

        <section className="border-t pt-4">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-xs font-semibold"><ShieldCheck className="h-3.5 w-3.5" /> Accuracy readiness</h2>
            <Button variant="ghost" size="sm" className="h-6 text-[9px]" onClick={() => void onRefreshCatalog()}>
              <RefreshCw className="h-3 w-3" /> Refresh
            </Button>
          </div>
          {context?.snapshot_id ? (
            <div className="space-y-2 text-[10px]">
              <div className="flex flex-wrap items-center gap-1">
                <Badge variant={context.fresh ? "success" : "destructive"}>{context.fresh ? "Fresh" : "Stale / unavailable"}</Badge>
                {context.refreshed && <Badge variant="secondary">Refreshed now</Badge>}
              </div>
              <ContextRow label="Snapshot" value={context.snapshot_id.slice(0, 16)} />
              <ContextRow label="Visible objects" value={(context.catalog_object_count ?? 0).toLocaleString()} />
              <ContextRow label="Visible columns" value={(context.catalog_column_count ?? 0).toLocaleString()} />
              <ContextRow label="Declared relationships" value={(context.catalog_relationship_count ?? 0).toLocaleString()} />
              <ContextRow label="Resolved objects" value={String(context.resolved_objects?.length ?? 0)} />
              <ContextRow label="Evidence records" value={String(Object.values(context.evidence_counts ?? {}).reduce((sum, value) => sum + value, 0))} />
              <ContextRow label="VIEW DEFINITION" value={context.capabilities.view_definition ? "Available" : "Missing / partial"} />
              <ContextRow label="Dependencies" value={context.capabilities.dependencies ? "Available" : "Partial"} />
              <ContextRow label="SELECT" value={context.permissions.select ? "Available" : "Not confirmed"} />
              <ContextRow label="Profiling" value={context.permissions.profiling ? "Available with approval" : "Unavailable"} />
              <ContextRow label="Estimated plan" value="Checked per proposal" />
              <div className="flex flex-wrap gap-1">
                {Object.entries(context.evidence_counts ?? {}).map(([label, count]) => (
                  <Badge key={label} variant="outline" className="capitalize">{label.replaceAll("_", " ")}: {count}</Badge>
                ))}
              </div>
              {[...context.warnings, ...context.truncation].map((warning, index) => (
                <p key={`${warning}-${index}`} className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-amber-700 dark:text-amber-300">{warning}</p>
              ))}
            </div>
          ) : (
            <p className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-[10px] text-amber-700 dark:text-amber-300">
              No permission-scoped catalogue snapshot is loaded. Preview or refresh before relying on database facts.
            </p>
          )}
        </section>

        <section className="border-t pt-4">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-xs font-semibold"><Database className="h-3.5 w-3.5" /> Attached context</h2>
            <Button variant="ghost" size="sm" className="h-6 text-[9px]" onClick={onPreview}>Preview</Button>
          </div>
          <div className="mb-3">
            <div className="flex gap-1">
              <Input value={objectName} onChange={(event) => setObjectName(event.target.value)} placeholder="Attach dbo.ObjectName" className="h-7 text-[10px]" />
              <Button variant="outline" size="sm" className="h-7 px-2" onClick={() => { const value = objectName.trim(); if (value) onAttachObject(value); setObjectName(""); }} disabled={!objectName.trim()}><Plus className="h-3 w-3" /></Button>
            </div>
            <div className="mt-2 flex flex-wrap gap-1">
              {selectedObjects.map((item) => <Badge key={item} variant="secondary" className="gap-1">{item}<button onClick={() => onRemoveObject(item)} aria-label={`Detach ${item}`}><X className="h-2.5 w-2.5" /></button></Badge>)}
            </div>
          </div>
          {context ? (
            <div className="space-y-2 text-[10px]">
              <ContextRow label="Database" value={context.database} />
              <ContextRow label="Resolved objects" value={String(context.resolved_objects?.length || context.tables.length)} />
              <ContextRow label="Evidence" value={String(Object.values(context.evidence_counts ?? {}).reduce((sum, value) => sum + value, 0))} />
              <ContextRow label="Relationships" value={String(context.relationships.length)} />
              <ContextRow label="Relevant definitions" value={String(context.objects.length)} />
              <ContextRow label="Current SQL" value={context.current_sql_included ? "Included" : "Not included"} />
              <ContextRow label="Output columns" value={String(context.output_columns.length)} />
              <ContextRow label="Characters" value={context.character_count.toLocaleString()} />
              {context.tables.length === 0 && selectedObjects.length === 0 && (
                <p className="rounded border border-blue-500/30 bg-blue-500/10 p-2 text-blue-700 dark:text-blue-300">
                  Database connected. Ask a specific question or attach an object; the backend investigates the full permission-scoped catalogue without dumping the entire database into one provider prompt.
                </p>
              )}
              {context.truncation.map((item, index) => <p key={index} className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-amber-700 dark:text-amber-300">{item}</p>)}
            </div>
          ) : <p className="text-[10px] text-muted-foreground">Preview the bounded metadata and SQL context before sending.</p>}
        </section>

        <section className="border-t pt-4">
          <h2 className="mb-2 flex items-center gap-2 text-xs font-semibold"><ShieldCheck className="h-3.5 w-3.5" /> Privacy and validation</h2>
          <div className="space-y-2 text-[10px] text-muted-foreground">
            <p>Local usage telemetry stays in this installation.</p>
            <p>Prompts plus relevant SQL definitions and metadata selected by the grounded backend are transmitted to the selected AI provider.</p>
            <p>Credentials, connection strings, unrelated definitions, and unapproved result rows are never attached.</p>
            <p>Data rows require a separate one-time confirmation. Sensitive columns can never be shared with the provider.</p>
            <p>Provider calls are stateless; conversation history stays encrypted locally for 30 days.</p>
          </div>
          <div className="mt-3 rounded-md border p-2">
            <p className="text-[10px] font-medium">Current status</p>
            <p className="mt-1 text-[10px] text-muted-foreground" aria-live="polite">{status}</p>
          </div>
        </section>
      </div>
    </aside>
  );
}

function ContextRow({ label, value }: { label: string; value: string }) {
  return <div className="flex justify-between gap-3 border-b pb-1"><span className="text-muted-foreground">{label}</span><span className="truncate font-medium">{value}</span></div>;
}

function MobilePanel({ open, side, onClose, children }: { open: boolean; side: "left" | "right"; onClose: () => void; children: React.ReactNode }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 xl:hidden">
      <button className="absolute inset-0 bg-black/50" onClick={onClose} aria-label="Close panel" />
      <div className={cn("absolute inset-y-0", side === "left" ? "left-0" : "right-0")}>
        <button className={cn("absolute top-2 z-10 rounded-full border bg-background p-1", side === "left" ? "right-2" : "left-2")} onClick={onClose} aria-label="Close panel"><X className="h-4 w-4" /></button>
        {children}
      </div>
    </div>
  );
}

export function ProviderSetupDialog({
  open,
  onOpenChange,
  provider,
  sessionId,
  environmentCredentialAvailable,
  onConfigured,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  provider: AiProviderKind;
  sessionId: string;
  environmentCredentialAvailable: boolean;
  onConfigured: (
    profile: AiProviderProfile,
    selectedModel: AiModel,
    catalog: AiModel[]
  ) => Promise<void>;
}) {
  const [name, setName] = React.useState("");
  const [apiKey, setApiKey] = React.useState("");
  const [endpoint, setEndpoint] = React.useState("");
  const [deployment, setDeployment] = React.useState("");
  const [createdProfile, setCreatedProfile] = React.useState<AiProviderProfile | null>(null);
  const [catalog, setCatalog] = React.useState<AiModel[]>([]);
  const [selectedModelId, setSelectedModelId] = React.useState("");
  const [step, setStep] = React.useState<"credentials" | "models">("credentials");
  const [saving, setSaving] = React.useState(false);
  const [discovering, setDiscovering] = React.useState(false);
  const [testing, setTesting] = React.useState(false);
  const [testMessage, setTestMessage] = React.useState("");
  const [groundedTestedModelId, setGroundedTestedModelId] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!open) return;
    setName(`${PROVIDER_LABELS[provider]} override`);
    setApiKey("");
    setEndpoint("");
    setDeployment("");
    setCreatedProfile(null);
    setCatalog([]);
    setSelectedModelId("");
    setStep("credentials");
    setDiscovering(false);
    setTesting(false);
    setTestMessage("");
    setGroundedTestedModelId("");
    setError(null);
  }, [open, provider]);

  const discover = async (profile: AiProviderProfile) => {
    setDiscovering(true);
    setError(null);
    try {
      const items = (await api.aiModels(sessionId, profile.id, true))
        .filter((item) => item.text && (item.source === "catalog" || item.tested));
      setCatalog(items);
      setSelectedModelId((current) => (
        items.some((item) => item.id === current) ? current : items[0]?.id ?? ""
      ));
      if (items.length === 0) {
        setError("The provider accepted the profile but did not report a compatible text model.");
      }
    } catch (cause) {
      setCatalog([]);
      setSelectedModelId("");
      setError(cause instanceof Error ? cause.message : "Models could not be discovered.");
    } finally {
      setDiscovering(false);
    }
  };

  const saveAndDiscover = async () => {
    setSaving(true);
    setError(null);
    try {
      const profile = await api.createAiProviderProfile(sessionId, {
        name,
        provider,
        api_key: apiKey.trim() || undefined,
        endpoint: endpoint || undefined,
        deployment: deployment || undefined,
      });
      setCreatedProfile(profile);
      setStep("models");
      await discover(profile);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Provider profile could not be saved.");
    } finally {
      setSaving(false);
    }
  };

  const testSelected = async () => {
    if (!createdProfile || !selectedModelId) return;
    setTesting(true);
    setTestMessage("");
    setError(null);
    try {
      const result = await api.testAiProviderProfile(
        sessionId,
        createdProfile.id,
        selectedModelId
      );
      setCreatedProfile(result.profile);
      setTestMessage(result.message);
      setGroundedTestedModelId(selectedModelId);
      setCatalog((current) => current.map((item) => (
        item.id === selectedModelId ? { ...item, grounded_ready: true } : item
      )));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The selected model test failed.");
    } finally {
      setTesting(false);
    }
  };

  const finish = async () => {
    if (!createdProfile || !selectedModelId) return;
    const selectedModel = catalog.find((item) => item.id === selectedModelId);
    if (!selectedModel) return;
    setSaving(true);
    setError(null);
    try {
      await api.updateAiPreferences(sessionId, {
        default_profile_id: createdProfile.id,
        default_model_id: selectedModel.id,
      });
      await onConfigured(createdProfile, selectedModel, catalog);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Default model could not be saved.");
    } finally {
      setSaving(false);
    }
  };

  const keyRequired = provider !== "openai_compatible" && !environmentCredentialAvailable;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {step === "credentials" ? "Configure" : "Choose a model for"} {PROVIDER_LABELS[provider]}
          </DialogTitle>
          <div className="flex items-center gap-2 text-[10px]">
            <Badge variant={step === "credentials" ? "secondary" : "success"}>1. Credentials</Badge>
            <span className="text-muted-foreground">→</span>
            <Badge variant={step === "models" ? "secondary" : "outline"}>2. Live models</Badge>
          </div>
          <p className="text-xs text-muted-foreground">
            {step === "credentials"
              ? "The key goes directly to the backend and is stored only as Fernet-encrypted data. It never enters browser storage."
              : "Models come from the provider's live catalog. Refreshing this list requires no application code change."}
          </p>
        </DialogHeader>
        {step === "credentials" ? (
          <>
            <div className="space-y-3">
              <label className="block text-xs"><span className="mb-1 block font-medium">Profile name</span><Input value={name} onChange={(event) => setName(event.target.value)} /></label>
              <label className="block text-xs">
                <span className="mb-1 block font-medium">API key or token</span>
                <Input
                  type="password"
                  autoComplete="off"
                  value={apiKey}
                  onChange={(event) => setApiKey(event.target.value)}
                  placeholder={environmentCredentialAvailable ? "Leave blank to inherit the environment credential" : "Required to discover available models"}
                />
              </label>
              {(provider === "openai_compatible" || provider === "azure_openai") && (
                <label className="block text-xs"><span className="mb-1 block font-medium">Endpoint</span><Input value={endpoint} onChange={(event) => setEndpoint(event.target.value)} placeholder={provider === "openai_compatible" ? "https://approved-host.example/v1" : "https://resource.openai.azure.com/openai/v1"} /></label>
              )}
              {provider === "azure_openai" && <label className="block text-xs"><span className="mb-1 block font-medium">Deployment name</span><Input value={deployment} onChange={(event) => setDeployment(event.target.value)} /></label>}
              {keyRequired && !apiKey.trim() && <p className="text-[10px] text-amber-500">Enter a provider API key to load the models available to your account.</p>}
              {provider === "openai_compatible" && <p className="text-[10px] text-muted-foreground">Web deployments require HTTPS and an operator-approved host. Packaged desktop can additionally use loopback HTTP for Ollama or LM Studio.</p>}
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
              <Button
                onClick={() => void saveAndDiscover()}
                disabled={
                  saving
                  || !name.trim()
                  || (keyRequired && !apiKey.trim())
                  || (provider === "openai_compatible" && !endpoint.trim())
                }
              >
                {saving && <Loader2 className="h-4 w-4 animate-spin" />} Save key & discover models
              </Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <div className="space-y-3">
              <div className="rounded-md border bg-muted/20 p-3">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-medium">Live provider catalog</p>
                    <p className="text-[10px] text-muted-foreground">
                      {discovering
                        ? "Discovering models…"
                        : `${catalog.length} compatible model${catalog.length === 1 ? "" : "s"} available to this key`}
                    </p>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-8"
                    onClick={() => createdProfile && void discover(createdProfile)}
                    disabled={discovering}
                  >
                    <RefreshCw className={cn("h-3.5 w-3.5", discovering && "animate-spin")} />
                    Refresh
                  </Button>
                </div>
              </div>
              <label className="block text-xs">
                <span className="mb-1 block font-medium">Default model</span>
                <Select
                  value={selectedModelId}
                  onChange={(event) => {
                    setSelectedModelId(event.target.value);
                    setTestMessage("");
                    setGroundedTestedModelId("");
                  }}
                  loading={discovering}
                  disabled={discovering || catalog.length === 0}
                  searchPlaceholder="Search all discovered models…"
                  emptyMessage="No compatible models reported"
                >
                  <option value="">Select a model</option>
                  {catalog.map((model) => (
                    <option key={model.id} value={model.id}>{model.display_name}</option>
                  ))}
                </Select>
              </label>
              {selectedModelId && (
                <div className="flex flex-wrap gap-1">
                  <Badge variant="outline">{selectedModelId}</Badge>
                  <Badge variant="outline">Streaming</Badge>
                  {catalog.find((item) => item.id === selectedModelId)?.structured_output && <Badge variant="outline">Structured output</Badge>}
                  {catalog.find((item) => item.id === selectedModelId)?.reasoning && <Badge variant="outline">Reasoning</Badge>}
                  <Badge variant={groundedTestedModelId === selectedModelId ? "success" : "destructive"}>
                    {groundedTestedModelId === selectedModelId ? "Grounded ready" : "Test required"}
                  </Badge>
                </div>
              )}
              <p className="text-[10px] text-muted-foreground">
                The catalog auto-refreshes every 10 minutes while AI Assistant is open. Provider launches and account permissions control which models appear.
              </p>
              {testMessage && <p className="rounded border border-emerald-500/30 bg-emerald-500/10 p-2 text-xs text-emerald-600 dark:text-emerald-300">{testMessage}</p>}
            </div>
            <DialogFooter className="flex-wrap">
              <Button variant="outline" onClick={() => onOpenChange(false)}>Close</Button>
              <Button
                variant="outline"
                onClick={() => void testSelected()}
                disabled={testing || discovering || !selectedModelId}
              >
                {testing && <Loader2 className="h-4 w-4 animate-spin" />} Test selected model
              </Button>
              <Button onClick={() => void finish()} disabled={saving || discovering || !selectedModelId || groundedTestedModelId !== selectedModelId}>
                {saving && <Loader2 className="h-4 w-4 animate-spin" />} Use this model
              </Button>
            </DialogFooter>
          </>
        )}
        {error && <p className="mt-3 rounded border border-destructive/30 bg-destructive/10 p-2 text-xs text-destructive">{error}</p>}
      </DialogContent>
    </Dialog>
  );
}
