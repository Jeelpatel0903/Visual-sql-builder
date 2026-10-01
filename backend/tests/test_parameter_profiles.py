from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

from config import get_settings
from database import parameter_profile_store
from models.query_parameters import (
    ParameterProfileCompatibilityRequest,
    ParameterProfileCreate,
    ParameterProfileUpdate,
)
from services import query_parameter_service

_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


def definitions() -> list[dict]:
    return [
        {
            "id": "from",
            "name": "@FromDate",
            "type": {"sql_name": "date"},
            "required": True,
            "sensitive": False,
        },
        {
            "id": "token",
            "name": "@SecretToken",
            "type": {"sql_name": "nvarchar", "length": 100},
            "required": True,
            "sensitive": True,
        },
    ]


def create_body(name: str = "Morning run") -> ParameterProfileCreate:
    parsed_definitions = ParameterProfileCreate.model_validate({
        "name": name,
        "query_artifact_id": "workspace-1",
        "query_revision": 4,
        "definition_fingerprint": "0" * 64,
        "definitions": definitions(),
        "values": {
            "fromdate": {"state": "value", "value": "2026-07-01"},
            "secrettoken": {"state": "value", "value": "never-plaintext"},
        },
    })
    return parsed_definitions.model_copy(update={
        "definition_fingerprint": query_parameter_service.definition_fingerprint(
            parsed_definitions.definitions
        )
    })


class ParameterProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in ("SQLITE_PATH", "ENCRYPTION_KEY")
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        get_settings.cache_clear()
        parameter_profile_store.init_db()
        self.scope = {
            "principal_key": "principal",
            "server_key": "server",
            "database_key": "database",
        }
        self.scope_patch = mock.patch.object(
            query_parameter_service,
            "_profile_scope",
            return_value=self.scope,
        )
        self.scope_patch.start()

    def tearDown(self) -> None:
        self.scope_patch.stop()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(self.path + suffix)
            except (FileNotFoundError, PermissionError):
                pass

    def test_values_and_name_are_encrypted_and_owner_scoped(self) -> None:
        created = query_parameter_service.create_profile(
            "session", create_body()
        )
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                """
                SELECT name_encrypted, contract_encrypted, values_encrypted
                FROM roadmap_parameter_profiles WHERE id = ?
                """,
                (created.id,),
            ).fetchone()
            columns = {
                item[1]
                for item in connection.execute(
                    "PRAGMA table_info(roadmap_parameter_profiles)"
                )
            }
        stored = "\n".join(row)
        self.assertNotIn("Morning run", stored)
        self.assertNotIn("never-plaintext", stored)
        self.assertNotIn("values", columns)
        self.assertIsNone(
            parameter_profile_store.get_profile(
                created.id, "other-principal", "server"
            )
        )
        loaded = query_parameter_service.get_profile(
            "session", created.id
        )
        self.assertEqual(
            "never-plaintext", loaded.values["secrettoken"].value
        )

    def test_revision_conflict_and_compatibility_are_explicit(self) -> None:
        created = query_parameter_service.create_profile(
            "session", create_body()
        )
        updated = query_parameter_service.update_profile(
            "session",
            created.id,
            ParameterProfileUpdate(
                expected_revision=created.revision,
                name="Updated",
                query_revision=4,
                definition_fingerprint=created.definition_fingerprint,
                definitions=created.definitions,
                values=created.values,
            ),
        )
        self.assertEqual(2, updated.revision)
        with self.assertRaises(
            query_parameter_service.QueryParameterError
        ) as raised:
            query_parameter_service.update_profile(
                "session",
                created.id,
                ParameterProfileUpdate(
                    expected_revision=1,
                    name="Stale",
                    query_revision=4,
                    definition_fingerprint=created.definition_fingerprint,
                    definitions=created.definitions,
                    values=created.values,
                ),
            )
        self.assertEqual(
            "STALE_PARAMETER_PROFILE_REVISION", raised.exception.code
        )
        changed = [
            item.model_copy(update={
                "definition_revision": item.definition_revision + 1
            })
            for item in created.definitions
        ]
        compatibility = query_parameter_service.profile_compatibility(
            "session",
            created.id,
            ParameterProfileCompatibilityRequest(definitions=changed),
        )
        self.assertEqual("needs_review", compatibility.status)

    def test_duplicate_clears_sensitive_values(self) -> None:
        created = query_parameter_service.create_profile(
            "session", create_body()
        )
        duplicate = query_parameter_service.duplicate_profile(
            "session", created.id, "Safe copy"
        )
        self.assertEqual(
            ["@SecretToken"],
            duplicate.cleared_sensitive_parameters,
        )
        self.assertNotIn("secrettoken", duplicate.profile.values)
        self.assertIn("fromdate", duplicate.profile.values)

    def test_tampering_fails_closed(self) -> None:
        created = query_parameter_service.create_profile(
            "session", create_body()
        )
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute(
                """
                UPDATE roadmap_parameter_profiles
                SET values_hash = ?
                WHERE id = ?
                """,
                (hashlib.sha256(b"tampered").hexdigest(), created.id),
            )
            connection.commit()
        with self.assertRaises(
            query_parameter_service.QueryParameterError
        ) as raised:
            query_parameter_service.get_profile("session", created.id)
        self.assertEqual("PARAMETER_PROFILE_CORRUPT", raised.exception.code)
