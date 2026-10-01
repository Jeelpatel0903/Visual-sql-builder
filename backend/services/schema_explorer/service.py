"""Application service for permission-scoped Schema Explorer snapshots."""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import logging
import re
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Optional

import pyodbc

from config import get_settings
from database import runtime_store
from database import schema_explorer_store as explorer_store
from services.connection_service import open_connection, sessions
from services.feature_access_service import resolve_identity
from services.schema_explorer.provider import CatalogChangedError, ProviderContext
from services.schema_explorer.sqlserver_provider import SqlServerMetadataProvider
from services.schema_explorer import metrics as explorer_metrics

logger = logging.getLogger(__name__)
timing_logger = logging.getLogger("uvicorn.error")
provider = SqlServerMetadataProvider()
_executor = ThreadPoolExecutor(
    max_workers=get_settings().background_task_workers,
    thread_name_prefix="schema-explorer",
)
_context_cache: dict[tuple[str, str], tuple[float, ProviderContext]] = {}
_context_lock = threading.Lock()
_indexed_database_names: dict[str, set[str]] = defaultdict(set)
_profile_results: dict[str, tuple[float, dict[str, Any]]] = {}
_profile_lock = threading.Lock()
_diagnostics_cache: dict[str, dict[str, Any]] = {}
_diagnostics_lock = threading.Lock()
_search_cache: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_search_cache_lock = threading.Lock()
_circuit_lock = threading.Lock()
_connection_failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_catalogue_refresh_locks: dict[str, threading.Lock] = {}
_catalogue_refresh_locks_guard = threading.Lock()


class _ExplorerConnectionPool:
    """Small session/database-scoped pool for refresh and profiling work."""

    def __init__(self, max_idle_per_scope: int = 4) -> None:
        self._max_idle = max_idle_per_scope
        self._lock = threading.Lock()
        self._idle: dict[tuple[str, str], deque[pyodbc.Connection]] = defaultdict(deque)

    def acquire(self, session_id: str, database: str) -> pyodbc.Connection:
        key = (session_id, database.lower())
        while True:
            with self._lock:
                conn = self._idle[key].pop() if self._idle[key] else None
            if conn is None:
                return _new_connection(session_id, database)
            try:
                conn.cursor().execute("SELECT 1").fetchone()
                return conn
            except pyodbc.Error:
                try:
                    conn.close()
                except pyodbc.Error:
                    pass

    def release(self, session_id: str, database: str, conn: pyodbc.Connection) -> None:
        key = (session_id, database.lower())
        with self._lock:
            if len(self._idle[key]) < self._max_idle:
                self._idle[key].append(conn)
                return
        try:
            conn.close()
        except pyodbc.Error:
            pass

    def close_session(self, session_id: str) -> None:
        with self._lock:
            keys = [key for key in self._idle if key[0] == session_id]
            connections = [conn for key in keys for conn in self._idle.pop(key)]
        for conn in connections:
            try:
                conn.close()
            except pyodbc.Error:
                pass

    def close_all(self) -> None:
        with self._lock:
            connections = [conn for values in self._idle.values() for conn in values]
            self._idle.clear()
        for conn in connections:
            try:
                conn.close()
            except pyodbc.Error:
                pass


_connection_pool = _ExplorerConnectionPool()


class ExplorerError(RuntimeError):
    def __init__(self, status: int, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


class _TrackedExplorerStore:
    """Mirror allow-listed Explorer jobs into the shared App Center registry."""

    def __getattr__(self, name: str) -> Any:
        return getattr(explorer_store, name)

    def create_job(
        self, kind: str, workspace_id: str, session_id: str, scope_key: str = ""
    ) -> dict[str, Any]:
        identity = resolve_identity(session_id)
        info = sessions.get(session_id)
        database_name = str(info.get("database", ""))
        job = explorer_store.create_job(kind, workspace_id, session_id, scope_key)
        try:
            runtime_store.create_task(
                task_id=job["id"],
                user_key=identity["key"],
                database_name=database_name,
                kind=f"schema_{kind}",
                correlation_id=job["id"],
                enforce_scope_limit=True,
            )
        except RuntimeError as exc:
            explorer_store.update_job(
                job["id"],
                status="failed",
                message="Another background task is already active for this database.",
                error_json=json.dumps(
                    {
                        "code": "TASK_CONCURRENCY_LIMIT",
                        "message": "Another background task is already active for this database.",
                        "retryable": True,
                    }
                ),
            )
            raise ExplorerError(
                409,
                "TASK_CONCURRENCY_LIMIT",
                "Another background task is already active for this database.",
                True,
            ) from exc
        return job

    def update_job(self, job_id: str, **values: Any) -> None:
        explorer_store.update_job(job_id, **values)
        changes: dict[str, Any] = {}
        if "progress" in values:
            changes["progress"] = max(0, min(100, int(values["progress"])))
        if "message" in values:
            changes["stage"] = str(values["message"])[:200]
        status = values.get("status")
        if status:
            changes["status"] = status
            if status == "running":
                changes["started_at"] = datetime.now(timezone.utc).isoformat()
            if status in {"completed", "failed", "cancelled"}:
                changes["finished_at"] = datetime.now(timezone.utc).isoformat()
        raw_error = values.get("error_json")
        if raw_error:
            try:
                error = json.loads(raw_error) if isinstance(raw_error, str) else raw_error
                changes["error_code"] = str(error.get("code", ""))[:80]
                changes["retryable"] = int(bool(error.get("retryable")))
            except (TypeError, ValueError):
                changes["error_code"] = "TASK_FAILED"
        runtime_store.update_task(job_id, **changes)

    def cancel_job(self, job_id: str, workspace_id: str) -> bool:
        changed = explorer_store.cancel_job(job_id, workspace_id)
        if changed:
            job = explorer_store.get_job(job_id)
            runtime_store.update_task(
                job_id,
                cancel_requested=1,
                status="cancelled" if job and job["status"] == "cancelled" else "cancelling",
                stage="Cancelling",
            )
        return changed


store = _TrackedExplorerStore()


def _session_hash(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]


def get_context(session_id: str, database: Optional[str] = None, fresh: bool = False) -> ProviderContext:
    try:
        info = sessions.get(session_id)
    except KeyError as exc:
        raise ExplorerError(401, "SESSION_EXPIRED", "Database session expired. Connect again.") from exc
    selected_database = database or str(info.get("database") or "")
    key = (session_id, selected_database.lower())
    with _context_lock:
        cached = _context_cache.get(key)
    if cached and not fresh and time.monotonic() - cached[0] < 30:
        return cached[1]
    conn: Optional[pyodbc.Connection] = None
    try:
        if selected_database and selected_database.lower() != str(info.get("database") or "").lower():
            conn = open_connection(info["params"], database_override=selected_database)
            context = provider.context(conn)
        else:
            with sessions.connection_scope(session_id) as session_conn:
                context = provider.context(session_conn)
    except pyodbc.Error as exc:
        logger.warning("Schema Explorer context failed session=%s", _session_hash(session_id))
        raise ExplorerError(503, "DATABASE_UNAVAILABLE", "Cannot read database metadata right now.", True) from exc
    finally:
        if conn is not None:
            conn.close()
    with _context_lock:
        _context_cache[key] = (time.monotonic(), context)
    return context


def _new_connection(session_id: str, database: str) -> pyodbc.Connection:
    try:
        info = sessions.get(session_id)
    except KeyError as exc:
        raise ExplorerError(401, "SESSION_EXPIRED", "Database session expired. Connect again.") from exc
    circuit_key = (session_id, database.lower())
    now = time.monotonic()
    with _circuit_lock:
        failures = _connection_failures[circuit_key]
        while failures and now - failures[0] > 30:
            failures.popleft()
        if len(failures) >= 3:
            raise ExplorerError(503, "DATABASE_CIRCUIT_OPEN", "Database metadata access is temporarily paused after repeated connection failures.", True)
    last_error: Optional[pyodbc.Error] = None
    for attempt in range(2):
        try:
            connection = open_connection(info["params"], database_override=database)
            with _circuit_lock:
                _connection_failures.pop(circuit_key, None)
            return connection
        except pyodbc.Error as exc:
            last_error = exc
            with _circuit_lock:
                _connection_failures[circuit_key].append(time.monotonic())
            if attempt == 0:
                time.sleep(0.1)
    raise ExplorerError(503, "DATABASE_UNAVAILABLE", "Cannot connect to the selected database.", True) from last_error


def _open_for(session_id: str, database: str) -> pyodbc.Connection:
    return _connection_pool.acquire(session_id, database)


def close_session_connections(session_id: str) -> None:
    _connection_pool.close_session(session_id)
    with _context_lock:
        for key in [key for key in _context_cache if key[0] == session_id]:
            _context_cache.pop(key, None)
        _indexed_database_names.pop(session_id, None)
    with _circuit_lock:
        for key in [key for key in _connection_failures if key[0] == session_id]:
            _connection_failures.pop(key, None)


def shutdown() -> None:
    _connection_pool.close_all()


def _cache_info(snapshot: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not snapshot:
        return {"snapshot_id": None, "created_at": None, "age_seconds": None,
                "fresh": False, "stale": False, "item_count": 0}
    try:
        created = datetime.fromisoformat(snapshot["created_at"])
        age = max(0, int((datetime.now(timezone.utc) - created).total_seconds()))
    except (ValueError, TypeError):
        age = 0
    fresh = age <= get_settings().schema_explorer_cache_ttl_seconds
    return {
        "snapshot_id": snapshot["id"], "created_at": snapshot["created_at"],
        "age_seconds": age, "fresh": fresh, "stale": not fresh,
        "item_count": int(snapshot.get("object_count", 0)) + int(snapshot.get("column_count", 0)),
    }


def _catalogue_lock(scope_key: str) -> threading.Lock:
    with _catalogue_refresh_locks_guard:
        return _catalogue_refresh_locks.setdefault(scope_key, threading.Lock())


def ensure_current_snapshot(
    session_id: str,
    database: Optional[str] = None,
    *,
    force: bool = False,
) -> tuple[ProviderContext, dict[str, Any], bool]:
    """Synchronously return a permission-scoped snapshot matching live DDL.

    This internal API is shared by Schema Explorer and grounded AI. It does not
    depend on either UI feature flag and never returns a stale snapshot after a
    failed live stamp check.
    """
    context = get_context(session_id, database, fresh=True)
    lock = _catalogue_lock(context.scope_key)
    with lock:
        previous = store.latest_snapshot(
            context.scope_key, context.permission_fingerprint
        )
        conn: Optional[pyodbc.Connection] = None
        try:
            info = sessions.get(session_id)
            active_database = str(info.get("database") or "")
            if context.database_name.casefold() == active_database.casefold():
                with sessions.connection_scope(session_id) as active_conn:
                    live_stamp = provider.catalog_stamp(active_conn)
                    if (
                        previous
                        and not force
                        and str(previous.get("catalog_stamp")) == live_stamp
                    ):
                        with _context_lock:
                            _indexed_database_names[session_id].add(
                                context.database_name
                            )
                        return context, previous, False
                    snapshot = provider.collect_snapshot(active_conn, context)
            else:
                conn = _new_connection(session_id, context.database_name)
                live_stamp = provider.catalog_stamp(conn)
                if (
                    previous
                    and not force
                    and str(previous.get("catalog_stamp")) == live_stamp
                ):
                    with _context_lock:
                        _indexed_database_names[session_id].add(
                            context.database_name
                        )
                    return context, previous, False
                snapshot = provider.collect_snapshot(conn, context)
        except (KeyError, pyodbc.Error) as exc:
            raise ExplorerError(
                503,
                "CATALOGUE_UNAVAILABLE",
                "A fresh permission-scoped database catalogue could not be verified.",
                True,
            ) from exc
        finally:
            if conn is not None:
                conn.close()
        store.save_snapshot(snapshot)
        store.record_changes(snapshot, previous)
        store.prune_snapshots(context.scope_key)
        with _context_lock:
            _indexed_database_names[session_id].add(context.database_name)
        return context, store.snapshot_by_id(snapshot["id"]) or snapshot, True


def current_snapshot_status(
    session_id: str,
    database: Optional[str] = None,
) -> dict[str, Any]:
    context, snapshot, refreshed = ensure_current_snapshot(
        session_id, database, force=False
    )
    cache = _cache_info(snapshot)
    # A matching live catalogue stamp is authoritative even when the retained
    # snapshot is older than the normal Explorer UI cache TTL.
    cache["fresh"] = True
    cache["stale"] = False
    return {
        "provider": context.provider,
        "server": context.server_name,
        "database": context.database_name,
        "snapshot_id": snapshot["id"],
        "fresh": True,
        "refreshed": refreshed,
        "object_count": int(snapshot.get("object_count", 0)),
        "column_count": int(snapshot.get("column_count", 0)),
        "relationship_count": int(snapshot.get("relationship_count", 0)),
        "capabilities": context.capabilities,
        "permissions": context.permissions,
        "warnings": [*context.warnings, *snapshot.get("warnings", [])],
        "cache": cache,
    }


def context_response(session_id: str, database: Optional[str] = None) -> dict[str, Any]:
    context = get_context(session_id, database)
    snapshot = store.latest_snapshot(context.scope_key, context.permission_fingerprint)
    settings = get_settings()
    if snapshot:
        with _context_lock:
            _indexed_database_names[session_id].add(context.database_name)
    with _context_lock:
        indexed_databases = sorted(_indexed_database_names.get(session_id, set()), key=str.lower)
    return {
        "provider": context.provider, "server": context.server_name,
        "database": context.database_name, "databases": context.databases,
        "indexed_databases": indexed_databases,
        "schemas": context.schemas, "capabilities": context.capabilities,
        "permissions": context.permissions, "cache": _cache_info(snapshot),
        "warnings": context.warnings,
        "limits": {"graph_nodes": settings.schema_explorer_max_graph_nodes,
                   "graph_edges": settings.schema_explorer_max_graph_edges,
                   "initial_graph_nodes": settings.schema_explorer_initial_graph_nodes,
                   "expand_nodes": settings.schema_explorer_max_expand_nodes,
                   "search_page": 200, "max_depth": 5},
    }


def start_refresh(session_id: str, workspace_id: str, database: Optional[str], force: bool) -> dict[str, Any]:
    context = get_context(session_id, database, fresh=True)
    active = store.active_job("refresh", workspace_id, context.scope_key)
    if active:
        return _public_job(active)
    job = store.create_job("refresh", workspace_id, session_id, context.scope_key)
    _executor.submit(_refresh_worker, job["id"], session_id, context.database_name, force)
    return _public_job(job)


def _refresh_worker(job_id: str, session_id: str, database: str, force: bool) -> None:
    metric_started = time.perf_counter()
    store.update_job(job_id, status="running", progress=5, message="Checking database capabilities")
    conn: Optional[pyodbc.Connection] = None
    try:
        conn = _open_for(session_id, database)
        context = provider.context(conn)
        store.update_job(job_id, scope_key=context.scope_key, progress=15, message="Reading catalogue metadata")
        previous = store.latest_snapshot(context.scope_key, context.permission_fingerprint)
        if previous and not force and _cache_info(previous)["fresh"]:
            store.update_job(
                job_id, status="completed", progress=100, message="Existing catalogue is current",
                result_json=json.dumps({"snapshot_id": previous["id"], "reused": True}),
            )
            explorer_metrics.observe(explorer_metrics.REFRESH, time.perf_counter() - metric_started, "reused")
            return
        snapshot: Optional[dict[str, Any]] = None
        catalogue_started = time.perf_counter()
        for attempt in range(2):
            try:
                snapshot = provider.collect_snapshot(conn, context)
                break
            except CatalogChangedError:
                if attempt:
                    raise
                store.update_job(job_id, progress=25, message="Catalogue changed; retrying a consistent refresh")
        assert snapshot is not None
        catalogue_seconds = time.perf_counter() - catalogue_started
        current = store.get_job(job_id)
        if current and current.get("cancel_requested"):
            store.update_job(job_id, status="cancelled", message="Refresh cancelled")
            return
        store.update_job(job_id, progress=85, message="Publishing indexed catalogue")
        publish_started = time.perf_counter()
        store.save_snapshot(snapshot)
        with _context_lock:
            _indexed_database_names[session_id].add(context.database_name)
        store.record_changes(snapshot, previous)
        store.prune_snapshots(context.scope_key)
        publish_seconds = time.perf_counter() - publish_started
        with _context_lock:
            _context_cache.pop((session_id, database.lower()), None)
        store.update_job(
            job_id, status="completed", progress=100, message="Catalogue refreshed",
            result_json=json.dumps({
                "snapshot_id": snapshot["id"], "object_count": len(snapshot["objects"]),
                "column_count": len(snapshot["columns"]),
                "relationship_count": len(snapshot["relationships"]), "reused": False,
            }),
        )
        scope_label = context.scope_key[:12]
        explorer_metrics.gauge(explorer_metrics.SNAPSHOT_OBJECTS, len(snapshot["objects"]), scope_label)
        explorer_metrics.gauge(explorer_metrics.SNAPSHOT_COLUMNS, len(snapshot["columns"]), scope_label)
        explorer_metrics.observe(explorer_metrics.REFRESH, time.perf_counter() - metric_started, "completed")
        timing_logger.info(
            "schema_explorer_refresh_timing scope=%s catalogue_ms=%d publish_ms=%d total_ms=%d objects=%d columns=%d relationships=%d",
            context.scope_key[:12], round(catalogue_seconds * 1000), round(publish_seconds * 1000),
            round((time.perf_counter() - metric_started) * 1000), len(snapshot["objects"]),
            len(snapshot["columns"]), len(snapshot["relationships"]),
        )
    except ExplorerError as exc:
        explorer_metrics.observe(explorer_metrics.REFRESH, time.perf_counter() - metric_started, "failed")
        store.update_job(job_id, status="failed", message=exc.message,
                         error_json=json.dumps({"code": exc.code, "message": exc.message, "retryable": exc.retryable}))
    except CatalogChangedError:
        explorer_metrics.observe(explorer_metrics.REFRESH, time.perf_counter() - metric_started, "concurrent_ddl")
        store.update_job(job_id, status="failed", message="Database schema changed during refresh.",
                         error_json=json.dumps({"code": "CONCURRENT_DDL", "message": "Database schema kept changing during refresh. Try again.", "retryable": True}))
    except pyodbc.Error:
        explorer_metrics.observe(explorer_metrics.REFRESH, time.perf_counter() - metric_started, "database_error")
        logger.exception("Schema Explorer refresh database error job=%s", job_id)
        store.update_job(job_id, status="failed", message="Metadata refresh failed.",
                         error_json=json.dumps({"code": "DATABASE_ERROR", "message": "Metadata refresh failed without publishing partial data.", "retryable": True}))
    except Exception:
        explorer_metrics.observe(explorer_metrics.REFRESH, time.perf_counter() - metric_started, "internal_error")
        logger.exception("Schema Explorer refresh unexpected error job=%s", job_id)
        store.update_job(job_id, status="failed", message="Metadata refresh failed.",
                         error_json=json.dumps({"code": "INTERNAL_ERROR", "message": "Metadata refresh failed.", "retryable": False}))
    finally:
        if conn is not None:
            _connection_pool.release(session_id, database, conn)


def get_job(job_id: str, workspace_id: str) -> dict[str, Any]:
    job = store.get_job(job_id, workspace_id)
    if not job:
        raise ExplorerError(404, "JOB_NOT_FOUND", "Explorer job was not found.")
    if job["kind"] == "profile" and job["status"] == "completed":
        with _profile_lock:
            cached = _profile_results.get(job_id)
            if cached and time.monotonic() - cached[0] < 300:
                job["result"] = cached[1]
    return _public_job(job)


def cancel_job(job_id: str, workspace_id: str) -> dict[str, Any]:
    if not store.cancel_job(job_id, workspace_id):
        job = store.get_job(job_id, workspace_id)
        if not job:
            raise ExplorerError(404, "JOB_NOT_FOUND", "Explorer job was not found.")
    with _profile_lock:
        _profile_results.pop(job_id, None)
    return get_job(job_id, workspace_id)


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {key: job.get(key) for key in (
        "id", "kind", "status", "progress", "message", "created_at", "updated_at", "result", "error"
    )}


def _snapshot_for(session_id: str, database: Optional[str] = None) -> tuple[ProviderContext, dict[str, Any]]:
    context = get_context(session_id, database)
    snapshot = store.latest_snapshot(context.scope_key, context.permission_fingerprint)
    if not snapshot:
        explorer_metrics.count(explorer_metrics.CACHE, "miss")
        raise ExplorerError(409, "SNAPSHOT_REQUIRED", "Refresh the metadata catalogue before exploring this database.", True)
    explorer_metrics.count(explorer_metrics.CACHE, "fresh" if _cache_info(snapshot)["fresh"] else "stale")
    return context, snapshot


def search(session_id: str, query: str, kinds: list[str], schemas: list[str], mode: str,
           cursor: Optional[str], limit: int, database: Optional[str]) -> dict[str, Any]:
    if database == "*":
        return _search_indexed_databases(session_id, query, kinds, schemas, mode, cursor, limit)
    context, snapshot = _snapshot_for(session_id, database)
    offset = _decode_cursor(cursor)
    limit = max(1, min(limit, 200))
    cache_key = (snapshot["id"], query, tuple(sorted(kinds)), tuple(sorted(schemas)), mode, offset, limit)
    with _search_cache_lock:
        cached_entry = _search_cache.get(cache_key)
        if cached_entry and time.monotonic() - cached_entry[0] >= 30:
            _search_cache.pop(cache_key, None)
            cached_entry = None
    if cached_entry is not None:
        explorer_metrics.count(explorer_metrics.CACHE, "search_memory")
        return cached_entry[1]
    if mode == "fuzzy" and query.strip():
        candidates = store.fuzzy_candidates(snapshot["id"], kinds, schemas)
        try:
            from rapidfuzz.fuzz import WRatio
            scored = [(float(WRatio(query, item["search_text"])), item) for item in candidates]
        except ImportError:
            from difflib import SequenceMatcher
            scored = [(SequenceMatcher(None, query.lower(), item["name"].lower()).ratio() * 100, item)
                      for item in candidates]
        scored = [(score, item) for score, item in scored if score >= 35]
        scored.sort(key=lambda pair: (-pair[0], pair[1]["name"].lower()))
        total = len(scored)
        selected = scored[offset:offset + limit]
        items = [_search_result(item, score / 100, query) for score, item in selected]
    else:
        items_raw, total = store.search_items(snapshot["id"], query, kinds, schemas, mode, offset, limit)
        items = [_search_result(item, 1.0, query) for item in items_raw]
    next_cursor = str(offset + limit) if offset + limit < total else None
    warnings = list(snapshot.get("warnings", []))
    if _cache_info(snapshot)["stale"]:
        warnings.insert(0, "Showing a stale catalogue snapshot. Refresh to verify recent DDL changes.")
    explorer_metrics.observe(explorer_metrics.SEARCH_RESULTS, total)
    result = {"items": items, "total": total, "next_cursor": next_cursor,
              "partial": False, "warnings": warnings, "cache": _cache_info(snapshot),
              "permissions": context.permissions}
    with _search_cache_lock:
        _search_cache[cache_key] = (time.monotonic(), result)
        while len(_search_cache) > 512:
            _search_cache.pop(next(iter(_search_cache)))
    return result


def _search_indexed_databases(session_id: str, query: str, kinds: list[str], schemas: list[str],
                              mode: str, cursor: Optional[str], limit: int) -> dict[str, Any]:
    offset = _decode_cursor(cursor)
    limit = max(1, min(limit, 200))
    with _context_lock:
        database_names = sorted(_indexed_database_names.get(session_id, set()), key=str.lower)
    if not database_names:
        current = get_context(session_id)
        database_names = [current.database_name]
    scoped: list[tuple[ProviderContext, dict[str, Any]]] = []
    warnings: list[str] = []
    for database_name in database_names:
        try:
            context = get_context(session_id, database_name)
            snapshot = store.latest_snapshot(context.scope_key, context.permission_fingerprint)
            if snapshot:
                scoped.append((context, snapshot))
        except ExplorerError:
            warnings.append(f"{database_name}: metadata access could not be revalidated, so its cached snapshot was excluded.")
    if not scoped:
        raise ExplorerError(409, "SNAPSHOT_REQUIRED", "Index at least one accessible database before cross-database search.", True)

    if mode == "fuzzy" and query.strip():
        candidates = [
            item for _, snapshot in scoped
            for item in store.fuzzy_candidates(snapshot["id"], kinds, schemas)
        ]
        try:
            from rapidfuzz.fuzz import WRatio
            scored = [(float(WRatio(query, item["search_text"])), item) for item in candidates]
        except ImportError:
            from difflib import SequenceMatcher
            scored = [(SequenceMatcher(None, query.lower(), item["name"].lower()).ratio() * 100, item)
                      for item in candidates]
        scored = [(score, item) for score, item in scored if score >= 35]
        scored.sort(key=lambda pair: (-pair[0], pair[1]["database_name"].lower(), pair[1]["name"].lower()))
        total = len(scored)
        items = [_search_result(item, score / 100, query) for score, item in scored[offset:offset + limit]]
    else:
        per_database_limit = offset + limit
        collected: list[dict[str, Any]] = []
        total = 0
        for _, snapshot in scoped:
            rows, row_total = store.search_items(
                snapshot["id"], query, kinds, schemas, mode, 0, per_database_limit
            )
            collected.extend(rows)
            total += row_total
        kind_order = {"table": 0, "view": 1, "column": 2}
        collected.sort(key=lambda item: (
            kind_order.get(item["kind"], 3), item["name"].lower(),
            item["database_name"].lower(), item["qualified_name"].lower(),
        ))
        items = [_search_result(item, 1.0, query) for item in collected[offset:offset + limit]]

    infos = [_cache_info(snapshot) for _, snapshot in scoped]
    snapshot_ids = sorted(str(info["snapshot_id"]) for info in infos)
    multi_cache = {
        "snapshot_id": "multi:" + hashlib.sha256("|".join(snapshot_ids).encode("utf-8")).hexdigest()[:24],
        "created_at": min((str(info["created_at"]) for info in infos if info["created_at"]), default=None),
        "age_seconds": max((int(info["age_seconds"] or 0) for info in infos), default=0),
        "fresh": all(bool(info["fresh"]) for info in infos),
        "stale": any(bool(info["stale"]) for info in infos),
        "item_count": sum(int(info["item_count"]) for info in infos),
    }
    permissions = {
        key: all(bool(context.permissions.get(key)) for context, _ in scoped)
        for key in scoped[0][0].permissions
    }
    for context, snapshot in scoped:
        warnings.extend(f"{context.database_name}: {warning}" for warning in snapshot.get("warnings", []))
    return {
        "items": items, "total": total,
        "next_cursor": str(offset + limit) if offset + limit < total else None,
        "partial": False, "warnings": warnings, "cache": multi_cache,
        "permissions": permissions,
    }


def _search_result(item: dict[str, Any], score: float, query: str) -> dict[str, Any]:
    highlights = [query] if query and query.lower() in item["search_text"].lower() else []
    return {
        "id": item["item_id"], "kind": item["kind"], "name": item["name"],
        "qualified_name": item["qualified_name"], "database": item["database_name"],
        "schema": item["schema_name"], "parent_id": item.get("parent_id"),
        "parent_name": item.get("parent_name"), "data_type": item.get("data_type"),
        "description": item.get("description"), "score": round(score, 3),
        "highlights": highlights, "flags": item.get("flags", []),
    }


def _decode_cursor(cursor: Optional[str]) -> int:
    if not cursor:
        return 0
    try:
        value = int(cursor)
    except ValueError as exc:
        raise ExplorerError(422, "INVALID_CURSOR", "Search cursor is invalid.") from exc
    return max(0, value)


def object_detail(session_id: str, requested_id: str, database: Optional[str] = None) -> dict[str, Any]:
    context, snapshot = _snapshot_for(session_id, database)
    row = store.object_row(snapshot["id"], requested_id)
    selected_id = requested_id
    if not row:
        item = store.search_item(snapshot["id"], requested_id)
        if item and item.get("parent_id"):
            row = store.object_row(snapshot["id"], item["parent_id"])
        if not row:
            raise ExplorerError(404, "OBJECT_NOT_FOUND", "The selected database object no longer exists.")
    return _detail_from_row(context, snapshot, row, selected_id)


def _detail_from_row(context: ProviderContext, snapshot: dict[str, Any], row: dict[str, Any],
                     selected_id: Optional[str] = None) -> dict[str, Any]:
    columns = [_column_api(col) for col in store.object_columns(snapshot["id"], row["id"])]
    relationships = [_relationship_api(rel) for rel in store.relationships_for(snapshot["id"], [row["id"]])]
    dependencies = [_dependency_api(dep) for dep in store.dependencies_for(snapshot["id"], [row["id"]])]
    constraints = store.object_constraints(snapshot["id"], row["id"])
    indexes = store.object_indexes(snapshot["id"], row["id"])
    metadata = row.get("metadata", {})
    warnings = list(metadata.get("warnings", []))
    if not relationships and row["kind"] == "table":
        warnings.append({"code": "ISOLATED_TABLE", "severity": "info",
                         "message": "No declared foreign-key relationships were found.", "evidence": "catalog"})
    raw = {key: value for key, value in metadata.items() if key not in {"constraints", "indexes", "triggers", "warnings"}}
    raw["selected_id"] = selected_id or row["id"]
    return {
        "id": row["id"], "native_id": row["native_id"], "kind": row["kind"],
        "database": row["database_name"], "schema": row["schema_name"], "name": row["name"],
        "qualified_name": row["qualified_name"], "description": row.get("description"),
        "created_at": row.get("created_at"), "modified_at": row.get("modified_at"),
        "row_count": row.get("row_count"), "data_size_bytes": row.get("data_size_bytes"),
        "index_size_bytes": row.get("index_size_bytes"), "partition_count": row.get("partition_count"),
        "columns": columns, "constraints": constraints,
        "indexes": indexes, "relationships": relationships,
        "dependencies": dependencies, "triggers": metadata.get("triggers", []),
        "warnings": warnings, "raw_metadata": raw,
        "capabilities": snapshot["capabilities"], "permissions": context.permissions,
        "snapshot_id": snapshot["id"],
    }


def _column_api(col: dict[str, Any]) -> dict[str, Any]:
    meta = col.get("metadata", {})
    return {
        "id": col["id"], "object_id": col["object_id"], "name": col["name"],
        "ordinal": col["ordinal"], "data_type": col["data_type"],
        "max_length": col.get("max_length"), "precision": col.get("precision"),
        "scale": col.get("scale"), "nullable": bool(col["nullable"]),
        "default": col.get("default_value"), "identity": bool(col["identity_flag"]),
        "computed": bool(col["computed_flag"]),
        "computed_definition": col.get("computed_definition"),
        "primary_key": bool(col["primary_key_flag"]), "foreign_key": bool(col["foreign_key_flag"]),
        "unique": bool(col["unique_flag"]), "sensitive": bool(col["sensitive_flag"]),
        "sensitivity_label": col.get("sensitivity_label"), "description": col.get("description"),
        "constraint_names": meta.get("constraint_names", []), "index_names": meta.get("index_names", []),
    }


def _relationship_api(rel: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": rel["id"], "name": rel["name"], "source_id": rel["source_id"],
        "target_id": rel["target_id"], "source_name": rel["source_name"],
        "target_name": rel["target_name"], "column_mappings": rel["column_mappings"],
        "cardinality": rel["cardinality"], "delete_action": rel["delete_action"],
        "update_action": rel["update_action"], "derived": bool(rel["derived_flag"]),
        "evidence": rel["evidence"],
    }


def _dependency_api(dep: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": dep["id"], "source_id": dep["source_id"], "target_id": dep.get("target_id"),
        "source_name": dep["source_name"], "target_name": dep["target_name"],
        "kind": dep["kind"], "ambiguous": bool(dep["ambiguous_flag"]),
    }


def graph(session_id: str, root_id: str, depth: int, direction: str = "both",
          include_dependencies: bool = False, database: Optional[str] = None,
          node_limit: Optional[int] = None, neighbor_offset: int = 0) -> dict[str, Any]:
    context, snapshot = _snapshot_for(session_id, database)
    if not store.object_row(snapshot["id"], root_id):
        item = store.search_item(snapshot["id"], root_id)
        root_id = item.get("parent_id") if item and item.get("parent_id") else root_id
    if not store.object_row(snapshot["id"], root_id):
        raise ExplorerError(404, "OBJECT_NOT_FOUND", "Graph root was not found in the current snapshot.")
    settings = get_settings()
    depth = max(0, min(depth, 5))
    node_limit = max(1, min(node_limit or settings.schema_explorer_max_graph_nodes,
                            settings.schema_explorer_max_graph_nodes))
    neighbor_offset = max(0, neighbor_offset)
    visited = {root_id: 0}
    queue: deque[tuple[str, int]] = deque([(root_id, 0)])
    collected_relationships: dict[str, dict[str, Any]] = {}
    collected_dependencies: dict[str, dict[str, Any]] = {}
    candidate_neighbors: dict[str, dict[str, int]] = defaultdict(dict)
    truncated_neighbors: dict[str, set[str]] = defaultdict(set)
    unresolved_nodes: dict[str, dict[str, Any]] = {}
    partial = False
    while queue:
        current, current_depth = queue.popleft()
        if current_depth >= depth:
            continue
        rels = store.relationships_for(snapshot["id"], [current])
        deps = store.dependencies_for(snapshot["id"], [current]) if include_dependencies else []
        for rel in rels:
            if direction == "outbound" and rel["source_id"] != current:
                continue
            if direction == "inbound" and rel["target_id"] != current:
                continue
            neighbor = rel["target_id"] if rel["source_id"] == current else rel["source_id"]
            if neighbor not in visited:
                ordinal = candidate_neighbors[current].setdefault(neighbor, len(candidate_neighbors[current]))
                if current == root_id and ordinal < neighbor_offset:
                    continue
                if len(visited) >= node_limit:
                    partial = True
                    truncated_neighbors[current].add(neighbor)
                    continue
                visited[neighbor] = current_depth + 1
                queue.append((neighbor, current_depth + 1))
            collected_relationships[rel["id"]] = rel
        for dep in deps:
            target = dep.get("target_id")
            if not target:
                if direction != "inbound" and dep["source_id"] == current:
                    unresolved_id = "unresolved|" + hashlib.sha256(
                        f"{snapshot['scope_key']}:{dep['target_name']}".encode("utf-8")
                    ).hexdigest()[:24]
                    if unresolved_id not in visited:
                        ordinal = candidate_neighbors[current].setdefault(
                            unresolved_id, len(candidate_neighbors[current])
                        )
                        if current == root_id and ordinal < neighbor_offset:
                            continue
                        if len(visited) >= node_limit:
                            partial = True
                            truncated_neighbors[current].add(unresolved_id)
                            continue
                        visited[unresolved_id] = current_depth + 1
                        unresolved_nodes[unresolved_id] = {
                            "id": unresolved_id, "kind": "unresolved", "database": snapshot["database_name"],
                            "schema": "?", "name": dep["target_name"], "qualified_name": dep["target_name"],
                            "columns": [], "column_count": 0, "row_count": None, "warning_count": 1,
                            "depth": current_depth + 1, "cluster_count": None,
                        }
                    collected_dependencies[dep["id"]] = {**dep, "target_id": unresolved_id}
                continue
            if direction == "outbound" and dep["source_id"] != current:
                continue
            if direction == "inbound" and target != current:
                continue
            neighbor = target if dep["source_id"] == current else dep["source_id"]
            if neighbor not in visited:
                ordinal = candidate_neighbors[current].setdefault(neighbor, len(candidate_neighbors[current]))
                if current == root_id and ordinal < neighbor_offset:
                    continue
                if len(visited) >= node_limit:
                    partial = True
                    truncated_neighbors[current].add(neighbor)
                    continue
                visited[neighbor] = current_depth + 1
                queue.append((neighbor, current_depth + 1))
            collected_dependencies[dep["id"]] = dep
        if len(collected_relationships) + len(collected_dependencies) >= settings.schema_explorer_max_graph_edges:
            partial = True
            break
    rows = store.objects_by_ids(snapshot["id"], list(visited))
    rows_by_id = {row["id"]: row for row in rows}
    nodes = []
    for row in rows:
        all_columns = store.object_columns(snapshot["id"], row["id"])
        meta = row.get("metadata", {})
        nodes.append({
            "id": row["id"], "kind": row["kind"], "database": row["database_name"],
            "schema": row["schema_name"], "name": row["name"], "qualified_name": row["qualified_name"],
            "columns": [_column_api(col) for col in all_columns[:20]], "column_count": len(all_columns),
            "row_count": row.get("row_count"), "warning_count": len(meta.get("warnings", [])),
            "depth": visited[row["id"]], "cluster_count": None,
        })
    nodes.extend(unresolved_nodes.values())
    cluster_cursors: list[int] = []
    cluster_edges = []
    for parent_id, hidden_ids in truncated_neighbors.items():
        if not hidden_ids or parent_id not in rows_by_id:
            continue
        parent = rows_by_id[parent_id]
        next_offset = min(candidate_neighbors[parent_id][hidden_id] for hidden_id in hidden_ids)
        cluster_cursors.append(next_offset)
        cluster_id = f"cluster|{parent_id}|{next_offset}"
        nodes.append({
            "id": cluster_id, "kind": "cluster", "database": parent["database_name"],
            "schema": parent["schema_name"], "name": f"{len(hidden_ids)} more objects",
            "qualified_name": f"More relationships for {parent['qualified_name']}",
            "columns": [], "column_count": 0, "row_count": None, "warning_count": 0,
            "depth": visited[parent_id] + 1, "cluster_count": len(hidden_ids),
        })
        cluster_edges.append({
            "id": f"cluster-edge|{parent_id}|{next_offset}", "kind": "cluster",
            "source": parent_id, "target": cluster_id, "label": f"{len(hidden_ids)} more",
            "column_mappings": [], "cardinality": "continuation", "depth": visited[parent_id] + 1,
            "derived": True, "evidence": "truncated", "delete_action": None, "update_action": None,
        })
    edges = [{
        "id": rel["id"], "kind": "relationship", "source": rel["source_id"],
        "target": rel["target_id"], "label": rel["name"],
        "column_mappings": rel["column_mappings"], "cardinality": rel["cardinality"],
        "depth": max(visited.get(rel["source_id"], 0), visited.get(rel["target_id"], 0)),
        "derived": bool(rel["derived_flag"]), "evidence": rel["evidence"],
        "delete_action": rel["delete_action"], "update_action": rel["update_action"],
    } for rel in collected_relationships.values()
        if rel["source_id"] in visited and rel["target_id"] in visited]
    edges.extend({
        "id": dep["id"], "kind": "dependency", "source": dep["source_id"],
        "target": dep["target_id"], "label": dep["kind"], "column_mappings": [],
        "cardinality": "dependency", "depth": max(visited.get(dep["source_id"], 0), visited.get(dep["target_id"], 0)),
        "derived": False, "evidence": "catalog", "delete_action": None, "update_action": None,
    } for dep in collected_dependencies.values()
        if dep["source_id"] in visited and dep.get("target_id") in visited)
    edges.extend(_derived_many_to_many(snapshot["id"], visited, collected_relationships, edges))
    edges.extend(cluster_edges)
    warnings = []
    if partial:
        warnings.append("Graph limits were reached. The view is partial; expand a smaller branch or apply filters.")
    if _cache_info(snapshot)["stale"]:
        warnings.append("Graph is based on a stale metadata snapshot.")
    output_edges = edges[:settings.schema_explorer_max_graph_edges]
    explorer_metrics.observe(explorer_metrics.GRAPH_NODES, len(nodes))
    explorer_metrics.observe(explorer_metrics.GRAPH_EDGES, len(output_edges))
    return {"root_id": root_id, "nodes": nodes, "edges": output_edges,
            "snapshot_id": snapshot["id"], "depth": depth, "partial": partial,
            "next_cursor": str(min(cluster_cursors)) if cluster_cursors else (str(depth + 1) if partial and depth < 5 else None),
            "warnings": warnings, "cache": _cache_info(snapshot),
            "permissions": context.permissions}


def _derived_many_to_many(snapshot_id: str, visited: dict[str, int],
                          relationships: dict[str, dict[str, Any]], existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rel in relationships.values():
        by_source[rel["source_id"]].append(rel)
    existing_pairs = {frozenset((edge["source"], edge["target"])) for edge in existing}
    result = []
    for association, rels in by_source.items():
        targets = {rel["target_id"] for rel in rels}
        if len(rels) != 2 or len(targets) != 2 or not targets.issubset(visited):
            continue
        association_row = store.object_row(snapshot_id, association)
        foreign_key_columns = {
            mapping["source_column"] for rel in rels for mapping in rel["column_mappings"]
        }
        unique_sets = [
            set(index.get("columns", []))
            for index in (association_row or {}).get("metadata", {}).get("indexes", [])
            if index.get("unique") or index.get("primary_key")
        ]
        if not foreign_key_columns or not any(columns == foreign_key_columns for columns in unique_sets):
            continue
        left, right = sorted(targets)
        if frozenset((left, right)) in existing_pairs:
            continue
        result.append({
            "id": f"derived:m2m:{association}:{left}:{right}", "kind": "many-to-many",
            "source": left, "target": right, "label": "many-to-many via association table",
            "column_mappings": [], "cardinality": "many-to-many",
            "depth": max(visited[left], visited[right]), "derived": True,
            "evidence": "derived", "delete_action": None, "update_action": None,
        })
    return result


def impact(session_id: str, object_id: str, database: Optional[str] = None) -> dict[str, Any]:
    return graph(session_id, object_id, 5, "both", True, database)


def start_profile(session_id: str, workspace_id: str, column_id: str,
                  include_samples: bool, database: Optional[str]) -> dict[str, Any]:
    context, snapshot = _snapshot_for(session_id, database)
    if not context.permissions["profiling"]:
        raise ExplorerError(403, "PROFILING_DISABLED", "Column profiling is disabled or not permitted.")
    column = store.column_row(snapshot["id"], column_id)
    if not column:
        raise ExplorerError(404, "COLUMN_NOT_FOUND", "The selected column no longer exists.")
    if column.get("sensitive_flag"):
        raise ExplorerError(403, "SENSITIVE_COLUMN", "Profiling is blocked for sensitive columns.")
    if include_samples and not context.permissions["sample_values"]:
        raise ExplorerError(403, "SAMPLES_DISABLED", "Sample values are disabled or not permitted.")
    job = store.create_job("profile", workspace_id, session_id, context.scope_key)
    _executor.submit(_profile_worker, job["id"], session_id, context.database_name,
                     snapshot["id"], column_id, include_samples)
    return _public_job(job)


def _profile_worker(job_id: str, session_id: str, database: str, snapshot_id: str,
                    column_id: str, include_samples: bool) -> None:
    metric_started = time.perf_counter()
    store.update_job(job_id, status="running", progress=10, message="Running bounded column profile")
    conn: Optional[pyodbc.Connection] = None
    try:
        job = store.get_job(job_id)
        if job and job.get("cancel_requested"):
            store.update_job(job_id, status="cancelled", message="Profile cancelled")
            return
        column = store.column_row(snapshot_id, column_id)
        obj = store.object_row(snapshot_id, column["object_id"]) if column else None
        if not column or not obj:
            raise ExplorerError(404, "STALE_SNAPSHOT", "The profiled object is no longer available.")
        conn = _open_for(session_id, database)
        result = provider.profile_column(conn, obj, column, include_samples)
        job = store.get_job(job_id)
        if job and job.get("cancel_requested"):
            store.update_job(job_id, status="cancelled", message="Profile cancelled")
            return
        with _profile_lock:
            _profile_results[job_id] = (time.monotonic(), result)
            for key, (created, _) in list(_profile_results.items()):
                if time.monotonic() - created > 300:
                    _profile_results.pop(key, None)
        persisted = {key: value for key, value in result.items() if key != "sample_values"}
        persisted["sample_values_available"] = bool(result.get("sample_values"))
        store.update_job(job_id, status="completed", progress=100, message="Profile completed",
                         result_json=json.dumps(persisted, default=str))
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "completed")
    except ExplorerError as exc:
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "failed")
        store.update_job(job_id, status="failed", message=exc.message,
                         error_json=json.dumps({"code": exc.code, "message": exc.message, "retryable": exc.retryable}))
    except PermissionError as exc:
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "denied")
        store.update_job(job_id, status="failed", message=str(exc),
                         error_json=json.dumps({"code": "PERMISSION_DENIED", "message": str(exc), "retryable": False}))
    except pyodbc.Error:
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "database_error")
        logger.warning("Schema Explorer profiling failed job=%s", job_id)
        store.update_job(job_id, status="failed", message="Profiling query failed or timed out.",
                         error_json=json.dumps({"code": "PROFILE_FAILED", "message": "Profiling query failed or timed out.", "retryable": True}))
    except Exception:
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "internal_error")
        logger.exception("Schema Explorer profiling unexpected error job=%s", job_id)
        store.update_job(job_id, status="failed", message="Profiling failed.",
                         error_json=json.dumps({"code": "INTERNAL_ERROR", "message": "Profiling failed.", "retryable": False}))
    finally:
        if conn is not None:
            _connection_pool.release(session_id, database, conn)


def start_relationship_validation(session_id: str, workspace_id: str, relationship_id: str,
                                  database: Optional[str]) -> dict[str, Any]:
    context, snapshot = _snapshot_for(session_id, database)
    if not context.permissions["profiling"]:
        raise ExplorerError(403, "VALIDATION_DISABLED", "Relationship validation is disabled or not permitted.")
    relationship = store.relationship_row(snapshot["id"], relationship_id)
    if not relationship or relationship.get("derived_flag"):
        raise ExplorerError(404, "RELATIONSHIP_NOT_FOUND", "A physical relationship was not found.")
    job = store.create_job("profile", workspace_id, session_id, context.scope_key)
    _executor.submit(_relationship_validation_worker, job["id"], session_id,
                     context.database_name, snapshot["id"], relationship_id)
    return _public_job(job)


def _relationship_validation_worker(job_id: str, session_id: str, database: str,
                                    snapshot_id: str, relationship_id: str) -> None:
    metric_started = time.perf_counter()
    store.update_job(job_id, status="running", progress=10, message="Checking orphaned references")
    conn: Optional[pyodbc.Connection] = None
    try:
        relationship = store.relationship_row(snapshot_id, relationship_id)
        source = store.object_row(snapshot_id, relationship["source_id"]) if relationship else None
        target = store.object_row(snapshot_id, relationship["target_id"]) if relationship else None
        if not relationship or not source or not target:
            raise ExplorerError(409, "STALE_SNAPSHOT", "Relationship metadata is no longer available.")
        conn = _open_for(session_id, database)
        result = provider.validate_relationship(conn, source, target, relationship)
        job = store.get_job(job_id)
        if job and job.get("cancel_requested"):
            store.update_job(job_id, status="cancelled", message="Relationship validation cancelled")
            return
        with _profile_lock:
            _profile_results[job_id] = (time.monotonic(), result)
        store.update_job(job_id, status="completed", progress=100,
                         message="Relationship validation completed",
                         result_json=json.dumps(result, default=str))
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "validation_completed")
    except ExplorerError as exc:
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "validation_failed")
        store.update_job(job_id, status="failed", message=exc.message,
                         error_json=json.dumps({"code": exc.code, "message": exc.message, "retryable": exc.retryable}))
    except (PermissionError, ValueError) as exc:
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "validation_denied")
        store.update_job(job_id, status="failed", message=str(exc),
                         error_json=json.dumps({"code": "VALIDATION_DENIED", "message": str(exc), "retryable": False}))
    except pyodbc.Error:
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "validation_database_error")
        logger.warning("Schema Explorer relationship validation failed job=%s", job_id)
        store.update_job(job_id, status="failed", message="Relationship validation failed or timed out.",
                         error_json=json.dumps({"code": "VALIDATION_FAILED", "message": "Relationship validation failed or timed out.", "retryable": True}))
    except Exception:
        explorer_metrics.observe(explorer_metrics.PROFILE, time.perf_counter() - metric_started, "validation_internal_error")
        logger.exception("Schema Explorer relationship validation unexpected error job=%s", job_id)
        store.update_job(job_id, status="failed", message="Relationship validation failed.",
                         error_json=json.dumps({"code": "INTERNAL_ERROR", "message": "Relationship validation failed.", "retryable": False}))
    finally:
        if conn is not None:
            _connection_pool.release(session_id, database, conn)


def compare(session_id: str, kind: str, left_id: str, right_id: str,
            database: Optional[str] = None) -> dict[str, Any]:
    context, snapshot = _snapshot_for(session_id, database)
    if kind == "schema":
        left = store.objects_in_schema(snapshot["id"], left_id)
        right = store.objects_in_schema(snapshot["id"], right_id)
        return _compare_named(left, right, "name", left_id, right_id)
    left_row = store.object_row(snapshot["id"], left_id)
    right_row = store.object_row(snapshot["id"], right_id)
    if not left_row or not right_row:
        raise ExplorerError(404, "OBJECT_NOT_FOUND", "One of the compared objects was not found.")
    left = _detail_from_row(context, snapshot, left_row)
    right = _detail_from_row(context, snapshot, right_row)
    columns = _compare_named(left["columns"], right["columns"], "name",
                             left["qualified_name"], right["qualified_name"])
    indexes = _compare_named(left["indexes"], right["indexes"], "name",
                             left["qualified_name"], right["qualified_name"])
    constraints = _compare_named(left["constraints"], right["constraints"], "name",
                                 left["qualified_name"], right["qualified_name"])
    return {"kind": "table", "left": left["qualified_name"], "right": right["qualified_name"],
            "columns": columns, "indexes": indexes, "constraints": constraints,
            "snapshot_id": snapshot["id"]}


def _compare_named(left: list[dict[str, Any]], right: list[dict[str, Any]], key: str,
                   left_name: str, right_name: str) -> dict[str, Any]:
    left_map = {str(item[key]).lower(): item for item in left}
    right_map = {str(item[key]).lower(): item for item in right}
    added = [right_map[name] for name in sorted(right_map.keys() - left_map.keys())]
    removed = [left_map[name] for name in sorted(left_map.keys() - right_map.keys())]
    changed = [{"name": name, "left": left_map[name], "right": right_map[name]}
               for name in sorted(left_map.keys() & right_map.keys())
               if _comparable(left_map[name]) != _comparable(right_map[name])]
    return {"left": left_name, "right": right_name, "added": added,
            "removed": removed, "changed": changed, "unchanged_count":
            len(left_map.keys() & right_map.keys()) - len(changed)}


def _comparable(value: dict[str, Any]) -> str:
    ignored = {"id", "object_id", "snapshot_id", "qualified_name", "database", "schema"}
    return json.dumps({k: v for k, v in value.items() if k not in ignored}, sort_keys=True, default=str)


def history(session_id: str, database: Optional[str] = None) -> dict[str, Any]:
    context = get_context(session_id, database)
    return {"items": store.snapshot_history(context.scope_key, context.permission_fingerprint), "scope": context.scope_key}


def change_history(session_id: str, database: Optional[str] = None) -> dict[str, Any]:
    context = get_context(session_id, database)
    return {"items": store.changes(context.scope_key, context.permission_fingerprint), "scope": context.scope_key}


def list_artifacts(session_id: str, workspace_id: str, kind: Optional[str],
                   database: Optional[str]) -> list[dict[str, Any]]:
    context, snapshot = _snapshot_for(session_id, database)
    visible_ids = store.visible_item_ids(snapshot["id"])
    return [
        artifact for artifact in store.list_artifacts(workspace_id, context.scope_key, kind)
        if not artifact.get("target_id") or artifact["target_id"] in visible_ids
    ]


def permission_filter_layout(session_id: str, layout: dict[str, Any],
                             database: Optional[str]) -> dict[str, Any]:
    context, snapshot = _snapshot_for(session_id, database)
    if layout["database_scope"] != context.scope_key:
        raise ExplorerError(409, "DATABASE_MISMATCH", "Connect to the database used by this shared layout.")
    visible_ids = store.visible_item_ids(snapshot["id"])
    if layout.get("root_id") and layout["root_id"] not in visible_ids:
        raise ExplorerError(404, "SHARE_NOT_VISIBLE", "The shared layout root is not visible to this database principal.")
    filtered = {**layout, "state": dict(layout.get("state", {}))}
    positions = filtered["state"].get("positions")
    if isinstance(positions, dict):
        filtered["state"]["positions"] = {
            object_id: position for object_id, position in positions.items() if object_id in visible_ids
        }
    selection = filtered["state"].get("selection")
    if isinstance(selection, dict):
        selected_ids = selection.get("object_ids")
        filtered["state"]["selection"] = {
            **selection,
            "object_ids": [
                object_id for object_id in (selected_ids if isinstance(selected_ids, list) else [])
                if isinstance(object_id, str) and object_id in visible_ids
            ],
            "active_object_id": selection.get("active_object_id")
            if selection.get("active_object_id") in visible_ids else None,
        }
    return filtered


def diagnostics(session_id: str, database: Optional[str] = None) -> dict[str, Any]:
    _, snapshot = _snapshot_for(session_id, database)
    with _diagnostics_lock:
        cached = _diagnostics_cache.get(snapshot["id"])
    if cached is not None:
        return cached
    objects = store.all_objects(snapshot["id"])
    relationships = store.all_relationships(snapshot["id"])
    columns = store.all_columns(snapshot["id"])
    connected = {rel["source_id"] for rel in relationships} | {rel["target_id"] for rel in relationships}
    findings: list[dict[str, Any]] = []
    for obj in objects:
        if obj["kind"] != "table":
            continue
        meta = obj.get("metadata", {})
        findings.extend({**warning, "object_id": obj["id"], "qualified_name": obj["qualified_name"]}
                        for warning in meta.get("warnings", []))
        if obj["id"] not in connected:
            findings.append({"code": "ISOLATED_TABLE", "severity": "info", "evidence": "catalog",
                             "object_id": obj["id"], "qualified_name": obj["qualified_name"],
                             "message": "Table has no declared foreign-key relationship."})
        if re.search(r"\s", obj["name"]):
            findings.append({"code": "NAMING_WHITESPACE", "severity": "info", "evidence": "heuristic",
                             "object_id": obj["id"], "qualified_name": obj["qualified_name"],
                             "message": "Object name contains whitespace; review naming consistency."})
    table_by_hint: dict[str, dict[str, Any]] = {}
    object_by_id = {obj["id"]: obj for obj in objects}
    for obj in objects:
        if obj["kind"] == "table":
            normalized = re.sub(r"[^a-z0-9]", "", obj["name"].lower()).rstrip("s")
            table_by_hint[normalized] = obj
    fk_column_ids = {
        mapping["source_column_id"]
        for rel in relationships for mapping in rel["column_mappings"]
        if mapping.get("source_column_id")
    }
    fk_column_names = {
        (rel["source_id"], str(mapping.get("source_column", "")).lower())
        for rel in relationships for mapping in rel["column_mappings"]
        if mapping.get("source_column")
    }
    for col in columns:
        if (col["id"] in fk_column_ids
                or (col["object_id"], col["name"].lower()) in fk_column_names
                or col["primary_key_flag"]):
            continue
        hint = re.sub(r"[^a-z0-9]", "", col["name"].lower())
        hint = re.sub(r"(identifier|id|key)$", "", hint)
        candidate = table_by_hint.get(hint.rstrip("s"))
        if candidate and candidate["id"] != col["object_id"]:
            source = object_by_id.get(col["object_id"])
            findings.append({
                "code": "POSSIBLE_UNDOCUMENTED_RELATIONSHIP", "severity": "info",
                "evidence": "heuristic", "object_id": col["object_id"],
                "qualified_name": f"{source['qualified_name']}.{col['name']}" if source else col["name"],
                "message": f"Column name may reference {candidate['qualified_name']}; verify before creating a constraint.",
                "candidate_target_id": candidate["id"], "confidence": "low",
            })
    cycles = _dependency_cycles(snapshot["id"])
    findings.extend({"code": "CIRCULAR_DEPENDENCY", "severity": "warning", "evidence": "catalog",
                     "object_id": cycle[0], "qualified_name": " -> ".join(cycle),
                     "message": "Circular dependency detected."} for cycle in cycles)
    result = {"items": findings, "snapshot_id": snapshot["id"],
              "limitations": ["Heuristic findings are candidates, not verified database constraints.",
                              "Usage findings cover only the current SQL Server DMV observation window."]}
    with _diagnostics_lock:
        _diagnostics_cache[snapshot["id"]] = result
        while len(_diagnostics_cache) > 64:
            _diagnostics_cache.pop(next(iter(_diagnostics_cache)))
    return result


def _dependency_cycles(snapshot_id: str) -> list[list[str]]:
    dependencies = store.dependencies_for(snapshot_id, [o["id"] for o in store.all_objects(snapshot_id)])
    graph_map: dict[str, set[str]] = defaultdict(set)
    for dep in dependencies:
        if dep.get("target_id"):
            graph_map[dep["source_id"]].add(dep["target_id"])
    cycles: list[list[str]] = []
    active: list[str] = []
    done: set[str] = set()

    def visit(node: str) -> None:
        if node in active:
            cycle = active[active.index(node):] + [node]
            signature = min("|".join(cycle[i:] + cycle[:i]) for i in range(len(cycle) - 1))
            if not any("|".join(item) == signature for item in cycles):
                cycles.append(signature.split("|"))
            return
        if node in done:
            return
        active.append(node)
        for target in graph_map.get(node, set()):
            visit(target)
        active.pop()
        done.add(node)

    for node in graph_map:
        visit(node)
    return cycles[:100]


def generate_sql(session_id: str, kind: str, object_ids: list[str], max_rows: int,
                 database: Optional[str] = None) -> dict[str, Any]:
    _, snapshot = _snapshot_for(session_id, database)
    objects = {obj["id"]: obj for obj in store.objects_by_ids(snapshot["id"], object_ids)}
    if len(objects) != len(set(object_ids)):
        raise ExplorerError(404, "OBJECT_NOT_FOUND", "One or more SQL-generation objects were not found.")
    if any(obj["kind"] not in {"table", "view"} for obj in objects.values()):
        raise ExplorerError(422, "UNSUPPORTED_OBJECT", "SQL can be generated only for tables and views.")
    first = objects[object_ids[0]]
    if kind == "select" or len(object_ids) == 1:
        sql = provider.generate_select_sql(first, max_rows)
        return {"sql": sql, "warnings": [], "executable": False}
    all_relationships = store.all_relationships(snapshot["id"])
    path = _relationship_path(object_ids[0], set(object_ids[1:]), all_relationships)
    if not path:
        raise ExplorerError(422, "NO_RELATIONSHIP_PATH", "No declared foreign-key path connects the selected objects.")
    aliases = {object_ids[0]: "t0"}
    lines = [f"SELECT TOP ({max_rows})", "    t0.*", f"FROM {_qualified(first)} AS t0"]
    current = object_ids[0]
    for index, rel in enumerate(path, 1):
        nxt = rel["target_id"] if rel["source_id"] == current else rel["source_id"]
        obj = store.object_row(snapshot["id"], nxt)
        if not obj:
            raise ExplorerError(409, "STALE_SNAPSHOT", "A relationship path refers to a stale object.")
        alias = f"t{index}"
        aliases[nxt] = alias
        current_alias = aliases[current]
        predicates = []
        for mapping in rel["column_mappings"]:
            if rel["source_id"] == current:
                predicates.append(f"{current_alias}.{provider.quote_identifier(mapping['source_column'])} = {alias}.{provider.quote_identifier(mapping['target_column'])}")
            else:
                predicates.append(f"{current_alias}.{provider.quote_identifier(mapping['target_column'])} = {alias}.{provider.quote_identifier(mapping['source_column'])}")
        lines.append(f"INNER JOIN {provider.qualified_object(obj)} AS {alias}\n    ON " + "\n   AND ".join(predicates))
        current = nxt
    return {"sql": "\n".join(lines) + ";", "warnings": [
        "Generated SQL uses declared foreign keys and is shown for review; it was not executed."
    ], "executable": False}


def _relationship_path(start: str, targets: set[str], relationships: list[dict[str, Any]]) -> list[dict[str, Any]]:
    adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for rel in relationships:
        adjacency[rel["source_id"]].append((rel["target_id"], rel))
        adjacency[rel["target_id"]].append((rel["source_id"], rel))
    queue: deque[tuple[str, list[dict[str, Any]]]] = deque([(start, [])])
    visited = {start}
    while queue:
        node, path = queue.popleft()
        if node in targets:
            return path
        for neighbor, rel in adjacency.get(node, []):
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append((neighbor, path + [rel]))
    return []


def _qualified(obj: dict[str, Any]) -> str:
    return provider.qualified_object(obj)


def export_metadata(session_id: str, format_name: str, object_ids: list[str],
                    database: Optional[str] = None) -> tuple[bytes, str, str]:
    _, snapshot = _snapshot_for(session_id, database)
    objects = store.objects_by_ids(snapshot["id"], object_ids) if object_ids else store.all_objects(snapshot["id"])
    selected = {obj["id"] for obj in objects}
    columns = [col for col in store.all_columns(snapshot["id"]) if col["object_id"] in selected]
    relationships = [rel for rel in store.all_relationships(snapshot["id"])
                     if rel["source_id"] in selected or rel["target_id"] in selected]
    payload = {"snapshot": {key: snapshot.get(key) for key in (
        "id", "provider", "server_name", "database_name", "catalog_stamp", "created_at", "warnings")},
        "objects": objects, "columns": columns, "relationships": relationships}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = f"schema-metadata-{snapshot['database_name']}-{stamp}"
    if format_name == "json":
        return json.dumps(payload, indent=2, default=str).encode("utf-8"), "application/json", base + ".json"
    if format_name == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["database", "schema", "object", "kind", "column", "ordinal", "data_type", "nullable", "pk", "fk", "sensitive"])
        object_map = {obj["id"]: obj for obj in objects}
        for col in columns:
            obj = object_map[col["object_id"]]
            writer.writerow([obj["database_name"], obj["schema_name"], obj["name"], obj["kind"],
                             col["name"], col["ordinal"], col["data_type"], bool(col["nullable"]),
                             bool(col["primary_key_flag"]), bool(col["foreign_key_flag"]), bool(col["sensitive_flag"])])
        return output.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", base + ".csv"
    if format_name == "xlsx":
        try:
            from openpyxl import Workbook
        except ImportError as exc:
            raise ExplorerError(503, "EXPORT_UNAVAILABLE", "XLSX export dependency is not installed.") from exc
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("Objects")
        sheet.append(["Database", "Schema", "Name", "Kind", "Rows", "Data bytes", "Index bytes", "Description"])
        for obj in objects:
            sheet.append([obj["database_name"], obj["schema_name"], obj["name"], obj["kind"],
                          obj.get("row_count"), obj.get("data_size_bytes"), obj.get("index_size_bytes"), obj.get("description")])
        sheet = workbook.create_sheet("Columns")
        sheet.append(["Object ID", "Name", "Ordinal", "Type", "Nullable", "PK", "FK", "Sensitive", "Description"])
        for col in columns:
            sheet.append([col["object_id"], col["name"], col["ordinal"], col["data_type"],
                          bool(col["nullable"]), bool(col["primary_key_flag"]), bool(col["foreign_key_flag"]),
                          bool(col["sensitive_flag"]), col.get("description")])
        sheet = workbook.create_sheet("Relationships")
        sheet.append(["Name", "Source", "Target", "Cardinality", "Delete", "Update"])
        for rel in relationships:
            sheet.append([rel["name"], rel["source_name"], rel["target_name"], rel["cardinality"],
                          rel["delete_action"], rel["update_action"]])
        output = io.BytesIO()
        workbook.save(output)
        return output.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", base + ".xlsx"
    if format_name in {"markdown", "html"}:
        markdown = _documentation(objects, columns, relationships)
        if format_name == "markdown":
            return markdown.encode("utf-8"), "text/markdown; charset=utf-8", base + ".md"
        document = "<!doctype html><html><head><meta charset='utf-8'><title>Schema documentation</title>" \
                   "<style>body{font-family:system-ui;margin:2rem;max-width:1100px}pre{white-space:pre-wrap}" \
                   "table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:.35rem}</style></head><body>" \
                   f"<pre>{html.escape(markdown)}</pre></body></html>"
        return document.encode("utf-8"), "text/html; charset=utf-8", base + ".html"
    raise ExplorerError(422, "INVALID_EXPORT", "Supported metadata exports are JSON, CSV, XLSX, Markdown, and HTML.")


def _documentation(objects: list[dict[str, Any]], columns: list[dict[str, Any]],
                   relationships: list[dict[str, Any]]) -> str:
    columns_by_object: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for column in columns:
        columns_by_object[column["object_id"]].append(column)
    lines = ["# Database Schema Documentation", "", f"Generated: {datetime.now(timezone.utc).isoformat()}", ""]
    for obj in objects:
        lines.extend([f"## {obj['qualified_name']}", "", obj.get("description") or "No description.", "",
                      "| Column | Type | Nullable | Key | Description |", "|---|---|---:|---|---|"])
        for col in columns_by_object.get(obj["id"], []):
            key = ", ".join(flag for flag, enabled in (("PK", col["primary_key_flag"]), ("FK", col["foreign_key_flag"]),
                                                                ("Unique", col["unique_flag"])) if enabled)
            lines.append(f"| {col['name']} | {col['data_type']} | {'Yes' if col['nullable'] else 'No'} | {key} | {col.get('description') or ''} |")
        lines.append("")
    lines.extend(["## Relationships", ""])
    for rel in relationships:
        lines.append(f"- **{rel['name']}**: {rel['source_name']} → {rel['target_name']} ({rel['cardinality']})")
    return "\n".join(lines)


def telemetry(
    session_id: str, workspace_id: str, events: list[dict[str, Any]]
) -> None:
    """Map the legacy Explorer batch into the single App Center event store."""
    if not get_settings().schema_explorer_telemetry_enabled:
        return
    identity = resolve_identity(session_id)
    if not runtime_store.get_preferences(identity["key"])["enabled"]:
        return
    for event in events:
        duration = event.get("duration_ms")
        if isinstance(duration, (int, float)):
            runtime_store.record_performance(
                user_key=identity["key"],
                client_session_id=workspace_id,
                metric="canvas_layout_ms",
                component="frontend",
                value=float(duration),
                unit="ms",
                outcome="observed",
                route_template="/api/schema-explorer",
                response_size_bucket="",
                correlation_id="",
                occurred_at=event.get("recorded_at"),
            )
        memory = event.get("memory_bytes")
        if isinstance(memory, (int, float)):
            runtime_store.record_performance(
                user_key=identity["key"],
                client_session_id=workspace_id,
                metric="heap_bytes",
                component="frontend",
                value=float(memory),
                unit="bytes",
                outcome="observed",
                route_template="/api/schema-explorer",
                response_size_bucket="",
                correlation_id="",
                occurred_at=event.get("recorded_at"),
            )
