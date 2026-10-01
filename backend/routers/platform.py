"""Canonical contract and release-set compatibility handshake."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Header
from config import get_settings
from contracts import (
    API_CONTRACT_VERSION,
    PARSER_CONTRACT_VERSION,
    PAYLOAD_ENVELOPE_VERSION,
)
from database.sqlite_connection import transaction
from models.domain import (
    ApiErrorPayload,
    ArtifactIdentity,
    BackgroundJob,
    Diagnostic,
    EvidenceRef,
    PageEnvelope,
    QuerySourceIdentity,
    StrictDomainModel,
)
from models.scope import ScopeBinding
from services import scope_binding_service

router = APIRouter(prefix="/api/platform", tags=["platform-contract"])


class CanonicalContractBundle(StrictDomainModel):
    binding: ScopeBinding
    artifact: ArtifactIdentity
    query_source: QuerySourceIdentity
    evidence: EvidenceRef
    diagnostic: Diagnostic
    job: BackgroundJob
    page: PageEnvelope[ArtifactIdentity]
    error: ApiErrorPayload


@router.get("/handshake")
def handshake(
    x_database_session: str | None = Header(
        default=None, alias="X-Database-Session"
    ),
) -> dict:
    binding = None
    if x_database_session:
        _info, resolved = scope_binding_service.resolve_scope(x_database_session)
        binding = {
            "installation_id": resolved["installation_id"],
            "server_key": resolved["server_key"],
            "database_key": resolved["database_key"],
            "environment": resolved["environment"],
        }
    with transaction() as connection:
        migrations = [
            {
                "name": str(row["name"]),
                "checksum": str(row["checksum"]),
                "app_version": str(row["app_version"]),
            }
            for row in connection.execute(
                """
                SELECT name, checksum, app_version
                FROM roadmap_schema_migrations ORDER BY name
                """
            ).fetchall()
        ]
    return {
        "compatible": True,
        "api_contract_version": API_CONTRACT_VERSION,
        "parser_contract_version": PARSER_CONTRACT_VERSION,
        "payload_envelope_version": PAYLOAD_ENVELOPE_VERSION,
        "app_version": get_settings().app_version,
        "surface": "desktop" if get_settings().desktop_token else "web",
        "binding": binding,
        "migrations": migrations,
        "compatibility_rule": (
            "Frontend, backend, parser, and desktop host are tested and shipped "
            "as one release set."
        ),
    }


@router.get("/contracts/example", response_model=CanonicalContractBundle)
def contract_example(
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> CanonicalContractBundle:
    _info, resolved = scope_binding_service.resolve_scope(x_database_session)
    binding = ScopeBinding.model_validate(resolved)
    now = datetime.now(timezone.utc)
    artifact = ArtifactIdentity(
        id=str(uuid.uuid4()),
        kind="workspace",
        owner_scope="principal",
        owner_id=binding.principal_key,
        revision=1,
        created_at=now,
        updated_at=now,
    )
    source_hash = hashlib.sha256(b"SELECT 1").hexdigest()
    evidence = EvidenceRef.model_validate(
        {
            "id": str(uuid.uuid4()),
            "status": "unresolved",
            "source": "scriptdom",
            "scope": {
                "installation_id": binding.installation_id,
                "principal_key": binding.principal_key,
                "server_key": binding.server_key,
                "database_key": binding.database_key,
            },
            "source_hash": source_hash,
            "captured_at": now,
            "expires_at": now + timedelta(minutes=5),
            "coverage": {"complete": False},
            "limitations": ["Contract example only; no database claim was made."],
        }
    )
    job = BackgroundJob(
        id=str(uuid.uuid4()),
        kind="accuracy_analysis",
        owner_principal_key=binding.principal_key,
        binding=binding,
        status="queued",
        phase="contract_example",
        progress=0,
        source_hash=source_hash,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(minutes=5),
        correlation_id=str(uuid.uuid4()),
    )
    diagnostic = Diagnostic(
        code="CONTRACT_EXAMPLE",
        severity="info",
        blocking=False,
        message="Canonical contract example.",
        remediation="No action is required.",
        evidence_ids=[evidence.id],
    )
    return CanonicalContractBundle(
        binding=binding,
        artifact=artifact,
        query_source=QuerySourceIdentity(
            raw_source_hash=source_hash,
            normalized_shape_hash=hashlib.sha256(b"select:?").hexdigest(),
            parser_version=PARSER_CONTRACT_VERSION,
            statement_count=1,
            consistency_mode="exact",
        ),
        evidence=evidence,
        diagnostic=diagnostic,
        job=job,
        page=PageEnvelope[ArtifactIdentity](
            items=[artifact], partial=False, warnings=[]
        ),
        error=ApiErrorPayload(
            code="CONTRACT_EXAMPLE",
            message="Canonical error example.",
            correlation_id=str(uuid.uuid4()),
            retryable=False,
        ),
    )
