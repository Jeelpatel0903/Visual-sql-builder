from __future__ import annotations

import os
import sqlite3
import tempfile
import time
import unittest
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest import mock

from config import get_settings
from database import sqlite_store, team_library_store
from services import feature_access_service
from services.team_library import service
from services.team_library import bundles

_TEST_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


class TeamLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temporary.close()
        self.path = temporary.name
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SQLITE_PATH",
                "ENCRYPTION_KEY",
                "TEAM_QUERY_LIBRARY_ENABLED",
                "TEAM_IDENTITY_MODE",
                "TEAM_LIBRARY_DRAFT_DELETE_RETENTION_DAYS",
                "TEAM_LIBRARY_PUBLISHED_DELETE_RETENTION_DAYS",
                "TEAM_LIBRARY_TEAM_DELETE_RETENTION_DAYS",
                "TEAM_LIBRARY_AUDIT_RETENTION_DAYS",
            )
        }
        os.environ["SQLITE_PATH"] = self.path
        os.environ["ENCRYPTION_KEY"] = _TEST_KEY
        os.environ["TEAM_QUERY_LIBRARY_ENABLED"] = "true"
        os.environ["TEAM_IDENTITY_MODE"] = "unique_sql_principal"
        os.environ["TEAM_LIBRARY_DRAFT_DELETE_RETENTION_DAYS"] = "1"
        os.environ["TEAM_LIBRARY_PUBLISHED_DELETE_RETENTION_DAYS"] = "10"
        os.environ["TEAM_LIBRARY_TEAM_DELETE_RETENTION_DAYS"] = "1"
        os.environ["TEAM_LIBRARY_AUDIT_RETENTION_DAYS"] = "30"
        get_settings.cache_clear()
        team_library_store.init_db()

    def tearDown(self) -> None:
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

    def test_identity_prerequisite_fails_closed(self) -> None:
        os.environ["TEAM_IDENTITY_MODE"] = "none"
        get_settings.cache_clear()
        report = service.capability(None)
        self.assertFalse(report.identity_available)
        self.assertFalse(report.actions_available)
        self.assertIn("unique SQL principal", report.reason)
        available, reason = feature_access_service._available(
            "team_query_library"
        )
        self.assertFalse(available)
        self.assertIn("unique SQL principal", reason)

    def test_feature_disable_preserves_personal_saved_queries(self) -> None:
        sqlite_store.init_db()
        saved = sqlite_store.create_saved_query(
            "personal-workspace",
            "Sales",
            {
                "name": "Personal query",
                "sql": "SELECT 1;",
                "consistency_mode": "exact",
                "layout": {},
            },
        )
        os.environ["TEAM_QUERY_LIBRARY_ENABLED"] = "false"
        get_settings.cache_clear()

        report = service.capability("session")
        self.assertFalse(report.deployment_enabled)
        self.assertFalse(report.actions_available)
        reopened = sqlite_store.get_saved_query(
            "personal-workspace", "Sales", saved["id"]
        )
        self.assertEqual("SELECT 1;", reopened["sql"])
        updated = sqlite_store.update_saved_query(
            "personal-workspace",
            "Sales",
            saved["id"],
            {
                "expected_revision": 1,
                "name": "Personal query",
                "sql": "SELECT 2;",
                "consistency_mode": "exact",
                "layout": {},
            },
        )
        self.assertEqual(2, updated["revision"])

    def test_complete_documented_role_policy_matrix(self) -> None:
        team = service.Team.model_validate({
            "id": "team-policy",
            "name": "Policy",
            "description": "",
            "independent_approval": True,
            "required_reviewer_count": 1,
            "membership_version": 1,
            "actor_role": "owner",
            "archived": False,
            "deleted_at": None,
            "created_at": "2026-07-30T00:00:00Z",
            "updated_at": "2026-07-30T00:00:00Z",
        })
        all_roles = {
            "owner", "maintainer", "editor", "reviewer", "viewer"
        }
        for action, allowed in service.TEAM_ACTION_ROLES.items():
            self.assertTrue(allowed, action)
            self.assertLessEqual(set(allowed), all_roles, action)
            for role in all_roles:
                candidate = team.model_copy(
                    update={"actor_role": role}
                )
                if role in allowed:
                    service._require_action(candidate, action)
                else:
                    with self.assertRaises(
                        service.TeamLibraryError
                    ) as denied:
                        service._require_action(candidate, action)
                    self.assertEqual(
                        "TEAM_ROLE_DENIED", denied.exception.code
                    )

    def test_search_authorization_meets_target_at_ten_thousand_artifacts(
        self,
    ) -> None:
        team = team_library_store.create_team(
            "owner",
            "Alice",
            {
                "name": "Scale team",
                "description": "",
                "independent_approval": True,
                "required_reviewer_count": 1,
            },
        )
        timestamp = "2026-07-30T00:00:00+00:00"
        rows = []
        for index in range(10_000):
            artifact_id = f"artifact-{index:05d}"
            metadata = {
                "name": f"Artifact {index:05d}",
                "description": "",
                "tags": [],
            }
            encrypted, digest = team_library_store._seal(
                "artifact",
                {"artifact_id": artifact_id, "team_id": team["id"]},
                metadata,
            )
            rows.append((
                artifact_id,
                team["id"],
                "draft",
                "owner",
                encrypted,
                digest,
                timestamp,
                timestamp,
            ))
        with closing(sqlite3.connect(self.path)) as connection:
            connection.executemany(
                """
                INSERT INTO roadmap_team_artifacts
                    (id, team_id, status, revision, owner_actor_key,
                     metadata_encrypted, metadata_hash, created_at, updated_at)
                VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            connection.executemany(
                """
                INSERT INTO roadmap_team_artifact_search
                    (team_id, artifact_id, gram_hash)
                VALUES (?, ?, ?)
                """,
                (
                    (team["id"], artifact_id, gram_hash)
                    for artifact_id, metadata in (
                        (
                            f"artifact-{index:05d}",
                            {
                                "name": f"Artifact {index:05d}",
                                "description": "",
                                "tags": [],
                            },
                        )
                        for index in range(10_000)
                    )
                    for gram_hash in team_library_store._artifact_search_hashes(
                        metadata
                    )
                ),
            )
            connection.commit()

        actor = {
            "key": "owner",
            "display_name": "Alice",
            "database_user": "Alice",
            "server": "sql",
        }
        durations = []
        with mock.patch.object(service, "_actor", return_value=actor):
            for _ in range(5):
                started = time.perf_counter()
                result = service.list_artifacts(
                    "session", team["id"], query="Artifact 09999"
                )
                durations.append((time.perf_counter() - started) * 1_000)
                self.assertEqual(
                    ["Artifact 09999"], [item.name for item in result]
                )
        p95 = sorted(durations)[-1]
        self.assertLess(
            p95,
            300,
            f"10,000-artifact authorized search p95 was {p95:.1f} ms",
        )

    def test_team_names_and_artifacts_are_encrypted_and_idor_safe(self) -> None:
        team = team_library_store.create_team(
            "owner",
            "Alice",
            {
                "name": "Secret analytics",
                "description": "Confidential",
                "independent_approval": True,
                "required_reviewer_count": 1,
            },
        )
        artifact = team_library_store.create_artifact(
            team["id"],
            "owner",
            {
                "name": "Revenue",
                "description": "Internal",
                "tags": ["finance"],
            },
            {
                "sql": "SELECT SecretRevenue FROM dbo.Finance",
                "consistency_mode": "exact",
                "parameter_definitions": [],
            },
            "a" * 64,
        )
        with closing(sqlite3.connect(self.path)) as connection:
            stored = "\n".join(str(value) for row in connection.execute(
                """
                SELECT metadata_encrypted FROM roadmap_teams
                UNION ALL
                SELECT metadata_encrypted FROM roadmap_team_artifacts
                UNION ALL
                SELECT payload_encrypted
                FROM roadmap_team_artifact_revisions
                """
            ) for value in row)
            revision_columns = {
                item[1]
                for item in connection.execute(
                    "PRAGMA table_info(roadmap_team_artifact_revisions)"
                )
            }
            search_index = "\n".join(
                str(row[0])
                for row in connection.execute(
                    "SELECT gram_hash FROM roadmap_team_artifact_search"
                )
            )
        connection.close()
        self.assertNotIn("Secret analytics", stored)
        self.assertNotIn("SecretRevenue", stored)
        self.assertNotIn("Revenue", search_index)
        self.assertNotIn("finance", search_index)
        self.assertFalse(
            {"parameter_values", "result_rows", "credentials"}
            & revision_columns
        )
        self.assertIsNone(
            team_library_store.get_team(team["id"], "non-member")
        )
        self.assertEqual(
            "SELECT SecretRevenue FROM dbo.Finance",
            team_library_store.get_artifact_revision(
                artifact["id"], 1
            )["sql"],
        )

    def test_last_owner_and_independent_review_rules(self) -> None:
        team = team_library_store.create_team(
            "owner",
            "Alice",
            {
                "name": "Team",
                "description": "",
                "independent_approval": True,
                "required_reviewer_count": 1,
            },
        )
        with self.assertRaises(team_library_store.TeamLibraryConflict):
            team_library_store.remove_member(team["id"], "owner")
        team_library_store.upsert_member(
            team["id"], "reviewer", "Bob", "reviewer"
        )
        members = team_library_store.list_members(team["id"])
        self.assertEqual({"owner", "reviewer"}, {
            item["role"] for item in members
        })
        with (
            mock.patch.object(
                service,
                "_actor",
                return_value={
                    "key": "owner",
                    "display_name": "Alice",
                    "database_user": "Alice",
                    "server": "sql",
                },
            ),
            mock.patch.object(
                service.workspace_service,
                "get_revision",
                return_value={
                    "source_hash": "b" * 64,
                    "payload": {
                        "sql": "SELECT 1",
                        "consistency_mode": "exact",
                        "parameter_definitions": [],
                    },
                },
            ),
        ):
            artifact = service.create_artifact(
                "session",
                team["id"],
                service.TeamArtifactCreate(
                    name="Query",
                    workspace_id="workspace",
                    workspace_revision=1,
                ),
            )
            service.submit_review(
                "session", team["id"], artifact.id, artifact.revision
            )
            with self.assertRaises(service.TeamLibraryError) as raised:
                service.review(
                    "session",
                    team["id"],
                    artifact.id,
                    service.TeamReviewRequest(
                        expected_revision=artifact.revision,
                        decision="approved",
                    ),
                )
        self.assertEqual(
            "INDEPENDENT_REVIEW_REQUIRED", raised.exception.code
        )

    def test_maintainer_matrix_and_viewer_published_revision_boundary(
        self,
    ) -> None:
        team = team_library_store.create_team(
            "owner",
            "Alice",
            {
                "name": "Team",
                "description": "",
                "independent_approval": True,
                "required_reviewer_count": 1,
            },
        )
        for actor_key, role in (
            ("maintainer", "maintainer"),
            ("editor", "editor"),
            ("reviewer", "reviewer"),
            ("viewer", "viewer"),
        ):
            team_library_store.upsert_member(
                team["id"], actor_key, actor_key.title(), role
            )

        first = team_library_store.create_artifact(
            team["id"],
            "editor",
            {"name": "Published with draft", "description": "", "tags": []},
            {
                "sql": "SELECT 1 AS PublishedValue",
                "consistency_mode": "exact",
                "parameter_definitions": [],
            },
            "c" * 64,
        )
        team_library_store.set_artifact_state(
            first["id"],
            team["id"],
            1,
            "approved",
            approved_revision=1,
        )
        team_library_store.set_artifact_state(
            first["id"],
            team["id"],
            1,
            "published",
            published_revision=1,
        )
        updated = team_library_store.add_artifact_revision(
            first["id"],
            team["id"],
            1,
            "editor",
            {
                "sql": "SELECT 2 AS PrivateDraftValue",
                "consistency_mode": "exact",
                "parameter_definitions": [],
            },
            "d" * 64,
        )
        self.assertEqual(1, updated["published_revision"])
        self.assertEqual("draft", updated["status"])

        second = team_library_store.create_artifact(
            team["id"],
            "editor",
            {"name": "Ready", "description": "", "tags": []},
            {
                "sql": "SELECT 3",
                "consistency_mode": "exact",
                "parameter_definitions": [],
            },
            "e" * 64,
        )
        team_library_store.set_artifact_state(
            second["id"],
            team["id"],
            1,
            "approved",
            approved_revision=1,
        )

        def actor(key: str):
            return mock.patch.object(
                service,
                "_actor",
                return_value={
                    "key": key,
                    "display_name": key.title(),
                    "database_user": key,
                    "server": "sql",
                },
            )

        with actor("maintainer"):
            folder = service.create_folder(
                "session",
                team["id"],
                service.TeamFolderCreate(name="Governed"),
            )
            published = service.publish(
                "session", team["id"], second["id"], 1
            )
        self.assertEqual("Governed", folder.name)
        self.assertEqual("published", published.status)

        with (
            actor("editor"),
            self.assertRaises(service.TeamLibraryError) as editor_denied,
        ):
            service.create_folder(
                "session",
                team["id"],
                service.TeamFolderCreate(name="Not allowed"),
            )
        self.assertEqual("TEAM_ROLE_DENIED", editor_denied.exception.code)

        with actor("viewer"):
            visible = service.list_artifacts("session", team["id"])
            first_visible = next(
                item for item in visible if item.id == first["id"]
            )
            published_revision = service.get_revision(
                "session", team["id"], first["id"], 1
            )
            revisions = service.list_revisions(
                "session", team["id"], first["id"]
            )
            with self.assertRaises(
                service.TeamLibraryError
            ) as draft_hidden:
                service.get_revision(
                    "session", team["id"], first["id"], 2
                )
            with self.assertRaises(
                service.TeamLibraryError
            ) as comments_hidden:
                service.list_comments(
                    "session", team["id"], first["id"]
                )
        self.assertEqual(1, first_visible.revision)
        self.assertEqual("published", first_visible.status)
        self.assertIn("PublishedValue", published_revision.sql)
        self.assertEqual([1], [item.revision for item in revisions])
        self.assertEqual(
            "TEAM_ARTIFACT_REVISION_NOT_FOUND",
            draft_hidden.exception.code,
        )
        self.assertEqual(
            "TEAM_ROLE_DENIED", comments_hidden.exception.code
        )

        with actor("reviewer"):
            private_draft = service.get_revision(
                "session", team["id"], first["id"], 2
            )
        self.assertIn("PrivateDraftValue", private_draft.sql)

        with actor("maintainer"):
            service.archive_artifact(
                "session", team["id"], second["id"], 1, True
            )
        with actor("viewer"):
            after_archive = service.list_artifacts(
                "session", team["id"]
            )
        self.assertNotIn(second["id"], {item.id for item in after_archive})

    def test_team_soft_delete_restore_and_bounded_retention_cleanup(
        self,
    ) -> None:
        team = team_library_store.create_team(
            "owner",
            "Alice",
            {
                "name": "Retained team",
                "description": "",
                "independent_approval": True,
                "required_reviewer_count": 1,
            },
        )
        draft = team_library_store.create_artifact(
            team["id"],
            "owner",
            {"name": "Draft", "description": "", "tags": []},
            {
                "sql": "SELECT 1",
                "consistency_mode": "exact",
                "parameter_definitions": [],
            },
            "1" * 64,
        )
        published = team_library_store.create_artifact(
            team["id"],
            "owner",
            {"name": "Published", "description": "", "tags": []},
            {
                "sql": "SELECT 2",
                "consistency_mode": "exact",
                "parameter_definitions": [],
            },
            "2" * 64,
        )
        team_library_store.set_artifact_state(
            published["id"],
            team["id"],
            1,
            "published",
            published_revision=1,
        )
        team_library_store.set_artifact_deleted(
            draft["id"], team["id"], 1, True
        )
        team_library_store.set_artifact_deleted(
            published["id"], team["id"], 1, True
        )
        team_library_store.record_audit(
            team["id"], "owner", "retention.test", "team", team["id"]
        )

        deleted_team = team_library_store.create_team(
            "other-owner",
            "Other",
            {
                "name": "Deleted team",
                "description": "",
                "independent_approval": True,
                "required_reviewer_count": 1,
            },
        )
        team_library_store.set_team_deleted(
            deleted_team["id"], "other-owner", 1, True
        )

        old_two_days = (
            datetime.now(timezone.utc) - timedelta(days=2)
        ).isoformat()
        old_thirty_one_days = (
            datetime.now(timezone.utc) - timedelta(days=31)
        ).isoformat()
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute(
                """
                UPDATE roadmap_team_artifacts SET deleted_at = ?
                WHERE id IN (?, ?)
                """,
                (old_two_days, draft["id"], published["id"]),
            )
            connection.execute(
                "UPDATE roadmap_teams SET deleted_at = ? WHERE id = ?",
                (old_two_days, deleted_team["id"]),
            )
            connection.execute(
                """
                UPDATE roadmap_team_audit SET created_at = ?
                WHERE team_id = ? AND action = 'retention.test'
                """,
                (old_thirty_one_days, team["id"]),
            )
            connection.commit()

        result = team_library_store.cleanup(limit=10)
        self.assertEqual(1, result["artifacts"])
        self.assertEqual(1, result["audit_events"])
        self.assertEqual(1, result["teams"])
        self.assertIsNone(
            team_library_store.get_artifact(draft["id"], team["id"])
        )
        self.assertIsNotNone(
            team_library_store.get_artifact(published["id"], team["id"])
        )
        self.assertIsNone(
            team_library_store.get_team(
                deleted_team["id"], "other-owner"
            )
        )

        def owner_actor():
            return mock.patch.object(
                service,
                "_actor",
                return_value={
                    "key": "owner",
                    "display_name": "Alice",
                    "database_user": "Alice",
                    "server": "sql",
                },
            )

        with owner_actor():
            deleted = service.set_team_deleted(
                "session",
                team["id"],
                service.TeamLifecycleRequest(
                    expected_membership_version=1
                ),
                True,
            )
            self.assertIsNotNone(deleted.deleted_at)
            self.assertEqual([], service.list_teams("session"))
            self.assertEqual(
                [team["id"]],
                [
                    item.id
                    for item in service.list_teams(
                        "session", include_deleted=True
                    )
                ],
            )
            with self.assertRaises(
                service.TeamLibraryError
            ) as hidden:
                service.list_members("session", team["id"])
            restored = service.set_team_deleted(
                "session",
                team["id"],
                service.TeamLifecycleRequest(
                    expected_membership_version=1
                ),
                False,
            )
            members = service.list_members("session", team["id"])
        self.assertEqual("TEAM_NOT_FOUND", hidden.exception.code)
        self.assertIsNone(restored.deleted_at)
        self.assertEqual(["owner"], [item.actor_key for item in members])

    def test_folders_comments_and_invites_are_encrypted_and_bounded(
        self,
    ) -> None:
        team = team_library_store.create_team(
            "owner",
            "Alice",
            {
                "name": "Team",
                "description": "",
                "independent_approval": True,
                "required_reviewer_count": 1,
            },
        )
        parent = team_library_store.create_folder(
            team["id"], "Private reports", None
        )
        child = team_library_store.create_folder(
            team["id"], "Quarterly", parent["id"]
        )
        artifact = team_library_store.create_artifact(
            team["id"],
            "owner",
            {"name": "Query", "description": "", "tags": []},
            {
                "sql": "SELECT 1",
                "consistency_mode": "exact",
                "parameter_definitions": [],
            },
            "b" * 64,
            folder_id=child["id"],
        )
        comment = team_library_store.create_comment(
            team["id"],
            artifact["id"],
            "owner",
            {
                "revision": 1,
                "body": "Do not expose this note",
                "parent_id": None,
                "target_kind": "artifact",
                "target_id": None,
                "start_offset": None,
                "end_offset": None,
            },
        )
        token = "x" * 43
        invite = team_library_store.create_invite(
            team["id"],
            team_library_store.invite_token_hash(token),
            "viewer",
            "Invited Person",
            "owner",
            (
                datetime.now(timezone.utc) + timedelta(hours=1)
            ).isoformat(),
        )
        accepted = team_library_store.accept_invite(
            team_library_store.invite_token_hash(token),
            "new-member",
            "New Member",
        )
        self.assertEqual(invite["id"], accepted["id"])
        with self.assertRaises(team_library_store.TeamLibraryConflict):
            team_library_store.accept_invite(
                team_library_store.invite_token_hash(token),
                "another-member",
                "Another",
            )
        with self.assertRaises(team_library_store.TeamLibraryConflict):
            team_library_store.update_folder(
                team["id"],
                parent["id"],
                "Private reports",
                child["id"],
            )
        self.assertEqual(comment["body"], "Do not expose this note")
        with closing(sqlite3.connect(self.path)) as connection:
            stored = "\n".join(
                str(value)
                for table, column in (
                    ("roadmap_team_folders", "metadata_encrypted"),
                    ("roadmap_team_comments", "payload_encrypted"),
                    ("roadmap_team_invites", "display_encrypted"),
                )
                for row in connection.execute(
                    f"SELECT {column} FROM {table}"
                )
                for value in row
            )
            token_rows = connection.execute(
                "SELECT token_hash FROM roadmap_team_invites"
            ).fetchall()
        self.assertNotIn("Private reports", stored)
        self.assertNotIn("Do not expose this note", stored)
        self.assertNotIn("Invited Person", stored)
        self.assertNotIn(token, "\n".join(row[0] for row in token_rows))

    def test_bundle_is_deterministic_value_free_and_rejects_traversal(
        self,
    ) -> None:
        artifact = {
            "id": "artifact-1",
            "name": "Safe query",
            "description": "Description",
            "tags": ["safe"],
        }
        revision = {
            "revision": 2,
            "sql": "SELECT @CustomerId",
            "consistency_mode": "exact",
            "parameter_definitions": [{
                "id": "customer-id",
                "name": "@CustomerId",
                "type": {
                    "sql_name": "int",
                    "length": None,
                    "precision": None,
                    "scale": None,
                },
                "nullable": False,
                "required": True,
                "sensitive": False,
                "description": "",
                "is_list": False,
                "definition_revision": 1,
            }],
            "source_hash": (
                __import__("hashlib")
                .sha256(b"SELECT @CustomerId")
                .hexdigest()
            ),
        }
        first = bundles.export_bundle(artifact, revision)
        second = bundles.export_bundle(artifact, revision)
        self.assertEqual(first, second)
        self.assertNotIn(b"parameter_values", first)
        parsed = bundles.import_bundle(first)
        self.assertEqual("SELECT @CustomerId", parsed["sql"])

        malicious = BytesIO()
        with zipfile.ZipFile(malicious, "w") as archive:
            for name in (
                "../query.sql",
                "visual-query.json",
                "parameters.json",
                "manifest.json",
                "README.txt",
            ):
                archive.writestr(name, b"{}")
        with self.assertRaises(bundles.BundleError):
            bundles.import_bundle(malicious.getvalue())

    def test_fork_revalidates_recipient_database_permissions(self) -> None:
        team = team_library_store.create_team(
            "owner",
            "Alice",
            {
                "name": "Team",
                "description": "",
                "independent_approval": True,
                "required_reviewer_count": 1,
            },
        )
        team_library_store.upsert_member(
            team["id"], "viewer", "Viewer", "viewer"
        )
        artifact = team_library_store.create_artifact(
            team["id"],
            "owner",
            {"name": "Published", "description": "", "tags": []},
            {
                "sql": "SELECT SecretValue FROM dbo.Restricted",
                "consistency_mode": "exact",
                "parameter_definitions": [],
            },
            "f" * 64,
        )
        team_library_store.set_artifact_state(
            artifact["id"],
            team["id"],
            1,
            "published",
            published_revision=1,
        )
        actor = {
            "key": "viewer",
            "display_name": "Viewer",
            "database_user": "viewer",
            "server": "sql",
        }
        workspace = mock.Mock()
        with (
            mock.patch.object(service, "_actor", return_value=actor),
            mock.patch.object(
                service.query_document_service,
                "validate",
                return_value=mock.Mock(
                    status="blocked", server_validated=False
                ),
            ),
            mock.patch.object(
                service.workspace_service,
                "create_workspace",
                workspace,
            ),
            self.assertRaises(service.TeamLibraryError) as denied,
        ):
            service.fork_personal(
                "recipient-session", team["id"], artifact["id"]
            )
        self.assertEqual(
            "TEAM_ARTIFACT_RECIPIENT_VALIDATION_FAILED",
            denied.exception.code,
        )
        workspace.assert_not_called()

        with (
            mock.patch.object(service, "_actor", return_value=actor),
            mock.patch.object(
                service.query_document_service,
                "validate",
                return_value=mock.Mock(
                    status="verified", server_validated=True
                ),
            ) as validate,
            mock.patch.object(
                service.scope_binding_service,
                "resolve_scope",
                return_value=({"context_generation": 4}, {}),
            ),
            mock.patch.object(
                service.workspace_service,
                "create_workspace",
                return_value={"id": "workspace-copy", "revision": 1},
            ) as create,
        ):
            result = service.fork_personal(
                "recipient-session", team["id"], artifact["id"]
            )
        self.assertEqual("workspace-copy", result.workspace_id)
        self.assertTrue(result.requires_apply_and_validation)
        self.assertEqual(
            "recipient-session",
            validate.call_args.args[0].session_id,
        )
        create.assert_called_once()
