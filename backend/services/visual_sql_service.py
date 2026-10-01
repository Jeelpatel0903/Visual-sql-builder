"""Feature-gated QueryDocument V3 shadow parse and safe edit proxy."""
from __future__ import annotations

from pydantic import ValidationError

from models.schemas import QueryDocumentParseRequest
from models.visual_sql import (
    VisualSqlEditRequest,
    VisualSqlEditResponse,
    VisualSqlLayoutMigrateRequest,
    VisualSqlLayoutMigrateResponse,
    VisualSqlParseRequest,
    VisualSqlV3Response,
    VisualSqlValidationResponse,
)
from services import feature_access_service, query_document_service


class VisualSqlError(RuntimeError):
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


def _require(session_id: str) -> None:
    try:
        feature_access_service.require_feature(session_id, "query_builder")
        feature_access_service.require_feature(
            session_id, "complex_visual_sql"
        )
    except PermissionError as exc:
        raise VisualSqlError(
            403,
            "COMPLEX_VISUAL_SQL_DISABLED",
            "Complex Visual SQL is disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise VisualSqlError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc


def _parser_context(session_id: str) -> int | None:
    try:
        server_major, _compatibility = (
            query_document_service._server_context(session_id)
        )
        return server_major
    except KeyError as exc:
        raise VisualSqlError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc


def _parse_payload(
    session_id: str, request: VisualSqlParseRequest
) -> VisualSqlV3Response:
    _require(session_id)
    try:
        payload = query_document_service._parser_request(
            "/query/v3/parse",
            {
                "source": request.sql,
                "server_major_version": _parser_context(session_id),
                "consistency_mode": request.consistency_mode,
            },
        )
        response = VisualSqlV3Response.model_validate(payload)
        if response.document is None:
            raise VisualSqlError(
                422,
                "VISUAL_SQL_V3_UNRESOLVED",
                "The exact source could not be represented by the V3 shadow document.",
            )
        return response
    except VisualSqlError:
        raise
    except query_document_service.QueryParserUnavailableError as exc:
        raise VisualSqlError(
            503,
            "VISUAL_SQL_V3_PARSER_UNAVAILABLE",
            "The V3 parser capability is unavailable; exact SQL remains authoritative.",
            retryable=True,
        ) from exc
    except ValidationError as exc:
        raise VisualSqlError(
            503,
            "VISUAL_SQL_V3_CONTRACT_MISMATCH",
            "The V3 parser contract is incompatible with this backend.",
            retryable=True,
        ) from exc


def parse(
    session_id: str, request: VisualSqlParseRequest
) -> VisualSqlV3Response:
    return _parse_payload(session_id, request)


def capabilities(
    session_id: str, request: VisualSqlParseRequest
) -> VisualSqlV3Response:
    # Capabilities are node-owned in the exact same immutable parse response.
    return _parse_payload(session_id, request)


def edit(
    session_id: str, request: VisualSqlEditRequest
) -> VisualSqlEditResponse:
    _require(session_id)
    try:
        payload = query_document_service._parser_request(
            "/query/v3/edit",
            {
                "source": request.sql,
                "base_source_hash": request.base_source_hash,
                "expected_document_version": (
                    request.expected_document_version
                ),
                "expected_analyzer_version": (
                    request.expected_analyzer_version
                ),
                "node_id": request.node_id,
                "operation": request.operation.model_dump(mode="json"),
                "server_major_version": _parser_context(session_id),
                "consistency_mode": request.consistency_mode,
            },
        )
        response = VisualSqlEditResponse.model_validate(payload)
        if not response.success:
            code = (
                response.diagnostics[0].code
                if response.diagnostics
                else "VISUAL_SQL_V3_EDIT_BLOCKED"
            )
            raise VisualSqlError(
                409 if "CHANGED" in code else 422,
                code,
                (
                    response.diagnostics[0].message
                    if response.diagnostics
                    else "The V3 visual edit was blocked."
                ),
            )
        return response
    except VisualSqlError:
        raise
    except query_document_service.QueryParserUnavailableError as exc:
        raise VisualSqlError(
            503,
            "VISUAL_SQL_V3_PARSER_UNAVAILABLE",
            "The V3 parser is unavailable; no edit was applied.",
            retryable=True,
        ) from exc
    except ValidationError as exc:
        raise VisualSqlError(
            503,
            "VISUAL_SQL_V3_CONTRACT_MISMATCH",
            "The V3 edit response is incompatible with this backend.",
            retryable=True,
        ) from exc


def validate(
    session_id: str, request: VisualSqlParseRequest
) -> VisualSqlValidationResponse:
    visual = _parse_payload(session_id, request)
    database = query_document_service.validate(
        QueryDocumentParseRequest(
            session_id=session_id,
            sql=request.sql,
            consistency_mode=request.consistency_mode,
        )
    )
    return VisualSqlValidationResponse(
        visual=visual,
        database=database,
        status=database.status,
        limitations=[
            "V3 structure is statically proven only for represented ScriptDOM nodes.",
            "Source-locked nodes remain valid visible structure, not editable claims.",
            "Database output metadata does not prove identical runtime values or performance.",
        ],
    )


def migrate_layout(
    session_id: str, request: VisualSqlLayoutMigrateRequest
) -> VisualSqlLayoutMigrateResponse:
    _require(session_id)
    if len(request.positions) > 5_000:
        raise VisualSqlError(
            413,
            "VISUAL_SQL_LAYOUT_TOO_LARGE",
            "The V2 layout exceeds the 5,000-node migration limit.",
        )
    # V2 table-node IDs and V3 expression-scope IDs intentionally have
    # different identity domains. Guessing would attach positions to the wrong
    # semantic scope, so unresolved positions are reset explicitly.
    return VisualSqlLayoutMigrateResponse(
        source_hash=request.source_hash,
        migrated_positions={},
        unresolved_ids=sorted(request.positions),
        limitations=[
            "V2 table positions cannot be deterministically assigned to V3 expression scopes without the exact parsed source.",
            "The V2 layout remains recoverable in its original workspace payload.",
        ],
    )
