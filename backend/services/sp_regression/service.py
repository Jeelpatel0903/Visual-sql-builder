"""Owner-scoped suite lifecycle and immutable revision handling."""
from __future__ import annotations

import hashlib
import sqlite3
import uuid
from typing import Any

from database import sp_regression_store
from models.sp_regression import (
    RegressionDuplicateRequest,
    RegressionSuiteCreate,
    RegressionSuiteDetail,
    RegressionSuiteStatusRequest,
    RegressionSuiteSummary,
    RegressionSuiteUpdate,
)
from services import feature_access_service, schema_service, scope_binding_service
from services.connection_service import sessions


class RegressionError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def require(
    session_id: str,
) -> tuple[dict[str, str], dict[str, Any], dict[str, Any]]:
    try:
        feature_access_service.require_feature(session_id, "sp_regression_testing")
        feature_access_service.require_feature(session_id, "sp_profiler")
        identity = feature_access_service.resolve_identity(session_id)
        info, binding = scope_binding_service.resolve_scope(
            session_id, identity=identity
        )
        return identity, info, binding
    except PermissionError as exc:
        raise RegressionError(
            403,
            "SP_REGRESSION_DISABLED",
            "SP Regression Testing and Stored Procedure Profiler must both be enabled.",
        ) from exc
    except KeyError as exc:
        raise RegressionError(
            401, "DATABASE_SESSION_EXPIRED", "The database session expired."
        ) from exc
    except ValueError as exc:
        raise RegressionError(
            409,
            "REGRESSION_BINDING_UNAVAILABLE",
            "The server/database binding is unavailable.",
        ) from exc


def _map_store(exc: Exception) -> RegressionError:
    if isinstance(exc, sp_regression_store.RegressionConflict):
        return RegressionError(
            409,
            "STALE_REGRESSION_REVISION",
            "This suite changed after it was opened. Reload it before saving.",
        )
    if isinstance(exc, sp_regression_store.RegressionLimitReached):
        return RegressionError(409, "REGRESSION_LIMIT_REACHED", str(exc))
    if isinstance(exc, sp_regression_store.RegressionCorrupt):
        return RegressionError(
            409,
            "REGRESSION_PAYLOAD_CORRUPT",
            "Encrypted suite data failed its integrity check.",
        )
    if isinstance(exc, sp_regression_store.RegressionStoreError):
        return RegressionError(409, "REGRESSION_STATE_CONFLICT", str(exc))
    if isinstance(exc, sqlite3.Error):
        return RegressionError(
            500,
            "REGRESSION_STORAGE_ERROR",
            "Regression storage could not complete the operation.",
        )
    return RegressionError(
        500,
        "REGRESSION_OPERATION_FAILED",
        "The regression operation could not be completed safely.",
    )


def _normalize_payload(
    session_id: str, body: RegressionSuiteCreate
) -> dict[str, Any]:
    payload = body.model_dump(mode="json")
    source = payload["source"]
    if source["kind"] == "draft":
        definition = str(source.get("sql") or "")
    else:
        try:
            with sessions.connection_scope(session_id) as connection:
                fetched = schema_service.fetch_sp_definition(
                    connection, str(source["object_name"])
                )
            definition = str(fetched["definition"])
        except Exception as exc:
            raise RegressionError(
                422,
                "PROCEDURE_DEFINITION_UNAVAILABLE",
                "The selected stored-procedure definition could not be loaded.",
            ) from exc
    definition_hash = hashlib.sha256(definition.encode("utf-8")).hexdigest()
    supplied_hash = str(source.get("definition_hash") or "")
    if supplied_hash and supplied_hash != definition_hash:
        raise RegressionError(
            409,
            "PROCEDURE_DEFINITION_CHANGED",
            "The procedure definition changed before the suite was saved.",
        )
    source["definition_hash"] = definition_hash
    payload["definition_hash"] = definition_hash
    seen_names: set[str] = set()
    for case in payload["cases"]:
        case["id"] = str(case.get("id") or uuid.uuid4())
        folded = str(case["name"]).casefold()
        if folded in seen_names:
            raise RegressionError(
                422,
                "DUPLICATE_CASE_NAME",
                "Case names must be unique within a suite.",
            )
        seen_names.add(folded)
        for assertion in case.get("assertions") or []:
            assertion["id"] = str(assertion.get("id") or uuid.uuid4())
    return payload


def _summary(item: dict[str, Any]) -> RegressionSuiteSummary:
    source = item["source"]
    return RegressionSuiteSummary.model_validate(
        {
            **item,
            "source_kind": source["kind"],
            "object_name": (
                source.get("object_name")
                or source.get("filename")
                or "Encrypted draft"
            ),
        }
    )


def _detail(item: dict[str, Any]) -> RegressionSuiteDetail:
    source = item["source"]
    return RegressionSuiteDetail.model_validate(
        {
            **item,
            "source_kind": source["kind"],
            "object_name": (
                source.get("object_name")
                or source.get("filename")
                or "Encrypted draft"
            ),
        }
    )


def list_suites(session_id: str) -> list[RegressionSuiteSummary]:
    identity, _info, binding = require(session_id)
    try:
        return [
            _summary(item)
            for item in sp_regression_store.list_suites(
                identity["key"], str(binding["server_key"])
            )
        ]
    except Exception as exc:
        raise _map_store(exc) from exc


def get_suite(session_id: str, suite_id: str) -> RegressionSuiteDetail:
    identity, _info, binding = require(session_id)
    try:
        item = sp_regression_store.get_suite(
            suite_id, identity["key"], str(binding["server_key"])
        )
    except Exception as exc:
        raise _map_store(exc) from exc
    if item is None:
        raise RegressionError(404, "REGRESSION_SUITE_NOT_FOUND", "Suite not found.")
    return _detail(item)


def create_suite(
    session_id: str, body: RegressionSuiteCreate
) -> RegressionSuiteDetail:
    identity, _info, binding = require(session_id)
    payload = _normalize_payload(session_id, body)
    try:
        item = sp_regression_store.create_suite(
            identity["key"], str(binding["server_key"]), payload
        )
        sp_regression_store.audit(
            identity["key"], "suite_created", "completed", suite_id=item["id"]
        )
        return _detail(item)
    except RegressionError:
        raise
    except Exception as exc:
        raise _map_store(exc) from exc


def update_suite(
    session_id: str, suite_id: str, body: RegressionSuiteUpdate
) -> RegressionSuiteDetail:
    identity, _info, binding = require(session_id)
    payload = _normalize_payload(
        session_id,
        RegressionSuiteCreate.model_validate(
            body.model_dump(exclude={"expected_revision"}, mode="python")
        ),
    )
    try:
        item = sp_regression_store.update_suite(
            suite_id,
            identity["key"],
            str(binding["server_key"]),
            body.expected_revision,
            payload,
        )
        if item is None:
            raise RegressionError(
                404, "REGRESSION_SUITE_NOT_FOUND", "Suite not found."
            )
        sp_regression_store.audit(
            identity["key"], "suite_updated", "completed", suite_id=suite_id
        )
        return _detail(item)
    except RegressionError:
        raise
    except Exception as exc:
        raise _map_store(exc) from exc


def set_status(
    session_id: str, suite_id: str, body: RegressionSuiteStatusRequest
) -> RegressionSuiteDetail:
    identity, _info, binding = require(session_id)
    try:
        item = sp_regression_store.set_status(
            suite_id,
            identity["key"],
            str(binding["server_key"]),
            body.expected_revision,
            body.status,
        )
        if item is None:
            raise RegressionError(
                404, "REGRESSION_SUITE_NOT_FOUND", "Suite not found."
            )
        return _detail(item)
    except RegressionError:
        raise
    except Exception as exc:
        raise _map_store(exc) from exc


def duplicate_suite(
    session_id: str, suite_id: str, body: RegressionDuplicateRequest
) -> RegressionSuiteDetail:
    existing = get_suite(session_id, suite_id)
    payload = existing.model_dump(
        exclude={
            "id",
            "revision",
            "status",
            "source_kind",
            "object_name",
            "definition_hash",
            "case_count",
            "created_at",
            "updated_at",
        },
        mode="python",
    )
    payload["name"] = body.name
    # A personal duplicate stays in the same owner scope and may retain its
    # encrypted secrets. Any future team-copy path must clear them explicitly.
    return create_suite(session_id, RegressionSuiteCreate.model_validate(payload))


def delete_suite(
    session_id: str, suite_id: str, expected_revision: int
) -> None:
    identity, _info, binding = require(session_id)
    try:
        if not sp_regression_store.delete_suite(
            suite_id,
            identity["key"],
            str(binding["server_key"]),
            expected_revision,
        ):
            raise RegressionError(
                404, "REGRESSION_SUITE_NOT_FOUND", "Suite not found."
            )
        sp_regression_store.audit(
            identity["key"], "suite_deleted", "completed", suite_id=suite_id
        )
    except RegressionError:
        raise
    except Exception as exc:
        raise _map_store(exc) from exc
