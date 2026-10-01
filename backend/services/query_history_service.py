"""Semantic history orchestration with fail-open execution capture."""
from __future__ import annotations

import difflib
import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from database import query_history_store
from models.query_history import (
    BrowserHistoryImportRequest,
    BrowserHistoryImportResult,
    QueryHistoryDeleteRange,
    QueryHistoryDeleteResult,
    QueryHistoryDetail,
    QueryHistoryDiffRequest,
    QueryHistoryDiffResponse,
    QueryHistoryPage,
    QueryHistorySummary,
    QueryHistoryTextHunk,
)
from models.schemas import QueryDocumentParseRequest
from models.workspace import WorkspaceCreate, WorkspacePayloadV1
from services import (
    feature_access_service,
    query_document_service,
    scope_binding_service,
    workspace_service,
)

RETENTION_DAYS = 90
MAX_ENTRIES = 10_000


class QueryHistoryError(RuntimeError):
    def __init__(
        self, status: int, code: str, message: str, *, retryable: bool = False
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


def _require(session_id: str) -> dict[str, str]:
    try:
        feature_access_service.require_feature(session_id, "query_history_v2")
        return feature_access_service.resolve_identity(session_id)
    except PermissionError as exc:
        raise QueryHistoryError(
            403,
            "QUERY_HISTORY_DISABLED",
            "Semantic Query History is disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise QueryHistoryError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc


def _shape_hash(sql: str, session_id: str, consistency_mode: str) -> str:
    try:
        parsed = query_document_service.parse(
            QueryDocumentParseRequest(
                session_id=session_id,
                sql=sql,
                consistency_mode=consistency_mode,
            ),
            discover_parameters=True,
        )
        if parsed.document is not None:
            document = parsed.document.model_dump(mode="json")
            document.pop("source_hash", None)
            # Spans and analyzer-specific IDs are location identities, not
            # structural grouping inputs. Expression text remains conservative:
            # this groups candidates and never claims semantic equivalence.
            def scrub(value: Any) -> Any:
                if isinstance(value, dict):
                    return {
                        key: scrub(item)
                        for key, item in value.items()
                        if key not in {"span", "id"}
                    }
                if isinstance(value, list):
                    return [scrub(item) for item in value]
                return value
            encoded = json.dumps(
                scrub(document),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            return hashlib.sha256(encoded).hexdigest()
    except Exception:
        pass
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def begin_capture(
    session_id: str,
    *,
    sql: str,
    consistency_mode: str,
    workspace_id: str | None = None,
    workspace_revision: int | None = None,
    parameter_profile_id: str | None = None,
    parameter_profile_revision: int | None = None,
    status: str = "running",
    created_at: str | None = None,
) -> str | None:
    """Capture failures never change query execution behavior."""
    try:
        if not feature_access_service.is_enabled(session_id, "query_history_v2"):
            return None
        identity = feature_access_service.resolve_identity(session_id)
        _, binding = scope_binding_service.resolve_scope(session_id)
        source_hash = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        return query_history_store.create(
            principal_key=identity["key"],
            binding=binding,
            status=status,
            sql=sql,
            source_hash=source_hash,
            shape_hash=_shape_hash(sql, session_id, consistency_mode),
            consistency_mode=consistency_mode,
            workspace_id=workspace_id,
            workspace_revision=workspace_revision,
            parameter_profile_id=parameter_profile_id,
            parameter_profile_revision=parameter_profile_revision,
            created_at=created_at,
        )
    except Exception:
        return None


def finish_capture(
    session_id: str,
    entry_id: str | None,
    *,
    status: str,
    row_count: int | None,
    truncated: bool,
    truncation_reason: str | None,
    duration_ms: float | None,
    error_code: str,
) -> None:
    if not entry_id:
        return
    try:
        identity = feature_access_service.resolve_identity(session_id)
        query_history_store.finish(
            entry_id,
            identity["key"],
            status=status,
            row_count=row_count,
            truncated=truncated,
            truncation_reason=truncation_reason,
            duration_ms=duration_ms,
            error_code=error_code,
        )
    except Exception:
        # History is explicitly non-authoritative for execution outcome.
        return


def list_history(
    session_id: str,
    *,
    limit: int,
    cursor: str | None,
    status: str | None,
    query: str,
) -> QueryHistoryPage:
    identity = _require(session_id)
    try:
        query_history_store.cleanup(RETENTION_DAYS, MAX_ENTRIES)
        items, next_cursor = query_history_store.list_entries(
            identity["key"],
            limit=limit,
            cursor=cursor,
            status=status,
            query=query,
        )
        return QueryHistoryPage(
            items=[QueryHistorySummary.model_validate(item) for item in items],
            next_cursor=next_cursor,
            retention_days=RETENTION_DAYS,
            max_entries=MAX_ENTRIES,
        )
    except ValueError as exc:
        raise QueryHistoryError(
            422, "QUERY_HISTORY_CURSOR_INVALID", str(exc)
        ) from exc


def get_history(session_id: str, entry_id: str) -> QueryHistoryDetail:
    identity = _require(session_id)
    try:
        item = query_history_store.get(entry_id, identity["key"])
        if item is None:
            raise QueryHistoryError(
                404,
                "QUERY_HISTORY_NOT_FOUND",
                "The query history entry was not found.",
            )
        return QueryHistoryDetail.model_validate(item)
    except QueryHistoryError:
        raise
    except query_history_store.QueryHistoryCorrupt as exc:
        raise QueryHistoryError(
            409,
            "QUERY_HISTORY_CORRUPT",
            "The encrypted query history entry cannot be opened.",
        ) from exc


def delete_history(session_id: str, entry_id: str) -> QueryHistoryDeleteResult:
    identity = _require(session_id)
    deleted = query_history_store.delete(entry_id, identity["key"])
    if not deleted:
        raise QueryHistoryError(
            404, "QUERY_HISTORY_NOT_FOUND", "The query history entry was not found."
        )
    return QueryHistoryDeleteResult(deleted=1)


def delete_range(
    session_id: str, request: QueryHistoryDeleteRange
) -> QueryHistoryDeleteResult:
    identity = _require(session_id)
    return QueryHistoryDeleteResult(
        deleted=query_history_store.delete_range(
            identity["key"],
            before=request.before.isoformat() if request.before else None,
            after=request.after.isoformat() if request.after else None,
            statuses=list(request.statuses),
        )
    )


def reopen(session_id: str, entry_id: str) -> dict[str, Any]:
    entry = get_history(session_id, entry_id)
    if not entry.sql:
        raise QueryHistoryError(
            409,
            "QUERY_HISTORY_SOURCE_UNAVAILABLE",
            "This metadata-only history entry has no source to reopen.",
        )
    try:
        feature_access_service.require_feature(session_id, "daily_workspace_v3")
        info, _binding = scope_binding_service.resolve_scope(session_id)
        payload = WorkspacePayloadV1(
            sql=entry.sql,
            consistency_mode=entry.consistency_mode,
        )
        return workspace_service.create_workspace(
            session_id,
            WorkspaceCreate(
                name=f"History {entry.created_at:%Y-%m-%d %H:%M}",
                context_generation=max(1, int(info.get("context_generation", 1))),
                source_hash=hashlib.sha256(entry.sql.encode("utf-8")).hexdigest(),
                payload=payload,
            ),
            f"history-reopen-{entry.id}-{uuid.uuid4()}",
        )
    except PermissionError as exc:
        raise QueryHistoryError(
            403,
            "DAILY_WORKSPACE_DISABLED",
            "Enable Daily Workspace V3 to reopen history as a safe copy.",
        ) from exc


def _text_hunks(left: str, right: str) -> list[QueryHistoryTextHunk]:
    matcher = difflib.SequenceMatcher(
        None, left.splitlines(keepends=True), right.splitlines(keepends=True),
        autojunk=False,
    )
    return [
        QueryHistoryTextHunk(
            kind=tag,
            left_start=left_start,
            left_length=left_end - left_start,
            right_start=right_start,
            right_length=right_end - right_start,
        )
        for tag, left_start, left_end, right_start, right_end in matcher.get_opcodes()
    ]


def diff(
    session_id: str, request: QueryHistoryDiffRequest
) -> QueryHistoryDiffResponse:
    left = get_history(session_id, request.left_id)
    right = get_history(session_id, request.right_id)
    if left.sql is None or right.sql is None:
        raise QueryHistoryError(
            409,
            "QUERY_HISTORY_SOURCE_UNAVAILABLE",
            "Both history entries need decryptable source for semantic diff.",
        )
    server_major, _ = query_document_service._server_context(session_id)
    payload = query_document_service._parser_request(
        "/query/diff",
        {
            "left_source": left.sql,
            "right_source": right.sql,
            "server_major_version": server_major,
            "left_consistency_mode": left.consistency_mode,
            "right_consistency_mode": right.consistency_mode,
        },
    )
    changes = payload.get("semantic_changes")
    if not isinstance(changes, list):
        raise QueryHistoryError(
            503,
            "QUERY_HISTORY_DIFF_UNAVAILABLE",
            "The parser does not support semantic query diff.",
            retryable=True,
        )
    return QueryHistoryDiffResponse.model_validate({
        "left_id": left.id,
        "right_id": right.id,
        "left_source_hash": left.source_hash,
        "right_source_hash": right.source_hash,
        "analyzer_version": payload.get("analyzer_version", ""),
        "text_hunks": [item.model_dump() for item in _text_hunks(left.sql, right.sql)],
        "semantic_changes": changes,
        "supported_nodes": payload.get("supported_nodes", 0),
        "unresolved_nodes": payload.get("unresolved_nodes", 0),
        "summary": payload.get(
            "summary",
            "Semantic diff is unresolved; review the text diff.",
        ),
        "equivalence_status": payload.get("equivalence_status", "unresolved"),
    })


def migrate_browser(
    session_id: str, request: BrowserHistoryImportRequest
) -> BrowserHistoryImportResult:
    _require(session_id)
    imported = 0
    skipped = 0
    seen: set[tuple[str, str]] = set()
    for entry in request.entries:
        source_hash = hashlib.sha256(entry.sql.encode("utf-8")).hexdigest()
        key = (source_hash, entry.created_at.isoformat() if entry.created_at else "")
        if key in seen:
            skipped += 1
            continue
        seen.add(key)
        history_id = begin_capture(
            session_id,
            sql=entry.sql,
            consistency_mode="exact",
            status="imported",
            created_at=(
                entry.created_at.astimezone(timezone.utc).isoformat()
                if entry.created_at
                else None
            ),
        )
        if history_id is None:
            skipped += 1
            continue
        finish_capture(
            session_id,
            history_id,
            status="imported",
            row_count=entry.row_count,
            truncated=False,
            truncation_reason=None,
            duration_ms=entry.duration_ms,
            error_code="",
        )
        imported += 1
    return BrowserHistoryImportResult(imported=imported, skipped=skipped)
