"""Provider registry and normalized streaming adapters.

All provider traffic originates here in the backend. API keys, raw provider
errors, and provider-specific stream objects never cross the public API.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any, Iterator

import anthropic
import httpx
from google import genai
from google.genai import types as genai_types
from openai import OpenAI

from config import get_settings


AI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "answer": {"type": "string"},
        "candidate_sql": {"type": ["string", "null"]},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "text": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": [
                            "database_verified",
                            "catalog_verified",
                            "statically_resolved",
                            "inferred",
                            "unresolved",
                        ],
                    },
                    "evidence_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                "required": ["text", "status", "evidence_ids"],
            },
        },
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "arguments_json": {"type": "string"},
                },
                "required": ["name", "arguments_json"],
            },
        },
    },
    "required": [
        "answer", "candidate_sql", "assumptions", "evidence",
        "evidence_ids", "claims", "tool_calls",
    ],
}


class AiProviderError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass
class ProviderChunk:
    delta: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    completed: bool = False


@dataclass
class ResolvedProviderProfile:
    id: str
    provider: str
    name: str
    api_key: str
    endpoint: str = ""
    deployment: str = ""
    api_version: str = ""
    manual_model_ids: list[str] = field(default_factory=list)
    tested_manual_model_ids: list[str] = field(default_factory=list)
    safety_identifier: str = ""


def _safe_error(exc: Exception) -> AiProviderError:
    name = type(exc).__name__.casefold()
    cause = getattr(exc, "__cause__", None)
    cause_name = type(cause).__name__.casefold() if cause is not None else ""
    status = getattr(exc, "status_code", None) or getattr(
        getattr(exc, "response", None), "status_code", None
    )
    body = str(getattr(exc, "body", "")).casefold()
    if "localprotocolerror" in cause_name or "localprotocolerror" in name:
        return AiProviderError(
            "AUTH_FAILED",
            "The API key format is invalid. Paste the raw key without spaces, quotes, or line breaks.",
        )
    if status in (401, 403) or "authentication" in name or "permission" in name:
        return AiProviderError("AUTH_FAILED", "The provider rejected these credentials.")
    if status == 404:
        return AiProviderError("MODEL_NOT_FOUND", "The selected model was not found.")
    if status == 429 or "rate" in name:
        if "quota" in body or "billing" in body:
            return AiProviderError("QUOTA_EXCEEDED", "The provider quota is exhausted.")
        return AiProviderError("RATE_LIMITED", "The provider rate limit was reached.", retryable=True)
    if status is not None and int(status) >= 500:
        return AiProviderError("PROVIDER_UNAVAILABLE", "The provider is temporarily unavailable.", retryable=True)
    if "timeout" in name or isinstance(exc, TimeoutError):
        return AiProviderError("TIMEOUT", "The provider request timed out.", retryable=True)
    if "connection" in name or cause_name in {
        "connecterror", "connecttimeout", "proxyerror", "sslerror",
    }:
        return AiProviderError(
            "PROVIDER_UNAVAILABLE",
            "Could not connect to the provider. Check internet access, proxy settings, and the provider endpoint.",
            retryable=True,
        )
    if "context" in str(exc).casefold() and (
        "large" in str(exc).casefold() or "length" in str(exc).casefold()
    ):
        return AiProviderError("CONTEXT_TOO_LARGE", "The selected context exceeds the model limit.")
    return AiProviderError("PROVIDER_UNAVAILABLE", "The provider could not complete the request.")


def _http_client() -> httpx.Client:
    return httpx.Client(
        follow_redirects=False,
        timeout=get_settings().ai_request_timeout_seconds,
    )


def _is_text_generation_model(model_id: str) -> bool:
    normalized = model_id.casefold()
    blocked = (
        "embedding",
        "moderation",
        "realtime",
        "audio",
        "whisper",
        "transcribe",
        "text-to-speech",
        "tts-",
        "dall-e",
        "gpt-image",
        "sora",
    )
    return bool(normalized) and not any(value in normalized for value in blocked)


def _is_openai_responses_model(model_id: str) -> bool:
    normalized = model_id.casefold()
    # The Models API reports availability and identifiers, but not a reliable
    # per-endpoint capability flag. Keep the catalog future-friendly by
    # excluding known non-Responses legacy families instead of maintaining an
    # allowlist that must change whenever OpenAI launches a new GPT/reasoning
    # family. A selected catalog model can still be tested before first use.
    legacy_or_specialized = (
        "ada",
        "babbage",
        "curie",
        "davinci",
        "text-",
        "code-",
        "computer-use",
    )
    return (
        _is_text_generation_model(model_id)
        and not normalized.startswith(legacy_or_specialized)
    )


class ProviderAdapter:
    structured_output = False
    reasoning = False

    def list_models(self, profile: ResolvedProviderProfile) -> list[dict[str, Any]]:
        raise NotImplementedError

    def stream_generation(
        self,
        profile: ResolvedProviderProfile,
        *,
        model_id: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        cancel: threading.Event,
    ) -> Iterator[ProviderChunk]:
        raise NotImplementedError

    def test_credentials(self, profile: ResolvedProviderProfile, model_id: str = "") -> str:
        if model_id:
            chunks = self.stream_generation(
                profile,
                model_id=model_id,
                system_prompt=(
                    "This is a grounded-mode capability test. Return exactly one "
                    "JSON object matching the configured response schema. It must "
                    "contain one tool call named catalog_search whose arguments_json "
                    "is the JSON string "
                    "'{\"query\":\"GroundedCapabilityTest\",\"kinds\":[\"table\"]}'. "
                    "Use answer 'capability-test', candidate_sql null, and empty "
                    "assumptions, evidence, evidence_ids, and claims."
                ),
                messages=[{"role": "user", "content": "Credential test."}],
                cancel=threading.Event(),
            )
            content = ""
            for chunk in chunks:
                content += chunk.delta
                if chunk.completed:
                    break
            try:
                payload = json.loads(content)
                calls = payload.get("tool_calls")
                call = calls[0] if isinstance(calls, list) and len(calls) == 1 else {}
                arguments = json.loads(str(call.get("arguments_json") or ""))
                valid = (
                    payload.get("answer") == "capability-test"
                    and payload.get("candidate_sql") is None
                    and call.get("name") == "catalog_search"
                    and arguments == {
                        "query": "GroundedCapabilityTest",
                        "kinds": ["table"],
                    }
                )
            except (TypeError, ValueError, json.JSONDecodeError):
                valid = False
            if not valid:
                raise AiProviderError(
                    "OUTPUT_INVALID",
                    (
                        f"Model '{model_id}' did not pass the grounded structured "
                        "action protocol test."
                    ),
                )
            return (
                f"Credentials and model '{model_id}' passed the grounded "
                "database protocol test."
            )
        models = self.list_models(profile)
        return f"Credentials accepted. {len(models)} compatible models discovered."

    def cancel(self, cancellation: threading.Event) -> None:
        """Signal an in-flight normalized stream to close at its next boundary."""
        cancellation.set()

    @staticmethod
    def _model(
        profile: ResolvedProviderProfile,
        model_id: str,
        display_name: str = "",
        **metadata: Any,
    ) -> dict[str, Any]:
        return {
            "id": model_id,
            "display_name": display_name or model_id,
            "provider": profile.provider,
            "profile_id": profile.id,
            "text": True,
            "streaming": True,
            "structured_output": False,
            "reasoning": False,
            "context_limit": None,
            "output_limit": None,
            "source": "catalog",
            "tested": True,
            **metadata,
        }


class OpenAIResponsesAdapter(ProviderAdapter):
    structured_output = True
    reasoning = True

    def _client(self, profile: ResolvedProviderProfile) -> OpenAI:
        return OpenAI(
            api_key=profile.api_key,
            base_url=profile.endpoint or get_settings().openai_base_url,
            timeout=get_settings().ai_request_timeout_seconds,
            max_retries=0,
            http_client=_http_client(),
        )

    def list_models(self, profile: ResolvedProviderProfile) -> list[dict[str, Any]]:
        try:
            with self._client(profile) as client:
                items = client.models.list()
                return [
                    self._model(
                        profile,
                        item.id,
                        structured_output=True,
                        reasoning=item.id.startswith(("gpt-", "o")),
                    )
                    for item in items
                    if _is_openai_responses_model(str(getattr(item, "id", "")))
                ]
        except Exception as exc:
            raise _safe_error(exc) from exc

    def stream_generation(
        self,
        profile: ResolvedProviderProfile,
        *,
        model_id: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        cancel: threading.Event,
    ) -> Iterator[ProviderChunk]:
        try:
            with self._client(profile) as client:
                stream = client.responses.create(
                    model=model_id,
                    instructions=system_prompt,
                    input=[
                        {"role": item["role"], "content": item["content"]}
                        for item in messages
                    ],
                    text={
                        "format": {
                            "type": "json_schema",
                            "name": "ai_assistant_response",
                            "strict": True,
                            "schema": AI_RESPONSE_SCHEMA,
                        }
                    },
                    safety_identifier=profile.safety_identifier or profile.id,
                    store=False,
                    stream=True,
                )
                input_tokens = 0
                output_tokens = 0
                for event in stream:
                    if cancel.is_set():
                        stream.close()
                        break
                    event_type = str(getattr(event, "type", ""))
                    if event_type == "response.output_text.delta":
                        yield ProviderChunk(delta=str(getattr(event, "delta", "")))
                    elif event_type == "response.completed":
                        usage = getattr(getattr(event, "response", None), "usage", None)
                        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
                        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
                yield ProviderChunk(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    completed=True,
                )
        except Exception as exc:
            raise _safe_error(exc) from exc


class AnthropicMessagesAdapter(ProviderAdapter):
    structured_output = True
    reasoning = True

    def _client(self, profile: ResolvedProviderProfile) -> anthropic.Anthropic:
        return anthropic.Anthropic(
            api_key=profile.api_key,
            base_url=profile.endpoint or get_settings().anthropic_base_url,
            timeout=get_settings().ai_request_timeout_seconds,
            max_retries=0,
            http_client=_http_client(),
        )

    def list_models(self, profile: ResolvedProviderProfile) -> list[dict[str, Any]]:
        try:
            with self._client(profile) as client:
                return [
                    self._model(
                        profile,
                        item.id,
                        getattr(item, "display_name", "") or item.id,
                        structured_output=True,
                        reasoning=True,
                    )
                    for item in client.models.list(limit=100).data
                ]
        except Exception as exc:
            raise _safe_error(exc) from exc

    def stream_generation(
        self,
        profile: ResolvedProviderProfile,
        *,
        model_id: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        cancel: threading.Event,
    ) -> Iterator[ProviderChunk]:
        try:
            with self._client(profile) as client:
                with client.messages.stream(
                    model=model_id,
                    max_tokens=8192,
                    system=system_prompt,
                    messages=[
                        {"role": item["role"], "content": item["content"]}
                        for item in messages
                    ],
                    output_format={
                        "type": "json_schema",
                        "schema": AI_RESPONSE_SCHEMA,
                    },
                ) as stream:
                    for text in stream.text_stream:
                        if cancel.is_set():
                            stream.close()
                            break
                        yield ProviderChunk(delta=text)
                    final = stream.get_final_message()
                    usage = getattr(final, "usage", None)
                    yield ProviderChunk(
                        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
                        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
                        completed=True,
                    )
        except Exception as exc:
            raise _safe_error(exc) from exc


class GeminiAdapter(ProviderAdapter):
    structured_output = True
    reasoning = True

    def _client(self, profile: ResolvedProviderProfile) -> genai.Client:
        http_options: dict[str, Any] = {
            "timeout": get_settings().ai_request_timeout_seconds * 1000,
        }
        if profile.endpoint:
            http_options["base_url"] = profile.endpoint
        return genai.Client(api_key=profile.api_key, http_options=http_options)

    def list_models(self, profile: ResolvedProviderProfile) -> list[dict[str, Any]]:
        try:
            client = self._client(profile)
            result = []
            for item in client.models.list(config={"page_size": 100}):
                model_id = str(getattr(item, "name", "")).removeprefix("models/")
                actions = set(getattr(item, "supported_actions", None) or [])
                if model_id and (not actions or "generateContent" in actions):
                    result.append(self._model(
                        profile,
                        model_id,
                        str(getattr(item, "display_name", "") or model_id),
                        structured_output=True,
                        reasoning=True,
                        context_limit=getattr(item, "input_token_limit", None),
                        output_limit=getattr(item, "output_token_limit", None),
                    ))
            return result
        except Exception as exc:
            raise _safe_error(exc) from exc

    def stream_generation(
        self,
        profile: ResolvedProviderProfile,
        *,
        model_id: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        cancel: threading.Event,
    ) -> Iterator[ProviderChunk]:
        try:
            client = self._client(profile)
            prompt = "\n\n".join(
                f"{item['role'].upper()}:\n{item['content']}" for item in messages
            )
            input_tokens = 0
            output_tokens = 0
            for chunk in client.models.generate_content_stream(
                model=model_id,
                contents=prompt,
                config=genai_types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    response_mime_type="application/json",
                    response_json_schema=AI_RESPONSE_SCHEMA,
                ),
            ):
                if cancel.is_set():
                    break
                if chunk.text:
                    yield ProviderChunk(delta=chunk.text)
                usage = getattr(chunk, "usage_metadata", None)
                input_tokens = int(getattr(usage, "prompt_token_count", 0) or input_tokens)
                output_tokens = int(getattr(usage, "candidates_token_count", 0) or output_tokens)
            yield ProviderChunk(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                completed=True,
            )
        except Exception as exc:
            raise _safe_error(exc) from exc


class OpenAICompatibleAdapter(ProviderAdapter):
    def _client(self, profile: ResolvedProviderProfile) -> OpenAI:
        return OpenAI(
            api_key=profile.api_key or "local-no-key",
            base_url=profile.endpoint,
            timeout=get_settings().ai_request_timeout_seconds,
            max_retries=0,
            http_client=_http_client(),
        )

    def list_models(self, profile: ResolvedProviderProfile) -> list[dict[str, Any]]:
        if profile.provider == "azure_openai" and profile.deployment:
            return [self._model(profile, profile.deployment)]
        try:
            with self._client(profile) as client:
                return [
                    self._model(profile, item.id)
                    for item in client.models.list()
                    if _is_text_generation_model(str(getattr(item, "id", "")))
                ]
        except Exception as exc:
            raise _safe_error(exc) from exc

    def stream_generation(
        self,
        profile: ResolvedProviderProfile,
        *,
        model_id: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        cancel: threading.Event,
    ) -> Iterator[ProviderChunk]:
        try:
            with self._client(profile) as client:
                stream = client.chat.completions.create(
                    model=model_id,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        *[
                            {"role": item["role"], "content": item["content"]}
                            for item in messages
                        ],
                    ],
                    stream=True,
                )
                input_tokens = 0
                output_tokens = 0
                for chunk in stream:
                    if cancel.is_set():
                        stream.close()
                        break
                    usage = getattr(chunk, "usage", None)
                    if usage:
                        input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
                        output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
                    choices = getattr(chunk, "choices", None) or []
                    if choices:
                        content = getattr(choices[0].delta, "content", None)
                        if content:
                            yield ProviderChunk(delta=content)
                yield ProviderChunk(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    completed=True,
                )
        except Exception as exc:
            raise _safe_error(exc) from exc


class GitHubModelsAdapter(OpenAICompatibleAdapter):
    def list_models(self, profile: ResolvedProviderProfile) -> list[dict[str, Any]]:
        try:
            with _http_client() as client:
                response = client.get(
                    "https://models.github.ai/catalog/models",
                    headers={
                        "Authorization": f"Bearer {profile.api_key}",
                        "Accept": "application/vnd.github+json",
                    },
                )
                response.raise_for_status()
                payload = response.json()
            return [
                self._model(
                    profile,
                    str(item.get("id", "")),
                    str(item.get("name") or item.get("id") or ""),
                )
                for item in payload
                if (
                    isinstance(item, dict)
                    and item.get("id")
                    and _is_text_generation_model(str(item.get("id")))
                    and str(item.get("task", "chat-completion")) in {
                        "chat-completion", "text-generation",
                    }
                )
            ]
        except Exception as exc:
            raise _safe_error(exc) from exc


class ProviderRegistry:
    def __init__(self) -> None:
        compatible = OpenAICompatibleAdapter()
        self._adapters: dict[str, ProviderAdapter] = {
            "openai": OpenAIResponsesAdapter(),
            "anthropic": AnthropicMessagesAdapter(),
            "gemini": GeminiAdapter(),
            "github_models": GitHubModelsAdapter(),
            "meta": compatible,
            "azure_openai": compatible,
            "openai_compatible": compatible,
        }

    def get(self, provider: str) -> ProviderAdapter:
        try:
            return self._adapters[provider]
        except KeyError as exc:
            raise AiProviderError("PROVIDER_UNAVAILABLE", "This provider is not supported.") from exc


registry = ProviderRegistry()
