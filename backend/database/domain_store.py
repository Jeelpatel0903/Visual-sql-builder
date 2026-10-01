"""Canonical background-job and evidence persistence primitives."""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from config import get_settings
from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import transaction
from models.domain import BackgroundJob, EvidenceRef, require_job_transition
from models.scope import ScopeBinding


class DomainStoreError(RuntimeError):
    pass


class DomainScopeError(DomainStoreError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    ).encode("utf-8")


def _digest(value: Any, purpose: str) -> str:
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        purpose.encode("utf-8") + b"\0" + _canonical(value),
        hashlib.sha256,
    ).hexdigest()


def create_job(
    *,
    kind: str,
    binding: ScopeBinding,
    phase: str,
    correlation_id: str,
    artifact_id: str | None = None,
    artifact_revision: int | None = None,
    source_hash: str | None = None,
    expires_in_days: int = 30,
) -> BackgroundJob:
    now = _now()
    job = BackgroundJob(
        id=str(uuid.uuid4()),
        kind=kind,
        owner_principal_key=binding.principal_key,
        binding=binding,
        status="queued",
        phase=phase,
        progress=0,
        artifact_id=artifact_id,
        artifact_revision=artifact_revision,
        source_hash=source_hash,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(days=min(max(expires_in_days, 1), 90)),
        correlation_id=correlation_id[:128],
    )
    with transaction() as connection:
        connection.execute(
            """
            INSERT INTO roadmap_jobs
                (id, kind, owner_principal_key, installation_id, server_key,
                 database_key, status, phase, progress, message, artifact_id,
                 artifact_revision, source_hash, created_at, started_at,
                 updated_at, finished_at, expires_at, correlation_id,
                 error_code, retryable)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, NULL, ?, NULL,
                    ?, ?, NULL, 0)
            """,
            (
                job.id,
                job.kind,
                job.owner_principal_key,
                binding.installation_id,
                binding.server_key,
                binding.database_key,
                job.status,
                job.phase,
                job.progress,
                job.artifact_id,
                job.artifact_revision,
                job.source_hash,
                job.created_at.isoformat(),
                job.updated_at.isoformat(),
                job.expires_at.isoformat(),
                job.correlation_id,
            ),
        )
    return job


def transition_job(
    job_id: str,
    principal_key: str,
    target: str,
    *,
    phase: str,
    progress: float | None,
    message: str = "",
    error_code: str | None = None,
    retryable: bool = False,
) -> None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT status FROM roadmap_jobs
            WHERE id = ? AND owner_principal_key = ?
            """,
            (job_id, principal_key),
        ).fetchone()
        if row is None:
            raise DomainScopeError("Background job not found in this principal scope.")
        require_job_transition(str(row["status"]), target)  # type: ignore[arg-type]
        now = _now().isoformat()
        terminal = target in {
            "cancelled",
            "succeeded",
            "partial",
            "failed",
            "expired",
        }
        connection.execute(
            """
            UPDATE roadmap_jobs
            SET status = ?, phase = ?, progress = ?, message = ?,
                started_at = CASE
                    WHEN ? = 'running' AND started_at IS NULL THEN ?
                    ELSE started_at END,
                updated_at = ?, finished_at = CASE WHEN ? THEN ? ELSE NULL END,
                error_code = ?, retryable = ?
            WHERE id = ? AND owner_principal_key = ?
            """,
            (
                target,
                phase[:80],
                progress,
                message[:1000],
                target,
                now,
                now,
                int(terminal),
                now,
                error_code,
                int(retryable),
                job_id,
                principal_key,
            ),
        )


def issue_evidence(
    *,
    principal_key: str,
    binding: ScopeBinding,
    feature_kind: str,
    status: str,
    source: str,
    source_hash: str | None,
    snapshot_id: str | None,
    coverage: dict[str, Any],
    limitations: list[str],
    detail: dict[str, Any] | None = None,
    ttl_days: int = 30,
) -> EvidenceRef:
    evidence_id = str(uuid.uuid4())
    captured = _now()
    expires = captured + timedelta(days=min(max(ttl_days, 1), 90))
    evidence = EvidenceRef.model_validate(
        {
            "id": evidence_id,
            "status": status,
            "source": source,
            "scope": {
                "installation_id": binding.installation_id,
                "server_key": binding.server_key,
                "database_key": binding.database_key,
                "principal_key": binding.principal_key,
            },
            "source_hash": source_hash,
            "snapshot_id": snapshot_id,
            "captured_at": captured,
            "expires_at": expires,
            "coverage": coverage,
            "limitations": limitations,
        }
    )
    encrypted = None
    detail_hash = None
    if detail is not None:
        context = {
            "evidence_id": evidence_id,
            "principal_key": principal_key,
            "server_key": binding.server_key,
            "database_key": binding.database_key,
        }
        payload_hash = _digest(detail, "roadmap-evidence-detail-v1")
        encrypted = encrypt_secret(
            _canonical(
                {
                    "cipher_version": 1,
                    "key_id": "installation-fernet-v1",
                    "context": context,
                    "payload": detail,
                }
            ).decode("utf-8")
        )
        detail_hash = payload_hash
    with transaction() as connection:
        connection.execute(
            """
            INSERT INTO roadmap_evidence_runs
                (id, principal_key, installation_id, server_key, database_key,
                 feature_kind, source_hash, snapshot_id, evidence_status,
                 coverage_json, diagnostic_counts_json, detail_encrypted,
                 detail_hash, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?, ?, ?, ?)
            """,
            (
                evidence_id,
                principal_key,
                binding.installation_id,
                binding.server_key,
                binding.database_key,
                feature_kind[:80],
                source_hash,
                snapshot_id,
                status,
                json.dumps(coverage, separators=(",", ":")),
                encrypted,
                detail_hash,
                captured.isoformat(),
                expires.isoformat(),
            ),
        )
    return evidence


def recover_jobs() -> int:
    now = _now().isoformat()
    with transaction() as connection:
        cursor = connection.execute(
            """
            UPDATE roadmap_jobs
            SET status = 'failed', phase = 'restart_reconciliation',
                progress = 100,
                message = 'The application restarted before this job completed.',
                error_code = 'JOB_INTERRUPTED', retryable = 1,
                updated_at = ?, finished_at = ?
            WHERE status IN ('running','cancelling')
            """,
            (now, now),
        )
        return cursor.rowcount


def cleanup(limit: int = 500) -> dict[str, int]:
    now = _now().isoformat()
    with transaction() as connection:
        evidence_ids = [
            str(row[0])
            for row in connection.execute(
                """
                SELECT id FROM roadmap_evidence_runs
                WHERE expires_at < ? ORDER BY expires_at LIMIT ?
                """,
                (now, min(max(limit, 1), 1000)),
            ).fetchall()
        ]
        if evidence_ids:
            connection.executemany(
                "DELETE FROM roadmap_evidence_runs WHERE id = ?",
                [(value,) for value in evidence_ids],
            )
        job_ids = [
            str(row[0])
            for row in connection.execute(
                """
                SELECT id FROM roadmap_jobs
                WHERE expires_at < ? AND status IN (
                    'cancelled','succeeded','partial','failed','expired'
                )
                ORDER BY expires_at LIMIT ?
                """,
                (now, min(max(limit, 1), 1000)),
            ).fetchall()
        ]
        if job_ids:
            connection.executemany(
                "DELETE FROM roadmap_jobs WHERE id = ?",
                [(value,) for value in job_ids],
            )
    return {"evidence_deleted": len(evidence_ids), "jobs_deleted": len(job_ids)}
