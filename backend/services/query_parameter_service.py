"""Feature-gated typed parameter validation, binding, and execution."""
from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import hmac
import json
import math
import uuid
from typing import Any

import pyodbc

from database import parameter_profile_store
from models.query_parameters import (
    ParameterProfileCompatibilityRequest,
    ParameterProfileCompatibilityResponse,
    ParameterProfileCreate,
    ParameterProfileDetail,
    ParameterProfileDuplicateResponse,
    ParameterProfileSummary,
    ParameterProfileUpdate,
    ParserParameterBindingDefinition,
    QueryParameterDefinition,
    QueryParameterDiscoverRequest,
    QueryParameterDiscoveryResponse,
    QueryParameterRunRequest,
    QueryParameterValidateRequest,
    QueryParameterValidationResponse,
    QueryParameterValue,
)
from models.schemas import QueryDocumentDiagnostic
from services import (
    feature_access_service,
    query_document_service,
    query_history_service,
    query_run_service,
    scope_binding_service,
)
from services.connection_service import sessions


class QueryParameterError(RuntimeError):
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


def discover(
    session_id: str,
    request: QueryParameterDiscoverRequest,
) -> QueryParameterDiscoveryResponse:
    try:
        feature_access_service.require_feature(session_id, "query_builder")
        feature_access_service.require_feature(session_id, "query_parameters")
        return query_document_service.discover_parameters(request, session_id)
    except PermissionError as exc:
        raise QueryParameterError(
            403,
            "QUERY_PARAMETERS_DISABLED",
            "Typed Query Parameters are disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise QueryParameterError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except query_document_service.QueryParserUnavailableError as exc:
        raise QueryParameterError(
            503,
            "QUERY_PARAMETER_PARSER_UNAVAILABLE",
            "The T-SQL parser is unavailable, so parameter references cannot be proven.",
            retryable=True,
        ) from exc


def _require(session_id: str) -> None:
    try:
        feature_access_service.require_feature(session_id, "query_builder")
        feature_access_service.require_feature(session_id, "query_parameters")
    except PermissionError as exc:
        raise QueryParameterError(
            403,
            "QUERY_PARAMETERS_DISABLED",
            "Typed Query Parameters are disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise QueryParameterError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc


def _diagnostic(code: str, message: str, remediation: str) -> QueryDocumentDiagnostic:
    return QueryDocumentDiagnostic(
        code=code,
        severity="error",
        blocking=True,
        message=message,
        remediation=remediation,
    )


def _definitions(
    definitions: list[QueryParameterDefinition],
) -> dict[str, QueryParameterDefinition]:
    mapped: dict[str, QueryParameterDefinition] = {}
    for definition in definitions:
        canonical = definition.canonical_name
        if canonical in mapped:
            raise QueryParameterError(
                422,
                "QUERY_PARAMETER_DUPLICATE_DEFINITION",
                f"Parameter {definition.name} is defined more than once.",
            )
        mapped[canonical] = definition
    return mapped


def definition_fingerprint(
    definitions: list[QueryParameterDefinition],
) -> str:
    normalized = [
        {
            "name": definition.canonical_name,
            "type": definition.type.model_dump(mode="json"),
            "nullable": definition.nullable,
            "required": definition.required,
            "sensitive": definition.sensitive,
            "is_list": definition.is_list,
            "revision": definition.definition_revision,
        }
        for definition in sorted(
            definitions, key=lambda item: item.canonical_name
        )
    ]
    encoded = json.dumps(
        normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _profile_scope(session_id: str) -> dict[str, Any]:
    _require(session_id)
    try:
        _info, binding = scope_binding_service.resolve_scope(session_id)
        return binding
    except (KeyError, ValueError) as exc:
        raise QueryParameterError(
            409,
            "QUERY_PARAMETER_PROFILE_BINDING_UNAVAILABLE",
            "The current server and database binding is unavailable.",
            retryable=True,
        ) from exc


def _map_profile_store_error(exc: Exception) -> QueryParameterError:
    if isinstance(exc, parameter_profile_store.ParameterProfileConflict):
        return QueryParameterError(
            409,
            "STALE_PARAMETER_PROFILE_REVISION",
            "This parameter profile changed after it was opened. Reload it before saving.",
        )
    if isinstance(exc, parameter_profile_store.ParameterProfileLimitReached):
        return QueryParameterError(
            409,
            "PARAMETER_PROFILE_LIMIT_REACHED",
            "This query already has 20 personal profiles. Delete one before creating another.",
        )
    if isinstance(exc, parameter_profile_store.ParameterProfileCorrupt):
        return QueryParameterError(
            409,
            "PARAMETER_PROFILE_CORRUPT",
            "The encrypted parameter profile failed its integrity check and was not used.",
        )
    return QueryParameterError(
        500,
        "PARAMETER_PROFILE_STORAGE_ERROR",
        "The parameter profile operation could not be completed safely.",
        retryable=False,
    )


def _validated_profile_payload(
    definitions: list[QueryParameterDefinition],
    values: dict[str, QueryParameterValue],
    submitted_fingerprint: str,
) -> tuple[
    str,
    list[dict[str, Any]],
    dict[str, Any],
    int,
    int,
    int,
]:
    fingerprint = definition_fingerprint(definitions)
    if not hmac.compare_digest(fingerprint, submitted_fingerprint):
        raise QueryParameterError(
            409,
            "PARAMETER_PROFILE_DEFINITION_MISMATCH",
            "The parameter definitions changed before this profile was saved.",
        )
    mapped_definitions = _definitions(definitions)
    mapped_values = _canonical_values(values, mapped_definitions)
    # This conversion is authoritative validation only. Converted values are
    # discarded; the structured submitted form remains the encrypted payload.
    converted, _lengths = _convert_values(
        mapped_definitions, mapped_values, require_values=False
    )
    converted.clear()
    encoded_values = {
        canonical: value.model_dump(mode="json")
        for canonical, value in mapped_values.items()
    }
    encoded = json.dumps(
        encoded_values,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if len(encoded) > 1_000_000:
        raise QueryParameterError(
            413,
            "PARAMETER_PROFILE_TOO_LARGE",
            "The encrypted parameter profile values exceed the 1 MB limit.",
        )
    missing_required = sum(
        1
        for canonical, definition in mapped_definitions.items()
        if definition.required
        and (
            canonical not in mapped_values
            or mapped_values[canonical].state == "unset"
        )
    )
    sensitive_count = sum(
        1
        for canonical, definition in mapped_definitions.items()
        if definition.sensitive
        and canonical in mapped_values
        and mapped_values[canonical].state != "unset"
    )
    return (
        fingerprint,
        [
            definition.model_dump(mode="json")
            for definition in definitions
        ],
        encoded_values,
        len([
            value for value in mapped_values.values()
            if value.state != "unset"
        ]),
        missing_required,
        sensitive_count,
    )


def _profile_detail(
    session_id: str,
    profile_id: str,
) -> ParameterProfileDetail:
    scope = _profile_scope(session_id)
    try:
        stored = parameter_profile_store.get_profile(
            profile_id,
            str(scope["principal_key"]),
            str(scope["server_key"]),
        )
        if stored is None:
            raise QueryParameterError(
                404,
                "PARAMETER_PROFILE_NOT_FOUND",
                "The parameter profile was not found in this principal scope.",
            )
        return ParameterProfileDetail.model_validate(stored)
    except QueryParameterError:
        raise
    except Exception as exc:
        raise _map_profile_store_error(exc) from exc


def list_profiles(
    session_id: str,
    query_artifact_id: str,
) -> list[ParameterProfileSummary]:
    scope = _profile_scope(session_id)
    try:
        return [
            ParameterProfileSummary.model_validate(item)
            for item in parameter_profile_store.list_profiles(
                str(scope["principal_key"]),
                str(scope["server_key"]),
                query_artifact_id,
            )
        ]
    except Exception as exc:
        raise _map_profile_store_error(exc) from exc


def get_profile(
    session_id: str,
    profile_id: str,
) -> ParameterProfileDetail:
    return _profile_detail(session_id, profile_id)


def create_profile(
    session_id: str,
    body: ParameterProfileCreate,
) -> ParameterProfileDetail:
    scope = _profile_scope(session_id)
    prepared = _validated_profile_payload(
        body.definitions, body.values, body.definition_fingerprint
    )
    try:
        result = parameter_profile_store.create_profile(
            principal_key=str(scope["principal_key"]),
            server_key=str(scope["server_key"]),
            database_key=str(scope["database_key"]),
            query_artifact_id=body.query_artifact_id,
            query_revision=body.query_revision,
            definition_fingerprint=prepared[0],
            name=body.name,
            definitions=prepared[1],
            values=prepared[2],
            value_count=prepared[3],
            missing_required_count=prepared[4],
            sensitive_value_count=prepared[5],
        )
        return ParameterProfileDetail.model_validate(result)
    except Exception as exc:
        raise _map_profile_store_error(exc) from exc


def update_profile(
    session_id: str,
    profile_id: str,
    body: ParameterProfileUpdate,
) -> ParameterProfileDetail:
    scope = _profile_scope(session_id)
    prepared = _validated_profile_payload(
        body.definitions, body.values, body.definition_fingerprint
    )
    try:
        result = parameter_profile_store.update_profile(
            profile_id=profile_id,
            principal_key=str(scope["principal_key"]),
            server_key=str(scope["server_key"]),
            expected_revision=body.expected_revision,
            query_revision=body.query_revision,
            definition_fingerprint=prepared[0],
            name=body.name,
            definitions=prepared[1],
            values=prepared[2],
            value_count=prepared[3],
            missing_required_count=prepared[4],
            sensitive_value_count=prepared[5],
        )
        if result is None:
            raise QueryParameterError(
                404,
                "PARAMETER_PROFILE_NOT_FOUND",
                "The parameter profile was not found in this principal scope.",
            )
        return ParameterProfileDetail.model_validate(result)
    except QueryParameterError:
        raise
    except Exception as exc:
        raise _map_profile_store_error(exc) from exc


def delete_profile(
    session_id: str,
    profile_id: str,
    expected_revision: int,
) -> None:
    scope = _profile_scope(session_id)
    try:
        deleted = parameter_profile_store.delete_profile(
            profile_id,
            str(scope["principal_key"]),
            str(scope["server_key"]),
            expected_revision,
        )
        if not deleted:
            raise QueryParameterError(
                404,
                "PARAMETER_PROFILE_NOT_FOUND",
                "The parameter profile was not found in this principal scope.",
            )
    except QueryParameterError:
        raise
    except Exception as exc:
        raise _map_profile_store_error(exc) from exc


def profile_compatibility(
    session_id: str,
    profile_id: str,
    body: ParameterProfileCompatibilityRequest,
) -> ParameterProfileCompatibilityResponse:
    profile = _profile_detail(session_id, profile_id)
    current_fingerprint = definition_fingerprint(body.definitions)
    profile_by_name = {
        definition.canonical_name: definition
        for definition in profile.definitions
    }
    current_by_name = {
        definition.canonical_name: definition
        for definition in body.definitions
    }
    changed = sorted(set(profile_by_name) ^ set(current_by_name))
    incompatible = bool(changed)
    review = False
    for name in sorted(set(profile_by_name) & set(current_by_name)):
        previous = profile_by_name[name]
        current = current_by_name[name]
        if (
            previous.type != current.type
            or previous.is_list != current.is_list
        ):
            incompatible = True
            changed.append(current.name)
        elif (
            previous.nullable != current.nullable
            or previous.required != current.required
            or previous.sensitive != current.sensitive
            or previous.definition_revision != current.definition_revision
        ):
            review = True
            changed.append(current.name)
    changed = sorted(set(changed), key=str.casefold)
    status = (
        "incompatible"
        if incompatible
        else "needs_review"
        if review or current_fingerprint != profile.definition_fingerprint
        else "compatible"
    )
    messages = {
        "compatible": "The profile matches the current parameter definition contract.",
        "needs_review": "The profile can be loaded, but definition policy changes require review before Run.",
        "incompatible": "The profile cannot run with the current parameter names, types, or list semantics.",
    }
    return ParameterProfileCompatibilityResponse(
        profile_id=profile.id,
        profile_revision=profile.revision,
        status=status,
        current_definition_fingerprint=current_fingerprint,
        profile_definition_fingerprint=profile.definition_fingerprint,
        changed_parameters=changed,
        message=messages[status],
    )


def duplicate_profile(
    session_id: str,
    profile_id: str,
    name: str,
) -> ParameterProfileDuplicateResponse:
    profile = _profile_detail(session_id, profile_id)
    sensitive = {
        definition.canonical_name: definition.name
        for definition in profile.definitions
        if definition.sensitive
    }
    retained_values = {
        key: value
        for key, value in profile.values.items()
        if key.casefold().removeprefix("@") not in sensitive
    }
    created = create_profile(
        session_id,
        ParameterProfileCreate(
            name=name,
            query_artifact_id=profile.query_artifact_id,
            query_revision=profile.query_revision,
            definition_fingerprint=profile.definition_fingerprint,
            definitions=profile.definitions,
            values=retained_values,
        ),
    )
    return ParameterProfileDuplicateResponse(
        profile=created,
        cleared_sensitive_parameters=sorted(
            sensitive.values(), key=str.casefold
        ),
    )


def _declaration_type(definition: QueryParameterDefinition) -> str:
    parameter_type = definition.type
    if parameter_type.length is not None:
        return f"{parameter_type.sql_name}({parameter_type.length})"
    if parameter_type.precision is not None:
        return (
            f"{parameter_type.sql_name}"
            f"({parameter_type.precision},{parameter_type.scale})"
        )
    return parameter_type.sql_name


def _declarations(definitions: list[QueryParameterDefinition]) -> str:
    return ", ".join(
        f"{definition.name} {_declaration_type(definition)}"
        for definition in definitions
    )


def _canonical_values(
    values: dict[str, QueryParameterValue],
    definitions: dict[str, QueryParameterDefinition],
) -> dict[str, QueryParameterValue]:
    mapped: dict[str, QueryParameterValue] = {}
    for name, value in values.items():
        canonical = name.strip().removeprefix("@").casefold()
        if canonical not in definitions:
            raise QueryParameterError(
                422,
                "QUERY_PARAMETER_VALUE_UNKNOWN",
                f"Value '{name}' does not match a parameter definition.",
            )
        if canonical in mapped:
            raise QueryParameterError(
                422,
                "QUERY_PARAMETER_VALUE_DUPLICATE",
                f"Parameter {definitions[canonical].name} has duplicate values.",
            )
        mapped[canonical] = value
    return mapped


def _value_error(definition: QueryParameterDefinition, message: str) -> QueryParameterError:
    return QueryParameterError(
        422,
        "QUERY_PARAMETER_VALUE_INVALID",
        f"{definition.name}: {message}",
    )


def _convert_scalar(
    definition: QueryParameterDefinition,
    submitted: QueryParameterValue,
) -> Any:
    if submitted.state == "unset":
        if definition.required:
            raise _value_error(definition, "a value is required")
        return None
    if submitted.state == "null":
        if not definition.nullable:
            raise _value_error(definition, "NULL is not allowed")
        return None
    value = submitted.value
    sql_name = definition.type.sql_name
    try:
        if sql_name in {"varchar", "nvarchar", "char", "nchar"}:
            if not isinstance(value, str):
                raise ValueError("enter text")
            if len(value) > int(definition.type.length or 0):
                raise ValueError(
                    f"text exceeds the configured length {definition.type.length}"
                )
            return value
        if sql_name in {"tinyint", "smallint", "int", "bigint"}:
            if isinstance(value, bool) or not isinstance(value, (int, str)):
                raise ValueError("enter a base-10 integer")
            parsed = int(value)
            bounds = {
                "tinyint": (0, 255),
                "smallint": (-32_768, 32_767),
                "int": (-2_147_483_648, 2_147_483_647),
                "bigint": (-9_223_372_036_854_775_808, 9_223_372_036_854_775_807),
            }[sql_name]
            if not bounds[0] <= parsed <= bounds[1]:
                raise ValueError(f"value is outside the {sql_name} range")
            return parsed
        if sql_name in {"decimal", "numeric", "money", "smallmoney"}:
            if not isinstance(value, (str, int)):
                raise ValueError("enter an exact decimal as text")
            parsed_decimal = decimal.Decimal(str(value))
            if not parsed_decimal.is_finite():
                raise ValueError("decimal must be finite")
            if sql_name in {"decimal", "numeric"}:
                sign, digits, exponent = parsed_decimal.as_tuple()
                del sign
                fractional = max(0, -exponent)
                integer_digits = max(0, len(digits) - fractional)
                precision = int(definition.type.precision or 0)
                scale = int(definition.type.scale or 0)
                if fractional > scale or integer_digits > precision - scale:
                    raise ValueError(
                        f"value does not fit {sql_name}({precision},{scale})"
                    )
            money_bounds = {
                "money": (
                    decimal.Decimal("-922337203685477.5808"),
                    decimal.Decimal("922337203685477.5807"),
                ),
                "smallmoney": (
                    decimal.Decimal("-214748.3648"),
                    decimal.Decimal("214748.3647"),
                ),
            }
            if sql_name in money_bounds:
                lower, upper = money_bounds[sql_name]
                if not lower <= parsed_decimal <= upper:
                    raise ValueError(f"value is outside the {sql_name} range")
            return parsed_decimal
        if sql_name in {"real", "float"}:
            parsed_float = float(value)
            if not math.isfinite(parsed_float):
                raise ValueError("floating-point value must be finite")
            return parsed_float
        if sql_name == "bit":
            if isinstance(value, bool):
                return value
            if value in (0, 1, "0", "1"):
                return bool(int(value))
            if isinstance(value, str) and value.casefold() in {"true", "false"}:
                return value.casefold() == "true"
            raise ValueError("enter true, false, 1, or 0")
        if sql_name == "date":
            return dt.date.fromisoformat(str(value))
        if sql_name == "time":
            return dt.time.fromisoformat(str(value))
        if sql_name in {
            "smalldatetime", "datetime", "datetime2", "datetimeoffset"
        }:
            parsed_datetime = dt.datetime.fromisoformat(
                str(value).replace("Z", "+00:00")
            )
            if sql_name == "datetimeoffset" and parsed_datetime.tzinfo is None:
                raise ValueError("datetimeoffset requires an explicit UTC offset")
            if sql_name != "datetimeoffset" and parsed_datetime.tzinfo is not None:
                raise ValueError(f"{sql_name} must not include a UTC offset")
            return parsed_datetime
        if sql_name == "uniqueidentifier":
            return uuid.UUID(str(value))
        if sql_name in {"binary", "varbinary"}:
            if not isinstance(value, str):
                raise ValueError("enter binary as a hexadecimal string")
            raw = value.removeprefix("0x")
            decoded = bytes.fromhex(raw)
            if len(decoded) > int(definition.type.length or 0):
                raise ValueError(
                    f"binary exceeds the configured length {definition.type.length}"
                )
            return decoded
    except (ValueError, TypeError, decimal.InvalidOperation) as exc:
        # Driver/codec errors can echo the submitted value. Stable diagnostics
        # identify only the owned parameter and expected structured type.
        raise _value_error(
            definition,
            f"the submitted value does not match {sql_name}",
        ) from exc
    raise _value_error(definition, f"type {sql_name} is not supported")


def _convert_values(
    definitions: dict[str, QueryParameterDefinition],
    values: dict[str, QueryParameterValue],
    *,
    require_values: bool,
) -> tuple[dict[str, list[Any]], dict[str, int]]:
    converted: dict[str, list[Any]] = {}
    lengths: dict[str, int] = {}
    for canonical, definition in definitions.items():
        submitted = values.get(canonical)
        if submitted is None:
            if require_values:
                raise _value_error(definition, "a value is required")
            lengths[canonical] = 1
            continue
        if definition.is_list:
            if submitted.state != "value" or not isinstance(submitted.value, list):
                raise _value_error(
                    definition,
                    "list parameters require a non-empty JSON array",
                )
            if not submitted.value:
                raise QueryParameterError(
                    422,
                    "QUERY_PARAMETER_EMPTY_LIST",
                    f"{definition.name}: empty lists are blocked until an explicit semantic policy is selected.",
                )
            if len(submitted.value) > 1_000:
                raise _value_error(definition, "list exceeds the 1,000 marker limit")
            items = [
                _convert_scalar(
                    definition,
                    QueryParameterValue(state="value", value=item),
                )
                for item in submitted.value
            ]
            converted[canonical] = items
            lengths[canonical] = len(items)
        else:
            converted[canonical] = [_convert_scalar(definition, submitted)]
            lengths[canonical] = 1
    return converted, lengths


def _prepare(
    session_id: str,
    request: QueryParameterValidateRequest,
    *,
    require_values: bool,
) -> tuple[
    QueryParameterValidationResponse,
    str,
    list[Any],
]:
    _require(session_id)
    definitions = _definitions(request.definitions)
    values = _canonical_values(request.values, definitions)
    converted, lengths = _convert_values(
        definitions, values, require_values=require_values
    )
    try:
        bound = query_document_service.bind_parameters(
            sql=request.sql,
            definitions=[
                ParserParameterBindingDefinition(
                    name=definition.name,
                    kind="list" if definition.is_list else "scalar",
                    list_length=lengths.get(canonical, 1),
                )
                for canonical, definition in definitions.items()
            ],
            session_id=session_id,
            consistency_mode=request.consistency_mode,
        )
    except query_document_service.QueryParserUnavailableError as exc:
        raise QueryParameterError(
            503,
            "QUERY_PARAMETER_PARSER_UNAVAILABLE",
            "The T-SQL parser is unavailable, so marker binding cannot be proven.",
            retryable=True,
        ) from exc
    fingerprint = definition_fingerprint(request.definitions)
    if (
        not bound.success
        or not bound.semantic_equivalence
        or any(item.blocking for item in bound.diagnostics)
    ):
        return (
            QueryParameterValidationResponse(
                success=False,
                source_hash=bound.source_hash,
                definition_fingerprint=fingerprint,
                evidence_status="unresolved",
                marker_count=0,
                diagnostics=bound.diagnostics,
            ),
            request.sql,
            [],
        )

    ordered_values: list[Any] = []
    if require_values:
        for binding in bound.ordered_bindings:
            items = converted.get(binding.canonical_name)
            if not items:
                raise QueryParameterError(
                    422,
                    "QUERY_PARAMETER_VALUE_MISSING",
                    f"Parameter @{binding.canonical_name} requires a value.",
                )
            index = binding.list_index or 0
            if index >= len(items):
                raise QueryParameterError(
                    422,
                    "QUERY_PARAMETER_BINDING_INVALID",
                    f"Parameter @{binding.canonical_name} binding is inconsistent.",
                )
            ordered_values.append(items[index])

    try:
        with sessions.connection_scope(session_id) as connection:
            output = query_document_service._describe_first_result_set(
                connection,
                request.sql,
                _declarations(request.definitions),
            )
    except KeyError as exc:
        raise QueryParameterError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except pyodbc.Error as exc:
        diagnostic = _diagnostic(
            "QUERY_PARAMETER_DATABASE_VALIDATION_FAILED",
            "SQL Server could not validate the typed parameter definitions.",
            "Review the parameter types and database-reported query issue, then retry.",
        )
        return (
            QueryParameterValidationResponse(
                success=False,
                source_hash=bound.source_hash,
                definition_fingerprint=fingerprint,
                evidence_status="unresolved",
                marker_count=len(bound.ordered_bindings),
                diagnostics=[*bound.diagnostics, diagnostic],
            ),
            request.sql,
            [],
        )
    return (
        QueryParameterValidationResponse(
            success=True,
            source_hash=bound.source_hash,
            definition_fingerprint=fingerprint,
            evidence_status="database_verified",
            marker_count=len(bound.ordered_bindings),
            output_columns=output,
            diagnostics=bound.diagnostics,
        ),
        bound.executable_source,
        ordered_values,
    )


def validate(
    session_id: str,
    request: QueryParameterValidateRequest,
) -> QueryParameterValidationResponse:
    response, _, values = _prepare(
        session_id, request, require_values=False
    )
    # Drop all request-local value references before returning.
    values.clear()
    return response


def run(
    session_id: str,
    request: QueryParameterRunRequest,
) -> dict[str, Any]:
    profile: ParameterProfileDetail | None = None
    effective_request = request
    if request.parameter_profile_id is not None:
        profile = _profile_detail(session_id, request.parameter_profile_id)
        if profile.revision != request.parameter_profile_revision:
            raise QueryParameterError(
                409,
                "STALE_PARAMETER_PROFILE_REVISION",
                "This parameter profile changed after it was selected. Reload it before Run.",
            )
        request_fingerprint = definition_fingerprint(request.definitions)
        if not hmac.compare_digest(
            request_fingerprint, profile.definition_fingerprint
        ):
            raise QueryParameterError(
                409,
                "INCOMPATIBLE_PARAMETER_PROFILE",
                "The selected parameter profile does not match the current definitions.",
            )
        effective_request = request.model_copy(update={
            "values": {
                key: value.model_copy(deep=True)
                for key, value in profile.values.items()
            },
            "parameter_profile_id": None,
            "parameter_profile_revision": None,
        })
    response, executable, values = _prepare(
        session_id, effective_request, require_values=True
    )
    if not response.success:
        raise QueryParameterError(
            422,
            "QUERY_PARAMETER_VALIDATION_FAILED",
            response.diagnostics[0].message
            if response.diagnostics
            else "Typed parameter validation failed.",
        )
    descriptor_context = None
    if feature_access_service.is_enabled(session_id, "result_workbench"):
        info, binding = scope_binding_service.resolve_scope(session_id)
        descriptor_context = {
            "workspace_id": None,
            "workspace_revision": None,
            "source_hash": response.source_hash,
            "binding": binding,
            "context_generation": max(
                1, int(info.get("context_generation", 1))
            ),
            "output_columns": [
                column.model_dump(mode="json")
                for column in response.output_columns
            ],
            "stale_reason": None,
        }
    history_id = query_history_service.begin_capture(
        session_id,
        sql=request.sql,
        consistency_mode=request.consistency_mode,
        parameter_profile_id=profile.id if profile else None,
        parameter_profile_revision=profile.revision if profile else None,
    )
    result = query_run_service.create(
        session_id=session_id,
        sql=executable,
        max_rows=request.max_rows,
        read_only_verified=True,
        descriptor_context=descriptor_context,
        bound_values=values,
        history_id=history_id,
    )
    if profile is not None:
        scope = _profile_scope(session_id)
        try:
            parameter_profile_store.touch_last_used(
                profile.id,
                str(scope["principal_key"]),
                str(scope["server_key"]),
            )
        except Exception:
            # Accepted execution remains valid if non-critical recency metadata
            # cannot be updated.
            pass
    effective_request.values.clear()
    return result
