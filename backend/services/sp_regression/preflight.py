"""Aggregate regression preflight and exact-revision confirmation."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from config import get_settings
from database import sp_regression_store
from models.profiler import PreflightRequest
from models.sp_regression import RegressionConfirmation, RegressionPreflight
from services.sp_profiler import preflight as profiler_preflight
from services.sp_regression import service

_lock = threading.RLock()
_records: dict[str, dict[str, Any]] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _token_hash(value: str) -> str:
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        b"sp-regression-confirmation-v1\0" + value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _request_hash(value: Any) -> str:
    return sp_regression_store.keyed_digest(value, "sp-regression-preflight-v1")


def _cleanup() -> None:
    now = _now()
    for key in [
        key for key, value in _records.items() if value["expires_at"] < now
    ]:
        _records.pop(key, None)


def run(session_id: str, suite_id: str) -> RegressionPreflight:
    identity, info, binding = service.require(session_id)
    suite = service.get_suite(session_id, suite_id)
    diagnostics: list[dict[str, Any]] = []
    environment = str(binding["environment"])
    if environment in {"production", "unclassified"}:
        diagnostics.append(
            {
                "code": (
                    "PRODUCTION_EXECUTION_PROHIBITED"
                    if environment == "production"
                    else "ENVIRONMENT_UNCLASSIFIED"
                ),
                "severity": "error",
                "message": (
                    "Regression suites can never execute in production."
                    if environment == "production"
                    else "Classify this connection as development, test, or staging."
                ),
            }
        )
    case_results: list[dict[str, Any]] = []
    internal_cases: list[dict[str, Any]] = []
    for case in suite.cases:
        request = PreflightRequest(
            source=suite.source,
            parameters=case.parameters,
            execution_mode="rollback",
            requested_tier=case.requested_tier,
        )
        try:
            result = profiler_preflight.preflight(session_id, request)
            result_payload = result.model_dump(mode="json")
            case_safe = result.safe_to_run and result.rollback_available
            case_diagnostics = list(result_payload["diagnostics"])
            if result.resolved_tier == "full":
                # Regression keeps captures restart-clean without durable XE
                # resources. Observed is the strongest V1 suite tier.
                case_diagnostics.append(
                    {
                        "code": "REGRESSION_FULL_CAPTURE_DOWNGRADED",
                        "severity": "warning",
                        "message": "Full capture is downgraded to Observed for regression isolation.",
                        "remediation": "Use the ordinary profiler for dedicated Full capture.",
                    }
                )
            case_results.append(
                {
                    "case_id": str(case.id),
                    "case_name": case.name,
                    "safe_to_run": case_safe,
                    "preflight_id": result.preflight_id,
                    "resolved_tier": (
                        "observed" if result.resolved_tier == "full" else result.resolved_tier
                    ),
                    "estimated_seconds": case.timeout_seconds,
                    "diagnostics": case_diagnostics,
                }
            )
            internal_cases.append(
                {
                    "case": case.model_dump(mode="json"),
                    "profiler_preflight_id": result.preflight_id,
                    "profiler_request": request.model_dump(mode="json"),
                    "resolved_tier": (
                        "observed" if result.resolved_tier == "full" else result.resolved_tier
                    ),
                }
            )
        except Exception:
            case_results.append(
                {
                    "case_id": str(case.id),
                    "case_name": case.name,
                    "safe_to_run": False,
                    "estimated_seconds": case.timeout_seconds,
                    "diagnostics": [
                        {
                            "code": "PROFILER_PREFLIGHT_FAILED",
                            "severity": "error",
                            "message": "The shared profiler preflight could not validate this case.",
                        }
                    ],
                }
            )
    safe = not diagnostics and all(item["safe_to_run"] for item in case_results)
    preflight_id = str(uuid.uuid4())
    expires_at = _now() + timedelta(minutes=15)
    frozen = {
        "suite_id": suite.id,
        "suite_revision": suite.revision,
        "definition_hash": suite.definition_hash,
        "principal_key": identity["key"],
        "server": str(info["server"]),
        "database": str(info["database"]),
        "environment": environment,
        "catalog_stamp": binding.get("catalog_stamp"),
        "cases": internal_cases,
        "suite": suite.model_dump(mode="json"),
    }
    request_hash = _request_hash(frozen)
    phrase = (
        f"RUN {suite.id[:8]} REVISION {suite.revision} "
        f"{suite.definition_hash[:12]}"
    )
    record = {
        **frozen,
        "id": preflight_id,
        "request_hash": request_hash,
        "expires_at": expires_at,
        "session_id": session_id,
        "connection_params": info["params"],
        "safe": safe,
    }
    with _lock:
        _cleanup()
        _records[preflight_id] = record
    sp_regression_store.audit(
        identity["key"],
        "preflight",
        "passed" if safe else "blocked",
        suite_id=suite.id,
    )
    return RegressionPreflight.model_validate(
        {
            "preflight_id": preflight_id,
            "suite_id": suite.id,
            "suite_revision": suite.revision,
            "definition_hash": suite.definition_hash,
            "environment": environment,
            "safe_to_run": safe,
            "expires_at": expires_at.isoformat(),
            "confirmation_phrase": phrase,
            "estimated_seconds": min(
                sum(item["estimated_seconds"] for item in case_results), 1800
            ),
            "cases": case_results,
            "diagnostics": diagnostics,
            "rollback_notice": (
                "Rollback is verified after every case, but cannot undo external "
                "systems, sequences/identity allocation, server/session state, "
                "or separately committed effects."
            ),
        }
    )


def _get(preflight_id: str, principal_key: str) -> dict[str, Any]:
    with _lock:
        _cleanup()
        record = _records.get(preflight_id)
    if (
        record is None
        or record["principal_key"] != principal_key
        or record["expires_at"] < _now()
    ):
        raise service.RegressionError(
            409,
            "REGRESSION_PREFLIGHT_EXPIRED",
            "The regression preflight expired. Run it again.",
        )
    return record


def confirm(
    session_id: str, preflight_id: str, phrase: str
) -> RegressionConfirmation:
    identity, _info, _binding = service.require(session_id)
    record = _get(preflight_id, identity["key"])
    expected = (
        f"RUN {record['suite_id'][:8]} REVISION {record['suite_revision']} "
        f"{record['definition_hash'][:12]}"
    )
    if not hmac.compare_digest(phrase.strip(), expected):
        raise service.RegressionError(
            409,
            "REGRESSION_CONFIRMATION_MISMATCH",
            "The confirmation phrase does not match the exact suite revision.",
        )
    if not record["safe"]:
        raise service.RegressionError(
            409,
            "REGRESSION_PREFLIGHT_BLOCKED",
            "The suite has blocking preflight diagnostics.",
        )
    token = secrets.token_urlsafe(32)
    expires_at = min(record["expires_at"], _now() + timedelta(minutes=5))
    sp_regression_store.save_confirmation(
        _token_hash(token),
        preflight_id,
        identity["key"],
        record["request_hash"],
        expires_at.isoformat(),
    )
    return RegressionConfirmation(token=token, expires_at=expires_at.isoformat())


def consume(
    session_id: str, preflight_id: str, token: str
) -> dict[str, Any]:
    identity, info, binding = service.require(session_id)
    record = _get(preflight_id, identity["key"])
    if not record["safe"]:
        raise service.RegressionError(
            409, "REGRESSION_PREFLIGHT_BLOCKED", "The suite preflight is blocked."
        )
    if str(binding["environment"]) in {"production", "unclassified"}:
        raise service.RegressionError(
            403,
            "REGRESSION_ENVIRONMENT_PROHIBITED",
            "Regression execution is limited to classified non-production environments.",
        )
    current = service.get_suite(session_id, record["suite_id"])
    if (
        current.revision != record["suite_revision"]
        or current.definition_hash != record["definition_hash"]
        or str(info["server"]) != record["server"]
        or str(info["database"]) != record["database"]
    ):
        raise service.RegressionError(
            409,
            "REGRESSION_PREFLIGHT_STALE",
            "Suite revision, source, server, or database changed after preflight.",
        )
    if not sp_regression_store.consume_confirmation(
        _token_hash(token),
        preflight_id,
        identity["key"],
        record["request_hash"],
    ):
        raise service.RegressionError(
            409,
            "REGRESSION_CONFIRMATION_INVALID",
            "A valid unused regression confirmation is required.",
        )
    return record
