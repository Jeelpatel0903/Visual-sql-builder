"""Automation policy, immutable preflight, execution, and managed export."""
from __future__ import annotations

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from config import get_settings
from database import automation_store, sqlite_store
from models.automation import (
    AutomationDefinition,
    AutomationDefinitionCreate,
    AutomationDefinitionUpdate,
    AutomationPreflight,
    AutomationRun,
    AutomationRuntimeCapabilities,
)
from models.query_parameters import (
    QueryParameterRunRequest,
    QueryParameterValidateRequest,
)
from models.schemas import QueryDocumentParseRequest
from models.schemas import ConnectionParams
from services import (
    feature_access_service,
    query_document_service,
    query_parameter_service,
    query_run_service,
    scope_binding_service,
    workspace_service,
)
from services.automation.export import (
    AutomationExportError,
    delete_managed_export,
    write_export,
)
from services.connection_service import sessions

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="automation")


class AutomationError(RuntimeError):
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


def _require(session_id: str) -> tuple[dict[str, str], dict[str, Any]]:
    try:
        feature_access_service.require_feature(session_id, "query_automation")
        feature_access_service.require_feature(session_id, "daily_workspace_v3")
        feature_access_service.require_feature(session_id, "result_workbench")
        identity = feature_access_service.resolve_identity(session_id)
        _info, binding = scope_binding_service.resolve_scope(session_id)
        return identity, binding
    except PermissionError as exc:
        raise AutomationError(
            403,
            "QUERY_AUTOMATION_DISABLED",
            "Query Automation or one of its required read-only features is disabled for this database principal.",
        ) from exc
    except KeyError as exc:
        raise AutomationError(
            401,
            "DATABASE_SESSION_EXPIRED",
            "The database session is no longer available.",
        ) from exc
    except ValueError as exc:
        raise AutomationError(
            409,
            "AUTOMATION_BINDING_UNAVAILABLE",
            "The current database binding is unavailable.",
            retryable=True,
        ) from exc


def _map_store_error(exc: Exception) -> AutomationError:
    if isinstance(exc, automation_store.AutomationConflict):
        return AutomationError(
            409,
            "STALE_AUTOMATION_REVISION",
            "This automation changed after it was opened. Reload it before saving.",
        )
    if isinstance(exc, automation_store.AutomationLimitReached):
        return AutomationError(
            409,
            "AUTOMATION_LIMIT_REACHED",
            str(exc),
        )
    if isinstance(exc, automation_store.AutomationCorrupt):
        return AutomationError(
            409,
            "AUTOMATION_PAYLOAD_CORRUPT",
            "The encrypted automation payload failed its integrity check.",
        )
    if isinstance(exc, sqlite3.IntegrityError):
        return AutomationError(
            409,
            "AUTOMATION_DUPLICATE_RUN",
            "This automation run was already reserved.",
        )
    return AutomationError(
        500,
        "AUTOMATION_STORAGE_ERROR",
        "The automation operation could not be completed safely.",
    )


def _next_run(body: AutomationDefinitionCreate) -> datetime | None:
    schedule = body.schedule
    try:
        zone = ZoneInfo(schedule.timezone)
    except ZoneInfoNotFoundError as exc:
        raise AutomationError(
            422,
            "AUTOMATION_TIMEZONE_INVALID",
            "Use a valid IANA timezone name.",
        ) from exc
    now = datetime.now(timezone.utc)
    if schedule.kind == "manual":
        return None
    if schedule.kind == "one_time":
        assert schedule.run_at is not None
        value = schedule.run_at
        if value.tzinfo is None:
            value = value.replace(tzinfo=zone)
        return value.astimezone(timezone.utc)
    assert schedule.interval_minutes is not None
    return now + timedelta(minutes=schedule.interval_minutes)


def _payload(body: AutomationDefinitionCreate) -> dict[str, Any]:
    return body.model_dump(mode="json")


def _owned(
    session_id: str, automation_id: str
) -> tuple[AutomationDefinition, dict[str, str], dict[str, Any]]:
    identity, binding = _require(session_id)
    try:
        stored = automation_store.get_definition(
            automation_id,
            identity["key"],
            str(binding["server_key"]),
        )
        if stored is None:
            raise AutomationError(
                404,
                "AUTOMATION_NOT_FOUND",
                "The automation was not found in this principal scope.",
            )
        return AutomationDefinition.model_validate(stored), identity, binding
    except AutomationError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def list_definitions(session_id: str) -> list[AutomationDefinition]:
    identity, binding = _require(session_id)
    try:
        return [
            AutomationDefinition.model_validate(item)
            for item in automation_store.list_definitions(
                identity["key"], str(binding["server_key"])
            )
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def create_definition(
    session_id: str, body: AutomationDefinitionCreate
) -> AutomationDefinition:
    identity, binding = _require(session_id)
    next_run = _next_run(body)
    try:
        result = automation_store.create_definition(
            identity["key"],
            str(binding["server_key"]),
            _payload(body),
            next_run.isoformat() if next_run else None,
        )
        return AutomationDefinition.model_validate(result)
    except Exception as exc:
        raise _map_store_error(exc) from exc


def get_definition(
    session_id: str, automation_id: str
) -> AutomationDefinition:
    return _owned(session_id, automation_id)[0]


def update_definition(
    session_id: str,
    automation_id: str,
    body: AutomationDefinitionUpdate,
) -> AutomationDefinition:
    _current, identity, binding = _owned(session_id, automation_id)
    base = AutomationDefinitionCreate.model_validate(
        body.model_dump(exclude={"expected_revision"})
    )
    next_run = _next_run(base)
    try:
        result = automation_store.update_definition(
            automation_id,
            identity["key"],
            str(binding["server_key"]),
            body.expected_revision,
            _payload(base),
            next_run.isoformat() if next_run else None,
        )
        if result is None:
            raise AutomationError(
                404, "AUTOMATION_NOT_FOUND", "The automation was not found."
            )
        return AutomationDefinition.model_validate(result)
    except AutomationError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def delete_definition(
    session_id: str, automation_id: str, expected_revision: int
) -> None:
    _current, identity, binding = _owned(session_id, automation_id)
    try:
        if not automation_store.delete_definition(
            automation_id,
            identity["key"],
            str(binding["server_key"]),
            expected_revision,
        ):
            raise AutomationError(
                404, "AUTOMATION_NOT_FOUND", "The automation was not found."
            )
    except AutomationError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def runtime_capabilities(session_id: str) -> AutomationRuntimeCapabilities:
    _identity, binding = _require(session_id)
    desktop = bool(get_settings().desktop_token)
    production_enabled = get_settings().query_automation_production_enabled
    return AutomationRuntimeCapabilities(
        run_now_available=(
            binding["environment"] != "production" or production_enabled
        ),
        scheduling_available=True,
        closed_app_scheduling_available=not desktop,
        production_enabled=production_enabled,
        runtime_mode="desktop_open_only" if desktop else "web_always_on",
        output_root_managed=True,
        supported_formats=["csv", "json", "markdown", "xlsx"],
        limitations=[
            (
                "Desktop schedules run only while Visual SQL Builder is open; no OS scheduler entry is installed."
                if desktop
                else "Web schedules require this backend and its durable SQLite/output volumes to remain available."
            ),
            "Email, cloud, and arbitrary network/path destinations are not supported.",
            "Production execution remains blocked unless the separate production deployment policy is enabled.",
        ],
    )


def _schedule_summary(definition: AutomationDefinition) -> str:
    schedule = definition.schedule
    if schedule.kind == "manual":
        return "Run now only"
    if schedule.kind == "one_time":
        return (
            f"Once at {schedule.run_at.isoformat()} "
            f"({schedule.timezone})"
        )
    return (
        f"Every {schedule.interval_minutes} minutes "
        f"({schedule.timezone}); misfire={schedule.misfire_policy}; "
        f"overlap={schedule.concurrency_policy}"
    )


def preflight(
    session_id: str, automation_id: str
) -> AutomationPreflight:
    definition, identity, binding = _owned(session_id, automation_id)
    blockers: list[str] = []
    source_hash: str | None = None
    profile_complete = definition.parameter_profile_id is None
    if definition.status == "retired":
        blockers.append("The automation is retired.")
    if binding["environment"] != definition.expected_environment:
        blockers.append(
            "The current environment no longer matches the frozen automation binding."
        )
    if (
        binding["environment"] == "production"
        and not get_settings().query_automation_production_enabled
    ):
        blockers.append(
            "Production automation is disabled by deployment policy."
        )
    connection_profile = sqlite_store.get_profile(
        definition.connection_profile_id
    )
    if connection_profile is None:
        blockers.append("The saved connection profile no longer exists.")
    elif (
        str(connection_profile["server"]).casefold()
        != str(binding["server_name"]).casefold()
        or str(connection_profile["database"]).casefold()
        != str(binding["database_name"]).casefold()
        or connection_profile.get("environment", "unclassified")
        != definition.expected_environment
    ):
        blockers.append(
            "The saved connection profile no longer matches the frozen server, database, and environment."
        )
    try:
        workspace = workspace_service.get_revision(
            session_id,
            definition.query_artifact_id,
            definition.query_revision,
        )
        source_hash = str(workspace["source_hash"])
        sql = str(workspace["payload"]["sql"])
        definitions = workspace["payload"].get(
            "parameter_definitions", []
        )
        if definitions:
            if definition.parameter_profile_id is None:
                blockers.append(
                    "The parameterized query requires a frozen personal profile revision."
                )
            else:
                profile = query_parameter_service.get_profile(
                    session_id, definition.parameter_profile_id
                )
                if profile.revision != definition.parameter_profile_revision:
                    blockers.append(
                        "The parameter profile revision changed and requires review."
                    )
                elif profile.query_artifact_id != definition.query_artifact_id:
                    blockers.append(
                        "The parameter profile belongs to a different query artifact."
                    )
                elif profile.missing_required_count:
                    blockers.append(
                        "The parameter profile has missing required values."
                    )
                else:
                    profile_complete = True
                validation = query_parameter_service.validate(
                    session_id,
                    QueryParameterValidateRequest(
                        sql=sql,
                        definitions=definitions,
                        values=profile.values,
                        consistency_mode=workspace["payload"][
                            "consistency_mode"
                        ],
                    ),
                )
                if not validation.success:
                    blockers.append(
                        "Current database validation rejected the frozen parameter contract."
                    )
        else:
            validation = query_document_service.validate(
                QueryDocumentParseRequest(
                    session_id=session_id,
                    sql=sql,
                    consistency_mode=workspace["payload"][
                        "consistency_mode"
                    ],
                )
            )
            if validation.status != "verified":
                blockers.append(
                    "Current database validation did not verify one read-only SELECT."
                )
    except Exception as exc:
        if isinstance(exc, AutomationError):
            raise
        blockers.append(
            "The frozen query/profile revision could not be loaded and validated."
        )
    status = "blocked" if blockers else "ready"
    try:
        automation_store.set_preflight_status(
            automation_id, identity["key"], status
        )
    except Exception:
        pass
    return AutomationPreflight(
        automation_id=definition.id,
        automation_revision=definition.revision,
        status=status,
        source_hash=source_hash,
        binding_database=str(binding["database_name"]),
        environment=str(binding["environment"]),
        parameter_profile_complete=profile_complete,
        output_format=definition.output_format,
        schedule_summary=_schedule_summary(definition),
        blockers=blockers,
        limitations=[
            "Every run revalidates the exact frozen revisions before execution.",
            "Rows stream into one managed atomic export and never enter automation history.",
            (
                "Schedules run only while the desktop application is open."
                if get_settings().desktop_token
                else "Schedules require the backend service to remain available."
            ),
        ],
    )


def set_state(
    session_id: str,
    automation_id: str,
    expected_revision: int,
    target: str,
) -> AutomationDefinition:
    definition, identity, binding = _owned(session_id, automation_id)
    if definition.revision != expected_revision:
        raise AutomationError(
            409,
            "STALE_AUTOMATION_REVISION",
            "This automation changed after it was opened.",
        )
    if target == "enabled":
        report = preflight(session_id, automation_id)
        if report.status != "ready":
            raise AutomationError(
                409,
                "AUTOMATION_PREFLIGHT_BLOCKED",
                report.blockers[0] if report.blockers else "Preflight blocked.",
            )
        enabled_count = sum(
            item.status == "enabled"
            for item in list_definitions(session_id)
            if item.id != automation_id
        )
        if enabled_count >= 10:
            raise AutomationError(
                409,
                "AUTOMATION_ENABLED_LIMIT_REACHED",
                "A principal can enable at most 10 automations.",
            )
    try:
        result = automation_store.set_state(
            automation_id,
            identity["key"],
            str(binding["server_key"]),
            expected_revision,
            target,
            preflight_status="ready" if target == "enabled" else None,
        )
        if result is None:
            raise AutomationError(
                404, "AUTOMATION_NOT_FOUND", "The automation was not found."
            )
        return AutomationDefinition.model_validate(result)
    except AutomationError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def _execute_reserved(
    session_id: str,
    definition: AutomationDefinition,
    principal_key: str,
    run_id: str,
    *,
    close_session: bool = False,
) -> None:
    query_run_id: str | None = None
    try:
        automation_store.update_run(
            run_id,
            principal_key,
            status="validating",
            message="Revalidating frozen revisions.",
        )
        report = preflight(session_id, definition.id)
        if report.status != "ready":
            raise AutomationError(
                409,
                "AUTOMATION_PREFLIGHT_BLOCKED",
                report.blockers[0] if report.blockers else "Preflight blocked.",
            )
        workspace = workspace_service.get_revision(
            session_id,
            definition.query_artifact_id,
            definition.query_revision,
        )
        sql = str(workspace["payload"]["sql"])
        definitions = workspace["payload"].get(
            "parameter_definitions", []
        )
        automation_store.update_run(
            run_id,
            principal_key,
            status="executing",
            message="Executing the verified read-only query.",
        )
        if definitions:
            accepted = query_parameter_service.run(
                session_id,
                QueryParameterRunRequest(
                    sql=sql,
                    definitions=definitions,
                    values={},
                    consistency_mode=workspace["payload"][
                        "consistency_mode"
                    ],
                    max_rows=definition.limits.max_rows,
                    parameter_profile_id=definition.parameter_profile_id,
                    parameter_profile_revision=(
                        definition.parameter_profile_revision
                    ),
                ),
            )
        else:
            accepted = query_run_service.create(
                session_id=session_id,
                sql=sql,
                max_rows=definition.limits.max_rows,
                read_only_verified=True,
            )
        query_run_id = str(accepted["id"])
        deadline = time.monotonic() + definition.limits.timeout_seconds
        status = accepted
        while status["status"] in {"queued", "running", "cancelling"}:
            if time.monotonic() >= deadline:
                query_run_service.cancel(query_run_id, session_id)
                raise AutomationError(
                    408,
                    "AUTOMATION_QUERY_TIMEOUT",
                    "The query exceeded the automation timeout.",
                )
            time.sleep(0.1)
            status = query_run_service.get(query_run_id, session_id) or {}
        if status.get("status") != "completed":
            raise AutomationError(
                409,
                str(status.get("error_code") or "AUTOMATION_QUERY_FAILED"),
                str(status.get("message") or "The query did not complete."),
            )
        columns = [str(item) for item in status.get("columns", [])]
        rows: list[list[Any]] = []
        cursor = 0 if int(status.get("page_count") or 0) > 0 else None
        while cursor is not None:
            page = query_run_service.page(
                query_run_id, session_id, cursor
            )
            if page is None:
                raise AutomationError(
                    409,
                    "AUTOMATION_RESULT_EXPIRED",
                    "The bounded query result expired before export.",
                )
            rows.extend(page["rows"])
            cursor = page["next_cursor"]
        automation_store.update_run(
            run_id,
            principal_key,
            status="exporting",
            message="Writing an atomic managed export.",
        )
        filename, output_bytes = write_export(
            task_name=definition.name,
            run_id=run_id,
            filename_template=definition.filename_template,
            output_format=definition.output_format,
            columns=columns,
            rows=rows,
            max_bytes=definition.limits.max_bytes,
        )
        automation_store.update_run(
            run_id,
            principal_key,
            status="succeeded",
            message="Automation export completed.",
            output_filename=filename,
            output_bytes=output_bytes,
            row_count=int(status.get("row_count") or len(rows)),
            terminal=True,
        )
    except Exception as exc:
        if query_run_id:
            try:
                query_run_service.cancel(query_run_id, session_id)
            except Exception:
                pass
        code = (
            exc.code
            if isinstance(exc, AutomationError)
            else "AUTOMATION_RUN_FAILED"
        )
        message = (
            exc.message
            if isinstance(exc, AutomationError)
            else (
                "The managed export could not be completed."
                if isinstance(exc, AutomationExportError)
                else "The automation run failed safely."
            )
        )
        try:
            automation_store.update_run(
                run_id,
                principal_key,
                status="failed",
                message=message,
                error_code=code,
                terminal=True,
            )
        except Exception:
            pass
    finally:
        if close_session:
            try:
                sessions.close(session_id)
            except Exception:
                pass


def run_now(
    session_id: str,
    automation_id: str,
    expected_revision: int,
    idempotency_key: str,
) -> AutomationRun:
    definition, identity, _binding = _owned(session_id, automation_id)
    if definition.revision != expected_revision:
        raise AutomationError(
            409,
            "STALE_AUTOMATION_REVISION",
            "This automation changed after it was opened.",
        )
    report = preflight(session_id, automation_id)
    if report.status != "ready":
        raise AutomationError(
            409,
            "AUTOMATION_PREFLIGHT_BLOCKED",
            report.blockers[0] if report.blockers else "Preflight blocked.",
        )
    try:
        reserved = automation_store.reserve_run(
            definition.model_dump(mode="json"),
            identity["key"],
            datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            idempotency_key,
        )
        run = AutomationRun.model_validate(reserved)
    except Exception as exc:
        raise _map_store_error(exc) from exc
    _executor.submit(
        _execute_reserved,
        session_id,
        definition,
        identity["key"],
        run.id,
    )
    return run


def _next_after_due(
    definition: AutomationDefinition,
    due: datetime,
    now: datetime,
) -> datetime | None:
    if definition.schedule.kind != "interval":
        return None
    assert definition.schedule.interval_minutes is not None
    step = timedelta(minutes=definition.schedule.interval_minutes)
    next_value = due + step
    # Advance arithmetically from the persisted reservation time. This avoids
    # drift and bounds catch-up after downtime or clock changes.
    while next_value <= now:
        next_value += step
    return next_value


def run_due_schedules() -> None:
    """Reserve due runs durably; safe to call repeatedly after restart."""
    if not get_settings().query_automation_enabled:
        return
    now = datetime.now(timezone.utc)
    try:
        due_items = [
            *automation_store.list_pending(),
            *automation_store.list_due(now.isoformat()),
        ]
    except Exception:
        return
    for stored in due_items:
        principal_key = str(stored.pop("_principal_key"))
        server_key = str(stored.pop("_server_key"))
        session_id: str | None = None
        definition: AutomationDefinition | None = None
        pending = False
        scheduled_for_override: str | None = None
        idempotency_override: str | None = None
        try:
            scheduled_for_override = stored.pop(
                "_pending_scheduled_for", None
            )
            idempotency_override = stored.pop(
                "_pending_idempotency_key", None
            )
            pending = scheduled_for_override is not None
            definition = AutomationDefinition.model_validate(stored)
            due = (
                datetime.fromisoformat(scheduled_for_override)
                if scheduled_for_override
                else definition.next_run_at
            )
            if due is None:
                continue
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            lateness = now - due.astimezone(timezone.utc)
            next_run = _next_after_due(definition, due, now)
            if (
                not pending
                and
                lateness > timedelta(seconds=60)
                and definition.schedule.misfire_policy == "skip"
            ):
                automation_store.advance_schedule(
                    definition.id,
                    principal_key,
                    next_run_at=(
                        next_run.isoformat() if next_run else None
                    ),
                    status=(
                        "paused"
                        if definition.schedule.kind == "one_time"
                        else None
                    ),
                )
                continue
            if (
                not pending
                and
                lateness > timedelta(seconds=60)
                and definition.schedule.misfire_policy
                == "pause_for_review"
            ):
                automation_store.advance_schedule(
                    definition.id,
                    principal_key,
                    next_run_at=None,
                    status="paused",
                )
                continue
            profile = sqlite_store.get_profile(
                definition.connection_profile_id,
                include_password=True,
            )
            if profile is None:
                automation_store.advance_schedule(
                    definition.id,
                    principal_key,
                    next_run_at=None,
                    status="needs_rebind",
                )
                continue
            params = ConnectionParams.model_validate({
                "server": profile["server"],
                "database": profile["database"],
                "auth_type": profile["auth_type"],
                "username": profile["username"],
                "password": profile["password"],
                "driver": profile["driver"],
                "trust_server_certificate": profile[
                    "trust_server_certificate"
                ],
                "environment": profile.get(
                    "environment", "unclassified"
                ),
            })
            session = sessions.create(
                params, database=str(profile["database"])
            )
            session_id = str(session["id"])
            identity, binding = _require(session_id)
            if (
                identity["key"] != principal_key
                or str(binding["server_key"]) != server_key
            ):
                raise AutomationError(
                    403,
                    "AUTOMATION_PRINCIPAL_CHANGED",
                    "The saved connection now resolves to a different principal or server.",
                )
            report = preflight(session_id, definition.id)
            if report.status != "ready":
                automation_store.advance_schedule(
                    definition.id,
                    principal_key,
                    next_run_at=None,
                    status=(
                        "disabled_by_policy"
                        if any(
                            "policy" in blocker.casefold()
                            for blocker in report.blockers
                        )
                        else "needs_profile_review"
                    ),
                )
                sessions.close(session_id)
                session_id = None
                if pending:
                    automation_store.delete_pending(
                        definition.id, principal_key
                    )
                continue
            reserved = automation_store.reserve_run(
                definition.model_dump(mode="json"),
                principal_key,
                due.astimezone(timezone.utc).replace(
                    microsecond=0
                ).isoformat(),
                idempotency_override
                or f"scheduled:{definition.id}:{due.isoformat()}",
            )
            if pending:
                automation_store.delete_pending(
                    definition.id, principal_key
                )
            else:
                automation_store.advance_schedule(
                    definition.id,
                    principal_key,
                    next_run_at=(
                        next_run.isoformat() if next_run else None
                    ),
                    status=(
                        "paused"
                        if definition.schedule.kind == "one_time"
                        else None
                    ),
                )
            _executor.submit(
                _execute_reserved,
                session_id,
                definition,
                principal_key,
                str(reserved["id"]),
                close_session=True,
            )
            session_id = None
        except automation_store.AutomationLimitReached:
            if (
                definition
                and definition.schedule.concurrency_policy == "queue_one"
                and not pending
            ):
                due = definition.next_run_at or now
                next_run = _next_after_due(definition, due, now)
                try:
                    automation_store.enqueue_pending(
                        definition.id,
                        principal_key,
                        due.astimezone(timezone.utc).replace(
                            microsecond=0
                        ).isoformat(),
                        f"scheduled:{definition.id}:{due.isoformat()}",
                    )
                    automation_store.advance_schedule(
                        definition.id,
                        principal_key,
                        next_run_at=(
                            next_run.isoformat() if next_run else None
                        ),
                    )
                except Exception:
                    pass
            elif (
                definition
                and not pending
                and definition.schedule.concurrency_policy != "queue_one"
            ):
                due = definition.next_run_at or now
                next_run = _next_after_due(definition, due, now)
                try:
                    automation_store.advance_schedule(
                        definition.id,
                        principal_key,
                        next_run_at=(
                            next_run.isoformat() if next_run else None
                        ),
                    )
                except Exception:
                    pass
        except Exception:
            if definition:
                try:
                    if pending:
                        automation_store.delete_pending(
                            definition.id, principal_key
                        )
                    automation_store.advance_schedule(
                        definition.id,
                        principal_key,
                        next_run_at=None,
                        status="needs_rebind",
                    )
                except Exception:
                    pass
        finally:
            if session_id:
                try:
                    sessions.close(session_id)
                except Exception:
                    pass


def list_runs(
    session_id: str, automation_id: str
) -> list[AutomationRun]:
    _definition, identity, _binding = _owned(session_id, automation_id)
    try:
        return [
            AutomationRun.model_validate(item)
            for item in automation_store.list_runs(
                automation_id, identity["key"]
            )
        ]
    except Exception as exc:
        raise _map_store_error(exc) from exc


def get_run(session_id: str, run_id: str) -> AutomationRun:
    identity, _binding = _require(session_id)
    try:
        item = automation_store.get_run(run_id, identity["key"])
        if item is None:
            raise AutomationError(
                404,
                "AUTOMATION_RUN_NOT_FOUND",
                "The automation run was not found in this principal scope.",
            )
        return AutomationRun.model_validate(item)
    except AutomationError:
        raise
    except Exception as exc:
        raise _map_store_error(exc) from exc


def cleanup() -> dict[str, int]:
    now = datetime.now(timezone.utc).isoformat()
    deleted = 0
    failed = 0
    for artifact in automation_store.expired_artifacts(now):
        try:
            delete_managed_export(str(artifact["filename"]))
            automation_store.clear_artifact(
                str(artifact["run_id"]), str(artifact["principal_key"])
            )
            deleted += 1
        except Exception:
            failed += 1
    runs = automation_store.cleanup_runs(now)
    return {
        "artifacts_deleted": deleted,
        "artifact_cleanup_failures": failed,
        "runs_deleted": runs,
    }


def shutdown() -> None:
    _executor.shutdown(wait=False, cancel_futures=True)
