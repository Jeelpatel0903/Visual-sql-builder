"""Encrypted persistence for rollback-first stored-procedure regression."""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from config import get_settings
from database.crypto import decrypt_secret, encrypt_secret
from database.sqlite_connection import retry_locked, transaction

_VERSION = 1


class RegressionStoreError(RuntimeError):
    pass


class RegressionConflict(RegressionStoreError):
    def __init__(self, current_revision: int) -> None:
        super().__init__("The regression suite revision is stale.")
        self.current_revision = current_revision


class RegressionCorrupt(RegressionStoreError):
    pass


class RegressionLimitReached(RegressionStoreError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def keyed_digest(value: Any, purpose: str) -> str:
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        purpose.encode("utf-8") + b"\0" + _canonical(value),
        hashlib.sha256,
    ).hexdigest()


def _seal(kind: str, context: dict[str, Any], value: Any) -> tuple[str, str]:
    envelope = {
        "version": _VERSION,
        "kind": kind,
        "context": context,
        "payload": value,
    }
    return (
        encrypt_secret(_canonical(envelope).decode("utf-8")),
        keyed_digest(value, f"sp-regression-{kind}-v1"),
    )


def _open(
    kind: str, context: dict[str, Any], encrypted: str, expected_hash: str
) -> Any:
    try:
        envelope = json.loads(decrypt_secret(encrypted))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise RegressionCorrupt("Regression data cannot be decrypted.") from exc
    if (
        not isinstance(envelope, dict)
        or envelope.get("version") != _VERSION
        or envelope.get("kind") != kind
        or envelope.get("context") != context
        or "payload" not in envelope
    ):
        raise RegressionCorrupt("Regression encryption context is invalid.")
    payload = envelope["payload"]
    if not hmac.compare_digest(
        keyed_digest(payload, f"sp-regression-{kind}-v1"), expected_hash
    ):
        raise RegressionCorrupt("Regression data integrity validation failed.")
    return payload


def init_db() -> None:
    with transaction() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS sp_regression_suites (
                id TEXT PRIMARY KEY,
                principal_key TEXT NOT NULL,
                server_key TEXT NOT NULL,
                revision INTEGER NOT NULL,
                status TEXT NOT NULL,
                source_kind TEXT NOT NULL,
                definition_hash TEXT NOT NULL DEFAULT '',
                case_count INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_sp_regression_suites_owner
            ON sp_regression_suites(principal_key, server_key, updated_at DESC);

            CREATE TABLE IF NOT EXISTS sp_regression_suite_revisions (
                suite_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                payload_encrypted TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(suite_id, revision),
                FOREIGN KEY(suite_id) REFERENCES sp_regression_suites(id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sp_regression_cases (
                suite_id TEXT NOT NULL,
                suite_revision INTEGER NOT NULL,
                case_id TEXT NOT NULL,
                ordinal INTEGER NOT NULL,
                name_encrypted TEXT NOT NULL,
                name_hash TEXT NOT NULL,
                timeout_seconds INTEGER NOT NULL,
                requested_tier TEXT NOT NULL,
                PRIMARY KEY(suite_id, suite_revision, case_id),
                FOREIGN KEY(suite_id, suite_revision)
                    REFERENCES sp_regression_suite_revisions(suite_id, revision)
                    ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS sp_regression_case_values (
                suite_id TEXT NOT NULL,
                suite_revision INTEGER NOT NULL,
                case_id TEXT NOT NULL,
                values_encrypted TEXT NOT NULL,
                values_hash TEXT NOT NULL,
                PRIMARY KEY(suite_id, suite_revision, case_id),
                FOREIGN KEY(suite_id, suite_revision, case_id)
                    REFERENCES sp_regression_cases(suite_id, suite_revision, case_id)
                    ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS sp_regression_assertions (
                suite_id TEXT NOT NULL,
                suite_revision INTEGER NOT NULL,
                case_id TEXT NOT NULL,
                assertion_id TEXT NOT NULL,
                ordinal INTEGER NOT NULL,
                kind TEXT NOT NULL,
                payload_encrypted TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                PRIMARY KEY(suite_id, suite_revision, case_id, assertion_id),
                FOREIGN KEY(suite_id, suite_revision, case_id)
                    REFERENCES sp_regression_cases(suite_id, suite_revision, case_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sp_regression_baselines (
                id TEXT PRIMARY KEY,
                suite_id TEXT NOT NULL,
                suite_revision INTEGER NOT NULL,
                run_id TEXT NOT NULL,
                case_id TEXT,
                definition_hash TEXT NOT NULL,
                capability_fingerprint TEXT NOT NULL,
                payload_encrypted TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(suite_id, suite_revision, case_id),
                FOREIGN KEY(suite_id) REFERENCES sp_regression_suites(id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sp_regression_runs (
                id TEXT PRIMARY KEY,
                suite_id TEXT NOT NULL,
                suite_revision INTEGER NOT NULL,
                principal_key TEXT NOT NULL,
                status TEXT NOT NULL,
                progress REAL NOT NULL DEFAULT 0,
                current_case INTEGER,
                case_count INTEGER NOT NULL,
                passed_cases INTEGER NOT NULL DEFAULT 0,
                failed_cases INTEGER NOT NULL DEFAULT 0,
                partial_cases INTEGER NOT NULL DEFAULT 0,
                assertion_failures INTEGER NOT NULL DEFAULT 0,
                observed_coverage REAL,
                rollback_verified INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL DEFAULT '',
                error_code TEXT NOT NULL DEFAULT '',
                snapshot_encrypted TEXT NOT NULL,
                snapshot_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                FOREIGN KEY(suite_id) REFERENCES sp_regression_suites(id)
                    ON DELETE CASCADE
            );
            CREATE UNIQUE INDEX IF NOT EXISTS ux_sp_regression_active_principal
            ON sp_regression_runs(principal_key)
            WHERE status IN ('queued','running');
            CREATE INDEX IF NOT EXISTS ix_sp_regression_runs_suite
            ON sp_regression_runs(suite_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS sp_regression_case_runs (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                case_id TEXT NOT NULL,
                case_ordinal INTEGER NOT NULL,
                status TEXT NOT NULL,
                rollback_outcome TEXT NOT NULL,
                assertion_failures INTEGER NOT NULL DEFAULT 0,
                evidence_encrypted TEXT NOT NULL,
                evidence_hash TEXT NOT NULL,
                started_at TEXT NOT NULL,
                completed_at TEXT NOT NULL,
                FOREIGN KEY(run_id) REFERENCES sp_regression_runs(id)
                    ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS sp_regression_assertion_results (
                id TEXT PRIMARY KEY,
                case_run_id TEXT NOT NULL,
                assertion_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
                code TEXT NOT NULL,
                evidence_encrypted TEXT NOT NULL,
                evidence_hash TEXT NOT NULL,
                FOREIGN KEY(case_run_id) REFERENCES sp_regression_case_runs(id)
                    ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS sp_regression_coverage (
                run_id TEXT NOT NULL,
                statement_id TEXT NOT NULL,
                state TEXT NOT NULL,
                case_ids_json TEXT NOT NULL DEFAULT '[]',
                PRIMARY KEY(run_id, statement_id),
                FOREIGN KEY(run_id) REFERENCES sp_regression_runs(id)
                    ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS sp_regression_confirmations (
                token_hash TEXT PRIMARY KEY,
                preflight_id TEXT NOT NULL,
                principal_key TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT
            );
            CREATE TABLE IF NOT EXISTS sp_regression_audit (
                id TEXT PRIMARY KEY,
                principal_key TEXT NOT NULL,
                suite_id TEXT,
                run_id TEXT,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                code TEXT NOT NULL DEFAULT '',
                occurred_at TEXT NOT NULL
            );
            """
        )


def _revision_context(suite_id: str, principal_key: str, revision: int) -> dict[str, Any]:
    return {
        "suite_id": suite_id,
        "principal_key": principal_key,
        "revision": revision,
    }


def _load_revision(row: sqlite3.Row) -> dict[str, Any]:
    payload_revision = int(
        row["payload_revision"]
        if "payload_revision" in row.keys()
        else row["revision"]
    )
    context = _revision_context(
        str(row["id"]), str(row["principal_key"]), payload_revision
    )
    payload = _open(
        "suite-revision",
        context,
        str(row["payload_encrypted"]),
        str(row["payload_hash"]),
    )
    if not isinstance(payload, dict):
        raise RegressionCorrupt("Regression suite payload is invalid.")
    return {
        **payload,
        "id": str(row["id"]),
        "revision": payload_revision,
        "status": str(row["status"]),
        "definition_hash": str(row["definition_hash"]),
        "case_count": int(row["case_count"]),
        "created_at": str(row["suite_created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _select_suite(
    connection: sqlite3.Connection,
    suite_id: str,
    principal_key: str,
    server_key: str,
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT s.*, s.created_at AS suite_created_at, r.payload_encrypted,
               r.payload_hash, r.revision AS payload_revision
        FROM sp_regression_suites s
        JOIN sp_regression_suite_revisions r
          ON r.suite_id = s.id AND r.revision = s.revision
        WHERE s.id = ? AND s.principal_key = ? AND s.server_key = ?
        """,
        (suite_id, principal_key, server_key),
    ).fetchone()


def list_suites(principal_key: str, server_key: str) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT s.*, s.created_at AS suite_created_at, r.payload_encrypted,
                   r.payload_hash, r.revision AS payload_revision
            FROM sp_regression_suites s
            JOIN sp_regression_suite_revisions r
              ON r.suite_id = s.id AND r.revision = s.revision
            WHERE s.principal_key = ? AND s.server_key = ?
            ORDER BY s.updated_at DESC LIMIT 50
            """,
            (principal_key, server_key),
        ).fetchall()
    return [_load_revision(row) for row in rows]


def get_suite(
    suite_id: str, principal_key: str, server_key: str, revision: int | None = None
) -> dict[str, Any] | None:
    with transaction() as connection:
        if revision is None:
            row = _select_suite(connection, suite_id, principal_key, server_key)
        else:
            row = connection.execute(
                """
                SELECT s.*, s.created_at AS suite_created_at,
                       r.payload_encrypted, r.payload_hash,
                       r.revision AS payload_revision
                FROM sp_regression_suites s
                JOIN sp_regression_suite_revisions r ON r.suite_id = s.id
                WHERE s.id = ? AND s.principal_key = ? AND s.server_key = ?
                  AND r.revision = ?
                """,
                (suite_id, principal_key, server_key, revision),
            ).fetchone()
    return _load_revision(row) if row is not None else None


def _insert_revision(
    connection: sqlite3.Connection,
    *,
    suite_id: str,
    principal_key: str,
    revision: int,
    payload: dict[str, Any],
    timestamp: str,
) -> None:
    context = _revision_context(suite_id, principal_key, revision)
    encrypted, payload_hash = _seal("suite-revision", context, payload)
    connection.execute(
        """
        INSERT INTO sp_regression_suite_revisions
            (suite_id, revision, payload_encrypted, payload_hash, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (suite_id, revision, encrypted, payload_hash, timestamp),
    )
    for case_ordinal, case in enumerate(payload.get("cases") or []):
        case_id = str(case["id"])
        case_context = {**context, "case_id": case_id}
        name_encrypted, name_hash = _seal(
            "case-name", case_context, {"name": case["name"]}
        )
        connection.execute(
            """
            INSERT INTO sp_regression_cases
                (suite_id, suite_revision, case_id, ordinal, name_encrypted,
                 name_hash, timeout_seconds, requested_tier)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                suite_id,
                revision,
                case_id,
                case_ordinal,
                name_encrypted,
                name_hash,
                int(case.get("timeout_seconds") or 300),
                str(case.get("requested_tier") or "auto"),
            ),
        )
        value_encrypted, value_hash = _seal(
            "case-values", case_context, list(case.get("parameters") or [])
        )
        connection.execute(
            """
            INSERT INTO sp_regression_case_values
                (suite_id, suite_revision, case_id, values_encrypted, values_hash)
            VALUES (?, ?, ?, ?, ?)
            """,
            (suite_id, revision, case_id, value_encrypted, value_hash),
        )
        for assertion_ordinal, assertion in enumerate(case.get("assertions") or []):
            assertion_id = str(assertion["id"])
            assertion_context = {**case_context, "assertion_id": assertion_id}
            assertion_encrypted, assertion_hash = _seal(
                "assertion", assertion_context, assertion
            )
            connection.execute(
                """
                INSERT INTO sp_regression_assertions
                    (suite_id, suite_revision, case_id, assertion_id, ordinal,
                     kind, payload_encrypted, payload_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    suite_id,
                    revision,
                    case_id,
                    assertion_id,
                    assertion_ordinal,
                    str(assertion["kind"]),
                    assertion_encrypted,
                    assertion_hash,
                ),
            )


def create_suite(
    principal_key: str, server_key: str, payload: dict[str, Any]
) -> dict[str, Any]:
    suite_id = str(uuid.uuid4())
    timestamp = _now()
    revision = 1

    def write() -> dict[str, Any]:
        with transaction() as connection:
            count = int(
                connection.execute(
                    """
                    SELECT COUNT(*) FROM sp_regression_suites
                    WHERE principal_key = ? AND server_key = ?
                    """,
                    (principal_key, server_key),
                ).fetchone()[0]
            )
            if count >= 50:
                raise RegressionLimitReached("The regression suite limit is reached.")
            connection.execute(
                """
                INSERT INTO sp_regression_suites
                    (id, principal_key, server_key, revision, status,
                     source_kind, definition_hash, case_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?)
                """,
                (
                    suite_id,
                    principal_key,
                    server_key,
                    revision,
                    str(payload["source"]["kind"]),
                    str(payload.get("definition_hash") or ""),
                    len(payload["cases"]),
                    timestamp,
                    timestamp,
                ),
            )
            _insert_revision(
                connection,
                suite_id=suite_id,
                principal_key=principal_key,
                revision=revision,
                payload=payload,
                timestamp=timestamp,
            )
            row = _select_suite(connection, suite_id, principal_key, server_key)
        if row is None:
            raise RegressionStoreError("Regression suite could not be reloaded.")
        return _load_revision(row)

    return retry_locked(write)


def update_suite(
    suite_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    def write() -> dict[str, Any] | None:
        with transaction() as connection:
            current = connection.execute(
                """
                SELECT revision FROM sp_regression_suites
                WHERE id = ? AND principal_key = ? AND server_key = ?
                """,
                (suite_id, principal_key, server_key),
            ).fetchone()
            if current is None:
                return None
            if int(current["revision"]) != expected_revision:
                raise RegressionConflict(int(current["revision"]))
            revision = expected_revision + 1
            timestamp = _now()
            _insert_revision(
                connection,
                suite_id=suite_id,
                principal_key=principal_key,
                revision=revision,
                payload=payload,
                timestamp=timestamp,
            )
            connection.execute(
                """
                UPDATE sp_regression_suites
                SET revision = ?, status = 'draft', source_kind = ?,
                    definition_hash = ?, case_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    revision,
                    str(payload["source"]["kind"]),
                    str(payload.get("definition_hash") or ""),
                    len(payload["cases"]),
                    timestamp,
                    suite_id,
                ),
            )
            row = _select_suite(connection, suite_id, principal_key, server_key)
        return _load_revision(row) if row is not None else None

    return retry_locked(write)


def set_status(
    suite_id: str,
    principal_key: str,
    server_key: str,
    expected_revision: int,
    status: str,
) -> dict[str, Any] | None:
    with transaction() as connection:
        cursor = connection.execute(
            """
            UPDATE sp_regression_suites SET status = ?, updated_at = ?
            WHERE id = ? AND principal_key = ? AND server_key = ? AND revision = ?
            """,
            (status, _now(), suite_id, principal_key, server_key, expected_revision),
        )
        if cursor.rowcount == 0:
            current = connection.execute(
                "SELECT revision FROM sp_regression_suites WHERE id = ?",
                (suite_id,),
            ).fetchone()
            if current is not None:
                raise RegressionConflict(int(current["revision"]))
            return None
        row = _select_suite(connection, suite_id, principal_key, server_key)
    return _load_revision(row) if row is not None else None


def delete_suite(
    suite_id: str, principal_key: str, server_key: str, expected_revision: int
) -> bool:
    with transaction() as connection:
        active = connection.execute(
            """
            SELECT 1 FROM sp_regression_runs
            WHERE suite_id = ? AND status IN ('queued','running')
            """,
            (suite_id,),
        ).fetchone()
        if active:
            raise RegressionStoreError("Cancel the active suite run before deleting it.")
        cursor = connection.execute(
            """
            DELETE FROM sp_regression_suites
            WHERE id = ? AND principal_key = ? AND server_key = ? AND revision = ?
            """,
            (suite_id, principal_key, server_key, expected_revision),
        )
        return cursor.rowcount == 1


def save_confirmation(
    token_hash: str,
    preflight_id: str,
    principal_key: str,
    request_hash: str,
    expires_at: str,
) -> None:
    with transaction() as connection:
        connection.execute(
            """
            INSERT INTO sp_regression_confirmations
                (token_hash, preflight_id, principal_key, request_hash, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (token_hash, preflight_id, principal_key, request_hash, expires_at),
        )


def consume_confirmation(
    token_hash: str, preflight_id: str, principal_key: str, request_hash: str
) -> bool:
    timestamp = _now()
    with transaction() as connection:
        cursor = connection.execute(
            """
            UPDATE sp_regression_confirmations SET used_at = ?
            WHERE token_hash = ? AND preflight_id = ? AND principal_key = ?
              AND request_hash = ? AND used_at IS NULL AND expires_at >= ?
            """,
            (
                timestamp,
                token_hash,
                preflight_id,
                principal_key,
                request_hash,
                timestamp,
            ),
        )
        return cursor.rowcount == 1


def create_run(
    *,
    suite_id: str,
    suite_revision: int,
    principal_key: str,
    snapshot: dict[str, Any],
    case_count: int,
) -> dict[str, Any]:
    run_id = str(uuid.uuid4())
    timestamp = _now()
    context = {
        "run_id": run_id,
        "suite_id": suite_id,
        "suite_revision": suite_revision,
        "principal_key": principal_key,
    }
    encrypted, snapshot_hash = _seal("run-snapshot", context, snapshot)

    def write() -> dict[str, Any]:
        with transaction() as connection:
            connection.execute(
                """
                INSERT INTO sp_regression_runs
                    (id, suite_id, suite_revision, principal_key, status,
                     case_count, message, snapshot_encrypted, snapshot_hash,
                     created_at)
                VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    suite_id,
                    suite_revision,
                    principal_key,
                    case_count,
                    "Waiting for the regression worker.",
                    encrypted,
                    snapshot_hash,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM sp_regression_runs WHERE id = ?", (run_id,)
            ).fetchone()
        return _run_summary(row)

    try:
        return retry_locked(write)
    except sqlite3.IntegrityError as exc:
        raise RegressionStoreError(
            "This principal already has an active regression suite."
        ) from exc


_RUN_FIELDS = {
    "status",
    "progress",
    "current_case",
    "passed_cases",
    "failed_cases",
    "partial_cases",
    "assertion_failures",
    "observed_coverage",
    "rollback_verified",
    "message",
    "error_code",
    "started_at",
    "completed_at",
}


def update_run(run_id: str, values: dict[str, Any]) -> None:
    safe = {key: value for key, value in values.items() if key in _RUN_FIELDS}
    if not safe:
        return
    assignments = ", ".join(f"{key} = ?" for key in safe)
    with transaction() as connection:
        connection.execute(
            f"UPDATE sp_regression_runs SET {assignments} WHERE id = ?",
            (*safe.values(), run_id),
        )


def _run_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "suite_id": str(row["suite_id"]),
        "suite_revision": int(row["suite_revision"]),
        "status": str(row["status"]),
        "progress": float(row["progress"]),
        "current_case": (
            int(row["current_case"]) if row["current_case"] is not None else None
        ),
        "case_count": int(row["case_count"]),
        "passed_cases": int(row["passed_cases"]),
        "failed_cases": int(row["failed_cases"]),
        "partial_cases": int(row["partial_cases"]),
        "assertion_failures": int(row["assertion_failures"]),
        "observed_coverage": (
            float(row["observed_coverage"])
            if row["observed_coverage"] is not None
            else None
        ),
        "rollback_verified": bool(row["rollback_verified"]),
        "message": str(row["message"]),
        "error_code": str(row["error_code"]),
        "created_at": str(row["created_at"]),
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
    }


def _public_snapshot(snapshot: Any) -> dict[str, Any]:
    """Remove all source, parameter, and expected values from run responses."""
    if not isinstance(snapshot, dict):
        return {}
    suite = snapshot.get("suite")
    safe_suite: dict[str, Any] = {}
    if isinstance(suite, dict):
        source = suite.get("source") if isinstance(suite.get("source"), dict) else {}
        safe_suite = {
            "id": suite.get("id"),
            "name": suite.get("name"),
            "revision": suite.get("revision"),
            "definition_hash": suite.get("definition_hash"),
            "source": {
                "kind": source.get("kind"),
                "object_name": source.get("object_name"),
                "filename": source.get("filename"),
                "definition_hash": source.get("definition_hash"),
            },
            "cases": [
                {
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "tags": item.get("tags") or [],
                    "timeout_seconds": item.get("timeout_seconds"),
                    "requested_tier": item.get("requested_tier"),
                    "parameter_count": len(item.get("parameters") or []),
                    "assertions": [
                        {
                            "id": assertion.get("id"),
                            "kind": assertion.get("kind"),
                            "result_set": assertion.get("result_set"),
                            "column_ordinal": assertion.get("column_ordinal"),
                            "required": assertion.get("required"),
                        }
                        for assertion in item.get("assertions") or []
                    ],
                }
                for item in suite.get("cases") or []
            ],
            "fail_fast": suite.get("fail_fast"),
            "thresholds": suite.get("thresholds") or {},
        }
    return {
        "suite": safe_suite,
        "suite_revision": snapshot.get("suite_revision"),
        "definition_hash": snapshot.get("definition_hash"),
        "server": snapshot.get("server"),
        "database": snapshot.get("database"),
        "environment": snapshot.get("environment"),
        "catalog_stamp": snapshot.get("catalog_stamp"),
        "profiler_settings": snapshot.get("profiler_settings") or {},
        "analyzer_versions": snapshot.get("analyzer_versions") or {},
        "values_retained": False,
    }


def get_run(
    run_id: str, principal_key: str, *, detail: bool = False
) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT * FROM sp_regression_runs
            WHERE id = ? AND principal_key = ?
            """,
            (run_id, principal_key),
        ).fetchone()
        if row is None:
            return None
        result = _run_summary(row)
        if not detail:
            return result
        context = {
            "run_id": str(row["id"]),
            "suite_id": str(row["suite_id"]),
            "suite_revision": int(row["suite_revision"]),
            "principal_key": str(row["principal_key"]),
        }
        result["snapshot"] = _public_snapshot(
            _open(
                "run-snapshot",
                context,
                str(row["snapshot_encrypted"]),
                str(row["snapshot_hash"]),
            )
        )
        case_rows = connection.execute(
            """
            SELECT * FROM sp_regression_case_runs
            WHERE run_id = ? ORDER BY case_ordinal
            """,
            (run_id,),
        ).fetchall()
        cases: list[dict[str, Any]] = []
        for case_row in case_rows:
            case_context = {
                "case_run_id": str(case_row["id"]),
                "run_id": run_id,
                "case_id": str(case_row["case_id"]),
            }
            evidence = _open(
                "case-evidence",
                case_context,
                str(case_row["evidence_encrypted"]),
                str(case_row["evidence_hash"]),
            )
            cases.append(
                {
                    **evidence,
                    "id": str(case_row["id"]),
                    "case_id": str(case_row["case_id"]),
                    "case_ordinal": int(case_row["case_ordinal"]),
                    "status": str(case_row["status"]),
                    "rollback_outcome": str(case_row["rollback_outcome"]),
                    "assertion_failures": int(case_row["assertion_failures"]),
                    "started_at": str(case_row["started_at"]),
                    "completed_at": str(case_row["completed_at"]),
                }
            )
        result["cases"] = cases
        coverage_rows = connection.execute(
            """
            SELECT statement_id, state, case_ids_json
            FROM sp_regression_coverage WHERE run_id = ?
            ORDER BY statement_id
            """,
            (run_id,),
        ).fetchall()
        result["coverage"] = [
            {
                "statement_id": str(item["statement_id"]),
                "state": str(item["state"]),
                "case_ids": json.loads(str(item["case_ids_json"])),
            }
            for item in coverage_rows
        ]
        result["comparison"] = {}
        return result


def list_runs(
    principal_key: str, suite_id: str | None = None, limit: int = 200
) -> list[dict[str, Any]]:
    with transaction() as connection:
        rows = connection.execute(
            """
            SELECT * FROM sp_regression_runs
            WHERE principal_key = ? AND (? IS NULL OR suite_id = ?)
            ORDER BY created_at DESC LIMIT ?
            """,
            (principal_key, suite_id, suite_id, min(max(limit, 1), 200)),
        ).fetchall()
    return [_run_summary(row) for row in rows]


def add_case_result(
    *,
    run_id: str,
    case_id: str,
    case_ordinal: int,
    status: str,
    rollback_outcome: str,
    assertion_results: list[dict[str, Any]],
    evidence: dict[str, Any],
    started_at: str,
    completed_at: str,
) -> str:
    case_run_id = str(uuid.uuid4())
    context = {
        "case_run_id": case_run_id,
        "run_id": run_id,
        "case_id": case_id,
    }
    encrypted, evidence_hash = _seal("case-evidence", context, evidence)
    failures = sum(1 for item in assertion_results if item.get("status") == "failed")
    with transaction() as connection:
        connection.execute(
            """
            INSERT INTO sp_regression_case_runs
                (id, run_id, case_id, case_ordinal, status, rollback_outcome,
                 assertion_failures, evidence_encrypted, evidence_hash,
                 started_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                case_run_id,
                run_id,
                case_id,
                case_ordinal,
                status,
                rollback_outcome,
                failures,
                encrypted,
                evidence_hash,
                started_at,
                completed_at,
            ),
        )
        for item in assertion_results:
            result_id = str(uuid.uuid4())
            result_context = {
                "assertion_result_id": result_id,
                "case_run_id": case_run_id,
            }
            detail = {
                key: value
                for key, value in item.items()
                if key not in {"actual", "expected"}
            }
            result_encrypted, result_hash = _seal(
                "assertion-result", result_context, detail
            )
            connection.execute(
                """
                INSERT INTO sp_regression_assertion_results
                    (id, case_run_id, assertion_id, kind, status, code,
                     evidence_encrypted, evidence_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result_id,
                    case_run_id,
                    str(item.get("assertion_id") or ""),
                    str(item.get("kind") or ""),
                    str(item.get("status") or "unresolved"),
                    str(item.get("code") or ""),
                    result_encrypted,
                    result_hash,
                ),
            )
    return case_run_id


def replace_coverage(run_id: str, items: list[dict[str, Any]]) -> None:
    with transaction() as connection:
        connection.execute(
            "DELETE FROM sp_regression_coverage WHERE run_id = ?", (run_id,)
        )
        connection.executemany(
            """
            INSERT INTO sp_regression_coverage
                (run_id, statement_id, state, case_ids_json)
            VALUES (?, ?, ?, ?)
            """,
            [
                (
                    run_id,
                    str(item["statement_id"]),
                    str(item["state"]),
                    json.dumps(item.get("case_ids") or [], separators=(",", ":")),
                )
                for item in items
            ],
        )


def create_baseline(
    *,
    suite_id: str,
    suite_revision: int,
    run_id: str,
    case_id: str | None,
    definition_hash: str,
    capability_fingerprint: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    baseline_id = str(uuid.uuid4())
    timestamp = _now()
    context = {
        "baseline_id": baseline_id,
        "suite_id": suite_id,
        "suite_revision": suite_revision,
        "case_id": case_id,
    }
    encrypted, payload_hash = _seal("baseline", context, payload)
    try:
        with transaction() as connection:
            connection.execute(
                """
                INSERT INTO sp_regression_baselines
                    (id, suite_id, suite_revision, run_id, case_id,
                     definition_hash, capability_fingerprint, payload_encrypted,
                     payload_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    baseline_id,
                    suite_id,
                    suite_revision,
                    run_id,
                    case_id,
                    definition_hash,
                    capability_fingerprint,
                    encrypted,
                    payload_hash,
                    timestamp,
                ),
            )
    except sqlite3.IntegrityError as exc:
        raise RegressionStoreError(
            "An immutable baseline already exists for this exact suite revision and case."
        ) from exc
    return {
        "id": baseline_id,
        "suite_id": suite_id,
        "suite_revision": suite_revision,
        "run_id": run_id,
        "case_id": case_id,
        "definition_hash": definition_hash,
        "capability_fingerprint": capability_fingerprint,
        "created_at": timestamp,
    }


def get_baseline(
    suite_id: str, suite_revision: int, case_id: str | None
) -> dict[str, Any] | None:
    with transaction() as connection:
        row = connection.execute(
            """
            SELECT * FROM sp_regression_baselines
            WHERE suite_id = ? AND suite_revision = ? AND case_id IS ?
            """,
            (suite_id, suite_revision, case_id),
        ).fetchone()
    if row is None:
        return None
    context = {
        "baseline_id": str(row["id"]),
        "suite_id": suite_id,
        "suite_revision": suite_revision,
        "case_id": case_id,
    }
    return {
        **_open(
            "baseline",
            context,
            str(row["payload_encrypted"]),
            str(row["payload_hash"]),
        ),
        "id": str(row["id"]),
        "run_id": str(row["run_id"]),
        "definition_hash": str(row["definition_hash"]),
        "capability_fingerprint": str(row["capability_fingerprint"]),
        "created_at": str(row["created_at"]),
    }


def recover_interrupted() -> int:
    with transaction() as connection:
        cursor = connection.execute(
            """
            UPDATE sp_regression_runs
            SET status = 'interrupted', progress = 1,
                message = 'The application restarted during this suite run.',
                error_code = 'REGRESSION_INTERRUPTED', completed_at = ?
            WHERE status IN ('queued','running')
            """,
            (_now(),),
        )
        return cursor.rowcount


def cleanup() -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    with transaction() as connection:
        connection.execute(
            """
            DELETE FROM sp_regression_confirmations
            WHERE expires_at < ? OR used_at IS NOT NULL
            """,
            (_now(),),
        )
        cursor = connection.execute(
            """
            DELETE FROM sp_regression_runs
            WHERE completed_at IS NOT NULL AND completed_at < ?
              AND id NOT IN (SELECT run_id FROM sp_regression_baselines)
            """,
            (cutoff,),
        )
        # Enforce the per-suite count after time retention.
        connection.execute(
            """
            DELETE FROM sp_regression_runs
            WHERE completed_at IS NOT NULL
              AND id NOT IN (SELECT run_id FROM sp_regression_baselines)
              AND id IN (
                SELECT old.id FROM sp_regression_runs old
                WHERE (
                    SELECT COUNT(*) FROM sp_regression_runs newer
                    WHERE newer.suite_id = old.suite_id
                      AND newer.created_at > old.created_at
                ) >= 200
              )
            """
        )
        return cursor.rowcount


def audit(
    principal_key: str,
    action: str,
    status: str,
    *,
    suite_id: str | None = None,
    run_id: str | None = None,
    code: str = "",
) -> None:
    with transaction() as connection:
        connection.execute(
            """
            INSERT INTO sp_regression_audit
                (id, principal_key, suite_id, run_id, action, status, code,
                 occurred_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                principal_key,
                suite_id,
                run_id,
                action,
                status,
                code[:80],
                _now(),
            ),
        )
