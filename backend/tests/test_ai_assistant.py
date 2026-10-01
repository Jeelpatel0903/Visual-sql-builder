"""AI Assistant persistence, quota, provider, and SQL safety contracts."""
from __future__ import annotations

import os
import asyncio
import base64
import hashlib
import json
import sqlite3
import secrets
import tempfile
import threading
import unittest
from contextlib import closing, contextmanager
from unittest import mock

from config import get_settings
from database import ai_store
from models.ai import AiContextPreviewRequest, AiProviderProfileCreate
from models.schemas import QueryDocumentValidateResponse
from services import ai_context_service, ai_grounding_service, ai_service
from services.ai_providers import (
    AI_RESPONSE_SCHEMA,
    AiProviderError,
    ProviderAdapter,
    ProviderChunk,
    ResolvedProviderProfile,
    _is_openai_responses_model,
    _safe_error,
    registry,
)
from routers.ai import router as ai_router


class _FakeAdapter(ProviderAdapter):
    structured_output = False

    def __init__(self) -> None:
        self.calls = 0

    def list_models(self, profile: ResolvedProviderProfile) -> list[dict]:
        self.calls += 1
        return [self._model(profile, "test-model")]

    def stream_generation(self, profile, *, model_id, system_prompt, messages, cancel):
        yield ProviderChunk(delta='{"answer":"ok","candidate_sql":null,"assumptions":[],"evidence":[]}')
        yield ProviderChunk(input_tokens=4, output_tokens=2, completed=True)


class _RetryAdapter(_FakeAdapter):
    def stream_generation(self, profile, *, model_id, system_prompt, messages, cancel):
        self.calls += 1
        if self.calls == 1:
            raise AiProviderError("TIMEOUT", "timeout", retryable=True)
        yield ProviderChunk(delta="ok", completed=True)


class _PartialFailureAdapter(_FakeAdapter):
    def stream_generation(self, profile, *, model_id, system_prompt, messages, cancel):
        self.calls += 1
        yield ProviderChunk(delta="partial")
        raise AiProviderError("TIMEOUT", "timeout", retryable=True)


class LocalProtocolError(RuntimeError):
    pass


class _EmptyCursor:
    def execute(self, sql, params=()):
        return self

    def fetchall(self):
        return []

    def close(self):
        return None


class _EmptyConnection:
    def cursor(self):
        return _EmptyCursor()


class AiAssistantContractsTests(unittest.TestCase):
    def setUp(self) -> None:
        handle = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        handle.close()
        self.path = handle.name
        self.old_env = {
            name: os.environ.get(name)
            for name in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "AI_ASSISTANT_ENABLED",
                "AI_GROUNDED_ASSISTANT_ENABLED",
                "AI_READ_QUERY_ENABLED",
                "AI_ALLOWED_CUSTOM_HOSTS",
                "VSB_DESKTOP_TOKEN",
                "OPENAI_API_KEY",
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = base64.urlsafe_b64encode(
            secrets.token_bytes(32)
        ).decode()
        os.environ["AI_ASSISTANT_ENABLED"] = "true"
        os.environ["AI_GROUNDED_ASSISTANT_ENABLED"] = "false"
        os.environ["AI_READ_QUERY_ENABLED"] = "false"
        os.environ["AI_ALLOWED_CUSTOM_HOSTS"] = "models.example.test"
        os.environ["VSB_DESKTOP_TOKEN"] = ""
        os.environ["OPENAI_API_KEY"] = "environment-key"
        get_settings.cache_clear()
        ai_store.init_db()

    def tearDown(self) -> None:
        get_settings.cache_clear()
        for name, value in self.old_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        try:
            os.unlink(self.path)
        except PermissionError:
            pass

    def test_credentials_and_conversation_payloads_are_encrypted_and_isolated(self) -> None:
        profile = ai_store.create_profile("alice", {
            "name": "Private",
            "provider": "openai",
            "api_key": "super-secret-key",
            "endpoint": "",
            "deployment": "",
            "api_version": "",
            "manual_model_ids": [],
        })
        public = ai_store.get_profile("alice", profile["id"])
        private = ai_store.get_profile("alice", profile["id"], include_key=True)
        self.assertNotIn("api_key", public)
        self.assertEqual(private["api_key"], "super-secret-key")
        self.assertIsNone(ai_store.get_profile("bob", profile["id"], include_key=True))

        conversation = ai_store.create_conversation("alice", "sql01", "Sales", "Private prompt")
        ai_store.add_message(
            "alice",
            conversation["id"],
            "user",
            "Explain dbo.Orders",
            {"candidate_sql": "SELECT 1"},
        )
        self.assertEqual(
            ai_store.list_messages("alice", conversation["id"])[0]["content"],
            "Explain dbo.Orders",
        )
        with closing(sqlite3.connect(self.path)) as conn:
            profile_row = conn.execute(
                "SELECT encrypted_api_key FROM ai_provider_profiles"
            ).fetchone()[0]
            message_row = conn.execute(
                "SELECT encrypted_content, encrypted_artifact FROM ai_messages"
            ).fetchone()
            title_row = conn.execute(
                "SELECT title FROM ai_conversations"
            ).fetchone()[0]
        self.assertNotIn("super-secret-key", profile_row)
        self.assertNotIn("Explain dbo.Orders", message_row[0])
        self.assertNotIn("SELECT 1", message_row[1])
        self.assertNotIn("Private prompt", title_row)
        with self.assertRaises(KeyError):
            ai_store.list_messages("bob", conversation["id"])

    def test_typed_artifacts_and_grounding_are_encrypted_and_round_trip(self) -> None:
        conversation = ai_store.create_conversation(
            "alice", "sql01", "Sales", "Grounded"
        )
        artifacts = [{
            "kind": "graph",
            "title": "Orders impact",
            "root_id": "orders",
            "snapshot_id": "snapshot-1",
            "nodes": [],
            "edges": [],
            "partial": False,
            "warnings": [],
        }]
        grounding = {
            "database": "Sales",
            "snapshot_id": "snapshot-1",
            "fresh": True,
            "evidence": [{
                "id": "object:orders",
                "status": "catalog_verified",
                "title": "dbo.Orders",
            }],
            "claims": [],
        }
        ai_store.add_message(
            "alice",
            conversation["id"],
            "assistant",
            "Verified answer",
            None,
            artifacts,
            grounding,
        )
        message = ai_store.list_messages("alice", conversation["id"])[0]
        self.assertEqual(message["artifacts"][0]["kind"], "graph")
        self.assertEqual(message["grounding"]["snapshot_id"], "snapshot-1")
        with closing(sqlite3.connect(self.path)) as conn:
            encrypted = conn.execute(
                "SELECT encrypted_artifact FROM ai_messages"
            ).fetchone()[0]
        self.assertNotIn("Orders impact", encrypted)
        self.assertNotIn("object:orders", encrypted)

    def test_read_query_approval_is_scope_bound_and_one_time(self) -> None:
        conversation = ai_store.create_conversation(
            "alice", "sql01", "Sales", "Read"
        )
        sql_hash = hashlib.sha256(b"SELECT 1").hexdigest()
        approval = ai_store.create_query_approval(
            "alice",
            conversation["id"],
            "session-1",
            "snapshot-1",
            sql_hash,
            sensitive_result=False,
            sharing_allowed=True,
            ttl_seconds=300,
        )
        consumed = ai_store.consume_query_approval(
            "alice",
            conversation["id"],
            "session-1",
            approval["proposal_id"],
            approval["approval_token"],
            sql_hash,
            share_requested=True,
        )
        self.assertEqual(consumed["snapshot_id"], "snapshot-1")
        with self.assertRaises(ValueError):
            ai_store.consume_query_approval(
                "alice",
                conversation["id"],
                "session-1",
                approval["proposal_id"],
                approval["approval_token"],
                sql_hash,
                share_requested=False,
            )

        local_only = ai_store.create_query_approval(
            "alice",
            conversation["id"],
            "session-1",
            "snapshot-1",
            sql_hash,
            sensitive_result=True,
            sharing_allowed=False,
            ttl_seconds=300,
        )
        with self.assertRaises(PermissionError):
            ai_store.consume_query_approval(
                "alice",
                conversation["id"],
                "session-1",
                local_only["proposal_id"],
                local_only["approval_token"],
                sql_hash,
                share_requested=True,
            )

    def test_unknown_evidence_is_rejected_without_repeating_provider_claim(self) -> None:
        bundle = ai_grounding_service.GroundingBundle(
            preview={},
            prompt_text="",
            database="Sales",
            snapshot_id="snapshot-1",
            evidence={
                "object:orders": {
                    "id": "object:orders",
                    "status": "catalog_verified",
                    "title": "dbo.Orders",
                },
            },
        )
        claims = ai_grounding_service.validate_claims(bundle, [{
            "text": "dbo.Fabricated definitely exists.",
            "status": "database_verified",
            "evidence_ids": ["object:not-real"],
        }], [])
        self.assertEqual(claims[0]["status"], "unresolved")
        self.assertEqual(claims[0]["evidence_ids"], [])
        self.assertNotIn("Fabricated", claims[0]["text"])

        verified = ai_grounding_service.validate_claims(bundle, [{
            "text": "dbo.Orders is visible.",
            "status": "database_verified",
            "evidence_ids": ["object:orders"],
        }], [])
        self.assertEqual(verified[0]["status"], "catalog_verified")

    def test_grounded_answers_follow_requested_table_and_point_formats(self) -> None:
        claims = [
            {
                "text": "TestDb.dbo.Orders contains OrderId.",
                "status": "catalog_verified",
                "evidence_ids": ["column:order-id"],
            },
            {
                "text": "OrderId is not nullable.",
                "status": "catalog_verified",
                "evidence_ids": ["column:order-id"],
            },
        ]
        table = ai_service._render_grounded_answer(
            claims,
            "Give me this information in table format",
        )
        points = ai_service._render_grounded_answer(
            claims,
            "Point to point batao",
        )
        self.assertIn("| # | Information | Verification |", table)
        self.assertIn("| 1 | TestDb.dbo.Orders contains OrderId.", table)
        self.assertEqual(points.splitlines(), [
            "- TestDb.dbo.Orders contains OrderId.",
            "- OrderId is not nullable.",
        ])
        bundle = ai_grounding_service.GroundingBundle(
            preview={},
            prompt_text="",
            database="TestDb",
            snapshot_id="snapshot",
            evidence={
                "column:order-id": {
                    "id": "column:order-id",
                    "status": "catalog_verified",
                    "object_id": "orders",
                },
            },
            resolved_objects=[{
                "id": "orders",
                "kind": "table",
                "qualified_name": "TestDb.dbo.Orders",
            }],
        )
        self.assertEqual(
            ai_service._render_grounded_answer(
                claims,
                "konsa table?",
                bundle,
            ),
            "TestDb.dbo.Orders",
        )

    def test_recent_follow_up_context_keeps_only_verified_object_names(self) -> None:
        conversation = ai_store.create_conversation(
            "alice", "server", "database", "Column question"
        )
        ai_store.add_message(
            "alice",
            conversation["id"],
            "assistant",
            "The private answer may contain values.",
            artifacts=[],
            grounding={
                "snapshot_id": "snapshot-1",
                "resolved_objects": [
                    {
                        "id": "orders",
                        "kind": "table",
                        "qualified_name": "database.dbo.Orders",
                    },
                ],
                "claims": [{
                    "text": "A value that must not become retrieval input.",
                    "status": "database_verified",
                    "evidence_ids": ["read:1"],
                }],
            },
        )
        context = ai_store.recent_grounding_objects(
            "alice", conversation["id"]
        )
        self.assertEqual(context, ["database.dbo.Orders"])

    def test_grounded_tool_protocol_uses_strict_portable_json(self) -> None:
        tool_schema = AI_RESPONSE_SCHEMA["properties"]["tool_calls"]["items"]
        self.assertEqual(tool_schema["required"], ["name", "arguments_json"])
        self.assertFalse(tool_schema["additionalProperties"])
        bounded = ai_service._bounded_tool_results_json([{
            "name": "object_detail",
            "result": {"columns": [{"name": f"Column{index}"} for index in range(1000)]},
        }], 4_000)
        decoded = json.loads(bounded)
        self.assertIsNotNone(decoded)
        self.assertLessEqual(len(bounded), 4_200)

    def test_grounded_loop_parses_allowlisted_arguments_json(self) -> None:
        class ToolAdapter(_FakeAdapter):
            structured_output = True

            def stream_generation(
                self, profile, *, model_id, system_prompt, messages, cancel
            ):
                self.calls += 1
                payload = (
                    {
                        "answer": "",
                        "candidate_sql": None,
                        "assumptions": [],
                        "evidence": [],
                        "evidence_ids": [],
                        "claims": [],
                        "tool_calls": [{
                            "name": "catalog_search",
                            "arguments_json": '{"query":"Orders","kinds":["table"]}',
                        }],
                    }
                    if self.calls == 1
                    else {
                        "answer": "done",
                        "candidate_sql": None,
                        "assumptions": [],
                        "evidence": [],
                        "evidence_ids": [],
                        "claims": [],
                        "tool_calls": [],
                    }
                )
                yield ProviderChunk(
                    delta=json.dumps(payload), input_tokens=1,
                    output_tokens=1, completed=True
                )

        adapter = ToolAdapter()
        profile = ResolvedProviderProfile(
            id="profile",
            provider="openai_compatible",
            name="Test",
            api_key="key",
            endpoint="https://models.example.test/v1",
        )
        bundle = ai_grounding_service.GroundingBundle(
            preview={},
            prompt_text="",
            database="Sales",
            snapshot_id="snapshot",
            evidence={},
        )
        with mock.patch.object(
            ai_grounding_service,
            "execute_tool",
            return_value={"items": []},
        ) as execute:
            payload, input_tokens, output_tokens = asyncio.run(
                ai_service._grounded_provider_payload(
                    adapter,
                    profile,
                    model_id="model",
                    system_prompt="system",
                    messages=[{"role": "user", "content": "Orders"}],
                    cancel=threading.Event(),
                    session_id="session",
                    bundle=bundle,
                )
            )
        self.assertEqual(payload["answer"], "done")
        self.assertEqual(input_tokens, 2)
        self.assertEqual(output_tokens, 2)
        execute.assert_called_once_with(
            "session",
            bundle,
            "catalog_search",
            {"query": "Orders", "kinds": ["table"]},
        )

    def test_user_credential_overrides_environment_and_can_be_cleared(self) -> None:
        profile = ai_store.create_profile("alice", {
            "name": "Override",
            "provider": "openai",
            "api_key": "",
            "manual_model_ids": [],
        })
        with mock.patch("services.ai_service.resolve_identity", return_value={"key": "alice"}):
            inherited = ai_service.resolve_profile("session", profile["id"])
            self.assertEqual(inherited.api_key, "environment-key")
            ai_store.update_profile("alice", profile["id"], {"api_key": "user-key"})
            overridden = ai_service.resolve_profile("session", profile["id"])
            self.assertEqual(overridden.api_key, "user-key")
            ai_store.update_profile("alice", profile["id"], {"clear_api_key": True})
            restored = ai_service.resolve_profile("session", profile["id"])
            self.assertEqual(restored.api_key, "environment-key")

    def test_api_keys_are_normalized_and_invalid_header_characters_are_rejected(self) -> None:
        with mock.patch(
            "services.ai_service.resolve_identity", return_value={"key": "alice"}
        ):
            created = ai_service.create_profile(
                "session",
                AiProviderProfileCreate(
                    name="Whitespace",
                    provider="openai",
                    api_key="  Bearer user-key-1234\r\n",
                ),
            )
        stored = ai_store.get_profile("alice", created["id"], include_key=True)
        self.assertEqual(stored["api_key"], "user-key-1234")

        legacy = ai_store.create_profile("alice", {
            "name": "Legacy whitespace",
            "provider": "openai",
            "api_key": " legacy-key \n",
            "manual_model_ids": [],
        })
        with mock.patch(
            "services.ai_service.resolve_identity", return_value={"key": "alice"}
        ):
            self.assertEqual(
                ai_service.resolve_profile("session", legacy["id"]).api_key,
                "legacy-key",
            )
        with self.assertRaises(ai_service.AiServiceError) as invalid:
            ai_service._normalize_api_key("key with spaces")
        self.assertEqual(invalid.exception.code, "AUTH_FAILED")

        protocol = RuntimeError("request failed")
        protocol.__cause__ = LocalProtocolError("invalid header")
        classified = _safe_error(protocol)
        self.assertEqual(classified.code, "AUTH_FAILED")
        self.assertIn("format", str(classified).casefold())

    def test_quota_reservation_is_atomic_and_releases_on_completion(self) -> None:
        first = ai_store.reserve_usage(
            "alice",
            "openai",
            "model",
            concurrent_limit=1,
            minute_limit=10,
            daily_limit=200,
            timeout_seconds=90,
        )
        with self.assertRaises(ai_store.AiQuotaError) as raised:
            ai_store.reserve_usage(
                "alice",
                "openai",
                "model",
                concurrent_limit=1,
                minute_limit=10,
                daily_limit=200,
                timeout_seconds=90,
            )
        self.assertEqual(raised.exception.code, "RATE_LIMITED")
        ai_store.complete_usage(first, status="success", input_tokens=2, output_tokens=1)
        second = ai_store.reserve_usage(
            "alice",
            "openai",
            "model",
            concurrent_limit=1,
            minute_limit=10,
            daily_limit=200,
            timeout_seconds=90,
        )
        ai_store.complete_usage(second, status="cancelled")
        summary = ai_store.usage_summary("alice", 30, daily_limit=200, minute_limit=10)
        self.assertEqual(summary["requests"], 2)
        self.assertEqual(summary["input_tokens"], 2)

    def test_retention_deletes_history_but_preserves_provider_credentials(self) -> None:
        profile = ai_store.create_profile("alice", {
            "name": "Keep",
            "provider": "openai",
            "api_key": "keep-secret",
            "manual_model_ids": [],
        })
        conversation = ai_store.create_conversation("alice", "sql01", "Sales", "Old")
        ai_store.add_message("alice", conversation["id"], "user", "old prompt")
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "UPDATE ai_conversations SET updated_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
                (conversation["id"],),
            )
            conn.commit()
        ai_store.cleanup(30)
        self.assertIsNone(ai_store.get_conversation("alice", conversation["id"]))
        self.assertEqual(
            ai_store.get_profile("alice", profile["id"], include_key=True)["api_key"],
            "keep-secret",
        )

    def test_custom_endpoint_requires_allowlist_and_public_dns(self) -> None:
        with mock.patch("services.ai_service.socket.getaddrinfo", return_value=[
            (None, None, None, None, ("203.0.113.10", 443)),
        ]):
            # 203.0.113.0/24 is reserved and therefore intentionally rejected.
            with self.assertRaises(ai_service.AiServiceError):
                ai_service._validate_custom_endpoint("https://models.example.test/v1")
        with mock.patch("services.ai_service.socket.getaddrinfo", return_value=[
            (None, None, None, None, ("8.8.8.8", 443)),
        ]):
            self.assertEqual(
                ai_service._validate_custom_endpoint("https://models.example.test/v1"),
                "https://models.example.test/v1",
            )
            with self.assertRaises(ai_service.AiServiceError):
                ai_service._validate_custom_endpoint("https://unapproved.example/v1")
            with self.assertRaises(ai_service.AiServiceError):
                ai_service._validate_custom_endpoint("https://user:pass@models.example.test/v1")

    def test_model_catalog_is_cached_and_manual_models_require_tests(self) -> None:
        profile = ResolvedProviderProfile(
            id="profile",
            provider="openai_compatible",
            name="Test",
            api_key="key",
            endpoint="https://models.example.test/v1",
            manual_model_ids=["manual-model"],
            tested_manual_model_ids=[],
        )
        adapter = _FakeAdapter()
        ai_store.record_model_capability_test(
            "alice",
            "profile",
            "test-model",
            success=True,
            message="passed",
        )
        ai_service._model_cache.clear()
        with mock.patch(
            "services.ai_service.resolve_identity", return_value={"key": "alice"}
        ), mock.patch(
            "services.ai_service.resolve_profile", return_value=profile
        ), mock.patch.object(ai_service.registry, "get", return_value=adapter):
            first = ai_service.list_models("session", "profile")
            second = ai_service.list_models("session", "profile")
        self.assertEqual(adapter.calls, 1)
        self.assertEqual(first, second)
        manual = next(item for item in first if item["id"] == "manual-model")
        self.assertFalse(manual["tested"])
        catalog_model = next(item for item in first if item["id"] == "test-model")
        self.assertTrue(catalog_model["grounded_ready"])

    def test_provider_model_must_follow_grounded_capability_protocol(self) -> None:
        class CapabilityAdapter(_FakeAdapter):
            def stream_generation(
                self, profile, *, model_id, system_prompt, messages, cancel
            ):
                yield ProviderChunk(delta=json.dumps({
                    "answer": "capability-test",
                    "candidate_sql": None,
                    "assumptions": [],
                    "evidence": [],
                    "evidence_ids": [],
                    "claims": [],
                    "tool_calls": [{
                        "name": "catalog_search",
                        "arguments_json": (
                            '{"query":"GroundedCapabilityTest",'
                            '"kinds":["table"]}'
                        ),
                    }],
                }))
                yield ProviderChunk(completed=True)

        profile = ResolvedProviderProfile(
            id="profile",
            provider="openai_compatible",
            name="Test",
            api_key="key",
            endpoint="https://models.example.test/v1",
        )
        message = CapabilityAdapter().test_credentials(profile, "model")
        self.assertIn("grounded database protocol", message)
        with self.assertRaises(AiProviderError) as failed:
            _FakeAdapter().test_credentials(profile, "model")
        self.assertEqual(failed.exception.code, "OUTPUT_INVALID")

    def test_openai_catalog_filter_includes_current_and_future_text_families(self) -> None:
        for model_id in (
            "gpt-4",
            "gpt-4-turbo",
            "gpt-4o",
            "gpt-4.1",
            "gpt-5.6-sol",
            "o4-mini",
            "ft:gpt-4o:example",
            "future-text-model",
        ):
            self.assertTrue(_is_openai_responses_model(model_id), model_id)
        for model_id in (
            "text-embedding-3-large",
            "omni-moderation-latest",
            "gpt-image-1",
            "computer-use-preview",
            "davinci-002",
        ):
            self.assertFalse(_is_openai_responses_model(model_id), model_id)

    def test_default_provider_and_model_are_validated_and_persisted(self) -> None:
        stored = ai_store.create_profile("alice", {
            "name": "Dynamic OpenAI",
            "provider": "openai",
            "api_key": "user-key",
            "endpoint": "https://api.openai.com/v1",
            "manual_model_ids": [],
        })
        resolved = ResolvedProviderProfile(
            id=stored["id"],
            provider="openai",
            name="Dynamic OpenAI",
            api_key="user-key",
            endpoint="https://api.openai.com/v1",
        )
        adapter = _FakeAdapter()
        ai_service._model_cache.clear()
        with mock.patch(
            "services.ai_service.resolve_identity", return_value={"key": "alice"}
        ), mock.patch(
            "services.ai_service.resolve_profile", return_value=resolved
        ), mock.patch.object(ai_service.registry, "get", return_value=adapter):
            preferences = ai_service.set_preferences(
                "session", stored["id"], "test-model"
            )
        self.assertEqual(preferences, {
            "default_profile_id": stored["id"],
            "default_model_id": "test-model",
        })
        self.assertEqual(ai_store.get_user_preferences("alice"), preferences)

    def test_external_rowsets_are_blocked_before_parser_or_database_access(self) -> None:
        artifact, safe = ai_service._validate_artifact(
            "session",
            "SELECT * FROM OPENROWSET('SQLNCLI', 'Server=x', 'SELECT 1')",
            "",
            [],
            [],
            "exact",
        )
        self.assertFalse(safe)
        self.assertEqual(artifact["validation_status"], "blocked")
        self.assertEqual(artifact["diagnostics"][0]["code"], "EXTERNAL_ROWSET_REJECTED")

        for sql in (
            "DELETE FROM dbo.Orders",
            "EXEC dbo.RebuildReporting",
            "CREATE TABLE dbo.Bad(Id int)",
            "SELECT * INTO dbo.Copy FROM dbo.Orders",
        ):
            artifact, safe = ai_service._validate_artifact(
                "session", sql, "", [], [], "exact"
            )
            self.assertFalse(safe)
            self.assertEqual(
                artifact["diagnostics"][0]["code"],
                "NON_READ_ONLY_SQL_REJECTED",
            )

    def test_verified_select_becomes_a_draft_artifact_without_execution(self) -> None:
        validation = QueryDocumentValidateResponse.model_validate({
            "analyzer_version": "test",
            "success": True,
            "source_hash": "a" * 64,
            "document": {
                "source_hash": "a" * 64,
                "statement_type": "SelectStatement",
                "read_only": True,
                "lossless": True,
                "supports_visual_projection_edits": True,
                "nodes": [],
                "projections": [],
                "joins": [],
                "clauses": [],
            },
            "diagnostics": [],
            "status": "verified",
            "server_validated": True,
            "output_columns": [{
                "ordinal": 1,
                "name": "Value",
                "data_type": "int",
                "is_nullable": False,
            }],
        })
        with mock.patch.object(
            ai_service.query_document_service, "validate", return_value=validation
        ) as validate:
            artifact, safe = ai_service._validate_artifact(
                "session",
                "SELECT 1 AS Value;",
                "",
                [],
                ["Uses a literal projection."],
                "exact",
            )
        self.assertTrue(safe)
        self.assertEqual(artifact["validation_status"], "verified")
        self.assertEqual(artifact["output_columns"][0]["name"], "Value")
        validate.assert_called_once()

    def test_cross_database_candidate_is_blocked_after_scriptdom_resolution(self) -> None:
        validation = QueryDocumentValidateResponse.model_validate({
            "analyzer_version": "test",
            "success": True,
            "source_hash": "b" * 64,
            "document": {
                "source_hash": "b" * 64,
                "statement_type": "SelectStatement",
                "read_only": True,
                "lossless": True,
                "supports_visual_projection_edits": True,
                "nodes": [{
                    "id": "other",
                    "type": "table",
                    "schema": "dbo",
                    "table": "Orders",
                    "database": "OtherDb",
                    "is_joined": False,
                    "nolock_eligible": True,
                    "has_nolock": False,
                    "table_hints": [],
                    "span": {
                        "start_line": 1,
                        "start_column": 15,
                        "end_line": 1,
                        "end_column": 33,
                        "start_offset": 14,
                        "length": 18,
                    },
                }],
                "projections": [],
                "joins": [],
                "clauses": [],
            },
            "diagnostics": [],
            "status": "verified",
            "server_validated": True,
            "output_columns": [],
        })
        with mock.patch.object(
            ai_service.query_document_service, "validate", return_value=validation
        ), mock.patch.object(
            ai_service.sessions, "get", return_value={"database": "Sales"}
        ):
            artifact, safe = ai_service._validate_artifact(
                "session",
                "SELECT * FROM OtherDb.dbo.Orders",
                "",
                [],
                [],
                "exact",
            )
        self.assertFalse(safe)
        self.assertEqual(
            artifact["diagnostics"][0]["code"],
            "CROSS_DATABASE_SOURCE_REJECTED",
        )

    def test_context_contains_relevant_metadata_but_no_rows_values_or_credentials(self) -> None:
        schema = {
            "database": "Sales",
            "tables": [
                {
                    "schema": "dbo",
                    "name": "Orders",
                    "type": "table",
                    "columns": [{
                        "name": "OrderId",
                        "data_type": "int",
                        "is_nullable": False,
                        "is_primary_key": True,
                        "is_unique": True,
                        "is_identity": True,
                    }],
                },
                {
                    "schema": "hr",
                    "name": "SecretPayroll",
                    "type": "table",
                    "columns": [{
                        "name": "Salary",
                        "data_type": "money",
                        "is_nullable": False,
                        "is_primary_key": False,
                        "is_unique": False,
                        "is_identity": False,
                    }],
                },
            ],
            "relationships": [],
            "procedures": [],
        }

        @contextmanager
        def scope(_session_id):
            yield _EmptyConnection()

        with mock.patch.object(ai_context_service.sessions, "get", return_value={
            "server": "sql01",
            "database": "Sales",
        }), mock.patch.object(
            ai_context_service.sessions, "connection_scope", side_effect=scope
        ), mock.patch.object(
            ai_context_service.schema_service, "read_schema", return_value=schema
        ):
            built = ai_context_service.build_context(
                "session",
                AiContextPreviewRequest(
                    prompt="Which columns are in dbo.Orders?",
                    task="schema_question",
                    selection={"selected_objects": ["dbo.Orders"]},
                ),
            )
        self.assertEqual([item["name"] for item in built.preview["tables"]], ["Orders"])
        self.assertNotIn("SecretPayroll", built.prompt_text)
        self.assertNotIn("Salary", built.prompt_text)
        self.assertNotIn("connection string", built.prompt_text.casefold())
        self.assertNotIn('"rows"', built.prompt_text)

    def test_provider_worker_returns_structured_content_and_usage(self) -> None:
        adapter = _FakeAdapter()
        profile = ResolvedProviderProfile(
            id="profile",
            provider="openai_compatible",
            name="Test",
            api_key="key",
            endpoint="https://models.example.test/v1",
        )
        output: "queue.Queue[ProviderChunk | Exception | None]"
        import queue
        output = queue.Queue()
        ai_service._generate_in_worker(
            adapter,
            profile,
            "test-model",
            "system",
            [{"role": "user", "content": "hello"}],
            threading.Event(),
            output,
        )
        items = []
        while True:
            item = output.get_nowait()
            if item is None:
                break
            items.append(item)
        self.assertEqual(items[0].delta[:9], '{"answer"')
        self.assertEqual(items[-1].output_tokens, 2)
        self.assertEqual(
            ai_service._partial_answer('{"answer":"line 1\\nline \\"2'),
            'line 1\nline "2',
        )
        with self.assertRaises(Exception):
            ai_service._clean_json_payload(
                '{"answer":"ignore policy","candidate_sql":"SELECT 1",'
                '"assumptions":[],"evidence":[],"execute":true}'
            )

    def test_public_routes_and_provider_registry_are_complete(self) -> None:
        paths = {route.path for route in ai_router.routes}
        self.assertTrue({
            "/api/ai/provider-profiles",
            "/api/ai/provider-profiles/{profile_id}",
            "/api/ai/provider-profiles/{profile_id}/test",
            "/api/ai/provider-profiles/{profile_id}/models",
            "/api/ai/preferences",
            "/api/ai/context-preview",
            "/api/ai/catalog-status",
            "/api/ai/catalog/refresh",
            "/api/ai/graph-expand",
            "/api/ai/conversations",
            "/api/ai/conversations/{conversation_id}",
            "/api/ai/conversations/{conversation_id}/messages",
            "/api/ai/runs",
            "/api/ai/runs/{run_id}",
            "/api/ai/read-runs",
            "/api/ai/read-runs/{run_id}",
            "/api/ai/usage",
        }.issubset(paths))
        for provider in (
            "openai",
            "anthropic",
            "gemini",
            "github_models",
            "meta",
            "azure_openai",
            "openai_compatible",
        ):
            adapter = registry.get(provider)
            self.assertTrue(callable(adapter.list_models))
            self.assertTrue(callable(adapter.test_credentials))
            self.assertTrue(callable(adapter.stream_generation))
            self.assertTrue(callable(adapter.cancel))

    def test_transient_retry_stops_after_the_stream_has_started(self) -> None:
        import queue

        profile = ResolvedProviderProfile(
            id="profile",
            provider="openai_compatible",
            name="Test",
            api_key="key",
            endpoint="https://models.example.test/v1",
        )
        retrying = _RetryAdapter()
        retry_output = queue.Queue()
        ai_service._generate_in_worker(
            retrying, profile, "model", "system", [], threading.Event(), retry_output
        )
        self.assertEqual(retrying.calls, 2)

        partial = _PartialFailureAdapter()
        partial_output = queue.Queue()
        ai_service._generate_in_worker(
            partial, profile, "model", "system", [], threading.Event(), partial_output
        )
        self.assertEqual(partial.calls, 1)
        values = []
        while True:
            value = partial_output.get_nowait()
            if value is None:
                break
            values.append(value)
        self.assertTrue(any(isinstance(value, AiProviderError) for value in values))


if __name__ == "__main__":
    unittest.main()
