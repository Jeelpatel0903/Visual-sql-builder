"""Query Accuracy static preflight and bounded exact observation."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

import pyodbc

from config import get_settings
from models.query_accuracy import (
    AccuracyConfirmationRequest,
    AccuracyConfirmationResponse,
    AccuracyEvidenceRef,
    AccuracyPreflightRequest,
    AccuracyPreflightResponse,
    AccuracyRun,
    AccuracyRunCreate,
)
from models.schemas import QueryDocumentParseRequest
from services import (
    feature_access_service,
    query_document_service,
    schema_service,
    scope_binding_service,
)
from services.connection_service import sessions
from services.query_accuracy import probe_planner, provider, static_analysis

_runtime_lock = threading.RLock()
_observation_preflights: dict[str, dict[str, Any]] = {}
_runs: dict[str, dict[str, Any]] = {}
_executor = ThreadPoolExecutor(
    max_workers=4, thread_name_prefix="query-accuracy"
)


class QueryAccuracyError(RuntimeError):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


def _evidence_id() -> str:
    return f"ev-{uuid.uuid4()}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _session_hash(session_id: str) -> str:
    return hashlib.sha256(
        b"query-accuracy-session-v1\0" + session_id.encode("utf-8")
    ).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(
        b"query-accuracy-token-v1\0" + token.encode("utf-8")
    ).hexdigest()


def _cleanup_runtime() -> None:
    now = _now()
    for key in [
        key
        for key, value in _observation_preflights.items()
        if value["expires_at"] < now
    ]:
        _observation_preflights.pop(key, None)
    for key in [
        key
        for key, value in _runs.items()
        if value["expires_at"] < now
        and value["status"] not in {"queued", "running"}
    ]:
        _runs.pop(key, None)


def _public_run(job: dict[str, Any]) -> AccuracyRun:
    return AccuracyRun.model_validate({
        key: value
        for key, value in job.items()
        if key in AccuracyRun.model_fields
    })


def _require(session_id: str) -> None:
    try:
        feature_access_service.require_feature(session_id, "query_builder")
        feature_access_service.require_feature(
            session_id, "query_accuracy_gate"
        )
    except PermissionError as exc:
        raise QueryAccuracyError(
            403,
            "QUERY_ACCURACY_GATE_DISABLED",
            "Query Accuracy Gate is disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise QueryAccuracyError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc


def preflight(
    session_id: str,
    request: AccuracyPreflightRequest,
) -> AccuracyPreflightResponse:
    _require(session_id)
    actual_hash = hashlib.sha256(request.sql.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(actual_hash, request.source_hash):
        raise QueryAccuracyError(
            409,
            "STALE_ACCURACY_SOURCE",
            "The SQL changed after this accuracy preflight was prepared.",
        )
    try:
        initial_info, initial_binding = scope_binding_service.resolve_scope(
            session_id
        )
    except KeyError as exc:
        raise QueryAccuracyError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except ValueError as exc:
        raise QueryAccuracyError(
            409,
            "QUERY_ACCURACY_BINDING_UNAVAILABLE",
            "The current database binding is unavailable.",
            retryable=True,
        ) from exc
    initial_generation = int(initial_info.get("context_generation", 1))
    try:
        validation = query_document_service.validate(
            QueryDocumentParseRequest(
                session_id=session_id,
                sql=request.sql,
                consistency_mode=request.consistency_mode,
            )
        )
    except query_document_service.QueryParserUnavailableError as exc:
        raise QueryAccuracyError(
            503,
            "QUERY_ACCURACY_PARSER_UNAVAILABLE",
            "The T-SQL parser is unavailable, so static accuracy evidence cannot be produced.",
            retryable=True,
        ) from exc
    except KeyError as exc:
        raise QueryAccuracyError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except pyodbc.Error as exc:
        raise QueryAccuracyError(
            503,
            "QUERY_ACCURACY_DATABASE_UNAVAILABLE",
            "SQL Server validation is temporarily unavailable.",
            retryable=True,
        ) from exc
    if (
        validation.status != "verified"
        or validation.document is None
        or not validation.server_validated
    ):
        raise QueryAccuracyError(
            422,
            "QUERY_ACCURACY_VALIDATION_REQUIRED",
            "Current successful database validation is required before accuracy preflight.",
        )
    if not hmac.compare_digest(validation.source_hash, actual_hash):
        raise QueryAccuracyError(
            503,
            "QUERY_ACCURACY_PARSER_MISMATCH",
            "The parser returned a different source identity.",
            retryable=True,
        )

    output_ordinals = {item.ordinal for item in validation.output_columns}
    requested_ordinals = {
        *request.intent.expected_grain_ordinals,
        *request.intent.measure_ordinals,
    }
    if requested_ordinals - output_ordinals:
        raise QueryAccuracyError(
            422,
            "ACCURACY_OUTPUT_ORDINAL_INVALID",
            "One or more selected output ordinals are not in the current result schema.",
        )

    try:
        info, binding = scope_binding_service.resolve_scope(session_id)
    except KeyError as exc:
        raise QueryAccuracyError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except ValueError as exc:
        raise QueryAccuracyError(
            409,
            "QUERY_ACCURACY_BINDING_UNAVAILABLE",
            "The current database binding is unavailable.",
            retryable=True,
        ) from exc
    binding_keys = ("principal_key", "server_key", "database_key")
    current_generation = int(info.get("context_generation", 1))
    if (
        any(initial_binding[key] != binding[key] for key in binding_keys)
        or initial_generation != current_generation
    ):
        raise QueryAccuracyError(
            409,
            "QUERY_ACCURACY_CONTEXT_CHANGED",
            "The database context changed during accuracy preflight.",
            retryable=True,
        )

    catalog_by_node: dict[str, dict[str, Any]] = {}
    catalog_limitations: list[str] = []
    eligible_nodes = [
        item
        for item in validation.document.nodes
        if item.type in {"table", "view"} and not item.database
    ]
    catalog_available = False
    try:
        details_by_identity: dict[tuple[str, str], dict[str, Any]] = {}
        with sessions.connection_scope(session_id) as connection:
            locked_info = sessions.get(session_id)
            if (
                str(locked_info.get("database", "")).casefold()
                != str(binding["database_name"]).casefold()
                or int(locked_info.get("context_generation", 1))
                != current_generation
            ):
                raise QueryAccuracyError(
                    409,
                    "QUERY_ACCURACY_CONTEXT_CHANGED",
                    "The database context changed during accuracy preflight.",
                    retryable=True,
                )
            binding["catalog_stamp"] = schema_service.catalogue_stamp(connection)
            catalog_available = True
            for node in eligible_nodes[:10]:
                identity = (
                    node.schema_name.casefold(),
                    node.table.casefold(),
                )
                try:
                    details = details_by_identity.get(identity)
                    if details is None:
                        details = schema_service.catalogue_table_details(
                            connection,
                            schema=node.schema_name,
                            table=node.table,
                        )
                        details_by_identity[identity] = details
                    catalog_by_node[node.id] = details
                except KeyError:
                    catalog_limitations.append(
                        f"Catalog metadata is unavailable for parser node {node.id}."
                    )
    except pyodbc.Error:
        catalog_limitations.append(
            "Catalog metadata could not be read; catalog-dependent checks are unresolved."
        )
    except KeyError as exc:
        raise QueryAccuracyError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    if len(eligible_nodes) > 10:
        catalog_limitations.append(
            "Only the first 10 physical sources are covered in the static release."
        )
    if binding.get("permission_fingerprint") is None:
        catalog_limitations.append(
            "A permission fingerprint is not yet available in this release."
        )

    captured_at = _now()
    parser_evidence_id = _evidence_id()
    validation_evidence_id = _evidence_id()
    catalog_evidence_id = _evidence_id()
    scope = dict(binding)
    evidence = [
        AccuracyEvidenceRef.model_validate({
            "id": parser_evidence_id,
            "status": "statically_proven",
            "source": "scriptdom",
            "scope": scope,
            "source_hash": actual_hash,
            "captured_at": captured_at,
            "coverage": {
                "mode": "static",
                "checked_items": len(validation.document.joins),
                "total_items": len(validation.document.joins),
                "population_known": False,
            },
            "limitations": [
                "Static structure does not observe current database rows."
            ],
        }),
        AccuracyEvidenceRef.model_validate({
            "id": validation_evidence_id,
            "status": "database_verified",
            "source": "result_description",
            "scope": scope,
            "source_hash": actual_hash,
            "captured_at": captured_at,
            "coverage": {
                "mode": "static",
                "checked_items": len(validation.output_columns),
                "total_items": len(validation.output_columns),
                "population_known": False,
            },
            "limitations": [
                "Database result description proves validity and shape, not business correctness."
            ],
        }),
        AccuracyEvidenceRef.model_validate({
            "id": catalog_evidence_id,
            "status": (
                "catalog_verified" if catalog_available else "unresolved"
            ),
            "source": "catalog_snapshot",
            "scope": scope,
            "source_hash": actual_hash,
            "captured_at": captured_at,
            "coverage": {
                "mode": "static",
                "checked_items": len(catalog_by_node),
                "total_items": len(eligible_nodes),
                "population_known": False,
            },
            "limitations": catalog_limitations,
        }),
    ]
    analysis = static_analysis.analyze(
        document=validation.document,
        output_columns=validation.output_columns,
        intent=request.intent,
        catalog_by_node=catalog_by_node,
        binding=scope,
        parser_evidence_id=parser_evidence_id,
        catalog_evidence_id=catalog_evidence_id,
    )
    exact_plan, exact_reason = probe_planner.plan_exact_grain(
        source=request.sql,
        document=validation.document,
        output_columns=validation.output_columns,
        grain_ordinals=request.intent.expected_grain_ordinals,
    )
    settings = get_settings()
    observation_requested = request.intent.observation_mode == "exact"
    environment_allowed = scope["environment"] in {
        "development", "test", "staging"
    }
    exact_supported = (
        observation_requested
        and settings.query_accuracy_observation_enabled
        and environment_allowed
        and request.consistency_mode == "exact"
        and exact_plan is not None
    )
    if not observation_requested:
        runtime_reason = (
            "Select exact observation explicitly to request a provider-owned "
            "aggregate grain probe."
        )
    elif not settings.query_accuracy_observation_enabled:
        runtime_reason = (
            "Runtime accuracy observation is disabled by operator policy."
        )
    elif not environment_allowed:
        runtime_reason = (
            "Exact accuracy observation is limited to development, test, and "
            "staging connections."
        )
    elif request.consistency_mode != "exact":
        runtime_reason = (
            "Exact observation requires exact consistency mode."
        )
    else:
        runtime_reason = exact_reason
    preflight_id = f"accuracy-{uuid.uuid4()}"
    phrase = (
        f"OBSERVE EXACT {actual_hash[:12].upper()} ON "
        f"{scope['database_name']}"
        if exact_supported
        else None
    )
    limitations = [
        "Preflight is static: it did not execute a query probe or read result rows.",
        "passed_supported_checks never means the business answer is correct.",
        *catalog_limitations,
    ]
    response = AccuracyPreflightResponse.model_validate({
        "preflight_id": preflight_id,
        "gate_state": analysis["gate_state"],
        "source_hash": actual_hash,
        "consistency_mode": request.consistency_mode,
        "workspace_id": request.workspace_id,
        "query_revision": request.query_revision,
        "binding": scope,
        "context_generation": max(
            1, int(info.get("context_generation", 1))
        ),
        "analyzer_version": validation.analyzer_version,
        "evidence": evidence,
        "checks": analysis["checks"],
        "joins": analysis["joins"],
        "findings": analysis["findings"],
        "coverage": analysis["coverage"],
        "runtime_observation": {
            "supported": exact_supported,
            "modes": (
                ["static", "exact"]
                if settings.query_accuracy_observation_enabled
                else ["static"]
            ),
            "required_permissions": [
                "Permission to validate the current SELECT statement.",
                "Visible catalog metadata for catalog-dependent checks.",
                "SELECT permission for every source covered by an exact probe.",
            ],
            "estimated_probe_count": 1 if exact_supported else 0,
            "timeout_seconds": (
                settings.query_accuracy_exact_timeout_seconds
                if exact_supported
                else 0
            ),
            "reason": (
                "One provider-owned aggregate-only exact grain probe is ready."
                if exact_supported
                else runtime_reason
            ),
            "confirmation_required": exact_supported,
            "confirmation_phrase": phrase,
        },
        "limitations": limitations,
        "created_at": captured_at,
        "expires_at": captured_at + timedelta(minutes=5),
    })
    if exact_supported and exact_plan is not None and phrase is not None:
        with _runtime_lock:
            _cleanup_runtime()
            _observation_preflights[preflight_id] = {
                "id": preflight_id,
                "session_hash": _session_hash(session_id),
                "principal_key": scope["principal_key"],
                "server_key": scope["server_key"],
                "database_key": scope["database_key"],
                "database_name": scope["database_name"],
                "source_hash": actual_hash,
                "workspace_id": request.workspace_id,
                "query_revision": request.query_revision,
                "context_generation": current_generation,
                "consistency_mode": request.consistency_mode,
                "grain_ordinals": list(
                    request.intent.expected_grain_ordinals
                ),
                "plan": exact_plan,
                "phrase": phrase,
                "token_hash": None,
                "token_expires_at": None,
                "token_consumed": False,
                "expires_at": captured_at + timedelta(minutes=5),
            }
    return response


def _observation_record(
    session_id: str,
    preflight_id: str,
) -> dict[str, Any]:
    try:
        _info, binding = scope_binding_service.resolve_scope(session_id)
    except KeyError as exc:
        raise QueryAccuracyError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    with _runtime_lock:
        _cleanup_runtime()
        record = _observation_preflights.get(preflight_id)
        if (
            record is None
            or record["session_hash"] != _session_hash(session_id)
            or record["principal_key"] != binding["principal_key"]
            or record["server_key"] != binding["server_key"]
            or record["database_key"] != binding["database_key"]
        ):
            raise QueryAccuracyError(
                404,
                "QUERY_ACCURACY_PREFLIGHT_NOT_FOUND",
                "The exact observation preflight expired or does not belong to this database session.",
            )
        return record


def confirm(
    session_id: str,
    request: AccuracyConfirmationRequest,
) -> AccuracyConfirmationResponse:
    record = _observation_record(session_id, request.preflight_id)
    if not hmac.compare_digest(request.phrase.strip(), record["phrase"]):
        raise QueryAccuracyError(
            422,
            "QUERY_ACCURACY_CONFIRMATION_MISMATCH",
            "The exact observation confirmation phrase does not match.",
        )
    token = secrets.token_urlsafe(32)
    expires_at = min(
        record["expires_at"], _now() + timedelta(minutes=2)
    )
    with _runtime_lock:
        record["token_hash"] = _token_hash(token)
        record["token_expires_at"] = expires_at
        record["token_consumed"] = False
    return AccuracyConfirmationResponse(
        token=token, expires_at=expires_at
    )


def _consume_token(record: dict[str, Any], token: str) -> None:
    with _runtime_lock:
        expected = record.get("token_hash")
        expires_at = record.get("token_expires_at")
        valid = (
            isinstance(expected, str)
            and isinstance(expires_at, datetime)
            and expires_at >= _now()
            and not record["token_consumed"]
            and hmac.compare_digest(expected, _token_hash(token))
        )
        if not valid:
            raise QueryAccuracyError(
                409,
                "QUERY_ACCURACY_CONFIRMATION_REQUIRED",
                "A valid, unused exact observation confirmation is required.",
            )
        record["token_consumed"] = True


def create_run(
    session_id: str,
    request: AccuracyRunCreate,
) -> AccuracyRun:
    record = _observation_record(session_id, request.preflight_id)
    expected = {
        "source_hash": request.source_hash,
        "workspace_id": request.workspace_id,
        "query_revision": request.query_revision,
        "consistency_mode": request.consistency_mode,
        "grain_ordinals": request.intent.expected_grain_ordinals,
    }
    if any(record[key] != value for key, value in expected.items()):
        raise QueryAccuracyError(
            409,
            "QUERY_ACCURACY_PREFLIGHT_CHANGED",
            "SQL identity, revision, consistency, or grain changed after exact observation preflight.",
        )
    checked = preflight(
        session_id,
        AccuracyPreflightRequest.model_validate(
            request.model_dump(
                mode="python",
                exclude={"preflight_id", "confirmation_token"},
            )
        ),
    )
    if not checked.runtime_observation.supported:
        raise QueryAccuracyError(
            409,
            "QUERY_ACCURACY_OBSERVATION_UNAVAILABLE",
            checked.runtime_observation.reason,
        )
    if checked.context_generation != record["context_generation"]:
        raise QueryAccuracyError(
            409,
            "QUERY_ACCURACY_CONTEXT_CHANGED",
            "The database context changed after exact observation preflight.",
            retryable=True,
        )
    now = _now()
    binding = checked.binding.model_dump(mode="json")
    with _runtime_lock:
        _cleanup_runtime()
        active = [
            item
            for item in _runs.values()
            if item["status"] in {"queued", "running"}
        ]
        if any(
            item["principal_key"] == binding["principal_key"]
            for item in active
        ):
            raise QueryAccuracyError(
                409,
                "QUERY_ACCURACY_RUN_ALREADY_ACTIVE",
                "One exact accuracy observation is already active for this principal.",
                retryable=True,
            )
        if len(active) >= get_settings().query_accuracy_workers:
            raise QueryAccuracyError(
                429,
                "QUERY_ACCURACY_WORKERS_BUSY",
                "The bounded accuracy observation worker pool is busy.",
                retryable=True,
            )
        _consume_token(record, request.confirmation_token)
        run_id = f"accuracy-run-{uuid.uuid4()}"
        job = {
            "id": run_id,
            "preflight_id": request.preflight_id,
            "session_id": session_id,
            "principal_key": binding["principal_key"],
            "server_key": binding["server_key"],
            "database_key": binding["database_key"],
            "status": "queued",
            "gate_state": "running",
            "source_hash": request.source_hash,
            "workspace_id": request.workspace_id,
            "query_revision": request.query_revision,
            "binding": binding,
            "context_generation": checked.context_generation,
            "grain_ordinals": list(
                request.intent.expected_grain_ordinals
            ),
            "metrics": [],
            "coverage": None,
            "no_row_values_returned": True,
            "message": "Waiting to execute one aggregate-only exact probe.",
            "error_code": "",
            "created_at": now.isoformat(),
            "completed_at": None,
            "expires_at": now + timedelta(minutes=15),
            "plan": record["plan"],
            "cancel": threading.Event(),
            "cursor": None,
        }
        _runs[run_id] = job
    _executor.submit(_execute_run, run_id)
    return _public_run(job)


def _set_run_cursor(run_id: str, cursor: Any) -> None:
    with _runtime_lock:
        job = _runs.get(run_id)
        if job is not None:
            job["cursor"] = cursor


def _execute_run(run_id: str) -> None:
    with _runtime_lock:
        job = _runs.get(run_id)
        if job is None:
            return
        if job["cancel"].is_set():
            job.update({
                "status": "cancelled",
                "gate_state": "partial",
                "message": "Exact observation was cancelled before execution.",
                "error_code": "QUERY_ACCURACY_CANCELLED",
                "completed_at": _now().isoformat(),
            })
            return
        job["status"] = "running"
        job["message"] = "Executing one aggregate-only exact grain probe."
    try:
        if not get_settings().query_accuracy_observation_enabled:
            raise QueryAccuracyError(
                403,
                "QUERY_ACCURACY_OBSERVATION_DISABLED",
                "Runtime accuracy observation was disabled before execution.",
            )
        _require(str(job["session_id"]))
        with sessions.connection_scope(str(job["session_id"])) as connection:
            info = sessions.get(str(job["session_id"]))
            if (
                str(info.get("database", "")).casefold()
                != str(job["binding"]["database_name"]).casefold()
                or int(info.get("context_generation", 1))
                != int(job["context_generation"])
            ):
                raise QueryAccuracyError(
                    409,
                    "QUERY_ACCURACY_CONTEXT_CHANGED",
                    "The database context changed before exact observation.",
                    retryable=True,
                )
            if job["cancel"].is_set():
                raise InterruptedError
            values = provider.execute_exact_grain(
                connection,
                plan=job["plan"],
                timeout_seconds=(
                    get_settings().query_accuracy_exact_timeout_seconds
                ),
                on_cursor=lambda value: _set_run_cursor(
                    run_id, value
                ),
            )
            if job["cancel"].is_set():
                raise InterruptedError
            captured_at = _now()
            units = {
                "total_rows": "rows",
                "distinct_grain_groups": "groups",
                "duplicate_grain_groups": "groups",
                "duplicate_excess_rows": "rows",
                "null_grain_rows": "rows",
                "maximum_multiplicity": "count",
            }
            metrics = [
                {
                    "code": code,
                    "value": value,
                    "unit": units[code],
                    "evidence_status": "observed_exact",
                    "limitations": [
                        "Exact applies only to the covered query population at this capture time and consistency mode.",
                        "This count does not establish future data quality or business correctness.",
                    ],
                }
                for code, value in values.items()
            ]
            warning = (
                values["duplicate_grain_groups"] > 0
                or values["null_grain_rows"] > 0
            )
            with _runtime_lock:
                job.update({
                    "status": "succeeded",
                    "gate_state": (
                        "warning"
                        if warning
                        else "passed_supported_checks"
                    ),
                    "metrics": metrics,
                    "coverage": {
                        "mode": "observed_exact",
                        "tested_rows": values["total_rows"],
                        "population_known": True,
                        "completed_without_timeout": True,
                        "consistency_mode": "exact",
                        "captured_at": captured_at.isoformat(),
                    },
                    "message": (
                        "Exact covered grain counts contain a duplicate or NULL-grain observation."
                        if warning
                        else "The declared grain was unique and non-NULL across the exact covered population."
                    ),
                    "completed_at": captured_at.isoformat(),
                })
    except InterruptedError:
        with _runtime_lock:
            job.update({
                "status": "cancelled",
                "gate_state": "partial",
                "message": "Exact observation was cancelled; absence was not proven.",
                "error_code": "QUERY_ACCURACY_CANCELLED",
                "completed_at": _now().isoformat(),
            })
    except provider.AccuracyProbeError as exc:
        with _runtime_lock:
            job.update({
                "status": "failed",
                "gate_state": "partial",
                "message": exc.message,
                "error_code": exc.code,
                "completed_at": _now().isoformat(),
            })
    except QueryAccuracyError as exc:
        with _runtime_lock:
            job.update({
                "status": (
                    "stale"
                    if exc.code == "QUERY_ACCURACY_CONTEXT_CHANGED"
                    else "failed"
                ),
                "gate_state": (
                    "stale"
                    if exc.code == "QUERY_ACCURACY_CONTEXT_CHANGED"
                    else "partial"
                ),
                "message": exc.message,
                "error_code": exc.code,
                "completed_at": _now().isoformat(),
            })
    except Exception:
        with _runtime_lock:
            job.update({
                "status": "failed",
                "gate_state": "partial",
                "message": "The exact accuracy observation failed safely.",
                "error_code": "QUERY_ACCURACY_OBSERVATION_FAILED",
                "completed_at": _now().isoformat(),
            })
    finally:
        _set_run_cursor(run_id, None)


def get_run(session_id: str, run_id: str) -> AccuracyRun:
    try:
        _info, binding = scope_binding_service.resolve_scope(session_id)
    except KeyError as exc:
        raise QueryAccuracyError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    with _runtime_lock:
        _cleanup_runtime()
        job = _runs.get(run_id)
        if (
            job is None
            or job["principal_key"] != binding["principal_key"]
            or job["server_key"] != binding["server_key"]
            or job["database_key"] != binding["database_key"]
        ):
            raise QueryAccuracyError(
                404,
                "QUERY_ACCURACY_RUN_NOT_FOUND",
                "The owned accuracy observation was not found or expired.",
            )
        return _public_run(job)


def cancel_run(session_id: str, run_id: str) -> AccuracyRun:
    job = get_run(session_id, run_id)
    with _runtime_lock:
        private = _runs[run_id]
        if private["status"] not in {"queued", "running"}:
            return job
        private["cancel"].set()
        cursor = private.get("cursor")
    if cursor is not None:
        try:
            cursor.cancel()
        except pyodbc.Error:
            pass
    return get_run(session_id, run_id)


def shutdown() -> None:
    with _runtime_lock:
        jobs = list(_runs.values())
    for job in jobs:
        job["cancel"].set()
        cursor = job.get("cursor")
        if cursor is not None:
            try:
                cursor.cancel()
            except pyodbc.Error:
                pass
    _executor.shutdown(wait=False, cancel_futures=True)
