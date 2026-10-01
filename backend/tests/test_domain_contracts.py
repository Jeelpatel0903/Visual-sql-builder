from __future__ import annotations

import subprocess
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from models.domain import (
    ArtifactIdentity,
    Diagnostic,
    EvidenceRef,
    require_job_transition,
)


class CanonicalDomainContractTests(unittest.TestCase):
    def test_artifact_revision_and_utc_are_strict(self) -> None:
        now = datetime.now(timezone.utc)
        value = ArtifactIdentity(
            id=str(uuid.uuid4()),
            kind="workspace",
            owner_scope="principal",
            owner_id="opaque-principal",
            revision=1,
            created_at=now,
            updated_at=now,
        )
        self.assertEqual(1, value.revision)
        with self.assertRaises(ValidationError):
            ArtifactIdentity(
                id=str(uuid.uuid4()),
                kind="workspace",
                owner_scope="principal",
                owner_id="owner",
                revision=0,
                created_at=now,
                updated_at=now,
            )

    def test_evidence_rejects_unknown_status_and_extra_fields(self) -> None:
        with self.assertRaises(ValidationError):
            EvidenceRef.model_validate(
                {
                    "id": str(uuid.uuid4()),
                    "status": "verified_by_client",
                    "source": "scriptdom",
                    "scope": {
                        "installation_id": "i",
                        "principal_key": "p",
                        "server_key": "s",
                        "database_key": "d",
                    },
                    "captured_at": datetime.now(timezone.utc),
                    "coverage": {},
                    "limitations": [],
                    "client_upgrade": True,
                }
            )

    def test_terminal_jobs_cannot_restart(self) -> None:
        require_job_transition("queued", "running")
        require_job_transition("running", "partial")
        with self.assertRaises(ValueError):
            require_job_transition("succeeded", "running")

    def test_diagnostics_are_stable_and_bounded(self) -> None:
        value = Diagnostic(
            code="SOURCE_CHANGED",
            severity="error",
            blocking=True,
            message="The source changed.",
        )
        self.assertTrue(value.blocking)
        with self.assertRaises(ValidationError):
            Diagnostic(
                code="driver says password=secret",
                severity="error",
                blocking=True,
                message="unsafe",
            )

    def test_reviewed_openapi_manifest_has_no_drift(self) -> None:
        root = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [
                sys.executable,
                str(root / "backend" / "scripts" / "check_api_contract.py"),
            ],
            cwd=root / "backend",
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stderr or result.stdout)
