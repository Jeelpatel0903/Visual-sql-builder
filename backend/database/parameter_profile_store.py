"""Encrypted, owner-scoped personal parameter profiles.

Runtime values and parameter contracts are encrypted in separate authenticated
envelopes.  The table keeps only opaque scope identifiers, a definition hash,
bounded completeness counts, and timestamps in plaintext.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from config import get_settings
from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import retry_locked, transaction

_CIPHER_VERSION = 1
_KEY_ID = "installation-fernet-v1"


class ParameterProfileStoreError(RuntimeError):
    pass


class ParameterProfileCorrupt(ParameterProfileStoreError):
    pass


class ParameterProfileConflict(ParameterProfileStoreError):
    def __init__(self, current_revision: int) -> None:
        super().__init__("Parameter profile revision is stale.")
        self.current_revision = current_revision


class ParameterProfileLimitReached(ParameterProfileStoreError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _keyed_hash(payload: bytes, purpose: str) -> str:
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        purpose.encode("utf-8") + b"\0" + payload,
        hashlib.sha256,
    ).hexdigest()


def _context(
    profile_id: str,
    principal_key: str,
    query_artifact_id: str,
    revision: int,
    definition_fingerprint: str,
) -> dict[str, Any]:
    return {
        "profile_id": profile_id,
        "principal_key": principal_key,
        "query_artifact_id": query_artifact_id,
        "revision": revision,
        "definition_fingerprint": definition_fingerprint,
    }


def _seal(
    kind: str,
    payload: Any,
    context: dict[str, Any],
) -> tuple[str, str]:
    payload_bytes = _canonical(payload)
    envelope = {
        "cipher_version": _CIPHER_VERSION,
        "key_id": _KEY_ID,
        "kind": kind,
        "context": context,
        "payload": payload,
    }
    return (
        encrypt_secret(_canonical(envelope).decode("utf-8")),
        _keyed_hash(payload_bytes, f"parameter-profile-{kind}-v1"),
    )


def _open(
    kind: str,
    encrypted: str,
    expected_hash: str,
    expected_context: dict[str, Any],
) -> Any:
    try:
        envelope = json.loads(decrypt_secret(encrypted))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ParameterProfileCorrupt(
            "The parameter profile cannot be decrypted."
        ) from exc
    if (
        not isinstance(envelope, dict)
        or envelope.get("cipher_version") != _CIPHER_VERSION
        or envelope.get("key_id") != _KEY_ID
        or envelope.get("kind") != kind
        or envelope.get("context") != expected_context
        or "payload" not in envelope
    ):
        raise ParameterProfileCorrupt(
            "The parameter profile encryption context is invalid."
        )
    payload = envelope["payload"]
    actual_hash = _keyed_hash(
        _canonical(payload), f"parameter-profile-{kind}-v1"
    )
    if not hmac.compare_digest(actual_hash, expected_hash):
        raise ParameterProfileCorrupt(
            "The parameter profile integrity check failed."
        )
    return payload


def init_db() -> None:
    with transaction() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS roadmap_parameter_profiles (
                id TEXT PRIMARY KEY,
                principal_key TEXT NOT NULL,
                server_key TEXT NOT NULL,
                database_key TEXT NOT NULL,
                query_artifact_id TEXT NOT NULL,
                query_revision INTEGER,
                definition_fingerprint TEXT NOT NULL,
                revision INTEGER NOT NULL,
                name_encrypted TEXT NOT NULL,
                name_hash TEXT NOT NULL,
                contract_encrypted TEXT NOT NULL,
                contract_hash TEXT NOT NULL,
                values_encrypted TEXT NOT NULL,
                values_hash TEXT NOT NULL,
                value_count INTEGER NOT NULL,
                missing_required_count INTEGER NOT NULL,
                sensitive_value_count INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_used_at TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_parameter_profiles_owner_query
            ON roadmap_parameter_profiles(
                principal_key, server_key, query_artifact_id, updated_at DESC
            );
            """
        )


def _row_context(row: sqlite3.Row) -> dict[str, Any]:
    return _context(
        str(row["id"]),
        str(row["principal_key"]),
        str(row["query_artifact_id"]),
        int(row["revision"]),
        str(row["definition_fingerprint"]),
    )


def _summary(row: sqlite3.Row) -> dict[str, Any]:
    name_payload = _open(
        "name",
        str(row["name_encrypted"]),
        str(row["name_hash"]),
        _row_context(row),
    )
    if not isinstance(name_payload, dict) or not isinstance(
        name_payload.get("name"), str
    ):
        raise ParameterProfileCorrupt(
            "The parameter profile name payload is invalid."
        )
    return {
        "id": str(row["id"]),
        "name": str(name_payload["name"]),
        "query_artifact_id": str(row["query_artifact_id"]),
        "query_revision": (
            int(row["query_revision"])
            if row["query_revision"] is not None
            else None
        ),
        "definition_fingerprint": str(row["definition_fingerprint"]),
        "revision": int(row["revision"]),
        "value_count": int(row["value_count"]),
        "missing_required_count": int(row["missing_required_count"]),
        "sensitive_value_count": int(row["sensitive_value_count"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "last_used_at": row["last_used_at"],
    }


def _detail(row: sqlite3.Row) -> dict[str, Any]:
    result = _summary(row)
    context = _row_context(row)
    definitions = _open(
        "contract",
        str(row["contract_encrypted"]),
        str(row["contract_hash"]),
        context,
    )
    values = _open(
        "values",
        str(row["values_encrypted"]),
        str(row["values_hash"]),
        context,
    )
    if not isinstance(definitions, list) or not isinstance(values, dict):
        raise ParameterProfileCorrupt(
            "The parameter profile payload shape is invalid."
        )
    result["definitions"] = definitions
    result["values"] = values
    return result


def list_profiles(
    principal_key: str,
    server_key: str,
    query_artifact_id: str,
) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT * FROM roadmap_parameter_profiles
            WHERE principal_key = ? AND server_key = ?
              AND query_artifact_id = ?
            ORDER BY updated_at DESC, id DESC
            LIMIT 20
            """,
            (principal_key, server_key, query_artifact_id),
        ).fetchall()
    return [_summary(row) for row in rows]


def get_profile(
    profile_id: str,
    principal_key: str,
    server_key: str,
) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT * FROM roadmap_parameter_profiles
            WHERE id = ? AND principal_key = ? AND server_key = ?
            """,
            (profile_id, principal_key, server_key),
        ).fetchone()
    return _detail(row) if row is not None else None


def create_profile(
    *,
    principal_key: str,
    server_key: str,
    database_key: str,
    query_artifact_id: str,
    query_revision: int | None,
    definition_fingerprint: str,
    name: str,
    definitions: list[dict[str, Any]],
    values: dict[str, Any],
    value_count: int,
    missing_required_count: int,
    sensitive_value_count: int,
) -> dict[str, Any]:
    profile_id = str(uuid.uuid4())
    revision = 1
    context = _context(
        profile_id,
        principal_key,
        query_artifact_id,
        revision,
        definition_fingerprint,
    )
    name_encrypted, name_hash = _seal("name", {"name": name}, context)
    contract_encrypted, contract_hash = _seal(
        "contract", definitions, context
    )
    values_encrypted, values_hash = _seal("values", values, context)
    timestamp = _now()

    def write() -> dict[str, Any]:
        with transaction() as connection:
            count = connection.execute(
                """
                SELECT COUNT(*) FROM roadmap_parameter_profiles
                WHERE principal_key = ? AND server_key = ?
                  AND query_artifact_id = ?
                """,
                (principal_key, server_key, query_artifact_id),
            ).fetchone()[0]
            if int(count) >= 20:
                raise ParameterProfileLimitReached(
                    "The query already has 20 personal profiles."
                )
            connection.execute(
                """
                INSERT INTO roadmap_parameter_profiles
                    (id, principal_key, server_key, database_key,
                     query_artifact_id, query_revision,
                     definition_fingerprint, revision, name_encrypted,
                     name_hash, contract_encrypted, contract_hash,
                     values_encrypted, values_hash, value_count,
                     missing_required_count, sensitive_value_count,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    principal_key,
                    server_key,
                    database_key,
                    query_artifact_id,
                    query_revision,
                    definition_fingerprint,
                    revision,
                    name_encrypted,
                    name_hash,
                    contract_encrypted,
                    contract_hash,
                    values_encrypted,
                    values_hash,
                    value_count,
                    missing_required_count,
                    sensitive_value_count,
                    timestamp,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_parameter_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
        if row is None:
            raise ParameterProfileStoreError(
                "The created parameter profile could not be reloaded."
            )
        return _detail(row)

    return retry_locked(write)


def update_profile(
    *,
    profile_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
    query_revision: int | None,
    definition_fingerprint: str,
    name: str,
    definitions: list[dict[str, Any]],
    values: dict[str, Any],
    value_count: int,
    missing_required_count: int,
    sensitive_value_count: int,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT * FROM roadmap_parameter_profiles
                WHERE id = ? AND principal_key = ? AND server_key = ?
                """,
                (profile_id, principal_key, server_key),
            ).fetchone()
            if row is None:
                return None
            current_revision = int(row["revision"])
            if current_revision != expected_revision:
                raise ParameterProfileConflict(current_revision)
            revision = current_revision + 1
            context = _context(
                profile_id,
                principal_key,
                str(row["query_artifact_id"]),
                revision,
                definition_fingerprint,
            )
            name_encrypted, name_hash = _seal(
                "name", {"name": name}, context
            )
            contract_encrypted, contract_hash = _seal(
                "contract", definitions, context
            )
            values_encrypted, values_hash = _seal(
                "values", values, context
            )
            connection.execute(
                """
                UPDATE roadmap_parameter_profiles
                SET query_revision = ?, definition_fingerprint = ?,
                    revision = ?, name_encrypted = ?, name_hash = ?,
                    contract_encrypted = ?, contract_hash = ?,
                    values_encrypted = ?, values_hash = ?, value_count = ?,
                    missing_required_count = ?, sensitive_value_count = ?,
                    updated_at = ?
                WHERE id = ? AND revision = ?
                """,
                (
                    query_revision,
                    definition_fingerprint,
                    revision,
                    name_encrypted,
                    name_hash,
                    contract_encrypted,
                    contract_hash,
                    values_encrypted,
                    values_hash,
                    value_count,
                    missing_required_count,
                    sensitive_value_count,
                    _now(),
                    profile_id,
                    expected_revision,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_parameter_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
        if updated is None:
            raise ParameterProfileStoreError(
                "The updated parameter profile could not be reloaded."
            )
        return _detail(updated)

    return retry_locked(write)


def delete_profile(
    profile_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
) -> bool:
    def write() -> bool:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT revision FROM roadmap_parameter_profiles
                WHERE id = ? AND principal_key = ? AND server_key = ?
                """,
                (profile_id, principal_key, server_key),
            ).fetchone()
            if row is None:
                return False
            current_revision = int(row["revision"])
            if current_revision != expected_revision:
                raise ParameterProfileConflict(current_revision)
            result = connection.execute(
                """
                DELETE FROM roadmap_parameter_profiles
                WHERE id = ? AND principal_key = ? AND server_key = ?
                  AND revision = ?
                """,
                (
                    profile_id,
                    principal_key,
                    server_key,
                    expected_revision,
                ),
            )
            return result.rowcount > 0

    return retry_locked(write)


def touch_last_used(
    profile_id: str,
    principal_key: str,
    server_key: str,
) -> None:
    def write() -> None:
        with transaction() as connection:
            connection.execute(
                """
                UPDATE roadmap_parameter_profiles
                SET last_used_at = ?
                WHERE id = ? AND principal_key = ? AND server_key = ?
                """,
                (_now(), profile_id, principal_key, server_key),
            )

    retry_locked(write)
