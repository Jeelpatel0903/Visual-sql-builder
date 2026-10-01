"""Profiler capability, policy, preflight, and approval service."""
from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import hmac
import json
import math
import re
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import pyodbc

from config import get_settings
from database import profiler_store
from models.profiler import (
    CapabilityReport,
    ConfirmationResponse,
    PreflightRequest,
    PreflightResult,
    ProfilerSettings,
)
from services import feature_access_service, schema_service
from services.connection_service import sessions
from services.sp_profiler import parser
from services.sp_profiler.sqlserver_provider import SqlServerProfilerProvider

_provider = SqlServerProfilerProvider()
_lock = threading.RLock()
_preflights: dict[str, dict[str, Any]] = {}
_PREFLIGHT_MINUTES = 5
_MAX_PARAMETER_VALUE = 2_000_000


class ProfilerPolicyError(PermissionError):
    pass


class ProfilerPreflightError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _session_hash(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _request_hash(
    *,
    session_id: str,
    database: str,
    environment: str,
    source: str,
    object_name: str,
    source_kind: str,
    parameters: list[dict[str, Any]],
    execution_mode: str,
    requested_tier: str,
) -> str:
    canonical = json.dumps(
        {
            "session_hash": _session_hash(session_id),
            "database": database,
            "environment": environment,
            "source": source,
            "object_name": object_name,
            "source_kind": source_kind,
            "parameters": parameters,
            "execution_mode": execution_mode,
            "requested_tier": requested_tier,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    key = hashlib.sha256(get_settings().encryption_key.encode("utf-8")).digest()
    return hmac.new(key, canonical, hashlib.sha256).hexdigest()


def parameter_fingerprint(parameters: list[dict[str, Any]]) -> str:
    canonical = json.dumps(
        parameters,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    key = hashlib.sha256(
        (get_settings().encryption_key + "\0profiler-parameters").encode("utf-8")
    ).digest()
    return hmac.new(key, canonical, hashlib.sha256).hexdigest()


def masked_parameters(
    values: list[dict[str, Any]], definitions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    by_name = {str(item.get("name", "")).casefold(): item for item in definitions}
    output: list[dict[str, Any]] = []
    for item in values:
        name = str(item["name"])
        definition = by_name.get(name.casefold(), {})
        value = item.get("value")
        if isinstance(value, list):
            display = f"•••• ({len(value)} row/value item(s))"
        elif value is None:
            display = "NULL"
        else:
            display = "••••"
        output.append(
            {
                "name": name,
                "data_type": definition.get("data_type", "unknown"),
                "display_value": display,
                "is_output": bool(definition.get("is_output")),
            }
        )
    return output


def _coerce_parameter_value(
    definition: dict[str, Any],
    value: Any,
    *,
    label: Optional[str] = None,
) -> Any:
    """Validate and convert JSON input using catalog/ScriptDOM SQL types."""

    name = label or str(definition.get("name") or "parameter")
    columns = list(definition.get("table_columns") or [])
    if columns:
        if not isinstance(value, list):
            raise ValueError(f"{name} must be a JSON array of table rows.")
        if len(value) > 100_000:
            raise ValueError(f"{name} exceeds the 100,000-row TVP safety limit.")
        output: list[dict[str, Any]] = []
        column_names = {str(column["name"]) for column in columns}
        for row_index, row in enumerate(value, start=1):
            if isinstance(row, dict):
                unknown = set(str(key) for key in row) - column_names
                if unknown:
                    raise ValueError(
                        f"{name} row {row_index} contains unknown column(s): "
                        + ", ".join(sorted(unknown))
                    )
                raw = [row.get(column["name"]) for column in columns]
                supplied = {str(key) for key in row}
            elif isinstance(row, (list, tuple)):
                if len(row) != len(columns):
                    raise ValueError(
                        f"{name} row {row_index} must contain {len(columns)} values."
                    )
                raw = list(row)
                supplied = column_names
            else:
                raise ValueError(f"{name} row {row_index} must be an object or array.")
            converted: dict[str, Any] = {}
            for column, cell in zip(columns, raw):
                column_name = str(column["name"])
                if (
                    column_name not in supplied
                    and not bool(column.get("nullable", True))
                ):
                    raise ValueError(
                        f"{name} row {row_index} is missing non-null column {column_name}."
                    )
                if cell is None and not bool(column.get("nullable", True)):
                    raise ValueError(
                        f"{name} row {row_index} column {column_name} does not allow NULL."
                    )
                converted[column_name] = _coerce_parameter_value(
                    {**column, "table_columns": []},
                    cell,
                    label=f"{name} row {row_index} column {column_name}",
                )
            output.append(converted)
        return output

    if value is None:
        return None
    data_type = str(
        definition.get("binding_type") or definition.get("data_type") or ""
    )
    base = data_type.replace("[", "").replace("]", "").split(".")[-1]
    base = base.split("(", 1)[0].strip().casefold()
    declared = str(definition.get("data_type") or "")
    arguments = re.search(r"\(\s*([^)]*)\)", declared)
    pieces = [
        item.strip().casefold()
        for item in (arguments.group(1).split(",") if arguments else [])
    ]
    max_length = definition.get("max_length")
    if max_length is None and pieces and pieces[0] != "max":
        max_length = int(pieces[0])
    precision = definition.get("precision")
    scale = definition.get("scale")
    if base in {"decimal", "numeric"} and pieces:
        precision = precision if precision is not None else int(pieces[0])
        scale = scale if scale is not None else int(pieces[1]) if len(pieces) > 1 else 0
    try:
        if base == "bit":
            if isinstance(value, bool):
                return value
            normalized = str(value).strip().casefold()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off"}:
                return False
            raise ValueError
        if base in {"tinyint", "smallint", "int", "bigint"}:
            converted = int(str(value).strip())
            bounds = {
                "tinyint": (0, 255),
                "smallint": (-32_768, 32_767),
                "int": (-2_147_483_648, 2_147_483_647),
                "bigint": (-9_223_372_036_854_775_808, 9_223_372_036_854_775_807),
            }
            if not bounds[base][0] <= converted <= bounds[base][1]:
                raise ValueError(f"{name} is outside the range for {base}.")
            return converted
        if base in {"decimal", "numeric", "money", "smallmoney"}:
            converted_decimal = decimal.Decimal(str(value).strip())
            _, digits, exponent = converted_decimal.as_tuple()
            fraction_digits = max(0, -exponent)
            integer_digits = max(
                0, len(digits) - fraction_digits + max(0, exponent)
            )
            if scale is not None and fraction_digits > int(scale):
                raise ValueError(f"{name} accepts at most {scale} decimal places.")
            if (
                precision is not None
                and integer_digits + fraction_digits > int(precision)
            ):
                raise ValueError(f"{name} exceeds numeric precision {precision}.")
            return converted_decimal
        if base in {"float", "real"}:
            converted_float = float(str(value).strip())
            if not math.isfinite(converted_float):
                raise ValueError
            return converted_float
        if base == "uniqueidentifier":
            return str(uuid.UUID(str(value).strip()))
        if base == "date":
            return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value).strip())
        if base in {"datetime", "datetime2", "smalldatetime", "datetimeoffset"}:
            return (
                value
                if isinstance(value, dt.datetime)
                else dt.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
            )
        if base == "time":
            return value if isinstance(value, dt.time) else dt.time.fromisoformat(str(value).strip())
        if base in {"binary", "varbinary", "image", "timestamp", "rowversion"}:
            if isinstance(value, bytes):
                converted_bytes = value
            else:
                text = str(value).strip()
                converted_bytes = bytes.fromhex(text[2:] if text.casefold().startswith("0x") else text)
            if max_length is not None and len(converted_bytes) > int(max_length):
                raise ValueError(f"{name} exceeds {max_length} bytes.")
            if len(converted_bytes) > _MAX_PARAMETER_VALUE:
                raise ValueError(f"{name} exceeds the profiler parameter size limit.")
            return converted_bytes
    except (ValueError, TypeError, decimal.InvalidOperation) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith(name):
            raise
        raise ValueError(f"{name} is not valid for SQL type {data_type}.") from exc

    if base in {
        "char", "varchar", "nchar", "nvarchar", "text", "ntext", "xml",
    }:
        converted_text = str(value)
        if max_length is not None and len(converted_text) > int(max_length):
            raise ValueError(f"{name} exceeds the maximum length of {max_length}.")
        if len(converted_text) > _MAX_PARAMETER_VALUE:
            raise ValueError(f"{name} exceeds the profiler parameter size limit.")
        return converted_text
    return value


def settings_for(session_id: str) -> ProfilerSettings:
    identity = feature_access_service.resolve_identity(session_id)
    deployment = get_settings()
    defaults = ProfilerSettings(
        enabled=True,
        max_execution_seconds=deployment.sp_profiler_max_execution_seconds,
        retention_days=deployment.sp_profiler_history_retention_days,
        max_history_runs=deployment.sp_profiler_history_max_runs,
        max_captured_statements=deployment.sp_profiler_max_statements,
        max_plan_bytes=deployment.sp_profiler_max_plan_bytes,
        sample_interval_ms=deployment.sp_profiler_sample_interval_ms,
    )
    saved = profiler_store.load_settings(identity["key"])
    if saved:
        defaults = ProfilerSettings.model_validate({**defaults.model_dump(), **saved})
    defaults.max_execution_seconds = min(
        defaults.max_execution_seconds, deployment.sp_profiler_max_execution_seconds
    )
    defaults.retention_days = min(
        defaults.retention_days, deployment.sp_profiler_history_retention_days
    )
    defaults.max_history_runs = min(
        defaults.max_history_runs, deployment.sp_profiler_history_max_runs
    )
    defaults.max_captured_statements = min(
        defaults.max_captured_statements, deployment.sp_profiler_max_statements
    )
    defaults.max_plan_bytes = min(
        defaults.max_plan_bytes, deployment.sp_profiler_max_plan_bytes
    )
    defaults.sample_interval_ms = max(
        defaults.sample_interval_ms, deployment.sp_profiler_sample_interval_ms
    )
    defaults.mask_parameter_values = True
    defaults.collect_row_counts = True
    defaults.rollback_first = True
    return defaults


def save_settings(session_id: str, value: ProfilerSettings) -> ProfilerSettings:
    identity = feature_access_service.resolve_identity(session_id)
    role = profiler_store.role_for(
        identity["key"], identity["display_name"], identity.get("database_user", "")
    )
    if role != "profiler_admin":
        # Users may save their own capture preferences but not exceed deployment caps.
        value.enabled = bool(value.enabled)
    deployment = get_settings()
    value.max_execution_seconds = min(
        value.max_execution_seconds, deployment.sp_profiler_max_execution_seconds
    )
    value.retention_days = min(
        value.retention_days, deployment.sp_profiler_history_retention_days
    )
    value.max_history_runs = min(
        value.max_history_runs, deployment.sp_profiler_history_max_runs
    )
    value.max_captured_statements = min(
        value.max_captured_statements, deployment.sp_profiler_max_statements
    )
    value.max_plan_bytes = min(
        value.max_plan_bytes, deployment.sp_profiler_max_plan_bytes
    )
    value.sample_interval_ms = max(
        value.sample_interval_ms, deployment.sp_profiler_sample_interval_ms
    )
    value.mask_parameter_values = True
    value.collect_row_counts = True
    value.rollback_first = True
    profiler_store.save_settings(identity["key"], value.model_dump(mode="json"))
    return value


def role_for(session_id: str) -> str:
    identity = feature_access_service.resolve_identity(session_id)
    return profiler_store.role_for(
        identity["key"], identity["display_name"], identity.get("database_user", "")
    )


def require_role(session_id: str, *allowed: str) -> str:
    role = role_for(session_id)
    if role not in allowed:
        raise ProfilerPolicyError(
            f"This action requires one of these profiler roles: {', '.join(allowed)}."
        )
    return role


def _require_feature(session_id: str) -> None:
    if not get_settings().sp_profiler_enabled:
        raise ProfilerPolicyError(
            "Stored Procedure Profiler is disabled by deployment policy."
        )
    feature_access_service.require_feature(session_id, "sp_profiler")
    if not settings_for(session_id).enabled:
        raise ProfilerPolicyError(
            "Stored Procedure Profiler is disabled in your profiler settings."
        )


def capabilities(session_id: str) -> dict[str, Any]:
    _require_feature(session_id)
    with sessions.connection_scope(session_id) as connection:
        report = _provider.discover_capabilities(connection)
    return CapabilityReport.model_validate(report).model_dump(mode="json")


def _catalog_source(
    session_id: str, object_name: str
) -> tuple[str, str, list[dict[str, Any]], dict[str, Any]]:
    with sessions.connection_scope(session_id) as connection:
        definition = schema_service.fetch_sp_definition(connection, object_name)
        full_name = f"{definition['schema']}.{definition['name']}"
        parameters = _provider.parameter_metadata(connection, full_name)
        capabilities = _provider.discover_capabilities(connection)
        cursor = connection.cursor()
        try:
            allowed = cursor.execute(
                "SELECT COALESCE(HAS_PERMS_BY_NAME(?, 'OBJECT', 'EXECUTE'), 0)",
                (full_name,),
            ).fetchone()
        finally:
            cursor.close()
    capabilities["can_execute_object"] = bool(allowed and allowed[0])
    return str(definition["definition"]), full_name, parameters, capabilities


def _draft_parameter_metadata(
    connection: pyodbc.Connection, parsed: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    cursor = connection.cursor()
    try:
        for item in parsed:
            value = dict(item)
            value["table_columns"] = []
            type_text = str(value.get("data_type", "")).replace("READONLY", "").strip()
            value["binding_type"] = (
                type_text.replace("[", "").replace("]", "").split(".")[-1].split("(", 1)[0]
            )
            type_arguments = re.search(r"\(\s*([^)]*)\)", type_text)
            if type_arguments:
                pieces = [part.strip().casefold() for part in type_arguments.group(1).split(",")]
                if pieces[0] != "max":
                    if value["binding_type"].casefold() in {"decimal", "numeric"}:
                        value["precision"] = int(pieces[0])
                        value["scale"] = int(pieces[1]) if len(pieces) > 1 else 0
                    else:
                        value["max_length"] = int(pieces[0])
            match = re.fullmatch(
                r"(?:\[?([A-Za-z0-9_]+)\]?\.)?\[?([A-Za-z0-9_]+)\]?",
                type_text,
            )
            if match:
                schema, name = match.group(1) or "dbo", match.group(2)
                rows = cursor.execute(
                    """SELECT c.name, ts.name, t.name, c.max_length,
                              c.precision, c.scale, c.is_nullable,
                              TYPE_NAME(t.system_type_id)
                       FROM sys.table_types tt
                       JOIN sys.schemas s ON s.schema_id = tt.schema_id
                       JOIN sys.columns c ON c.object_id = tt.type_table_object_id
                       JOIN sys.types t ON t.user_type_id = c.user_type_id
                       JOIN sys.schemas ts ON ts.schema_id = t.schema_id
                       WHERE s.name = ? AND tt.name = ?
                       ORDER BY c.column_id""",
                    (schema, name),
                ).fetchall()
                if rows:
                    value["data_type"] = f"[{schema}].[{name}]"
                    value["table_columns"] = [
                        {
                            "name": str(row[0]),
                            "data_type": _provider._format_type(
                                str(row[1]), str(row[2]), row[3], row[4], row[5]
                            ),
                            "nullable": bool(row[6]),
                            "max_length": _provider._declared_length(
                                str(row[2]), row[3]
                            ),
                            "precision": int(row[4]) if row[4] is not None else None,
                            "scale": int(row[5]) if row[5] is not None else None,
                            "binding_type": str(row[7] or row[2]),
                        }
                        for row in rows
                    ]
            output.append(value)
    finally:
        cursor.close()
    return output


def preflight(session_id: str, request: PreflightRequest) -> PreflightResult:
    _require_feature(session_id)
    profiler_settings = settings_for(session_id)
    info = sessions.get(session_id)
    identity = feature_access_service.resolve_identity(session_id)
    environment = str(info.get("environment", "unclassified"))
    diagnostics: list[dict[str, Any]] = []
    if environment == "unclassified":
        diagnostics.append(
            {
                "code": "ENVIRONMENT_UNCLASSIFIED",
                "severity": "error",
                "message": "Classify this connection profile before profiling.",
                "remediation": "Edit the connection and select Development, Test, Staging, or Production.",
            }
        )

    source_kind = request.source.kind
    if source_kind == "catalog":
        source, object_name, parameter_definitions, internal_capabilities = _catalog_source(
            session_id, str(request.source.object_name)
        )
        if not internal_capabilities.get("can_execute_object"):
            diagnostics.append(
                {
                    "code": "EXECUTE_PERMISSION_REQUIRED",
                    "severity": "error",
                    "message": f"EXECUTE permission is required for {object_name}.",
                    "remediation": "Ask a database administrator to grant only the required procedure permission.",
                }
            )
    else:
        source = str(request.source.sql or "")
        object_name = str(request.source.object_name or request.source.filename or "draft")
        with sessions.connection_scope(session_id) as connection:
            internal_capabilities = _provider.discover_capabilities(connection)
        parameter_definitions = []

    definition_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if (
        request.source.definition_hash
        and not hmac.compare_digest(request.source.definition_hash, definition_hash)
    ):
        diagnostics.append(
            {
                "code": "DEFINITION_CHANGED",
                "severity": "error",
                "message": "The stored procedure definition changed after it was selected.",
                "remediation": "Reload the current definition and preflight again.",
            }
        )

    temporary_name = (
        "#vsbp_" + uuid.uuid4().hex[:24] if source_kind == "draft" else None
    )
    parsed = parser.analyze(
        source,
        object_name,
        temporary_name=temporary_name,
        server_major_version=internal_capabilities.get("server_major_version"),
    )
    diagnostics.extend(
        {
            "code": item.get("code", "PARSER_DIAGNOSTIC"),
            "severity": item.get("severity", "warning"),
            "message": item.get("message", "Profiler validation diagnostic."),
            "remediation": item.get("remediation", ""),
            "statement_id": None,
            "span": item.get("span"),
        }
        for item in parsed.get("diagnostics", [])
    )
    if source_kind == "draft":
        object_name = str(parsed.get("object_name") or object_name)
        with sessions.connection_scope(session_id) as connection:
            parameter_definitions = _draft_parameter_metadata(
                connection, list(parsed.get("parameters") or [])
            )
        if not internal_capabilities["execute_draft"]["available"]:
            diagnostics.append(
                {
                    "code": "DRAFT_EXECUTION_PERMISSION_REQUIRED",
                    "severity": "error",
                    "message": internal_capabilities["execute_draft"]["reason"],
                    "remediation": "Profile a deployed procedure or request CREATE PROCEDURE permission.",
                }
            )
    else:
        parsed_parameters = {
            str(item.get("name") or "").casefold(): item
            for item in list(parsed.get("parameters") or [])
        }
        parameter_definitions = [
            {
                **definition,
                "has_default": bool(
                    parsed_parameters.get(
                        str(definition["name"]).casefold(), {}
                    ).get("has_default", definition.get("has_default"))
                ),
                "default": parsed_parameters.get(
                    str(definition["name"]).casefold(), {}
                ).get("default", definition.get("default")),
                "is_output": bool(
                    parsed_parameters.get(
                        str(definition["name"]).casefold(), {}
                    ).get("is_output", definition.get("is_output"))
                ),
                "is_readonly": bool(
                    parsed_parameters.get(
                        str(definition["name"]).casefold(), {}
                    ).get("is_readonly", definition.get("is_readonly"))
                ),
                "required": not bool(
                    parsed_parameters.get(
                        str(definition["name"]).casefold(), {}
                    ).get("has_default", definition.get("has_default"))
                ),
            }
            for definition in parameter_definitions
        ]
    supplied: dict[str, Any] = {}
    for value in request.parameters:
        key = value.name.casefold()
        if key in supplied:
            diagnostics.append(
                {
                    "code": "DUPLICATE_PARAMETER",
                    "severity": "error",
                    "message": f"Parameter {value.name} was provided more than once.",
                    "remediation": "Provide each procedure parameter once.",
                }
            )
        supplied[key] = value.value
    defined = {str(item["name"]).casefold(): item for item in parameter_definitions}
    for key, definition in defined.items():
        if definition.get("required") and key not in supplied:
            diagnostics.append(
                {
                    "code": "MISSING_PARAMETER",
                    "severity": "error",
                    "message": f"Required parameter {definition['name']} is missing.",
                    "remediation": "Enter a value with the declared SQL Server data type.",
                }
            )
    for key in supplied:
        if key not in defined:
            diagnostics.append(
                {
                    "code": "UNKNOWN_PARAMETER",
                    "severity": "error",
                    "message": f"Parameter {key} is not declared by this procedure.",
                    "remediation": "Remove the parameter or reload the procedure definition.",
                }
            )
    coerced: dict[str, Any] = {}
    for key, value in supplied.items():
        definition = defined.get(key)
        if definition is None:
            continue
        try:
            coerced[key] = _coerce_parameter_value(definition, value)
        except ValueError as exc:
            diagnostics.append(
                {
                    "code": "INVALID_PARAMETER_VALUE",
                    "severity": "error",
                    "message": str(exc),
                    "remediation": "Enter a value that matches the catalog/parser-derived SQL type.",
                }
            )

    if (
        internal_capabilities.get("platform") == "sqlserver"
        and int(internal_capabilities.get("server_major_version") or 0) < 15
    ):
        diagnostics.append(
            {
                "code": "SQL_SERVER_VERSION_UNSUPPORTED",
                "severity": "error",
                "message": "Stored Procedure Profiler requires SQL Server 2019 or newer.",
                "remediation": "Use SQL Server 2019+, Azure SQL Database, or Azure SQL Managed Instance.",
            }
        )
    role = profiler_store.role_for(
        identity["key"], identity["display_name"], identity.get("database_user", "")
    )
    if request.execution_mode == "commit":
        if not get_settings().sp_profiler_allow_commit:
            diagnostics.append(
                {
                    "code": "COMMIT_DISABLED",
                    "severity": "error",
                    "message": "Committed profiler executions are disabled by deployment policy.",
                    "remediation": "Use rollback mode or ask an administrator to enable approved commits.",
                }
            )
        if role not in {"profiler_operator", "profiler_admin"}:
            diagnostics.append(
                {
                    "code": "COMMIT_ROLE_REQUIRED",
                    "severity": "error",
                    "message": "Committed execution requires the profiler_operator or profiler_admin role.",
                    "remediation": "Use rollback mode or request the least-privileged required role.",
                }
            )

    rollback_available = bool(parsed.get("rollback_available"))
    if request.execution_mode == "rollback" and not rollback_available:
        diagnostics.append(
            {
                "code": "ROLLBACK_NOT_GUARANTEED",
                "severity": "error",
                "message": "This procedure can control transactions, run dynamic SQL, or cause non-transactional effects.",
                "remediation": "Use an approved non-production committed run after reviewing every side effect.",
            }
        )
    effective_request_tier = (
        profiler_settings.preferred_tier
        if request.requested_tier == "auto"
        and profiler_settings.preferred_tier != "auto"
        else request.requested_tier
    )
    resolved_tier = _provider.resolve_tier(
        effective_request_tier, internal_capabilities
    )
    if not profiler_settings.collect_actual_plans and resolved_tier != "basic":
        resolved_tier = "basic"
        diagnostics.append(
            {
                "code": "ACTUAL_PLANS_DISABLED",
                "severity": "warning",
                "message": "Actual plan collection is disabled in profiler settings; Basic capture will be used.",
                "remediation": "Enable actual plans in profiler settings to use Plan, Observed, or Full capture.",
            }
        )
    if effective_request_tier != "auto" and resolved_tier != effective_request_tier:
        diagnostics.append(
            {
                "code": "CAPTURE_TIER_DOWNGRADED",
                "severity": "warning",
                "message": f"{effective_request_tier.title()} capture is unavailable; {resolved_tier.title()} will be used.",
                "remediation": "Review the capability report or grant only the documented profiling permissions.",
            }
        )

    safe = bool(parsed.get("success")) and not any(
        item["severity"] == "error" for item in diagnostics
    )
    request_parameter_values = [
        {"name": item.name, "value": item.value} for item in request.parameters
    ]
    parameter_values = [
        {
            "name": item.name,
            "value": coerced.get(item.name.casefold(), item.value),
        }
        for item in request.parameters
    ]
    request_hash = _request_hash(
        session_id=session_id,
        database=str(info["database"]),
        environment=environment,
        source=source,
        object_name=object_name,
        source_kind=source_kind,
        parameters=request_parameter_values,
        execution_mode=request.execution_mode,
        requested_tier=request.requested_tier,
    )
    preflight_id = str(uuid.uuid4())
    expires = _now() + timedelta(minutes=_PREFLIGHT_MINUTES)
    confirmation_required = request.execution_mode == "commit"
    phrase = (
        f"PRODUCTION {info['database']} {object_name}"
        if environment == "production"
        else f"COMMIT {info['database']} {object_name}"
    ) if confirmation_required else None
    record = {
        "id": preflight_id,
        "expires_at": expires,
        "request_hash": request_hash,
        "session_hash": _session_hash(session_id),
        "principal_key": identity["key"],
        "principal_display": identity["display_name"],
        "server": str(info["server"]),
        "database": str(info["database"]),
        "environment": environment,
        "object_name": object_name,
        "source_kind": source_kind,
        "source": source,
        "definition_hash": definition_hash,
        "parameter_definitions": parameter_definitions,
        "parameter_values": parameter_values,
        "execution_mode": request.execution_mode,
        "requested_tier": request.requested_tier,
        "resolved_tier": resolved_tier,
        "capabilities": internal_capabilities,
        "statements": list(parsed.get("statements") or []),
        "offset_map": list(parsed.get("offset_map") or []),
        "temporary_name": temporary_name,
        "temporary_source": parsed.get("rewritten_source"),
        "confirmation_required": confirmation_required,
        "confirmation_phrase": phrase,
        "safe": safe,
    }
    with _lock:
        _cleanup_preflights()
        _preflights[preflight_id] = record
    profiler_store.audit(
        principal_key=identity["key"],
        principal_display=identity["display_name"],
        server=str(info["server"]),
        database=str(info["database"]),
        environment=environment,
        action="preflight",
        status="passed" if safe else "blocked",
        detail={
            "capture_tier": resolved_tier,
            "execution_mode": request.execution_mode,
            "source_kind": source_kind,
        },
    )
    return PreflightResult.model_validate(
        {
            "preflight_id": preflight_id,
            "expires_at": expires.isoformat(),
            "request_hash": request_hash,
            "object_name": object_name,
            "source_kind": source_kind,
            "definition_hash": definition_hash,
            "database": info["database"],
            "server": info["server"],
            "environment": environment,
            "safe_to_run": safe,
            "rollback_available": rollback_available,
            "confirmation_required": confirmation_required,
            "confirmation_phrase": phrase,
            "resolved_tier": resolved_tier,
            "capabilities": internal_capabilities,
            "parameters": parameter_definitions,
            "statements": parsed.get("statements", []),
            "offset_map": parsed.get("offset_map", []),
            "diagnostics": diagnostics,
        }
    )


def _cleanup_preflights() -> None:
    now = _now()
    for key in [
        key for key, value in _preflights.items() if value["expires_at"] < now
    ]:
        _preflights.pop(key, None)


def get_preflight(
    session_id: str,
    preflight_id: str,
    request: Optional[PreflightRequest] = None,
) -> dict[str, Any]:
    identity = feature_access_service.resolve_identity(session_id)
    with _lock:
        _cleanup_preflights()
        record = _preflights.get(preflight_id)
    if (
        record is None
        or record["principal_key"] != identity["key"]
        or record["session_hash"] != _session_hash(session_id)
    ):
        raise ProfilerPreflightError("Preflight expired or does not belong to this session.")
    if not record["safe"]:
        raise ProfilerPreflightError("This preflight contains blocking validation errors.")
    if request is not None:
        parameters = [
            {"name": item.name, "value": item.value} for item in request.parameters
        ]
        candidate = _request_hash(
            session_id=session_id,
            database=record["database"],
            environment=record["environment"],
            source=record["source"],
            object_name=record["object_name"],
            source_kind=record["source_kind"],
            parameters=parameters,
            execution_mode=request.execution_mode,
            requested_tier=request.requested_tier,
        )
        if not hmac.compare_digest(candidate, record["request_hash"]):
            raise ProfilerPreflightError(
                "Source, parameters, execution mode, or capture tier changed after preflight."
            )
    return record


def confirm(
    session_id: str, preflight_id: str, phrase: str
) -> ConfirmationResponse:
    record = get_preflight(session_id, preflight_id)
    if not record["confirmation_required"]:
        raise ProfilerPreflightError("This preflight does not require confirmation.")
    if not hmac.compare_digest(phrase.strip(), str(record["confirmation_phrase"])):
        raise ProfilerPreflightError("The confirmation phrase does not match.")
    token = secrets.token_urlsafe(32)
    expires = min(record["expires_at"], _now() + timedelta(minutes=5))
    profiler_store.save_approval(
        token_hash=_token_hash(token),
        preflight_id=preflight_id,
        principal_key=record["principal_key"],
        session_hash=record["session_hash"],
        request_hash=record["request_hash"],
        expires_at=expires.isoformat(),
    )
    return ConfirmationResponse(token=token, expires_at=expires.isoformat())


def consume_confirmation(record: dict[str, Any], token: Optional[str]) -> None:
    if not record["confirmation_required"]:
        return
    if not token or not profiler_store.consume_approval(
        token_hash=_token_hash(token),
        preflight_id=record["id"],
        principal_key=record["principal_key"],
        session_hash=record["session_hash"],
        request_hash=record["request_hash"],
    ):
        raise ProfilerPolicyError(
            "A valid, unused committed-execution confirmation is required."
        )
