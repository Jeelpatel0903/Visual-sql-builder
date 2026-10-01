"""Encrypted Team Query Library storage with membership-scoped reads."""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from config import get_settings
from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import retry_locked, transaction


class TeamLibraryStoreError(RuntimeError):
    pass


class TeamLibraryCorrupt(TeamLibraryStoreError):
    pass


class TeamLibraryConflict(TeamLibraryStoreError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _hash(value: bytes, purpose: str) -> str:
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        purpose.encode("utf-8") + b"\0" + value,
        hashlib.sha256,
    ).hexdigest()


def _artifact_search_hash(value: str) -> str:
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        b"team-library-artifact-search-v1\0" + value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _artifact_search_hashes(metadata: dict[str, Any]) -> set[str]:
    hashes = {_artifact_search_hash("\0indexed")}
    fields = [
        metadata.get("name", ""),
        metadata.get("description", ""),
        *(metadata.get("tags", []) if isinstance(metadata.get("tags"), list) else []),
    ]
    for field in fields:
        if not isinstance(field, str):
            continue
        normalized = field.casefold()
        hashes.update(
            _artifact_search_hash(normalized[index:index + 3])
            for index in range(max(0, len(normalized) - 2))
        )
    return hashes


def _replace_artifact_search(
    connection: sqlite3.Connection,
    *,
    team_id: str,
    artifact_id: str,
    metadata: dict[str, Any],
) -> None:
    connection.execute(
        "DELETE FROM roadmap_team_artifact_search WHERE artifact_id = ?",
        (artifact_id,),
    )
    connection.executemany(
        """
        INSERT INTO roadmap_team_artifact_search
            (team_id, artifact_id, gram_hash)
        VALUES (?, ?, ?)
        """,
        (
            (team_id, artifact_id, gram_hash)
            for gram_hash in sorted(_artifact_search_hashes(metadata))
        ),
    )


def _seal(kind: str, context: dict[str, Any], payload: Any) -> tuple[str, str]:
    envelope = {
        "version": 1,
        "kind": kind,
        "context": context,
        "payload": payload,
    }
    return (
        encrypt_secret(_canonical(envelope).decode("utf-8")),
        _hash(_canonical(payload), f"team-library-{kind}-v1"),
    )


def _open(
    kind: str,
    context: dict[str, Any],
    encrypted: str,
    expected_hash: str,
) -> Any:
    try:
        envelope = json.loads(decrypt_secret(encrypted))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise TeamLibraryCorrupt(
            "The team library payload cannot be decrypted."
        ) from exc
    if (
        not isinstance(envelope, dict)
        or envelope.get("version") != 1
        or envelope.get("kind") != kind
        or envelope.get("context") != context
        or "payload" not in envelope
    ):
        raise TeamLibraryCorrupt(
            "The team library encryption context is invalid."
        )
    payload = envelope["payload"]
    if not hmac.compare_digest(
        _hash(_canonical(payload), f"team-library-{kind}-v1"),
        expected_hash,
    ):
        raise TeamLibraryCorrupt(
            "The team library payload integrity check failed."
        )
    return payload


def init_db() -> None:
    with transaction() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS roadmap_teams (
                id TEXT PRIMARY KEY,
                membership_version INTEGER NOT NULL,
                archived INTEGER NOT NULL DEFAULT 0,
                deleted_at TEXT,
                metadata_encrypted TEXT NOT NULL,
                metadata_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS roadmap_team_members (
                team_id TEXT NOT NULL,
                actor_key TEXT NOT NULL,
                role TEXT NOT NULL,
                display_encrypted TEXT NOT NULL,
                display_hash TEXT NOT NULL,
                joined_at TEXT NOT NULL,
                PRIMARY KEY(team_id, actor_key),
                FOREIGN KEY(team_id) REFERENCES roadmap_teams(id)
                    ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_team_members_actor
            ON roadmap_team_members(actor_key, team_id);

            CREATE TABLE IF NOT EXISTS roadmap_team_artifacts (
                id TEXT PRIMARY KEY,
                team_id TEXT NOT NULL,
                folder_id TEXT,
                status TEXT NOT NULL,
                revision INTEGER NOT NULL,
                approved_revision INTEGER,
                published_revision INTEGER,
                owner_actor_key TEXT NOT NULL,
                source_artifact_id TEXT,
                source_revision INTEGER,
                deleted_at TEXT,
                metadata_encrypted TEXT NOT NULL,
                metadata_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(team_id) REFERENCES roadmap_teams(id)
                    ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_team_artifacts_team_updated
            ON roadmap_team_artifacts(team_id, updated_at DESC);
            CREATE TABLE IF NOT EXISTS roadmap_team_artifact_search (
                team_id TEXT NOT NULL,
                artifact_id TEXT NOT NULL,
                gram_hash TEXT NOT NULL,
                PRIMARY KEY(artifact_id, gram_hash),
                FOREIGN KEY(team_id) REFERENCES roadmap_teams(id)
                    ON DELETE CASCADE,
                FOREIGN KEY(artifact_id)
                    REFERENCES roadmap_team_artifacts(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_team_artifact_search_lookup
            ON roadmap_team_artifact_search(team_id, gram_hash, artifact_id);

            CREATE TABLE IF NOT EXISTS roadmap_team_artifact_revisions (
                artifact_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                source_hash TEXT NOT NULL,
                payload_encrypted TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(artifact_id, revision),
                FOREIGN KEY(artifact_id)
                    REFERENCES roadmap_team_artifacts(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS roadmap_team_reviews (
                id TEXT PRIMARY KEY,
                artifact_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                reviewer_actor_key TEXT NOT NULL,
                decision TEXT NOT NULL,
                comment_encrypted TEXT NOT NULL,
                comment_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(artifact_id, revision, reviewer_actor_key),
                FOREIGN KEY(artifact_id)
                    REFERENCES roadmap_team_artifacts(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS roadmap_team_folders (
                id TEXT PRIMARY KEY,
                team_id TEXT NOT NULL,
                parent_id TEXT,
                depth INTEGER NOT NULL,
                metadata_encrypted TEXT NOT NULL,
                metadata_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(team_id) REFERENCES roadmap_teams(id)
                    ON DELETE CASCADE,
                FOREIGN KEY(parent_id) REFERENCES roadmap_team_folders(id)
                    ON DELETE RESTRICT
            );
            CREATE INDEX IF NOT EXISTS ix_team_folders_team_parent
            ON roadmap_team_folders(team_id, parent_id, created_at);
            CREATE TABLE IF NOT EXISTS roadmap_team_comments (
                id TEXT PRIMARY KEY,
                team_id TEXT NOT NULL,
                artifact_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                parent_id TEXT,
                author_actor_key TEXT NOT NULL,
                resolved INTEGER NOT NULL DEFAULT 0,
                payload_encrypted TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(team_id) REFERENCES roadmap_teams(id)
                    ON DELETE CASCADE,
                FOREIGN KEY(artifact_id) REFERENCES roadmap_team_artifacts(id)
                    ON DELETE CASCADE,
                FOREIGN KEY(parent_id) REFERENCES roadmap_team_comments(id)
                    ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_team_comments_artifact
            ON roadmap_team_comments(artifact_id, revision, created_at);
            CREATE TABLE IF NOT EXISTS roadmap_team_invites (
                id TEXT PRIMARY KEY,
                team_id TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL,
                invited_by TEXT NOT NULL,
                display_encrypted TEXT NOT NULL,
                display_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                accepted_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(team_id) REFERENCES roadmap_teams(id)
                    ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_team_invites_team
            ON roadmap_team_invites(team_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS roadmap_team_audit (
                id TEXT PRIMARY KEY,
                team_id TEXT NOT NULL,
                actor_key TEXT NOT NULL,
                action TEXT NOT NULL,
                target_kind TEXT NOT NULL,
                target_id TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(team_id) REFERENCES roadmap_teams(id)
                    ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_team_audit_team
            ON roadmap_team_audit(team_id, created_at DESC);
            """
        )
        artifact_columns = {
            str(row["name"])
            for row in connection.execute(
                "PRAGMA table_info(roadmap_team_artifacts)"
            ).fetchall()
        }
        for name, definition in (
            ("folder_id", "TEXT"),
            ("source_artifact_id", "TEXT"),
            ("source_revision", "INTEGER"),
            ("deleted_at", "TEXT"),
        ):
            if name not in artifact_columns:
                connection.execute(
                    f"ALTER TABLE roadmap_team_artifacts "
                    f"ADD COLUMN {name} {definition}"
                )
        team_columns = {
            str(row["name"])
            for row in connection.execute(
                "PRAGMA table_info(roadmap_teams)"
            ).fetchall()
        }
        if "deleted_at" not in team_columns:
            connection.execute(
                "ALTER TABLE roadmap_teams ADD COLUMN deleted_at TEXT"
            )
        missing_search_rows = connection.execute(
            """
            SELECT artifact.*
            FROM roadmap_team_artifacts AS artifact
            WHERE NOT EXISTS (
                SELECT 1
                FROM roadmap_team_artifact_search AS search
                WHERE search.artifact_id = artifact.id
                  AND search.gram_hash = ?
            )
            """,
            (_artifact_search_hash("\0indexed"),),
        ).fetchall()
        for row in missing_search_rows:
            metadata = _open(
                "artifact",
                {
                    "artifact_id": str(row["id"]),
                    "team_id": str(row["team_id"]),
                },
                str(row["metadata_encrypted"]),
                str(row["metadata_hash"]),
            )
            if not isinstance(metadata, dict):
                raise TeamLibraryCorrupt(
                    "The artifact metadata is invalid."
                )
            _replace_artifact_search(
                connection,
                team_id=str(row["team_id"]),
                artifact_id=str(row["id"]),
                metadata=metadata,
            )


def _team(row: sqlite3.Row, actor_role: str) -> dict[str, Any]:
    context = {"team_id": str(row["id"])}
    metadata = _open(
        "team",
        context,
        str(row["metadata_encrypted"]),
        str(row["metadata_hash"]),
    )
    if not isinstance(metadata, dict):
        raise TeamLibraryCorrupt("The team metadata is invalid.")
    return {
        **metadata,
        "id": str(row["id"]),
        "membership_version": int(row["membership_version"]),
        "actor_role": actor_role,
        "archived": bool(row["archived"]),
        "deleted_at": row["deleted_at"],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def create_team(
    actor_key: str,
    actor_display_name: str,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    team_id = str(uuid.uuid4())
    encrypted, payload_hash = _seal(
        "team", {"team_id": team_id}, metadata
    )
    display_encrypted, display_hash = _seal(
        "member-display",
        {"team_id": team_id, "actor_key": actor_key},
        {"display_name": actor_display_name},
    )
    timestamp = _now()

    def write() -> dict[str, Any]:
        with transaction() as connection:
            team_count = int(connection.execute(
                """
                SELECT COUNT(*) FROM roadmap_team_members
                WHERE actor_key = ? AND role = 'owner'
                """,
                (actor_key,),
            ).fetchone()[0])
            if team_count >= 20:
                raise TeamLibraryConflict(
                    "The actor already owns 20 teams."
                )
            connection.execute(
                """
                INSERT INTO roadmap_teams
                    (id, membership_version, metadata_encrypted,
                     metadata_hash, created_at, updated_at)
                VALUES (?, 1, ?, ?, ?, ?)
                """,
                (
                    team_id,
                    encrypted,
                    payload_hash,
                    timestamp,
                    timestamp,
                ),
            )
            connection.execute(
                """
                INSERT INTO roadmap_team_members
                    (team_id, actor_key, role, display_encrypted,
                     display_hash, joined_at)
                VALUES (?, ?, 'owner', ?, ?, ?)
                """,
                (
                    team_id,
                    actor_key,
                    display_encrypted,
                    display_hash,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_teams WHERE id = ?", (team_id,)
            ).fetchone()
        if row is None:
            raise TeamLibraryStoreError("Team could not be reloaded.")
        return _team(row, "owner")

    return retry_locked(write)


def list_teams(
    actor_key: str, *, include_deleted: bool = False
) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT t.*, m.role AS actor_role
            FROM roadmap_teams t
            JOIN roadmap_team_members m ON m.team_id = t.id
            WHERE m.actor_key = ?
              AND (? = 1 OR t.deleted_at IS NULL)
            ORDER BY t.updated_at DESC LIMIT 100
            """,
            (actor_key, 1 if include_deleted else 0),
        ).fetchall()
    return [_team(row, str(row["actor_role"])) for row in rows]


def get_team(team_id: str, actor_key: str) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT t.*, m.role AS actor_role
            FROM roadmap_teams t
            JOIN roadmap_team_members m ON m.team_id = t.id
            WHERE t.id = ? AND m.actor_key = ?
            """,
            (team_id, actor_key),
        ).fetchone()
    return _team(row, str(row["actor_role"])) if row is not None else None


def update_team(
    team_id: str,
    actor_key: str,
    expected_membership_version: int,
    metadata: dict[str, Any],
) -> dict[str, Any] | None:
    encrypted, payload_hash = _seal("team", {"team_id": team_id}, metadata)

    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT t.*, m.role AS actor_role
                FROM roadmap_teams t
                JOIN roadmap_team_members m ON m.team_id = t.id
                WHERE t.id = ? AND m.actor_key = ?
                """,
                (team_id, actor_key),
            ).fetchone()
            if row is None:
                return None
            if int(row["membership_version"]) != expected_membership_version:
                raise TeamLibraryConflict("The team membership changed.")
            timestamp = _now()
            connection.execute(
                """
                UPDATE roadmap_teams
                SET metadata_encrypted = ?, metadata_hash = ?, updated_at = ?
                WHERE id = ? AND membership_version = ?
                """,
                (
                    encrypted,
                    payload_hash,
                    timestamp,
                    team_id,
                    expected_membership_version,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_teams WHERE id = ?", (team_id,)
            ).fetchone()
        return (
            _team(updated, str(row["actor_role"]))
            if updated is not None
            else None
        )

    return retry_locked(write)


def set_team_archived(
    team_id: str,
    actor_key: str,
    expected_membership_version: int,
    archived: bool,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT t.*, m.role AS actor_role
                FROM roadmap_teams t
                JOIN roadmap_team_members m ON m.team_id = t.id
                WHERE t.id = ? AND m.actor_key = ?
                """,
                (team_id, actor_key),
            ).fetchone()
            if row is None:
                return None
            if int(row["membership_version"]) != expected_membership_version:
                raise TeamLibraryConflict("The team membership changed.")
            connection.execute(
                "UPDATE roadmap_teams SET archived = ?, updated_at = ? "
                "WHERE id = ? AND membership_version = ?",
                (
                    1 if archived else 0,
                    _now(),
                    team_id,
                    expected_membership_version,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_teams WHERE id = ?", (team_id,)
            ).fetchone()
        return (
            _team(updated, str(row["actor_role"]))
            if updated is not None
            else None
        )

    return retry_locked(write)


def set_team_deleted(
    team_id: str,
    actor_key: str,
    expected_membership_version: int,
    deleted: bool,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT t.*, m.role AS actor_role
                FROM roadmap_teams t
                JOIN roadmap_team_members m ON m.team_id = t.id
                WHERE t.id = ? AND m.actor_key = ?
                """,
                (team_id, actor_key),
            ).fetchone()
            if row is None:
                return None
            if int(row["membership_version"]) != expected_membership_version:
                raise TeamLibraryConflict("The team membership changed.")
            timestamp = _now()
            connection.execute(
                """
                UPDATE roadmap_teams
                SET deleted_at = ?, archived = ?, updated_at = ?
                WHERE id = ? AND membership_version = ?
                """,
                (
                    timestamp if deleted else None,
                    1 if deleted else int(row["archived"]),
                    timestamp,
                    team_id,
                    expected_membership_version,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_teams WHERE id = ?", (team_id,)
            ).fetchone()
        return (
            _team(updated, str(row["actor_role"]))
            if updated is not None
            else None
        )

    return retry_locked(write)


def transfer_ownership(
    team_id: str,
    current_owner: str,
    next_owner: str,
    expected_membership_version: int,
) -> None:
    def write() -> None:
        with transaction() as connection:
            team = connection.execute(
                "SELECT membership_version FROM roadmap_teams WHERE id = ?",
                (team_id,),
            ).fetchone()
            current = connection.execute(
                "SELECT role FROM roadmap_team_members "
                "WHERE team_id = ? AND actor_key = ?",
                (team_id, current_owner),
            ).fetchone()
            target = connection.execute(
                "SELECT role FROM roadmap_team_members "
                "WHERE team_id = ? AND actor_key = ?",
                (team_id, next_owner),
            ).fetchone()
            if team is None or current is None or current["role"] != "owner":
                raise TeamLibraryConflict("The current owner is unavailable.")
            if int(team["membership_version"]) != expected_membership_version:
                raise TeamLibraryConflict("The team membership changed.")
            if target is None:
                raise TeamLibraryConflict(
                    "The new owner must already be a team member."
                )
            if current_owner != next_owner:
                connection.execute(
                    "UPDATE roadmap_team_members SET role = 'editor' "
                    "WHERE team_id = ? AND actor_key = ?",
                    (team_id, current_owner),
                )
                connection.execute(
                    "UPDATE roadmap_team_members SET role = 'owner' "
                    "WHERE team_id = ? AND actor_key = ?",
                    (team_id, next_owner),
                )
            connection.execute(
                """
                UPDATE roadmap_teams
                SET membership_version = membership_version + 1,
                    updated_at = ?
                WHERE id = ?
                """,
                (_now(), team_id),
            )

    retry_locked(write)


def list_members(team_id: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT * FROM roadmap_team_members
            WHERE team_id = ? ORDER BY joined_at, actor_key LIMIT 500
            """,
            (team_id,),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        payload = _open(
            "member-display",
            {
                "team_id": team_id,
                "actor_key": str(row["actor_key"]),
            },
            str(row["display_encrypted"]),
            str(row["display_hash"]),
        )
        result.append({
            "actor_key": str(row["actor_key"]),
            "display_name": str(payload["display_name"]),
            "role": str(row["role"]),
            "joined_at": str(row["joined_at"]),
        })
    return result


def upsert_member(
    team_id: str,
    actor_key: str,
    display_name: str,
    role: str,
) -> None:
    encrypted, payload_hash = _seal(
        "member-display",
        {"team_id": team_id, "actor_key": actor_key},
        {"display_name": display_name},
    )

    def write() -> None:
        with transaction() as connection:
            count = int(connection.execute(
                "SELECT COUNT(*) FROM roadmap_team_members WHERE team_id = ?",
                (team_id,),
            ).fetchone()[0])
            exists = connection.execute(
                """
                SELECT 1 FROM roadmap_team_members
                WHERE team_id = ? AND actor_key = ?
                """,
                (team_id, actor_key),
            ).fetchone()
            if count >= 500 and exists is None:
                raise TeamLibraryConflict(
                    "The team member limit is reached."
                )
            connection.execute(
                """
                INSERT INTO roadmap_team_members
                    (team_id, actor_key, role, display_encrypted,
                     display_hash, joined_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(team_id, actor_key) DO UPDATE SET
                    role = excluded.role,
                    display_encrypted = excluded.display_encrypted,
                    display_hash = excluded.display_hash
                """,
                (
                    team_id,
                    actor_key,
                    role,
                    encrypted,
                    payload_hash,
                    _now(),
                ),
            )
            connection.execute(
                """
                UPDATE roadmap_teams
                SET membership_version = membership_version + 1,
                    updated_at = ?
                WHERE id = ?
                """,
                (_now(), team_id),
            )

    retry_locked(write)


def remove_member(team_id: str, actor_key: str) -> bool:
    def write() -> bool:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT role FROM roadmap_team_members
                WHERE team_id = ? AND actor_key = ?
                """,
                (team_id, actor_key),
            ).fetchone()
            if row is None:
                return False
            if row["role"] == "owner":
                owners = int(connection.execute(
                    """
                    SELECT COUNT(*) FROM roadmap_team_members
                    WHERE team_id = ? AND role = 'owner'
                    """,
                    (team_id,),
                ).fetchone()[0])
                if owners <= 1:
                    raise TeamLibraryConflict(
                        "Transfer ownership before removing the last owner."
                    )
            connection.execute(
                """
                DELETE FROM roadmap_team_members
                WHERE team_id = ? AND actor_key = ?
                """,
                (team_id, actor_key),
            )
            connection.execute(
                """
                UPDATE roadmap_teams
                SET membership_version = membership_version + 1,
                    updated_at = ?
                WHERE id = ?
                """,
                (_now(), team_id),
            )
            return True

    return retry_locked(write)


def _folder(row: sqlite3.Row) -> dict[str, Any]:
    folder_id = str(row["id"])
    payload = _open(
        "folder",
        {"folder_id": folder_id, "team_id": str(row["team_id"])},
        str(row["metadata_encrypted"]),
        str(row["metadata_hash"]),
    )
    return {
        "id": folder_id,
        "team_id": str(row["team_id"]),
        "parent_id": row["parent_id"],
        "name": str(payload["name"]),
        "depth": int(row["depth"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def get_folder(team_id: str, folder_id: str) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            "SELECT * FROM roadmap_team_folders "
            "WHERE id = ? AND team_id = ?",
            (folder_id, team_id),
        ).fetchone()
    return _folder(row) if row is not None else None


def list_folders(team_id: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            "SELECT * FROM roadmap_team_folders WHERE team_id = ? "
            "ORDER BY depth, created_at, id LIMIT 1000",
            (team_id,),
        ).fetchall()
    return [_folder(row) for row in rows]


def create_folder(
    team_id: str, name: str, parent_id: str | None
) -> dict[str, Any]:
    folder_id = str(uuid.uuid4())
    timestamp = _now()
    encrypted, payload_hash = _seal(
        "folder",
        {"folder_id": folder_id, "team_id": team_id},
        {"name": name},
    )

    def write() -> dict[str, Any]:
        with transaction() as connection:
            depth = 0
            if parent_id:
                parent = connection.execute(
                    "SELECT depth FROM roadmap_team_folders "
                    "WHERE id = ? AND team_id = ?",
                    (parent_id, team_id),
                ).fetchone()
                if parent is None:
                    raise TeamLibraryConflict(
                        "The parent folder was not found."
                    )
                depth = int(parent["depth"]) + 1
            if depth > 10:
                raise TeamLibraryConflict(
                    "Team folders cannot exceed ten nested levels."
                )
            connection.execute(
                """
                INSERT INTO roadmap_team_folders
                    (id, team_id, parent_id, depth, metadata_encrypted,
                     metadata_hash, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    folder_id,
                    team_id,
                    parent_id,
                    depth,
                    encrypted,
                    payload_hash,
                    timestamp,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_team_folders WHERE id = ?",
                (folder_id,),
            ).fetchone()
        if row is None:
            raise TeamLibraryStoreError("Folder could not be reloaded.")
        return _folder(row)

    return retry_locked(write)


def update_folder(
    team_id: str,
    folder_id: str,
    name: str,
    parent_id: str | None,
) -> dict[str, Any] | None:
    encrypted, payload_hash = _seal(
        "folder",
        {"folder_id": folder_id, "team_id": team_id},
        {"name": name},
    )

    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            current = connection.execute(
                "SELECT depth FROM roadmap_team_folders "
                "WHERE id = ? AND team_id = ?",
                (folder_id, team_id),
            ).fetchone()
            if current is None:
                return None
            if parent_id == folder_id:
                raise TeamLibraryConflict(
                    "A folder cannot contain itself."
                )
            descendants = connection.execute(
                """
                WITH RECURSIVE tree(id, depth) AS (
                    SELECT id, 0 FROM roadmap_team_folders WHERE id = ?
                    UNION ALL
                    SELECT f.id, tree.depth + 1
                    FROM roadmap_team_folders f
                    JOIN tree ON f.parent_id = tree.id
                )
                SELECT id, depth FROM tree
                """,
                (folder_id,),
            ).fetchall()
            descendant_ids = {str(row["id"]) for row in descendants}
            if parent_id in descendant_ids:
                raise TeamLibraryConflict(
                    "A folder cannot be moved beneath its descendant."
                )
            new_depth = 0
            if parent_id:
                parent = connection.execute(
                    "SELECT depth FROM roadmap_team_folders "
                    "WHERE id = ? AND team_id = ?",
                    (parent_id, team_id),
                ).fetchone()
                if parent is None:
                    raise TeamLibraryConflict(
                        "The parent folder was not found."
                    )
                new_depth = int(parent["depth"]) + 1
            subtree_height = max(int(row["depth"]) for row in descendants)
            if new_depth + subtree_height > 10:
                raise TeamLibraryConflict(
                    "Team folders cannot exceed ten nested levels."
                )
            delta = new_depth - int(current["depth"])
            timestamp = _now()
            connection.execute(
                """
                UPDATE roadmap_team_folders
                SET parent_id = ?, depth = ?, metadata_encrypted = ?,
                    metadata_hash = ?, updated_at = ?
                WHERE id = ? AND team_id = ?
                """,
                (
                    parent_id,
                    new_depth,
                    encrypted,
                    payload_hash,
                    timestamp,
                    folder_id,
                    team_id,
                ),
            )
            if delta:
                for descendant_id in descendant_ids - {folder_id}:
                    connection.execute(
                        "UPDATE roadmap_team_folders "
                        "SET depth = depth + ?, updated_at = ? WHERE id = ?",
                        (delta, timestamp, descendant_id),
                    )
            row = connection.execute(
                "SELECT * FROM roadmap_team_folders WHERE id = ?",
                (folder_id,),
            ).fetchone()
        return _folder(row) if row is not None else None

    return retry_locked(write)


def delete_folder(team_id: str, folder_id: str) -> bool:
    def write() -> bool:
        with transaction() as connection:
            row = connection.execute(
                "SELECT 1 FROM roadmap_team_folders "
                "WHERE id = ? AND team_id = ?",
                (folder_id, team_id),
            ).fetchone()
            if row is None:
                return False
            children = int(connection.execute(
                "SELECT COUNT(*) FROM roadmap_team_folders "
                "WHERE parent_id = ?",
                (folder_id,),
            ).fetchone()[0])
            artifacts = int(connection.execute(
                "SELECT COUNT(*) FROM roadmap_team_artifacts "
                "WHERE folder_id = ? AND deleted_at IS NULL",
                (folder_id,),
            ).fetchone()[0])
            if children or artifacts:
                raise TeamLibraryConflict(
                    "Move child folders and artifacts before deleting this folder."
                )
            connection.execute(
                "DELETE FROM roadmap_team_folders "
                "WHERE id = ? AND team_id = ?",
                (folder_id, team_id),
            )
            return True

    return retry_locked(write)


def _artifact(row: sqlite3.Row) -> dict[str, Any]:
    metadata = _open(
        "artifact",
        {"artifact_id": str(row["id"]), "team_id": str(row["team_id"])},
        str(row["metadata_encrypted"]),
        str(row["metadata_hash"]),
    )
    if not isinstance(metadata, dict):
        raise TeamLibraryCorrupt("The artifact metadata is invalid.")
    return {
        **metadata,
        "id": str(row["id"]),
        "team_id": str(row["team_id"]),
        "status": str(row["status"]),
        "revision": int(row["revision"]),
        "approved_revision": row["approved_revision"],
        "published_revision": row["published_revision"],
        "owner_actor_key": str(row["owner_actor_key"]),
        "folder_id": row["folder_id"],
        "source_artifact_id": row["source_artifact_id"],
        "source_revision": row["source_revision"],
        "deleted_at": row["deleted_at"],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def create_artifact(
    team_id: str,
    actor_key: str,
    metadata: dict[str, Any],
    revision_payload: dict[str, Any],
    source_hash: str,
    *,
    folder_id: str | None = None,
    source_artifact_id: str | None = None,
    source_revision: int | None = None,
) -> dict[str, Any]:
    artifact_id = str(uuid.uuid4())
    metadata_encrypted, metadata_hash = _seal(
        "artifact",
        {"artifact_id": artifact_id, "team_id": team_id},
        metadata,
    )
    revision_encrypted, revision_hash = _seal(
        "artifact-revision",
        {"artifact_id": artifact_id, "revision": 1},
        revision_payload,
    )
    timestamp = _now()

    def write() -> dict[str, Any]:
        with transaction() as connection:
            connection.execute(
                """
                INSERT INTO roadmap_team_artifacts
                    (id, team_id, folder_id, status, revision, owner_actor_key,
                     source_artifact_id, source_revision,
                     metadata_encrypted, metadata_hash, created_at, updated_at)
                VALUES (?, ?, ?, 'draft', 1, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact_id,
                    team_id,
                    folder_id,
                    actor_key,
                    source_artifact_id,
                    source_revision,
                    metadata_encrypted,
                    metadata_hash,
                    timestamp,
                    timestamp,
                ),
            )
            _replace_artifact_search(
                connection,
                team_id=team_id,
                artifact_id=artifact_id,
                metadata=metadata,
            )
            connection.execute(
                """
                INSERT INTO roadmap_team_artifact_revisions
                    (artifact_id, revision, source_hash, payload_encrypted,
                     payload_hash, created_by, created_at)
                VALUES (?, 1, ?, ?, ?, ?, ?)
                """,
                (
                    artifact_id,
                    source_hash,
                    revision_encrypted,
                    revision_hash,
                    actor_key,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_team_artifacts WHERE id = ?",
                (artifact_id,),
            ).fetchone()
        if row is None:
            raise TeamLibraryStoreError("Artifact could not be reloaded.")
        return _artifact(row)

    return retry_locked(write)


def list_artifacts(
    team_id: str, *, include_deleted: bool = False, limit: int = 500
) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(10_000, int(limit)))
    with transaction() as connection:
        rows = connection.execute(
            "SELECT * FROM roadmap_team_artifacts "
            "WHERE team_id = ? "
            + ("" if include_deleted else "AND deleted_at IS NULL ")
            + "ORDER BY updated_at DESC, id DESC LIMIT ?",
            (team_id, bounded_limit),
        ).fetchall()
    return [_artifact(row) for row in rows]


def search_artifacts(
    team_id: str,
    query: str,
    *,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    normalized = query.casefold().strip()
    if len(normalized) < 3:
        return list_artifacts(
            team_id, include_deleted=include_deleted, limit=10_000
        )
    gram_hashes = sorted({
        _artifact_search_hash(normalized[index:index + 3])
        for index in range(len(normalized) - 2)
    })
    placeholders = ",".join("?" for _ in gram_hashes)
    with transaction() as connection:
        rows = connection.execute(
            f"""
            SELECT artifact.*
            FROM roadmap_team_artifacts AS artifact
            JOIN (
                SELECT artifact_id
                FROM roadmap_team_artifact_search
                WHERE team_id = ?
                  AND gram_hash IN ({placeholders})
                GROUP BY artifact_id
                HAVING COUNT(DISTINCT gram_hash) = ?
            ) AS matches ON matches.artifact_id = artifact.id
            WHERE artifact.team_id = ?
            {" " if include_deleted else "AND artifact.deleted_at IS NULL "}
            ORDER BY artifact.updated_at DESC, artifact.id DESC
            LIMIT 10000
            """,
            (
                team_id,
                *gram_hashes,
                len(gram_hashes),
                team_id,
            ),
        ).fetchall()
    return [_artifact(row) for row in rows]


def get_artifact(
    artifact_id: str, team_id: str
) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT * FROM roadmap_team_artifacts
            WHERE id = ? AND team_id = ?
            """,
            (artifact_id, team_id),
        ).fetchone()
    return _artifact(row) if row is not None else None


def get_artifact_revision(
    artifact_id: str, revision: int
) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT * FROM roadmap_team_artifact_revisions
            WHERE artifact_id = ? AND revision = ?
            """,
            (artifact_id, revision),
        ).fetchone()
    if row is None:
        return None
    payload = _open(
        "artifact-revision",
        {"artifact_id": artifact_id, "revision": revision},
        str(row["payload_encrypted"]),
        str(row["payload_hash"]),
    )
    return {
        "artifact_id": artifact_id,
        "revision": revision,
        "source_hash": str(row["source_hash"]),
        **payload,
        "created_by": str(row["created_by"]),
        "created_at": str(row["created_at"]),
    }


def add_artifact_revision(
    artifact_id: str,
    team_id: str,
    expected_revision: int,
    actor_key: str,
    revision_payload: dict[str, Any],
    source_hash: str,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            artifact = connection.execute(
                """
                SELECT * FROM roadmap_team_artifacts
                WHERE id = ? AND team_id = ?
                """,
                (artifact_id, team_id),
            ).fetchone()
            if artifact is None:
                return None
            if int(artifact["revision"]) != expected_revision:
                raise TeamLibraryConflict(
                    "The artifact revision changed."
                )
            revision = expected_revision + 1
            encrypted, payload_hash = _seal(
                "artifact-revision",
                {"artifact_id": artifact_id, "revision": revision},
                revision_payload,
            )
            timestamp = _now()
            connection.execute(
                """
                INSERT INTO roadmap_team_artifact_revisions
                    (artifact_id, revision, source_hash, payload_encrypted,
                     payload_hash, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact_id,
                    revision,
                    source_hash,
                    encrypted,
                    payload_hash,
                    actor_key,
                    timestamp,
                ),
            )
            connection.execute(
                """
                UPDATE roadmap_team_artifacts
                SET revision = ?, status = 'draft',
                    approved_revision = NULL,
                    updated_at = ?
                WHERE id = ? AND revision = ?
                """,
                (
                    revision,
                    timestamp,
                    artifact_id,
                    expected_revision,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_team_artifacts WHERE id = ?",
                (artifact_id,),
            ).fetchone()
        return _artifact(updated) if updated is not None else None

    return retry_locked(write)


def set_artifact_state(
    artifact_id: str,
    team_id: str,
    expected_revision: int,
    status: str,
    *,
    approved_revision: int | None = None,
    published_revision: int | None = None,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            row = connection.execute(
                """
                SELECT * FROM roadmap_team_artifacts
                WHERE id = ? AND team_id = ?
                """,
                (artifact_id, team_id),
            ).fetchone()
            if row is None:
                return None
            if int(row["revision"]) != expected_revision:
                raise TeamLibraryConflict(
                    "The artifact revision changed."
                )
            connection.execute(
                """
                UPDATE roadmap_team_artifacts
                SET status = ?,
                    approved_revision = COALESCE(?, approved_revision),
                    published_revision = COALESCE(?, published_revision),
                    updated_at = ?
                WHERE id = ? AND revision = ?
                """,
                (
                    status,
                    approved_revision,
                    published_revision,
                    _now(),
                    artifact_id,
                    expected_revision,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_team_artifacts WHERE id = ?",
                (artifact_id,),
            ).fetchone()
        return _artifact(updated) if updated is not None else None

    return retry_locked(write)


def add_review(
    artifact_id: str,
    revision: int,
    reviewer_actor_key: str,
    decision: str,
    comment: str,
) -> dict[str, Any]:
    review_id = str(uuid.uuid4())
    timestamp = _now()

    def write() -> dict[str, Any]:
        with transaction() as connection:
            existing = connection.execute(
                """
                SELECT id FROM roadmap_team_reviews
                WHERE artifact_id = ? AND revision = ?
                  AND reviewer_actor_key = ?
                """,
                (artifact_id, revision, reviewer_actor_key),
            ).fetchone()
            effective_id = (
                str(existing["id"]) if existing is not None else review_id
            )
            encrypted, comment_hash = _seal(
                "review",
                {
                    "review_id": effective_id,
                    "artifact_id": artifact_id,
                },
                {"comment": comment},
            )
            connection.execute(
                """
                INSERT INTO roadmap_team_reviews
                    (id, artifact_id, revision, reviewer_actor_key,
                     decision, comment_encrypted, comment_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id, revision, reviewer_actor_key)
                DO UPDATE SET decision = excluded.decision,
                    comment_encrypted = excluded.comment_encrypted,
                    comment_hash = excluded.comment_hash,
                    created_at = excluded.created_at
                """,
                (
                    effective_id,
                    artifact_id,
                    revision,
                    reviewer_actor_key,
                    decision,
                    encrypted,
                    comment_hash,
                    timestamp,
                ),
            )
            row = connection.execute(
                """
                SELECT * FROM roadmap_team_reviews
                WHERE artifact_id = ? AND revision = ?
                  AND reviewer_actor_key = ?
                """,
                (artifact_id, revision, reviewer_actor_key),
            ).fetchone()
        if row is None:
            raise TeamLibraryStoreError("Review could not be reloaded.")
        payload = _open(
            "review",
            {
                "review_id": str(row["id"]),
                "artifact_id": artifact_id,
            },
            str(row["comment_encrypted"]),
            str(row["comment_hash"]),
        )
        return {
            "id": str(row["id"]),
            "artifact_id": artifact_id,
            "revision": int(row["revision"]),
            "reviewer_actor_key": str(row["reviewer_actor_key"]),
            "decision": str(row["decision"]),
            "comment": str(payload["comment"]),
            "created_at": str(row["created_at"]),
        }

    return retry_locked(write)


def approval_count(artifact_id: str, revision: int) -> int:
    with transaction() as connection:
        return int(connection.execute(
            """
            SELECT COUNT(*) FROM roadmap_team_reviews
            WHERE artifact_id = ? AND revision = ?
              AND decision = 'approved'
            """,
            (artifact_id, revision),
        ).fetchone()[0])


def list_artifact_revisions(artifact_id: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT artifact_id, revision, source_hash, created_by, created_at
            FROM roadmap_team_artifact_revisions
            WHERE artifact_id = ? ORDER BY revision DESC LIMIT 500
            """,
            (artifact_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def set_artifact_deleted(
    artifact_id: str,
    team_id: str,
    expected_revision: int,
    deleted: bool,
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            row = connection.execute(
                "SELECT * FROM roadmap_team_artifacts "
                "WHERE id = ? AND team_id = ?",
                (artifact_id, team_id),
            ).fetchone()
            if row is None:
                return None
            if int(row["revision"]) != expected_revision:
                raise TeamLibraryConflict("The artifact revision changed.")
            timestamp = _now()
            connection.execute(
                """
                UPDATE roadmap_team_artifacts
                SET deleted_at = ?, updated_at = ?
                WHERE id = ? AND team_id = ? AND revision = ?
                """,
                (
                    timestamp if deleted else None,
                    timestamp,
                    artifact_id,
                    team_id,
                    expected_revision,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_team_artifacts WHERE id = ?",
                (artifact_id,),
            ).fetchone()
        return _artifact(updated) if updated is not None else None

    return retry_locked(write)


def _comment(row: sqlite3.Row) -> dict[str, Any]:
    payload = _open(
        "comment",
        {
            "comment_id": str(row["id"]),
            "team_id": str(row["team_id"]),
            "artifact_id": str(row["artifact_id"]),
        },
        str(row["payload_encrypted"]),
        str(row["payload_hash"]),
    )
    return {
        **payload,
        "id": str(row["id"]),
        "artifact_id": str(row["artifact_id"]),
        "author_actor_key": str(row["author_actor_key"]),
        "resolved": bool(row["resolved"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def create_comment(
    team_id: str,
    artifact_id: str,
    author_actor_key: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    comment_id = str(uuid.uuid4())
    timestamp = _now()
    encrypted, payload_hash = _seal(
        "comment",
        {
            "comment_id": comment_id,
            "team_id": team_id,
            "artifact_id": artifact_id,
        },
        payload,
    )

    def write() -> dict[str, Any]:
        with transaction() as connection:
            parent_id = payload.get("parent_id")
            if parent_id:
                parent = connection.execute(
                    "SELECT 1 FROM roadmap_team_comments "
                    "WHERE id = ? AND artifact_id = ?",
                    (parent_id, artifact_id),
                ).fetchone()
                if parent is None:
                    raise TeamLibraryConflict(
                        "The parent discussion comment was not found."
                    )
            connection.execute(
                """
                INSERT INTO roadmap_team_comments
                    (id, team_id, artifact_id, revision, parent_id,
                     author_actor_key, payload_encrypted, payload_hash,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    comment_id,
                    team_id,
                    artifact_id,
                    int(payload["revision"]),
                    parent_id,
                    author_actor_key,
                    encrypted,
                    payload_hash,
                    timestamp,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_team_comments WHERE id = ?",
                (comment_id,),
            ).fetchone()
        if row is None:
            raise TeamLibraryStoreError("Comment could not be reloaded.")
        return _comment(row)

    return retry_locked(write)


def list_comments(
    team_id: str, artifact_id: str, revision: int | None = None
) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            "SELECT * FROM roadmap_team_comments "
            "WHERE team_id = ? AND artifact_id = ? "
            + ("" if revision is None else "AND revision = ? ")
            + "ORDER BY created_at, id LIMIT 2000",
            (
                (team_id, artifact_id)
                if revision is None
                else (team_id, artifact_id, revision)
            ),
        ).fetchall()
    return [_comment(row) for row in rows]


def set_comment_resolved(
    team_id: str, artifact_id: str, comment_id: str, resolved: bool
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            row = connection.execute(
                "SELECT 1 FROM roadmap_team_comments "
                "WHERE id = ? AND team_id = ? AND artifact_id = ?",
                (comment_id, team_id, artifact_id),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE roadmap_team_comments "
                "SET resolved = ?, updated_at = ? WHERE id = ?",
                (1 if resolved else 0, _now(), comment_id),
            )
            updated = connection.execute(
                "SELECT * FROM roadmap_team_comments WHERE id = ?",
                (comment_id,),
            ).fetchone()
        return _comment(updated) if updated is not None else None

    return retry_locked(write)


def invite_token_hash(token: str) -> str:
    return _hash(token.encode("utf-8"), "team-invite-token-v1")


def _invite(row: sqlite3.Row) -> dict[str, Any]:
    payload = _open(
        "invite-display",
        {"invite_id": str(row["id"]), "team_id": str(row["team_id"])},
        str(row["display_encrypted"]),
        str(row["display_hash"]),
    )
    return {
        "id": str(row["id"]),
        "team_id": str(row["team_id"]),
        "display_name": str(payload["display_name"]),
        "role": str(row["role"]),
        "invited_by": str(row["invited_by"]),
        "expires_at": str(row["expires_at"]),
        "revoked_at": row["revoked_at"],
        "accepted_at": row["accepted_at"],
        "created_at": str(row["created_at"]),
    }


def create_invite(
    team_id: str,
    token_hash: str,
    role: str,
    display_name: str,
    invited_by: str,
    expires_at: str,
) -> dict[str, Any]:
    invite_id = str(uuid.uuid4())
    timestamp = _now()
    encrypted, display_hash = _seal(
        "invite-display",
        {"invite_id": invite_id, "team_id": team_id},
        {"display_name": display_name},
    )

    def write() -> dict[str, Any]:
        with transaction() as connection:
            connection.execute(
                """
                INSERT INTO roadmap_team_invites
                    (id, team_id, token_hash, role, invited_by,
                     display_encrypted, display_hash, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    invite_id,
                    team_id,
                    token_hash,
                    role,
                    invited_by,
                    encrypted,
                    display_hash,
                    expires_at,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM roadmap_team_invites WHERE id = ?",
                (invite_id,),
            ).fetchone()
        if row is None:
            raise TeamLibraryStoreError("Invite could not be reloaded.")
        return _invite(row)

    return retry_locked(write)


def list_invites(team_id: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            "SELECT * FROM roadmap_team_invites WHERE team_id = ? "
            "ORDER BY created_at DESC LIMIT 500",
            (team_id,),
        ).fetchall()
    return [_invite(row) for row in rows]


def revoke_invite(team_id: str, invite_id: str) -> bool:
    def write() -> bool:
        with transaction() as connection:
            cursor = connection.execute(
                "UPDATE roadmap_team_invites SET revoked_at = ? "
                "WHERE id = ? AND team_id = ? AND revoked_at IS NULL "
                "AND accepted_at IS NULL",
                (_now(), invite_id, team_id),
            )
            return cursor.rowcount > 0

    return retry_locked(write)


def accept_invite(
    token_hash: str, actor_key: str, actor_display_name: str
) -> dict[str, Any]:
    def write() -> dict[str, Any]:
        with transaction() as connection:
            row = connection.execute(
                "SELECT * FROM roadmap_team_invites WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                raise TeamLibraryConflict(
                    "The invitation is invalid or is no longer available."
                )
            now = _now()
            if (
                row["revoked_at"] is not None
                or row["accepted_at"] is not None
                or str(row["expires_at"]) <= now
            ):
                raise TeamLibraryConflict(
                    "The invitation is expired, revoked, or already accepted."
                )
            team_id = str(row["team_id"])
            encrypted, display_hash = _seal(
                "member-display",
                {"team_id": team_id, "actor_key": actor_key},
                {"display_name": actor_display_name},
            )
            connection.execute(
                """
                INSERT INTO roadmap_team_members
                    (team_id, actor_key, role, display_encrypted,
                     display_hash, joined_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(team_id, actor_key) DO NOTHING
                """,
                (
                    team_id,
                    actor_key,
                    str(row["role"]),
                    encrypted,
                    display_hash,
                    now,
                ),
            )
            updated = connection.execute(
                "UPDATE roadmap_team_invites SET accepted_at = ? "
                "WHERE id = ? AND accepted_at IS NULL",
                (now, str(row["id"])),
            )
            if updated.rowcount != 1:
                raise TeamLibraryConflict(
                    "The invitation was accepted concurrently."
                )
            connection.execute(
                "UPDATE roadmap_teams "
                "SET membership_version = membership_version + 1, "
                "updated_at = ? WHERE id = ?",
                (now, team_id),
            )
            accepted = connection.execute(
                "SELECT * FROM roadmap_team_invites WHERE id = ?",
                (str(row["id"]),),
            ).fetchone()
        if accepted is None:
            raise TeamLibraryStoreError("Invite could not be reloaded.")
        return _invite(accepted)

    return retry_locked(write)


def record_audit(
    team_id: str,
    actor_key: str,
    action: str,
    target_kind: str,
    target_id: str | None = None,
) -> None:
    def write() -> None:
        with transaction() as connection:
            connection.execute(
                """
                INSERT INTO roadmap_team_audit
                    (id, team_id, actor_key, action, target_kind,
                     target_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    team_id,
                    actor_key,
                    action[:80],
                    target_kind[:40],
                    target_id,
                    _now(),
                ),
            )

    retry_locked(write)


def list_audit(team_id: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            "SELECT * FROM roadmap_team_audit WHERE team_id = ? "
            "ORDER BY created_at DESC LIMIT 1000",
            (team_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def cleanup(*, limit: int = 100) -> dict[str, int]:
    """Bounded hard deletion after the documented soft-delete windows."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    draft_cutoff = (
        now - timedelta(
            days=settings.team_library_draft_delete_retention_days
        )
    ).isoformat()
    published_cutoff = (
        now - timedelta(
            days=settings.team_library_published_delete_retention_days
        )
    ).isoformat()
    team_cutoff = (
        now - timedelta(
            days=settings.team_library_team_delete_retention_days
        )
    ).isoformat()
    audit_cutoff = (
        now - timedelta(days=settings.team_library_audit_retention_days)
    ).isoformat()
    bounded = max(1, min(1_000, int(limit)))

    def write() -> dict[str, int]:
        with transaction() as connection:
            artifact_rows = connection.execute(
                """
                SELECT id FROM roadmap_team_artifacts
                WHERE deleted_at IS NOT NULL
                  AND (
                    (published_revision IS NULL AND deleted_at < ?)
                    OR
                    (published_revision IS NOT NULL AND deleted_at < ?)
                  )
                ORDER BY deleted_at, id
                LIMIT ?
                """,
                (draft_cutoff, published_cutoff, bounded),
            ).fetchall()
            artifact_ids = [str(row["id"]) for row in artifact_rows]
            if artifact_ids:
                placeholders = ",".join("?" for _ in artifact_ids)
                connection.execute(
                    "DELETE FROM roadmap_team_artifacts "
                    f"WHERE id IN ({placeholders})",
                    artifact_ids,
                )

            audit_rows = connection.execute(
                """
                SELECT id FROM roadmap_team_audit
                WHERE created_at < ?
                ORDER BY created_at, id
                LIMIT ?
                """,
                (audit_cutoff, bounded),
            ).fetchall()
            audit_ids = [str(row["id"]) for row in audit_rows]
            if audit_ids:
                placeholders = ",".join("?" for _ in audit_ids)
                connection.execute(
                    "DELETE FROM roadmap_team_audit "
                    f"WHERE id IN ({placeholders})",
                    audit_ids,
                )

            team_rows = connection.execute(
                """
                SELECT id FROM roadmap_teams
                WHERE deleted_at IS NOT NULL AND deleted_at < ?
                ORDER BY deleted_at, id
                LIMIT ?
                """,
                (team_cutoff, bounded),
            ).fetchall()
            team_ids = [str(row["id"]) for row in team_rows]
            if team_ids:
                placeholders = ",".join("?" for _ in team_ids)
                connection.execute(
                    "DELETE FROM roadmap_teams "
                    f"WHERE id IN ({placeholders})",
                    team_ids,
                )
        return {
            "artifacts": len(artifact_ids),
            "audit_events": len(audit_ids),
            "teams": len(team_ids),
        }

    return retry_locked(write)
