"""Query Performance Lab capability and static-preflight orchestration."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pyodbc

from config import get_settings
from database import query_performance_store
from models.query_performance import (
    PerformanceCapabilityReport,
    PerformanceActualPlanConfirmationRequest,
    PerformanceActualPlanConfirmationResponse,
    PerformanceActualPlanPreflightRequest,
    PerformanceActualPlanPreflightResponse,
    PerformanceActualPlanRequest,
    PerformanceActualPlanResponse,
    PerformanceComparisonRequest,
    PerformanceComparisonResponse,
    PerformanceDeleteResponse,
    PerformanceEstimatedPlanRequest,
    PerformanceEstimatedPlanResponse,
    PerformanceEvidenceRef,
    PerformanceHistoryDetail,
    PerformanceHistoryPage,
    PerformanceQueryStoreMatchRequest,
    PerformanceQueryStoreMatchResponse,
    PerformancePreflightRequest,
    PerformancePreflightResponse,
)
from models.schemas import ConnectionParams, QueryDocumentParseRequest
from services import (
    connection_service,
    feature_access_service,
    query_document_service,
    schema_service,
    scope_binding_service,
)
from services.connection_service import sessions
from services.query_performance import (
    actual,
    capabilities,
    comparison,
    plan_projection,
    query_store,
    sqlserver_provider,
    static_analysis,
)

_actual_lock = threading.RLock()
_actual_preflights: dict[str, dict[str, Any]] = {}


class QueryPerformanceError(RuntimeError):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        remediation: str = "",
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable
        self.remediation = remediation


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _evidence_id() -> str:
    return f"performance-evidence-{uuid.uuid4()}"


def _session_hash(session_id: str) -> str:
    return hashlib.sha256(
        b"query-performance-actual-session-v1\0"
        + session_id.encode("utf-8")
    ).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(
        b"query-performance-actual-token-v1\0"
        + token.encode("utf-8")
    ).hexdigest()


def _cleanup_actual_preflights() -> None:
    now = _now()
    for preflight_id in [
        key
        for key, value in _actual_preflights.items()
        if value["expires_at"] < now
    ]:
        _actual_preflights.pop(preflight_id, None)


def _require(session_id: str) -> None:
    try:
        feature_access_service.require_feature(session_id, "query_builder")
        feature_access_service.require_feature(
            session_id, "query_performance_lab"
        )
    except PermissionError as exc:
        raise QueryPerformanceError(
            403,
            "QUERY_PERFORMANCE_LAB_DISABLED",
            "Query Performance Lab is disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise QueryPerformanceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc


def _scope(session_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        return scope_binding_service.resolve_scope(session_id)
    except KeyError as exc:
        raise QueryPerformanceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except query_performance_store.PerformanceHistoryCursorError as exc:
        raise QueryPerformanceError(
            409,
            "QUERY_PERFORMANCE_BINDING_UNAVAILABLE",
            "The current database binding is unavailable.",
            retryable=True,
        ) from exc
    except query_performance_store.PerformanceHistoryCorruptionError as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_HISTORY_UNAVAILABLE",
            "Stored Query Performance history is invalid.",
            retryable=False,
        ) from exc


def _context_matches(
    info: dict[str, Any],
    binding: dict[str, Any],
    *,
    generation: int,
) -> bool:
    return (
        str(info.get("database", "")).casefold()
        == str(binding["database_name"]).casefold()
        and int(info.get("context_generation", 1)) == generation
    )


def _database_capabilities(
    session_id: str,
    *,
    info: dict[str, Any],
    binding: dict[str, Any],
    parser_available: bool,
    parser_version: str | None,
    parser_reason: str,
) -> PerformanceCapabilityReport:
    generation = int(info.get("context_generation", 1))
    try:
        with sessions.connection_scope(session_id) as connection:
            locked_info = sessions.get(session_id)
            if not _context_matches(
                locked_info, binding, generation=generation
            ):
                raise QueryPerformanceError(
                    409,
                    "QUERY_PERFORMANCE_CONTEXT_CHANGED",
                    "The database context changed during capability discovery.",
                    retryable=True,
                )
            binding["catalog_stamp"] = schema_service.catalogue_stamp(connection)
            report = capabilities.read(
                connection,
                scope=dict(binding),
                context_generation=generation,
                parser_available=parser_available,
                parser_version=parser_version,
                parser_reason=parser_reason,
            )
    except KeyError as exc:
        raise QueryPerformanceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except pyodbc.Error as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_CAPABILITY_UNAVAILABLE",
            "SQL Server capability discovery is temporarily unavailable.",
            retryable=True,
        ) from exc
    return PerformanceCapabilityReport.model_validate(report)


def get_capabilities(session_id: str) -> PerformanceCapabilityReport:
    _require(session_id)
    info, binding = _scope(session_id)
    parser_available, parser_version, parser_reason = (
        capabilities.parser_health()
    )
    return _database_capabilities(
        session_id,
        info=info,
        binding=binding,
        parser_available=parser_available,
        parser_version=parser_version,
        parser_reason=parser_reason,
    )


def preflight(
    session_id: str,
    request: PerformancePreflightRequest,
) -> PerformancePreflightResponse:
    _require(session_id)
    actual_hash = hashlib.sha256(request.sql.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(actual_hash, request.source_hash):
        raise QueryPerformanceError(
            409,
            "STALE_PERFORMANCE_SOURCE",
            "The SQL changed after this performance preflight was prepared.",
        )

    initial_info, initial_binding = _scope(session_id)
    initial_generation = int(initial_info.get("context_generation", 1))
    try:
        validation = query_document_service.validate(
            QueryDocumentParseRequest(
                session_id=session_id,
                sql=request.sql,
                consistency_mode=request.consistency_mode,
            ),
            discover_performance=True,
        )
    except query_document_service.QueryParserUnavailableError as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_PARSER_UNAVAILABLE",
            "The T-SQL parser is unavailable, so static performance evidence cannot be produced.",
            retryable=True,
        ) from exc
    except KeyError as exc:
        raise QueryPerformanceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except pyodbc.Error as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_DATABASE_UNAVAILABLE",
            "SQL Server validation is temporarily unavailable.",
            retryable=True,
        ) from exc
    if (
        validation.status != "verified"
        or validation.document is None
        or not validation.server_validated
    ):
        raise QueryPerformanceError(
            422,
            "QUERY_PERFORMANCE_VALIDATION_REQUIRED",
            "Current successful database validation is required before performance preflight.",
        )
    if not hmac.compare_digest(validation.source_hash, actual_hash):
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_PARSER_MISMATCH",
            "The parser returned a different source identity.",
            retryable=True,
        )

    info, binding = _scope(session_id)
    generation = int(info.get("context_generation", 1))
    if (
        initial_generation != generation
        or any(
            initial_binding[key] != binding[key]
            for key in ("principal_key", "server_key", "database_key")
        )
    ):
        raise QueryPerformanceError(
            409,
            "QUERY_PERFORMANCE_CONTEXT_CHANGED",
            "The database context changed during performance preflight.",
            retryable=True,
        )

    capability_report = _database_capabilities(
        session_id,
        info=info,
        binding=binding,
        parser_available=True,
        parser_version=validation.analyzer_version,
        parser_reason="",
    )
    scope = capability_report.scope.model_dump(mode="json")
    captured_at = _now()
    parser_evidence_id = _evidence_id()
    validation_evidence_id = _evidence_id()
    capability_evidence_id = _evidence_id()
    evidence = [
        PerformanceEvidenceRef.model_validate({
            "id": parser_evidence_id,
            "status": "statically_proven",
            "source": "scriptdom",
            "scope": scope,
            "source_hash": actual_hash,
            "captured_at": captured_at,
            "limitations": [
                "Static structure does not expose optimizer choices or runtime work."
            ],
        }),
        PerformanceEvidenceRef.model_validate({
            "id": validation_evidence_id,
            "status": "database_verified",
            "source": "result_description",
            "scope": scope,
            "source_hash": actual_hash,
            "captured_at": captured_at,
            "limitations": [
                "Database result description proves validity and shape, not performance."
            ],
        }),
        PerformanceEvidenceRef.model_validate({
            "id": capability_evidence_id,
            "status": "catalog_verified",
            "source": "capability_snapshot",
            "scope": scope,
            "source_hash": actual_hash,
            "captured_at": captured_at,
            "limitations": [
                "Permissions and database capability state can change after this snapshot."
            ],
        }),
    ]
    analysis = static_analysis.analyze(
        document=validation.document,
        binding=scope,
        parser_evidence_id=parser_evidence_id,
    )
    signal_truncated = any(
        item.code == "QUERY_PERFORMANCE_SIGNAL_LIMIT_EXCEEDED"
        for item in validation.diagnostics
    )
    status = "partial" if signal_truncated else analysis["status"]
    limitations = [
        "Static-only release: no SHOWPLAN state was enabled and the query was not executed.",
        "No result rows, plan XML, parameter values, or Query Store text are returned or retained.",
        "Static findings do not predict elapsed time or prove root cause.",
        "Ordinary Query Builder Run behavior is unchanged.",
    ]
    if signal_truncated:
        limitations.append(
            "The parser signal ceiling was reached; static coverage is partial."
        )
    return PerformancePreflightResponse.model_validate({
        "preflight_id": f"performance-preflight-{uuid.uuid4()}",
        "status": status,
        "source_hash": actual_hash,
        "consistency_mode": request.consistency_mode,
        "workspace_id": request.workspace_id,
        "query_revision": request.query_revision,
        "binding": scope,
        "context_generation": generation,
        "analyzer_version": validation.analyzer_version,
        "capabilities": capability_report,
        "evidence": evidence,
        "checks": analysis["checks"],
        "findings": analysis["findings"],
        "coverage": analysis["coverage"],
        "limitations": limitations,
        "created_at": captured_at,
        "expires_at": captured_at + timedelta(minutes=5),
    })


def _require_estimated_capability(
    report: PerformanceCapabilityReport,
) -> None:
    capability = report.capabilities.estimated_plan
    if capability.available and capability.implemented:
        return
    if capability.status == "disabled_by_policy":
        raise QueryPerformanceError(
            403,
            "QUERY_PERFORMANCE_ESTIMATED_PLAN_POLICY_DENIED",
            "Estimated-plan capture is limited to internal environments in this rollout.",
            remediation=(
                "Use a connection profile classified as development, test, "
                "or staging."
            ),
        )
    if capability.permission_granted is False:
        raise QueryPerformanceError(
            403,
            "QUERY_PERFORMANCE_SHOWPLAN_DENIED",
            "SHOWPLAN permission is required for estimated-plan capture.",
            remediation=(
                "Ask the database owner to grant SHOWPLAN for this database."
            ),
        )
    raise QueryPerformanceError(
        503,
        "QUERY_PERFORMANCE_ESTIMATED_PLAN_UNAVAILABLE",
        "Estimated-plan capture is temporarily unavailable.",
        retryable=True,
        remediation="Refresh capabilities and retry.",
    )


def _require_actual_capability(
    report: PerformanceCapabilityReport,
) -> None:
    capability = report.capabilities.actual_plan
    if capability.available and capability.implemented:
        return
    if capability.status == "disabled_by_policy":
        raise QueryPerformanceError(
            403,
            "QUERY_PERFORMANCE_ACTUAL_PLAN_POLICY_DENIED",
            capability.reason
            or "Actual-plan capture is disabled by operator policy.",
            remediation=(
                "Enable the operator policy only for an approved, explicitly "
                "classified environment."
            ),
        )
    if capability.permission_granted is False:
        raise QueryPerformanceError(
            403,
            "QUERY_PERFORMANCE_SHOWPLAN_DENIED",
            "SHOWPLAN permission is required for actual-plan capture.",
            remediation=(
                "Ask the database owner to grant SHOWPLAN for this database."
            ),
        )
    raise QueryPerformanceError(
        503,
        "QUERY_PERFORMANCE_ACTUAL_PLAN_UNAVAILABLE",
        "Actual-plan capture is temporarily unavailable.",
        retryable=True,
        remediation="Refresh capabilities and retry.",
    )


def _require_query_store_capability(
    report: PerformanceCapabilityReport,
) -> None:
    capability = report.capabilities.query_store
    if capability.available and capability.implemented:
        return
    if capability.permission_granted is False:
        raise QueryPerformanceError(
            403,
            "QUERY_PERFORMANCE_QUERY_STORE_DENIED",
            "Performance-state permission is required for Query Store history.",
        )
    raise QueryPerformanceError(
        409,
        "QUERY_PERFORMANCE_QUERY_STORE_UNAVAILABLE",
        capability.reason or "Query Store is not enabled for readable history.",
    )


def query_store_matches(
    session_id: str,
    request: PerformanceQueryStoreMatchRequest,
) -> PerformanceQueryStoreMatchResponse:
    """Return exact-text aggregate candidates without returning stored text."""
    checked = preflight(
        session_id,
        PerformancePreflightRequest.model_validate(
            request.model_dump(
                mode="python", exclude={"max_candidates"}
            )
        ),
    )
    _require_query_store_capability(checked.capabilities)
    expected_binding = checked.binding.model_dump(mode="json")
    expected_generation = checked.context_generation
    try:
        with sessions.connection_scope(session_id) as connection:
            info, binding = _scope(session_id)
            if not _same_capture_context(
                info=info,
                binding=binding,
                expected_binding=expected_binding,
                expected_generation=expected_generation,
            ):
                raise QueryPerformanceError(
                    409,
                    "QUERY_PERFORMANCE_CONTEXT_CHANGED",
                    "The database context changed before Query Store matching.",
                    retryable=True,
                )
            current_report = PerformanceCapabilityReport.model_validate(
                capabilities.read(
                    connection,
                    scope=expected_binding,
                    context_generation=expected_generation,
                    parser_available=True,
                    parser_version=checked.analyzer_version,
                    parser_reason="",
                )
            )
            _require_query_store_capability(current_report)
            candidates, truncated, limitations = (
                query_store.find_candidates(
                    connection,
                    sql=request.sql,
                    history_days=(
                        current_report.limits.query_store_history_days
                    ),
                    max_intervals=(
                        current_report.limits.max_query_store_intervals
                    ),
                    max_candidates=request.max_candidates,
                )
            )
    except query_store.QueryStoreLookupError as exc:
        raise QueryPerformanceError(
            503 if exc.retryable else 409,
            exc.code,
            exc.message,
            retryable=exc.retryable,
        ) from exc
    except KeyError as exc:
        raise QueryPerformanceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    status = (
        "no_match"
        if not candidates
        else "unique"
        if len(candidates) == 1 and not truncated
        else "ambiguous"
    )
    return PerformanceQueryStoreMatchResponse.model_validate({
        "status": status,
        "auto_linked": status == "unique",
        "source_hash": request.source_hash,
        "binding": current_report.scope,
        "context_generation": expected_generation,
        "match_evidence": (
            "exact_query_store_text_current_database"
        ),
        "candidates": candidates,
        "candidate_truncated": truncated,
        "history_days": (
            current_report.limits.query_store_history_days
        ),
        "max_intervals": (
            current_report.limits.max_query_store_intervals
        ),
        "query_text_returned": False,
        "limitations": [
            *limitations,
            "Whitespace, comments, SET context, and Query Store normalization can prevent an exact-text match.",
            "Ambiguous candidates are never auto-linked; select and review one explicitly.",
        ],
        "captured_at": _now(),
    })


def actual_plan_preflight(
    session_id: str,
    request: PerformanceActualPlanPreflightRequest,
) -> PerformanceActualPlanPreflightResponse:
    """Prepare an exact, value-free confirmation for one actual capture."""
    result = preflight(
        session_id,
        PerformancePreflightRequest.model_validate(
            request.model_dump(mode="python", exclude={"max_rows"})
        ),
    )
    _require_actual_capability(result.capabilities)
    try:
        parsed = query_document_service.parse(
            QueryDocumentParseRequest(
                session_id=session_id,
                sql=request.sql,
                consistency_mode=request.consistency_mode,
            ),
            discover_parameters=True,
        )
    except (
        query_document_service.QueryParserUnavailableError,
        KeyError,
        pyodbc.Error,
    ) as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_ACTUAL_PREFLIGHT_UNAVAILABLE",
            "Actual-plan parameter and object discovery is unavailable.",
            retryable=True,
        ) from exc
    if parsed.document is None or not parsed.success:
        raise QueryPerformanceError(
            422,
            "QUERY_PERFORMANCE_ACTUAL_VALIDATION_REQUIRED",
            "Current successful parser validation is required.",
        )
    if parsed.document.parameters:
        raise QueryPerformanceError(
            422,
            "QUERY_PERFORMANCE_ACTUAL_PARAMETERS_UNSUPPORTED",
            "Actual-plan capture currently requires a literal query; transient parameter values are never inferred or retained.",
            remediation=(
                "Use the ordinary typed-parameter Run path, or replace the "
                "parameters with reviewed literals in a separate workspace revision."
            ),
        )
    objects = sorted({
        ".".join(
            part
            for part in (node.database, node.schema_name, node.table)
            if part
        )
        for node in parsed.document.nodes
        if node.table
    }, key=str.casefold)[:1_000]
    now = _now()
    expires_at = now + timedelta(minutes=5)
    preflight_id = f"performance-actual-preflight-{uuid.uuid4()}"
    binding = result.binding.model_dump(mode="json")
    phrase = (
        f"RUN ACTUAL {request.source_hash[:12].upper()} ON "
        f"{binding['database_name']}"
    )
    record = {
        "id": preflight_id,
        "session_hash": _session_hash(session_id),
        "principal_key": binding["principal_key"],
        "server_key": binding["server_key"],
        "database_key": binding["database_key"],
        "source_hash": request.source_hash,
        "consistency_mode": request.consistency_mode,
        "workspace_id": request.workspace_id,
        "query_revision": request.query_revision,
        "context_generation": result.context_generation,
        "max_rows": request.max_rows,
        "phrase": phrase,
        "token_hash": None,
        "token_expires_at": None,
        "token_consumed": False,
        "expires_at": expires_at,
    }
    with _actual_lock:
        _cleanup_actual_preflights()
        _actual_preflights[preflight_id] = record
    return PerformanceActualPlanPreflightResponse.model_validate({
        "preflight_id": preflight_id,
        "source_hash": request.source_hash,
        "workspace_id": request.workspace_id,
        "query_revision": request.query_revision,
        "binding": result.binding,
        "context_generation": result.context_generation,
        "environment": result.capabilities.policy.environment,
        "accessed_objects": objects,
        "timeout_seconds": (
            result.capabilities.limits.actual_timeout_seconds
        ),
        "max_rows": request.max_rows,
        "max_plan_bytes": result.capabilities.limits.max_plan_bytes,
        "confirmation_phrase": phrase,
        "warnings": [
            "This action executes the read-only SELECT on SQL Server.",
            "Execution can affect cache, locks, tempdb, and server load.",
            "Rows are drained only to obtain the plan; no result values are retained.",
            "The capture stops at the displayed row, cell, plan, or timeout ceiling.",
        ],
        "expires_at": expires_at,
    })


def _actual_record(
    session_id: str,
    preflight_id: str,
) -> dict[str, Any]:
    _info, binding = _scope(session_id)
    with _actual_lock:
        _cleanup_actual_preflights()
        record = _actual_preflights.get(preflight_id)
        if (
            record is None
            or record["session_hash"] != _session_hash(session_id)
            or record["principal_key"] != binding["principal_key"]
            or record["server_key"] != binding["server_key"]
            or record["database_key"] != binding["database_key"]
        ):
            raise QueryPerformanceError(
                404,
                "QUERY_PERFORMANCE_ACTUAL_PREFLIGHT_NOT_FOUND",
                "The actual-plan preflight expired or does not belong to this database session.",
            )
        return record


def confirm_actual_plan(
    session_id: str,
    request: PerformanceActualPlanConfirmationRequest,
) -> PerformanceActualPlanConfirmationResponse:
    record = _actual_record(session_id, request.preflight_id)
    if not hmac.compare_digest(request.phrase.strip(), record["phrase"]):
        raise QueryPerformanceError(
            422,
            "QUERY_PERFORMANCE_ACTUAL_CONFIRMATION_MISMATCH",
            "The actual-plan confirmation phrase does not match.",
        )
    token = secrets.token_urlsafe(32)
    expires_at = min(
        record["expires_at"], _now() + timedelta(minutes=2)
    )
    with _actual_lock:
        record["token_hash"] = _token_hash(token)
        record["token_expires_at"] = expires_at
        record["token_consumed"] = False
    return PerformanceActualPlanConfirmationResponse(
        token=token,
        expires_at=expires_at,
    )


def _consume_actual_token(
    record: dict[str, Any],
    token: str,
) -> None:
    with _actual_lock:
        expected = record.get("token_hash")
        expires = record.get("token_expires_at")
        valid = (
            isinstance(expected, str)
            and isinstance(expires, datetime)
            and expires >= _now()
            and not record["token_consumed"]
            and hmac.compare_digest(expected, _token_hash(token))
        )
        if not valid:
            raise QueryPerformanceError(
                409,
                "QUERY_PERFORMANCE_ACTUAL_CONFIRMATION_REQUIRED",
                "A valid, unused actual-plan confirmation is required.",
            )
        record["token_consumed"] = True


def actual_plan(
    session_id: str,
    request: PerformanceActualPlanRequest,
) -> PerformanceActualPlanResponse:
    """Execute one separately confirmed, currently validated SELECT."""
    record = _actual_record(session_id, request.preflight_id)
    expected = {
        "source_hash": request.source_hash,
        "consistency_mode": request.consistency_mode,
        "workspace_id": request.workspace_id,
        "query_revision": request.query_revision,
        "max_rows": request.max_rows,
    }
    if any(record[key] != value for key, value in expected.items()):
        raise QueryPerformanceError(
            409,
            "QUERY_PERFORMANCE_ACTUAL_PREFLIGHT_CHANGED",
            "SQL identity, revision, consistency, or capture limits changed after confirmation preflight.",
        )
    checked = preflight(
        session_id,
        PerformancePreflightRequest.model_validate(
            request.model_dump(
                mode="python",
                exclude={
                    "preflight_id",
                    "confirmation_token",
                    "max_rows",
                },
            )
        ),
    )
    _require_actual_capability(checked.capabilities)
    expected_binding = checked.binding.model_dump(mode="json")
    expected_generation = checked.context_generation
    if expected_generation != record["context_generation"]:
        raise QueryPerformanceError(
            409,
            "QUERY_PERFORMANCE_CONTEXT_CHANGED",
            "The database context changed after actual-plan preflight.",
            retryable=True,
        )
    info, binding = _scope(session_id)
    if not _same_capture_context(
        info=info,
        binding=binding,
        expected_binding=expected_binding,
        expected_generation=expected_generation,
    ):
        raise QueryPerformanceError(
            409,
            "QUERY_PERFORMANCE_CONTEXT_CHANGED",
            "The database context changed before actual-plan capture.",
            retryable=True,
        )
    operation_lock = info.get("operation_lock")
    if operation_lock is None:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_ACTUAL_PLAN_UNAVAILABLE",
            "The database session cannot create an isolated capture connection.",
            retryable=True,
        )

    plan_id = f"performance-actual-plan-{uuid.uuid4()}"
    owned_connection: pyodbc.Connection | None = None
    parsed_plan: dict[str, Any] | None = None
    capture_report: PerformanceCapabilityReport | None = None
    result_rows = 0
    result_truncated = False
    elapsed_ms = 0.0
    reset_succeeded = True
    try:
        with operation_lock:
            current_info, current_binding = _scope(session_id)
            if (
                current_info is not info
                or not _same_capture_context(
                    info=current_info,
                    binding=current_binding,
                    expected_binding=expected_binding,
                    expected_generation=expected_generation,
                )
            ):
                raise QueryPerformanceError(
                    409,
                    "QUERY_PERFORMANCE_CONTEXT_CHANGED",
                    "The database context changed before actual-plan capture.",
                    retryable=True,
                )
            try:
                params = ConnectionParams.model_validate(
                    current_info.get("params")
                )
            except (TypeError, ValueError) as exc:
                raise QueryPerformanceError(
                    503,
                    "QUERY_PERFORMANCE_ACTUAL_PLAN_UNAVAILABLE",
                    "The database session cannot create an isolated capture connection.",
                    retryable=True,
                ) from exc
            settings = get_settings()
            try:
                owned_connection = connection_service.open_connection(
                    params,
                    database_override=expected_binding["database_name"],
                    application_name=(
                        "Visual SQL Builder Query Performance Actual"
                    ),
                    application_intent_read_only=True,
                )
                owned_connection.timeout = (
                    settings.query_performance_actual_timeout_seconds
                )
                capture_stamp = schema_service.catalogue_stamp(
                    owned_connection
                )
                if (
                    expected_binding.get("catalog_stamp")
                    and capture_stamp
                    != expected_binding["catalog_stamp"]
                ):
                    raise QueryPerformanceError(
                        409,
                        "QUERY_PERFORMANCE_CATALOG_CHANGED",
                        "Database metadata changed after actual-plan preflight.",
                        retryable=True,
                    )
                capture_report = PerformanceCapabilityReport.model_validate(
                    capabilities.read(
                        owned_connection,
                        scope={
                            **expected_binding,
                            "catalog_stamp": capture_stamp,
                        },
                        context_generation=expected_generation,
                        parser_available=True,
                        parser_version=checked.analyzer_version,
                        parser_reason="",
                    )
                )
                _require_actual_capability(capture_report)
                _consume_actual_token(
                    record, request.confirmation_token
                )
                (
                    parsed_plan,
                    result_rows,
                    result_truncated,
                    elapsed_ms,
                    reset_succeeded,
                ) = actual.capture_actual_plan(
                    owned_connection,
                    sql=request.sql,
                    parameters=[],
                    expected_database=expected_binding["database_name"],
                    plan_id=plan_id,
                    timeout_seconds=(
                        settings.query_performance_actual_timeout_seconds
                    ),
                    max_rows=request.max_rows,
                    max_cell_bytes=settings.max_query_cell_bytes,
                    max_plan_bytes=(
                        settings.query_performance_max_plan_bytes
                    ),
                    max_operators=(
                        settings.query_performance_max_operators
                    ),
                )
            except actual.ActualPlanCaptureError as exc:
                reset_succeeded = exc.reset_succeeded
                raise QueryPerformanceError(
                    (
                        403
                        if exc.code
                        == "QUERY_PERFORMANCE_SHOWPLAN_DENIED"
                        else 409
                        if exc.code
                        == "QUERY_PERFORMANCE_CONTEXT_CHANGED"
                        else 413
                        if exc.code in {
                            "QUERY_PERFORMANCE_ACTUAL_ROW_LIMIT",
                            "QUERY_PERFORMANCE_ACTUAL_CELL_LIMIT",
                        }
                        else 504
                        if exc.code
                        == "QUERY_PERFORMANCE_ACTUAL_PLAN_TIMEOUT"
                        else 503
                    ),
                    exc.code,
                    exc.message,
                    retryable=exc.retryable,
                ) from exc
            finally:
                if owned_connection is not None:
                    try:
                        owned_connection.rollback()
                    except pyodbc.Error:
                        pass
                    try:
                        owned_connection.close()
                    except pyodbc.Error:
                        pass
                    owned_connection = None
    except KeyError as exc:
        raise QueryPerformanceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    if parsed_plan is None or capture_report is None:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_ACTUAL_PLAN_UNAVAILABLE",
            "SQL Server did not return actual-plan evidence.",
            retryable=True,
        )
    public_plan = plan_projection.public_actual_plan(
        parsed_plan,
        plan_id=plan_id,
        source=request.sql,
    )
    captured_at = _now()
    limitations = [
        "This was one explicitly approved execution; it does not predict future runs.",
        "No result values, raw plan XML, statement text, predicate literals, or parameter values are returned or retained.",
        "Running the SELECT may have affected cache, locks, tempdb, and server load.",
        "The owned read-only-intent connection was rolled back and discarded.",
        "Actual captures are request-local and are not added to estimated-plan history.",
    ]
    if not reset_succeeded:
        limitations.append(
            "STATISTICS XML reset was not confirmed; the owned connection was discarded."
        )
    return PerformanceActualPlanResponse.model_validate({
        "capture_id": f"performance-actual-capture-{uuid.uuid4()}",
        "preflight_id": request.preflight_id,
        "status": "complete" if public_plan["complete"] else "partial",
        "mode": "actual_plan",
        "query_executed": True,
        "result_rows_retained": 0,
        "result_rows_observed": result_rows,
        "result_truncated": result_truncated,
        "source_hash": request.source_hash,
        "consistency_mode": request.consistency_mode,
        "workspace_id": request.workspace_id,
        "query_revision": request.query_revision,
        "binding": capture_report.scope,
        "context_generation": expected_generation,
        "analyzer_version": checked.analyzer_version,
        "capabilities": capture_report,
        "plan": public_plan,
        "client_elapsed_ms": elapsed_ms,
        "statistics_xml_reset_succeeded": reset_succeeded,
        "connection_disposition": "closed",
        "history_saved": False,
        "limitations": limitations,
        "captured_at": captured_at,
        "expires_at": captured_at + timedelta(minutes=15),
    })


def _same_capture_context(
    *,
    info: dict[str, Any],
    binding: dict[str, Any],
    expected_binding: dict[str, Any],
    expected_generation: int,
) -> bool:
    return (
        _context_matches(
            info,
            binding,
            generation=expected_generation,
        )
        and all(
            binding[key] == expected_binding[key]
            for key in ("principal_key", "server_key", "database_key")
        )
    )


def estimated_plan(
    session_id: str,
    request: PerformanceEstimatedPlanRequest,
) -> PerformanceEstimatedPlanResponse:
    """Preflight and compile one SELECT without executing it."""
    preflight_result = preflight(
        session_id,
        PerformancePreflightRequest.model_validate(
            request.model_dump(mode="python")
        ),
    )
    _require_estimated_capability(preflight_result.capabilities)
    expected_binding = preflight_result.binding.model_dump(mode="json")
    expected_generation = preflight_result.context_generation

    info, binding = _scope(session_id)
    if not _same_capture_context(
        info=info,
        binding=binding,
        expected_binding=expected_binding,
        expected_generation=expected_generation,
    ):
        raise QueryPerformanceError(
            409,
            "QUERY_PERFORMANCE_CONTEXT_CHANGED",
            "The database context changed before estimated-plan capture.",
            retryable=True,
        )
    operation_lock = info.get("operation_lock")
    if operation_lock is None:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_ESTIMATED_PLAN_UNAVAILABLE",
            "The database session cannot create an isolated capture connection.",
            retryable=True,
        )

    plan_id = f"performance-plan-{uuid.uuid4()}"
    owned_connection: pyodbc.Connection | None = None
    reset_succeeded = True
    capture_report: PerformanceCapabilityReport | None = None
    parsed: dict[str, Any] | None = None
    try:
        with operation_lock:
            try:
                current_info, current_binding = _scope(session_id)
            except QueryPerformanceError:
                raise
            if (
                current_info is not info
                or not _same_capture_context(
                    info=current_info,
                    binding=current_binding,
                    expected_binding=expected_binding,
                    expected_generation=expected_generation,
                )
            ):
                raise QueryPerformanceError(
                    409,
                    "QUERY_PERFORMANCE_CONTEXT_CHANGED",
                    "The database context changed before estimated-plan capture.",
                    retryable=True,
                )
            try:
                params = ConnectionParams.model_validate(
                    current_info.get("params")
                )
            except (TypeError, ValueError) as exc:
                raise QueryPerformanceError(
                    503,
                    "QUERY_PERFORMANCE_ESTIMATED_PLAN_UNAVAILABLE",
                    "The database session cannot create an isolated capture connection.",
                    retryable=True,
                ) from exc

            settings = get_settings()
            try:
                owned_connection = connection_service.open_connection(
                    params,
                    database_override=expected_binding["database_name"],
                    application_name=(
                        "Visual SQL Builder Query Performance Estimated"
                    ),
                    application_intent_read_only=True,
                )
                owned_connection.timeout = (
                    settings.query_performance_estimated_timeout_seconds
                )
                capture_stamp = schema_service.catalogue_stamp(
                    owned_connection
                )
                if (
                    expected_binding.get("catalog_stamp")
                    and capture_stamp
                    != expected_binding["catalog_stamp"]
                ):
                    raise QueryPerformanceError(
                        409,
                        "QUERY_PERFORMANCE_CATALOG_CHANGED",
                        "Database metadata changed after performance preflight.",
                        retryable=True,
                    )
                capture_binding = {
                    **expected_binding,
                    "catalog_stamp": capture_stamp,
                }
                capture_report = PerformanceCapabilityReport.model_validate(
                    capabilities.read(
                        owned_connection,
                        scope=capture_binding,
                        context_generation=expected_generation,
                        parser_available=True,
                        parser_version=preflight_result.analyzer_version,
                        parser_reason="",
                    )
                )
                _require_estimated_capability(capture_report)
                parsed, reset_succeeded = (
                    sqlserver_provider.capture_estimated_plan(
                        owned_connection,
                        sql=request.sql,
                        expected_database=expected_binding["database_name"],
                        plan_id=plan_id,
                        timeout_seconds=(
                            settings.query_performance_estimated_timeout_seconds
                        ),
                        max_plan_bytes=(
                            settings.query_performance_max_plan_bytes
                        ),
                        max_operators=(
                            settings.query_performance_max_operators
                        ),
                    )
                )
            except sqlserver_provider.EstimatedPlanCaptureError as exc:
                reset_succeeded = exc.reset_succeeded
                status = (
                    403
                    if exc.code == "QUERY_PERFORMANCE_SHOWPLAN_DENIED"
                    else 409
                    if exc.code == "QUERY_PERFORMANCE_CONTEXT_CHANGED"
                    else 504
                    if exc.code
                    == "QUERY_PERFORMANCE_ESTIMATED_PLAN_TIMEOUT"
                    else 503
                )
                raise QueryPerformanceError(
                    status,
                    exc.code,
                    exc.message,
                    retryable=exc.retryable,
                    remediation=(
                        "Ask the database owner to grant SHOWPLAN."
                        if exc.code
                        == "QUERY_PERFORMANCE_SHOWPLAN_DENIED"
                        else "Refresh the database binding and retry."
                        if exc.code
                        == "QUERY_PERFORMANCE_CONTEXT_CHANGED"
                        else "Reduce query complexity or retry."
                        if exc.code
                        == "QUERY_PERFORMANCE_ESTIMATED_PLAN_TIMEOUT"
                        else "Refresh capabilities and retry."
                    ),
                ) from exc
            except QueryPerformanceError:
                raise
            except (pyodbc.Error, OSError, ValueError) as exc:
                raise QueryPerformanceError(
                    503,
                    "QUERY_PERFORMANCE_ESTIMATED_PLAN_UNAVAILABLE",
                    "The isolated estimated-plan connection is unavailable.",
                    retryable=True,
                ) from exc
            finally:
                if owned_connection is not None:
                    try:
                        owned_connection.close()
                    except pyodbc.Error:
                        pass
                    owned_connection = None
    except KeyError as exc:
        raise QueryPerformanceError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc

    if parsed is None or capture_report is None:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_ESTIMATED_PLAN_UNAVAILABLE",
            "SQL Server did not return an estimated plan.",
            retryable=True,
        )
    public_plan = plan_projection.public_plan(
        parsed,
        plan_id=plan_id,
        source=request.sql,
    )
    captured_at = _now()
    limitations = [
        "SHOWPLAN compiled the validated SELECT but did not execute it.",
        "No query result rows, raw plan XML, statement text, or predicate literals are returned or retained.",
        "All operator and cost values are optimizer estimates, not runtime observations.",
        "The owned read-only-intent connection was discarded after capture.",
        "Ordinary Query Builder Run behavior is unchanged.",
    ]
    if not reset_succeeded:
        limitations.append(
            "SHOWPLAN reset was not confirmed; the owned connection was discarded."
        )
    capture_id = f"performance-capture-{uuid.uuid4()}"
    response = PerformanceEstimatedPlanResponse.model_validate({
        "capture_id": capture_id,
        "preflight_id": preflight_result.preflight_id,
        "status": (
            "complete" if public_plan["complete"] else "partial"
        ),
        "mode": "estimated_plan",
        "non_executing": True,
        "result_rows_returned": 0,
        "source_hash": preflight_result.source_hash,
        "consistency_mode": request.consistency_mode,
        "workspace_id": request.workspace_id,
        "query_revision": request.query_revision,
        "binding": capture_report.scope,
        "context_generation": expected_generation,
        "analyzer_version": preflight_result.analyzer_version,
        "capabilities": capture_report,
        "plan": public_plan,
        "showplan_reset_succeeded": reset_succeeded,
        "connection_disposition": "closed",
        "history_saved": True,
        "limitations": limitations,
        "captured_at": captured_at,
        "expires_at": captured_at + timedelta(
            days=get_settings().query_performance_history_retention_days
        ),
    })
    try:
        query_performance_store.save_capture(
            response=response.model_dump(mode="json", by_alias=True),
            preflight=preflight_result.model_dump(
                mode="json", by_alias=True
            ),
            source=request.sql,
        )
    except (sqlite3.Error, ValueError, KeyError) as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_HISTORY_UNAVAILABLE",
            "The estimated plan was captured but its encrypted history could not be stored.",
            retryable=True,
            remediation="Check application storage health and retry capture.",
        ) from exc
    return response


def _history_binding(session_id: str) -> dict[str, Any]:
    _require(session_id)
    _info, binding = _scope(session_id)
    return binding


def list_history(
    session_id: str,
    *,
    limit: int,
    cursor: str | None,
) -> PerformanceHistoryPage:
    binding = _history_binding(session_id)
    try:
        page = query_performance_store.list_captures(
            principal_key=binding["principal_key"],
            database_key=binding["database_key"],
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise QueryPerformanceError(
            422,
            "QUERY_PERFORMANCE_HISTORY_CURSOR_INVALID",
            "The Query Performance history cursor is invalid.",
            remediation="Reload history from the first page.",
        ) from exc
    except sqlite3.Error as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_HISTORY_UNAVAILABLE",
            "Query Performance history is temporarily unavailable.",
            retryable=True,
        ) from exc
    settings = get_settings()
    return PerformanceHistoryPage.model_validate({
        **page,
        "retention_days": (
            settings.query_performance_history_retention_days
        ),
        "max_runs": settings.query_performance_history_max_runs,
    })


def _history_record(
    session_id: str,
    capture_id: str,
) -> dict[str, Any]:
    binding = _history_binding(session_id)
    try:
        record = query_performance_store.get_capture(
            capture_id=capture_id,
            principal_key=binding["principal_key"],
            database_key=binding["database_key"],
        )
    except (
        query_performance_store.PerformanceHistoryCorruptionError,
        sqlite3.Error,
    ) as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_HISTORY_UNAVAILABLE",
            "Stored Query Performance history could not be read.",
            retryable=True,
        ) from exc
    if record is None:
        raise QueryPerformanceError(
            404,
            "QUERY_PERFORMANCE_CAPTURE_NOT_FOUND",
            "The estimated-plan capture was not found in this database scope.",
            remediation="Refresh history and choose an available capture.",
        )
    return record


def get_history(
    session_id: str,
    capture_id: str,
) -> PerformanceHistoryDetail:
    record = _history_record(session_id, capture_id)
    preflight_data = record["preflight"]
    try:
        return PerformanceHistoryDetail.model_validate({
            "summary": record["summary"],
            "capture": record["response"],
            "preflight_status": preflight_data["status"],
            "checks": preflight_data.get("checks", []),
            "findings": preflight_data.get("findings", []),
            "coverage": preflight_data["coverage"],
            "limitations": [
                *preflight_data.get("limitations", []),
                "Exact SQL remains encrypted and is not returned by history APIs.",
            ],
        })
    except (ValueError, KeyError) as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_HISTORY_UNAVAILABLE",
            "Stored Query Performance history is invalid.",
            retryable=False,
        ) from exc


def delete_history(
    session_id: str,
    capture_id: str,
) -> PerformanceDeleteResponse:
    binding = _history_binding(session_id)
    try:
        deleted = query_performance_store.delete_capture(
            capture_id=capture_id,
            principal_key=binding["principal_key"],
            database_key=binding["database_key"],
        )
    except sqlite3.Error as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_HISTORY_UNAVAILABLE",
            "Query Performance history is temporarily unavailable.",
            retryable=True,
        ) from exc
    if not deleted:
        raise QueryPerformanceError(
            404,
            "QUERY_PERFORMANCE_CAPTURE_NOT_FOUND",
            "The estimated-plan capture was not found in this database scope.",
        )
    return PerformanceDeleteResponse(
        capture_id=capture_id,
        deleted=True,
    )


def compare_history(
    session_id: str,
    request: PerformanceComparisonRequest,
) -> PerformanceComparisonResponse:
    left = _history_record(session_id, request.left_capture_id)
    right = _history_record(session_id, request.right_capture_id)
    try:
        result = comparison.compare(
            left_record=left,
            right_record=right,
            selected_metric=request.selected_metric,
        )
        return PerformanceComparisonResponse.model_validate(result)
    except comparison.PerformanceComparisonError as exc:
        raise QueryPerformanceError(
            409,
            "QUERY_PERFORMANCE_COMPARISON_INCOMPATIBLE",
            str(exc),
            remediation=(
                "Choose captures from the exact source or ordered revisions "
                "of the same workspace and database."
            ),
        ) from exc
    except (ValueError, KeyError) as exc:
        raise QueryPerformanceError(
            503,
            "QUERY_PERFORMANCE_HISTORY_UNAVAILABLE",
            "Stored Query Performance history is invalid.",
            retryable=False,
        ) from exc
