"""Personal read-only query automation API, disabled by default."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query, Response, status

from models.automation import (
    AutomationDefinition,
    AutomationDefinitionCreate,
    AutomationDefinitionUpdate,
    AutomationPreflight,
    AutomationRun,
    AutomationRunRequest,
    AutomationRuntimeCapabilities,
    AutomationStateRequest,
)
from services.automation import manager

router = APIRouter(prefix="/api/automations", tags=["automations"])


@router.get(
    "/runtime-capabilities",
    response_model=AutomationRuntimeCapabilities,
)
def runtime_capabilities(
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationRuntimeCapabilities:
    return manager.runtime_capabilities(x_database_session)


@router.get("", response_model=list[AutomationDefinition])
def list_automations(
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[AutomationDefinition]:
    return manager.list_definitions(x_database_session)


@router.post(
    "",
    response_model=AutomationDefinition,
    status_code=status.HTTP_201_CREATED,
)
def create_automation(
    body: AutomationDefinitionCreate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationDefinition:
    return manager.create_definition(x_database_session, body)


@router.get("/{automation_id}", response_model=AutomationDefinition)
def get_automation(
    automation_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationDefinition:
    return manager.get_definition(x_database_session, automation_id)


@router.put("/{automation_id}", response_model=AutomationDefinition)
def update_automation(
    automation_id: str,
    body: AutomationDefinitionUpdate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationDefinition:
    return manager.update_definition(
        x_database_session, automation_id, body
    )


@router.delete(
    "/{automation_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_automation(
    automation_id: str,
    expected_revision: int = Query(ge=1),
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> Response:
    manager.delete_definition(
        x_database_session, automation_id, expected_revision
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{automation_id}/preflight",
    response_model=AutomationPreflight,
)
def preflight_automation(
    automation_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationPreflight:
    return manager.preflight(x_database_session, automation_id)


@router.post(
    "/{automation_id}/enable",
    response_model=AutomationDefinition,
)
def enable_automation(
    automation_id: str,
    body: AutomationStateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationDefinition:
    return manager.set_state(
        x_database_session,
        automation_id,
        body.expected_revision,
        "enabled",
    )


@router.post(
    "/{automation_id}/pause",
    response_model=AutomationDefinition,
)
def pause_automation(
    automation_id: str,
    body: AutomationStateRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationDefinition:
    return manager.set_state(
        x_database_session,
        automation_id,
        body.expected_revision,
        "paused",
    )


@router.post(
    "/{automation_id}/run",
    response_model=AutomationRun,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_automation(
    automation_id: str,
    body: AutomationRunRequest,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationRun:
    return manager.run_now(
        x_database_session,
        automation_id,
        body.expected_revision,
        body.idempotency_key,
    )


@router.get(
    "/{automation_id}/runs", response_model=list[AutomationRun]
)
def list_automation_runs(
    automation_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> list[AutomationRun]:
    return manager.list_runs(x_database_session, automation_id)


@router.get("/runs/{run_id}", response_model=AutomationRun)
def get_automation_run(
    run_id: str,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> AutomationRun:
    return manager.get_run(x_database_session, run_id)
