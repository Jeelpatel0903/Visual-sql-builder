"""Bounded, cancellable full-result rerun exports with atomic finalization."""
from __future__ import annotations

import csv
import datetime
import decimal
import hashlib
import json
import math
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any

import pyodbc

from config import get_settings
from models.results import ResultExportCreate, ResultExportJob
from models.schemas import QueryDocumentParseRequest
from services import (
    connection_service,
    feature_access_service,
    query_document_service,
    query_run_service,
    scope_binding_service,
    workspace_service,
)
from services.result_service import ResultError

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="result-export")
_lock = threading.RLock()
_jobs: dict[str, dict[str, Any]] = {}


def _now() -> datetime.datetime:
    return datetime.datetime.now(timezone.utc)


def _root() -> Path:
    root = Path(get_settings().result_export_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _public(job: dict[str, Any]) -> ResultExportJob:
    return ResultExportJob.model_validate({
        key: value
        for key, value in job.items()
        if key in ResultExportJob.model_fields
    })


def _safe_delete(path: Path | None) -> None:
    if path is None:
        return
    root = _root()
    resolved = path.resolve()
    if (
        resolved.parent == root
        and resolved.exists()
        and resolved.is_file()
        and not resolved.is_symlink()
    ):
        resolved.unlink()


def _cleanup() -> None:
    now = _now()
    with _lock:
        expired = [
            job_id
            for job_id, job in _jobs.items()
            if datetime.datetime.fromisoformat(job["expires_at"]) < now
            and job["status"] not in {"queued", "running"}
        ]
        paths = [_jobs[job_id].get("path") for job_id in expired]
        for job_id in expired:
            _jobs.pop(job_id, None)
    for path in paths:
        _safe_delete(path)


def _owned_descriptor(session_id: str, run_id: str) -> dict[str, Any]:
    try:
        feature_access_service.require_feature(
            session_id, "result_workbench"
        )
        run = query_run_service.get(run_id, session_id)
        descriptor = query_run_service.descriptor(run_id, session_id)
    except PermissionError as exc:
        raise ResultError(
            403,
            "RESULT_WORKBENCH_DISABLED",
            "Result Workbench is disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise ResultError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    if run is None or descriptor is None:
        raise ResultError(
            404,
            "RESULT_NOT_FOUND",
            "The owned result was not found or has expired.",
        )
    if run["status"] != "completed":
        raise ResultError(
            409,
            "RESULT_NOT_COMPLETE",
            "Only a completed result can be exported by rerun.",
        )
    if not descriptor.get("workspace_id") or not descriptor.get(
        "workspace_revision"
    ):
        raise ResultError(
            409,
            "RESULT_EXPORT_WORKSPACE_REQUIRED",
            "Full export requires an immutable Daily Workspace revision.",
        )
    return descriptor


def _validated_source(
    session_id: str, descriptor: dict[str, Any]
) -> tuple[str, str]:
    workspace = workspace_service.get_revision(
        session_id,
        str(descriptor["workspace_id"]),
        int(descriptor["workspace_revision"]),
    )
    payload = workspace["payload"]
    sql = str(payload["sql"])
    source_hash = hashlib.sha256(sql.encode("utf-8")).hexdigest()
    if source_hash != descriptor["source_hash"]:
        raise ResultError(
            409,
            "RESULT_EXPORT_SOURCE_CHANGED",
            "The immutable workspace source does not match the result descriptor.",
        )
    if payload.get("parameter_definitions"):
        raise ResultError(
            409,
            "RESULT_EXPORT_PARAMETERS_REQUIRED",
            "Full rerun export is unavailable for parameterized results because runtime values are intentionally not retained.",
        )
    _info, binding = scope_binding_service.resolve_scope(session_id)
    expected = descriptor["binding"]
    for field in ("principal_key", "server_key", "database_key"):
        if str(binding.get(field)) != str(expected.get(field)):
            raise ResultError(
                409,
                "RESULT_EXPORT_SCOPE_CHANGED",
                "Principal, server, or database scope changed after the result run.",
            )
    validation = query_document_service.validate(
        QueryDocumentParseRequest(
            session_id=session_id,
            sql=sql,
            consistency_mode=str(payload["consistency_mode"]),
        )
    )
    if validation.status != "verified" or validation.source_hash != source_hash:
        raise ResultError(
            409,
            "RESULT_EXPORT_VALIDATION_FAILED",
            "The exact workspace revision no longer passes current database validation.",
        )
    return sql, str(payload["consistency_mode"])


def create(
    session_id: str, run_id: str, body: ResultExportCreate
) -> ResultExportJob:
    _cleanup()
    descriptor = _owned_descriptor(session_id, run_id)
    _validated_source(session_id, descriptor)
    settings = get_settings()
    root = _root()
    if shutil.disk_usage(root).free < settings.result_export_max_bytes * 2:
        raise ResultError(
            507,
            "RESULT_EXPORT_DISK_UNAVAILABLE",
            "Managed export storage does not have the required free space.",
            retryable=True,
        )
    with _lock:
        if any(
            item["session_id"] == session_id
            and item["status"] in {"queued", "running"}
            for item in _jobs.values()
        ):
            raise ResultError(
                409,
                "RESULT_EXPORT_ALREADY_RUNNING",
                "One full result export is already active for this session.",
                retryable=True,
            )
        job_id = str(uuid.uuid4())
        now = _now()
        job = {
            "id": job_id,
            "run_id": run_id,
            "session_id": session_id,
            "status": "queued",
            "format": body.format,
            "max_rows": min(
                body.max_rows, settings.result_export_max_rows
            ),
            "progress": 0,
            "row_count": 0,
            "bytes_written": 0,
            "message": "Waiting to export.",
            "error_code": "",
            "created_at": now.isoformat(),
            "completed_at": None,
            "expires_at": (now + timedelta(minutes=15)).isoformat(),
            "download_available": False,
            "cancel": threading.Event(),
            "cursor": None,
            "path": None,
        }
        _jobs[job_id] = job
    _executor.submit(_execute, job_id)
    return _public(job)


def _cell(value: Any) -> Any:
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, uuid.UUID):
        return str(value)
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    return str(value)


def _spreadsheet(value: Any) -> Any:
    converted = _cell(value)
    if isinstance(converted, str) and converted.startswith(
        ("=", "+", "-", "@", "\t", "\r")
    ):
        return "'" + converted
    return converted


def _check_size(path: Path) -> int:
    size = path.stat().st_size
    if size > get_settings().result_export_max_bytes:
        raise ResultError(
            413,
            "RESULT_EXPORT_TOO_LARGE",
            "The full export exceeded the configured byte ceiling.",
        )
    return size


def _execute(job_id: str) -> None:
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            return
        job["status"] = "running"
        job["message"] = "Revalidating the immutable query revision."
        session_id = str(job["session_id"])
        run_id = str(job["run_id"])
    connection = None
    temporary: Path | None = None
    final: Path | None = None
    cursor = None
    succeeded = False
    try:
        if job["cancel"].is_set():
            raise InterruptedError
        descriptor = _owned_descriptor(session_id, run_id)
        sql, _mode = _validated_source(session_id, descriptor)
        if job["cancel"].is_set():
            raise InterruptedError
        info = connection_service.sessions.get(session_id)
        connection = connection_service.open_connection(
            info["params"], database_override=info["database"]
        )
        cursor = connection.cursor()
        try:
            cursor.timeout = min(
                120, max(1, get_settings().query_timeout_seconds)
            )
        except (AttributeError, pyodbc.Error):
            pass
        with _lock:
            job["cursor"] = cursor
            job["message"] = "Streaming rows to managed temporary storage."
        cursor.execute(sql)
        if cursor.description is None:
            raise ResultError(
                422,
                "RESULT_EXPORT_MISSING_RESULT",
                "The revalidated SELECT did not return a result set.",
            )
        columns = [str(item[0] or "") for item in cursor.description]
        root = _root()
        temporary = root / f".{job_id}.tmp"
        suffix = str(job["format"])
        final = root / f"{job_id}.{suffix}"
        row_count = 0
        if job["format"] == "csv":
            with temporary.open(
                "w", encoding="utf-8", newline=""
            ) as handle:
                writer = csv.writer(handle)
                writer.writerow([_spreadsheet(item) for item in columns])
                while True:
                    if job["cancel"].is_set():
                        raise InterruptedError
                    rows = cursor.fetchmany(500)
                    if not rows:
                        break
                    for source_row in rows:
                        if row_count >= int(job["max_rows"]):
                            raise ResultError(
                                413,
                                "RESULT_EXPORT_ROW_LIMIT",
                                "The full export exceeded its configured row ceiling.",
                            )
                        values = [_spreadsheet(item) for item in source_row]
                        if any(
                            len(json.dumps(item, default=str).encode("utf-8"))
                            > get_settings().max_query_cell_bytes
                            for item in values
                        ):
                            raise ResultError(
                                413,
                                "RESULT_EXPORT_CELL_TOO_LARGE",
                                "A result cell exceeded the configured cell ceiling.",
                            )
                        writer.writerow(values)
                        row_count += 1
                    handle.flush()
                    size = _check_size(temporary)
                    with _lock:
                        job["row_count"] = row_count
                        job["bytes_written"] = size
                handle.flush()
                os.fsync(handle.fileno())
                size = _check_size(temporary)
        else:
            with temporary.open("wb") as handle:
                prefix = json.dumps(
                    {"columns": columns}, ensure_ascii=False
                )[:-1].encode("utf-8") + b',"rows":['
                handle.write(prefix)
                first = True
                while True:
                    if job["cancel"].is_set():
                        raise InterruptedError
                    rows = cursor.fetchmany(500)
                    if not rows:
                        break
                    for source_row in rows:
                        if row_count >= int(job["max_rows"]):
                            raise ResultError(
                                413,
                                "RESULT_EXPORT_ROW_LIMIT",
                                "The full export exceeded its configured row ceiling.",
                            )
                        values = [_cell(item) for item in source_row]
                        if any(
                            len(
                                json.dumps(
                                    item,
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                ).encode("utf-8")
                            )
                            > get_settings().max_query_cell_bytes
                            for item in values
                        ):
                            raise ResultError(
                                413,
                                "RESULT_EXPORT_CELL_TOO_LARGE",
                                "A result cell exceeded the configured cell ceiling.",
                            )
                        encoded = json.dumps(
                            values,
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ).encode("utf-8")
                        if not first:
                            handle.write(b",")
                        handle.write(encoded)
                        first = False
                        row_count += 1
                    handle.flush()
                    size = _check_size(temporary)
                    with _lock:
                        job["row_count"] = row_count
                        job["bytes_written"] = size
                handle.write(b"]}")
                handle.flush()
                os.fsync(handle.fileno())
                size = _check_size(temporary)
        if job["cancel"].is_set():
            raise InterruptedError
        os.replace(temporary, final)
        temporary = None
        try:
            os.chmod(final, 0o600)
        except OSError:
            pass
        with _lock:
            job.update({
                "status": "succeeded",
                "progress": 1,
                "row_count": row_count,
                "bytes_written": final.stat().st_size,
                "message": "Full rerun export completed.",
                "completed_at": _now().isoformat(),
                "download_available": True,
                "path": final,
            })
    except InterruptedError:
        with _lock:
            job.update({
                "status": "cancelled",
                "progress": 1,
                "message": "Export cancelled; temporary output was removed.",
                "error_code": "RESULT_EXPORT_CANCELLED",
                "completed_at": _now().isoformat(),
            })
    except Exception as exc:
        code = (
            exc.code if isinstance(exc, ResultError)
            else "RESULT_EXPORT_FAILED"
        )
        message = (
            exc.message
            if isinstance(exc, ResultError)
            else "The full result export failed safely."
        )
        with _lock:
            job.update({
                "status": "failed",
                "progress": 1,
                "message": message,
                "error_code": code,
                "completed_at": _now().isoformat(),
            })
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except pyodbc.Error:
                pass
        if connection is not None:
            try:
                connection.rollback()
            except pyodbc.Error:
                pass
            try:
                connection.close()
            except pyodbc.Error:
                pass
        _safe_delete(temporary)
        with _lock:
            if job_id in _jobs:
                job["cursor"] = None
                succeeded = job["status"] == "succeeded"
        if not succeeded:
            _safe_delete(final)


def get(session_id: str, export_id: str) -> ResultExportJob:
    _cleanup()
    with _lock:
        job = _jobs.get(export_id)
        if job is None or job["session_id"] != session_id:
            raise ResultError(
                404,
                "RESULT_EXPORT_NOT_FOUND",
                "The owned result export was not found or has expired.",
            )
        return _public(job)


def cancel(session_id: str, export_id: str) -> ResultExportJob:
    with _lock:
        job = _jobs.get(export_id)
        if job is None or job["session_id"] != session_id:
            raise ResultError(
                404,
                "RESULT_EXPORT_NOT_FOUND",
                "The owned result export was not found.",
            )
        if job["status"] not in {"queued", "running"}:
            return _public(job)
        job["cancel"].set()
        cursor = job.get("cursor")
    if cursor is not None:
        try:
            cursor.cancel()
        except pyodbc.Error:
            pass
    return get(session_id, export_id)


def download(
    session_id: str, export_id: str
) -> tuple[Path, str, str]:
    job = get(session_id, export_id)
    with _lock:
        private = _jobs.get(export_id)
        path = private.get("path") if private else None
    if (
        job.status != "succeeded"
        or not job.download_available
        or not isinstance(path, Path)
        or not path.is_file()
    ):
        raise ResultError(
            409,
            "RESULT_EXPORT_NOT_READY",
            "The result export is not available for download.",
        )
    media = "text/csv; charset=utf-8" if job.format == "csv" else "application/json"
    return path, f"full-result-{job.run_id[:8]}.{job.format}", media


def shutdown() -> None:
    with _lock:
        jobs = list(_jobs.values())
    for job in jobs:
        job["cancel"].set()
        cursor = job.get("cursor")
        if cursor is not None:
            try:
                cursor.cancel()
            except pyodbc.Error:
                pass
    _executor.shutdown(wait=False, cancel_futures=True)
