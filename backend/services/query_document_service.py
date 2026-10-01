"""Lossless Query Builder V2 parsing, edit orchestration, and static validation."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

import pyodbc

from config import get_settings
from models.schemas import (
    QueryDocumentEditRequest,
    QueryDocumentEditResponse,
    QueryFormatRequest,
    QueryFormatResponse,
    QueryDocumentParseRequest,
    QueryDocumentResponse,
    QueryDocumentValidateResponse,
    QueryOutputMetadata,
)
from models.query_parameters import (
    ParserParameterBindingDefinition,
    ParserParameterBindResponse,
    QueryParameterDiscoverRequest,
    QueryParameterDiscoveryResponse,
)
from services.connection_service import sessions


class QueryParserUnavailableError(RuntimeError):
    pass


def _server_context(session_id: Optional[str]) -> tuple[Optional[int], Optional[int]]:
    if not session_id:
        return None, None
    with sessions.connection_scope(session_id) as conn:
        cursor = conn.cursor()
        try:
            row = cursor.execute(
                """
                SELECT
                    TRY_CONVERT(int, SERVERPROPERTY('ProductMajorVersion')),
                    compatibility_level
                FROM sys.databases
                WHERE name = DB_NAME()
                """
            ).fetchone()
        finally:
            cursor.close()
    if row is None:
        return None, None
    return (
        int(row[0]) if row[0] is not None else None,
        int(row[1]) if row[1] is not None else None,
    )


def _parser_request(path: str, body: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    request = urllib.request.Request(
        f"{settings.tsql_parser_url}{path}",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(
            request, timeout=settings.query_parser_timeout_seconds
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as decode_exc:
            raise QueryParserUnavailableError("T-SQL parser returned an invalid error response.") from decode_exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise QueryParserUnavailableError("T-SQL parser service is unavailable.") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise QueryParserUnavailableError("T-SQL parser returned an invalid response.") from exc
    if not isinstance(payload, dict) or "success" not in payload:
        raise QueryParserUnavailableError("T-SQL parser response is missing its status.")
    return payload


def _require_parameter_discovery_contract(payload: dict[str, Any]) -> None:
    document = payload.get("document")
    if isinstance(document, dict) and "parameters" not in document:
        raise QueryParserUnavailableError(
            "The T-SQL parser version does not support parameter discovery."
        )


def _require_performance_discovery_contract(
    payload: dict[str, Any],
) -> None:
    document = payload.get("document")
    if isinstance(document, dict) and "performance_signals" not in document:
        raise QueryParserUnavailableError(
            "The T-SQL parser version does not support performance discovery."
        )


def parse(
    request: QueryDocumentParseRequest,
    *,
    discover_parameters: bool = False,
    discover_performance: bool = False,
) -> QueryDocumentResponse:
    server_major, _ = _server_context(request.session_id)
    payload = _parser_request(
        "/query/parse",
        {
            "source": request.sql,
            "server_major_version": server_major,
            "consistency_mode": request.consistency_mode,
            "discover_parameters": discover_parameters,
            "discover_performance": discover_performance,
        },
    )
    if discover_parameters:
        _require_parameter_discovery_contract(payload)
    if discover_performance:
        _require_performance_discovery_contract(payload)
    return QueryDocumentResponse.model_validate(payload)


def discover_parameters(
    request: QueryParameterDiscoverRequest,
    session_id: str,
) -> QueryParameterDiscoveryResponse:
    server_major, _ = _server_context(session_id)
    payload = _parser_request(
        "/query/parse",
        {
            "source": request.sql,
            "server_major_version": server_major,
            "consistency_mode": request.consistency_mode,
            "discover_parameters": True,
        },
    )
    _require_parameter_discovery_contract(payload)
    parsed = QueryDocumentResponse.model_validate(payload)
    parameters = parsed.document.parameters if parsed.document is not None else []
    parameter_blocking = any(
        item.blocking and item.code.startswith("QUERY_PARAMETER_")
        for item in parsed.diagnostics
    )
    evidence_status = (
        "statically_proven"
        if parsed.document is not None and not parameter_blocking
        else "unresolved"
    )
    return QueryParameterDiscoveryResponse(
        analyzer_version=parsed.analyzer_version,
        success=parsed.success and evidence_status == "statically_proven",
        source_hash=parsed.source_hash,
        evidence_status=evidence_status,
        parameters=parameters,
        diagnostics=parsed.diagnostics,
    )


def bind_parameters(
    *,
    sql: str,
    definitions: list[ParserParameterBindingDefinition],
    session_id: str,
    consistency_mode: str,
) -> ParserParameterBindResponse:
    server_major, _ = _server_context(session_id)
    payload = _parser_request(
        "/query/parameters/bind",
        {
            "source": sql,
            "server_major_version": server_major,
            "consistency_mode": consistency_mode,
            "definitions": [
                definition.model_dump(mode="json") for definition in definitions
            ],
        },
    )
    if (
        "ordered_bindings" not in payload
        or "semantic_equivalence" not in payload
        or "executable_source" not in payload
    ):
        raise QueryParserUnavailableError(
            "The T-SQL parser version does not support trusted parameter binding."
        )
    return ParserParameterBindResponse.model_validate(payload)


def edit(request: QueryDocumentEditRequest) -> QueryDocumentEditResponse:
    server_major, _ = _server_context(request.session_id)
    payload = _parser_request(
        "/query/edit",
        {
            "source": request.sql,
            "base_source_hash": request.base_source_hash,
            "server_major_version": server_major,
            "consistency_mode": request.consistency_mode,
            "operation": request.operation.model_dump(mode="json"),
        },
    )
    return QueryDocumentEditResponse.model_validate(payload)


def format_query(request: QueryFormatRequest) -> QueryFormatResponse:
    server_major, _ = _server_context(request.session_id)
    payload = _parser_request(
        "/query/format",
        {
            "source": request.sql,
            "server_major_version": server_major,
            "consistency_mode": request.consistency_mode,
            "selection_start": request.selection_start,
            "selection_length": request.selection_length,
            "keyword_case": request.keyword_case,
            "indent_size": request.indent_size,
            "new_line_before_clauses": request.new_line_before_clauses,
            "new_line_after_select_comma": request.new_line_after_select_comma,
        },
    )
    if "token_equivalent" not in payload or "equivalence_status" not in payload:
        raise QueryParserUnavailableError(
            "The T-SQL parser version does not support safe formatting."
        )
    return QueryFormatResponse.model_validate(payload)


def assert_safe_read_only(
    sql: str,
    session_id: Optional[str],
    consistency_mode: str,
) -> QueryDocumentResponse:
    parsed = parse(QueryDocumentParseRequest(
        session_id=session_id,
        sql=sql,
        consistency_mode=consistency_mode,
    ))
    blocking = [item for item in parsed.diagnostics if item.blocking]
    if not parsed.success or parsed.document is None or not parsed.document.read_only or blocking:
        message = blocking[0].message if blocking else "The SQL is not a verified read-only SELECT statement."
        raise ValueError(message)
    return parsed


def _describe_first_result_set(
    conn: pyodbc.Connection,
    sql: str,
    parameter_declarations: str | None = None,
) -> list[QueryOutputMetadata]:
    cursor = conn.cursor()
    try:
        cursor.execute(
            "EXEC sys.sp_describe_first_result_set "
            "@tsql = ?, @params = ?, @browse_information_mode = 1",
            (sql, parameter_declarations),
        )
        names = [str(item[0]) for item in cursor.description or []]
        positions = {name: index for index, name in enumerate(names)}
        output: list[QueryOutputMetadata] = []
        for row in cursor.fetchall():
            def value(name: str) -> Any:
                index = positions.get(name)
                return row[index] if index is not None else None

            if bool(value("is_hidden")):
                continue
            output.append(QueryOutputMetadata(
                ordinal=int(value("column_ordinal") or len(output) + 1),
                name=str(value("name")) if value("name") is not None else None,
                data_type=str(value("system_type_name")) if value("system_type_name") is not None else None,
                is_nullable=bool(value("is_nullable")) if value("is_nullable") is not None else None,
                source_schema=str(value("source_schema")) if value("source_schema") is not None else None,
                source_table=str(value("source_table")) if value("source_table") is not None else None,
                source_column=str(value("source_column")) if value("source_column") is not None else None,
            ))
        return output
    finally:
        cursor.close()


def validate(
    request: QueryDocumentParseRequest,
    *,
    discover_parameters: bool = False,
    discover_performance: bool = False,
) -> QueryDocumentValidateResponse:
    parsed = parse(
        request,
        discover_parameters=discover_parameters,
        discover_performance=discover_performance,
    )
    server_major, compatibility_level = _server_context(request.session_id)
    blocking = any(item.blocking for item in parsed.diagnostics)
    if not parsed.success or parsed.document is None or not parsed.document.read_only or blocking:
        return QueryDocumentValidateResponse(
            **parsed.model_dump(),
            status="blocked",
            server_validated=False,
            server_major_version=server_major,
            compatibility_level=compatibility_level,
        )
    if not request.session_id:
        return QueryDocumentValidateResponse(
            **parsed.model_dump(),
            status="valid",
            server_validated=False,
            server_major_version=server_major,
            compatibility_level=compatibility_level,
        )

    try:
        with sessions.connection_scope(request.session_id) as conn:
            output = _describe_first_result_set(conn, request.sql)
    except pyodbc.Error as exc:
        data = parsed.model_dump()
        data["diagnostics"] = [
            *data["diagnostics"],
            {
                "code": "DATABASE_VALIDATION_FAILED",
                "severity": "error",
                "blocking": True,
                "message": str(exc)[:2000],
                "remediation": "Fix the database-reported error and validate again.",
                "span": None,
            },
        ]
        return QueryDocumentValidateResponse(
            **data,
            status="blocked",
            server_validated=False,
            server_major_version=server_major,
            compatibility_level=compatibility_level,
        )
    return QueryDocumentValidateResponse(
        **parsed.model_dump(),
        status="verified",
        server_validated=True,
        server_major_version=server_major,
        compatibility_level=compatibility_level,
        output_columns=output,
    )
