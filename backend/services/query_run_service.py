"""Cancellable, bounded in-memory query runs for the shared result grid."""
from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import pyodbc

from config import get_settings
from services import connection_service, feature_access_service, query_runner_service
from services.feature_access_service import resolve_identity

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="query-run")
_lock = threading.RLock()
_runs: dict[str, dict[str, Any]] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _public(run: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in run.items()
        if key
        in {
            "id",
            "status",
            "columns",
            "row_count",
            "page_count",
            "truncated",
            "truncation_reason",
            "elapsed_ms",
            "error_code",
            "message",
            "created_at",
            "updated_at",
            "expires_at",
        }
    }


def _cleanup() -> None:
    now = datetime.now(timezone.utc)
    with _lock:
        expired = [
            run_id
            for run_id, run in _runs.items()
            if datetime.fromisoformat(run["expires_at"]) < now
            and run["status"] not in {"queued", "running", "cancelling"}
        ]
        for run_id in expired:
            _runs.pop(run_id, None)


def create(
    *,
    session_id: str,
    sql: str,
    max_rows: Optional[int],
    read_only_verified: bool,
    descriptor_context: dict[str, Any] | None = None,
    bound_values: list[Any] | None = None,
    history_id: str | None = None,
) -> dict[str, Any]:
    _cleanup()
    identity = resolve_identity(session_id)
    info = connection_service.sessions.get(session_id)
    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    run: dict[str, Any] = {
        "id": run_id,
        "user_key": identity["key"],
        "session_id": session_id,
        "sql": sql,
        "max_rows": max_rows,
        "params": info["params"],
        "database": info["database"],
        "status": "queued",
        "columns": [],
        "pages": [],
        "row_count": 0,
        "page_count": 0,
        "truncated": False,
        "truncation_reason": None,
        "elapsed_ms": 0.0,
        "error_code": "",
        "message": "Waiting to run.",
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=get_settings().query_run_ttl_seconds)).isoformat(),
        "cancel": threading.Event(),
        "cursor": None,
        "connection": None,
        "descriptor_context": descriptor_context,
        "bound_values": list(bound_values or []),
        "history_id": history_id,
    }
    with _lock:
        _runs[run_id] = run
    _executor.submit(_execute, run_id, read_only_verified)
    return _public(run)


def _execute(run_id: str, read_only_verified: bool) -> None:
    with _lock:
        run = _runs.get(run_id)
        if not run:
            return
        run["status"] = "running"
        run["message"] = "Query is running."
        run["updated_at"] = _now()
    connection = None

    def observe(cursor: Optional[pyodbc.Cursor]) -> None:
        with _lock:
            current = _runs.get(run_id)
            if current is not None:
                current["cursor"] = cursor

    try:
        connection = connection_service.open_connection(
            run["params"], database_override=run["database"]
        )
        with _lock:
            run["connection"] = connection
        result = query_runner_service.run_query(
            connection,
            run["sql"],
            run["max_rows"],
            read_only_verified=read_only_verified,
            cursor_observer=observe,
            cancelled=run["cancel"].is_set,
            bound_values=run.get("bound_values") or None,
        )
        page_size = get_settings().query_run_page_size
        pages = [
            result["rows"][index : index + page_size]
            for index in range(0, len(result["rows"]), page_size)
        ]
        with _lock:
            run.update(
                {
                    "status": "completed",
                    "columns": result["columns"],
                    "pages": pages,
                    "row_count": result["row_count"],
                    "page_count": len(pages),
                    "truncated": result["truncated"],
                    "truncation_reason": result["truncation_reason"],
                    "elapsed_ms": result["elapsed_ms"],
                    "message": "Query completed.",
                    "updated_at": _now(),
                }
            )
    except InterruptedError:
        with _lock:
            run.update(
                {
                    "status": "cancelled",
                    "error_code": "QUERY_CANCELLED",
                    "message": "Query was cancelled.",
                    "updated_at": _now(),
                }
            )
    except query_runner_service.QueryResultError as exc:
        with _lock:
            run.update(
                {
                    "status": "failed",
                    "error_code": exc.error_code,
                    "message": str(exc),
                    "updated_at": _now(),
                }
            )
    except pyodbc.Error as exc:
        text = str(exc)
        cancelled = run["cancel"].is_set()
        with _lock:
            run.update(
                {
                    "status": "cancelled" if cancelled else "failed",
                    "error_code": "QUERY_CANCELLED" if cancelled else "QUERY_FAILED",
                    "message": "Query was cancelled."
                    if cancelled
                    else (
                        "Query timed out. Add filters or a TOP clause."
                        if "timeout" in text.casefold()
                        else "SQL Server could not complete the query."
                    ),
                    "updated_at": _now(),
                }
            )
    except Exception:
        with _lock:
            run.update(
                {
                    "status": "failed",
                    "error_code": "QUERY_RUN_FAILED",
                    "message": "The query run could not be completed safely.",
                    "updated_at": _now(),
                }
            )
    finally:
        if connection is not None:
            try:
                connection.rollback()
            except pyodbc.Error:
                pass
            try:
                connection.close()
            except pyodbc.Error:
                pass
        history_snapshot: dict[str, Any] | None = None
        with _lock:
            if run_id in _runs:
                run["cursor"] = None
                run["connection"] = None
                history_snapshot = {
                    "status": run.get("status"),
                    "row_count": run.get("row_count"),
                    "truncated": run.get("truncated"),
                    "truncation_reason": run.get("truncation_reason"),
                    "duration_ms": run.get("elapsed_ms"),
                    "error_code": run.get("error_code") or "",
                    "history_id": run.get("history_id"),
                }
                run["sql"] = ""
                run["params"] = None
                run["bound_values"] = None
        if history_snapshot and history_snapshot.get("history_id"):
            from services import query_history_service
            public_status = {
                "completed": "succeeded",
                "cancelled": "cancelled",
                "failed": (
                    "timed_out"
                    if "TIMEOUT" in str(history_snapshot["error_code"]).upper()
                    else "failed"
                ),
            }.get(str(history_snapshot["status"]), "failed")
            query_history_service.finish_capture(
                run["session_id"],
                str(history_snapshot["history_id"]),
                status=public_status,
                row_count=(
                    int(history_snapshot["row_count"])
                    if history_snapshot["row_count"] is not None
                    else None
                ),
                truncated=bool(history_snapshot["truncated"]),
                truncation_reason=history_snapshot["truncation_reason"],
                duration_ms=(
                    float(history_snapshot["duration_ms"])
                    if history_snapshot["duration_ms"] is not None
                    else None
                ),
                error_code=str(history_snapshot["error_code"]),
            )


def get(run_id: str, session_id: str) -> Optional[dict[str, Any]]:
    _cleanup()
    identity = resolve_identity(session_id)
    with _lock:
        run = _runs.get(run_id)
        if (
            run is None
            or run["user_key"] != identity["key"]
            or run["session_id"] != session_id
        ):
            return None
        return _public(run)


def page(run_id: str, session_id: str, cursor: int) -> Optional[dict[str, Any]]:
    identity = resolve_identity(session_id)
    with _lock:
        run = _runs.get(run_id)
        if (
            run is None
            or run["user_key"] != identity["key"]
            or run["session_id"] != session_id
        ):
            return None
        if run["status"] != "completed":
            raise RuntimeError("QUERY_NOT_COMPLETE")
        pages = run["pages"]
        if not pages:
            if cursor != 0:
                raise IndexError("QUERY_PAGE_NOT_FOUND")
            rows: list[list[Any]] = []
        elif cursor < 0 or cursor >= len(pages):
            raise IndexError("QUERY_PAGE_NOT_FOUND")
        else:
            rows = pages[cursor]
        run["expires_at"] = (
            datetime.now(timezone.utc)
            + timedelta(seconds=get_settings().query_run_ttl_seconds)
        ).isoformat()
        return {
            "run_id": run_id,
            "cursor": cursor,
            "next_cursor": cursor + 1 if cursor + 1 < len(pages) else None,
            "columns": run["columns"],
            "rows": rows,
        }


def _binary_encoding(sql_type: Any) -> str:
    normalized = str(sql_type or "").strip().casefold()
    if normalized.startswith(("binary", "varbinary", "image", "rowversion", "timestamp")):
        return "hex_string"
    return "json_scalar"


def _descriptor_columns(run: dict[str, Any]) -> list[dict[str, Any]]:
    context = run.get("descriptor_context") or {}
    verified = context.get("output_columns") or []
    runtime_names = list(run.get("columns") or [])
    count = max(len(verified), len(runtime_names))
    columns: list[dict[str, Any]] = []
    for ordinal in range(count):
        metadata = verified[ordinal] if ordinal < len(verified) else {}
        runtime_name = runtime_names[ordinal] if ordinal < len(runtime_names) else None
        sql_type = metadata.get("data_type")
        columns.append(
            {
                "id": f"column-{ordinal:06d}",
                "ordinal": ordinal,
                "name": (
                    runtime_name
                    if runtime_name is not None
                    else metadata.get("name")
                ),
                "sql_type": sql_type,
                "nullable": metadata.get("is_nullable"),
                "metadata_status": (
                    "database_verified"
                    if metadata
                    else ("runtime_observed" if runtime_name is not None else "unresolved")
                ),
                "sensitivity": "unavailable",
                "value_encoding": _binary_encoding(sql_type),
            }
        )
    return columns


def _coverage(run: dict[str, Any]) -> dict[str, Any]:
    status = str(run.get("status") or "queued")
    fetched_rows = max(0, int(run.get("row_count") or 0))
    if status == "completed" and not run.get("truncated"):
        return {
            "status": "complete",
            "evidence_status": "observed_exact",
            "fetched_rows": fetched_rows,
            "total_rows": fetched_rows,
            "total_known": True,
            "truncation_reason": None,
            "limitations": [],
        }
    if status == "completed":
        return {
            "status": "truncated",
            "evidence_status": "unresolved",
            "fetched_rows": fetched_rows,
            "total_rows": None,
            "total_known": False,
            "truncation_reason": run.get("truncation_reason"),
            "limitations": [
                "The result contains a bounded prefix; the total row count was not computed."
            ],
        }
    if status == "failed":
        coverage_status = "failed"
    elif status == "cancelled":
        coverage_status = "cancelled"
    else:
        coverage_status = "pending"
    return {
        "status": coverage_status,
        "evidence_status": "unresolved",
        "fetched_rows": fetched_rows,
        "total_rows": None,
        "total_known": False,
        "truncation_reason": None,
        "limitations": ["Result coverage is unavailable because the run is not complete."],
    }


def descriptor(run_id: str, session_id: str) -> Optional[dict[str, Any]]:
    """Return owned descriptor metadata without exposing SQL, parameters, or rows."""
    _cleanup()
    feature_access_service.require_feature(session_id, "result_workbench")
    identity = resolve_identity(session_id)
    with _lock:
        run = _runs.get(run_id)
        if (
            run is None
            or run.get("user_key") != identity["key"]
            or run.get("session_id") != session_id
        ):
            return None
        context = run.get("descriptor_context")
        if not context:
            return None
        return {
            "run_id": run_id,
            "workspace_id": context.get("workspace_id"),
            "workspace_revision": context.get("workspace_revision"),
            "source_hash": context["source_hash"],
            "binding": context["binding"],
            "context_generation": context["context_generation"],
            "columns": _descriptor_columns(run),
            "coverage": _coverage(run),
            "elapsed_ms": max(0.0, float(run.get("elapsed_ms") or 0.0)),
            "created_at": run["created_at"],
            "expires_at": run["expires_at"],
            "stale_reason": context.get("stale_reason"),
        }


def cancel(run_id: str, session_id: str) -> Optional[dict[str, Any]]:
    identity = resolve_identity(session_id)
    with _lock:
        run = _runs.get(run_id)
        if (
            run is None
            or run["user_key"] != identity["key"]
            or run["session_id"] != session_id
        ):
            return None
        if run["status"] not in {"queued", "running", "cancelling"}:
            return _public(run)
        run["status"] = "cancelling"
        run["message"] = "Cancelling query."
        run["cancel"].set()
        cursor = run.get("cursor")
    if cursor is not None:
        try:
            cursor.cancel()
        except pyodbc.Error:
            pass
    return get(run_id, session_id)


def shutdown() -> None:
    with _lock:
        runs = list(_runs.values())
    for run in runs:
        run["cancel"].set()
        cursor = run.get("cursor")
        if cursor is not None:
            try:
                cursor.cancel()
            except pyodbc.Error:
                pass
    _executor.shutdown(wait=False, cancel_futures=True)
