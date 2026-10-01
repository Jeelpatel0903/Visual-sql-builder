"""Rollback-only stored-procedure regression API."""
from __future__ import annotations

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from config import get_settings
from database import sp_regression_store
from models.sp_regression import (
    RegressionBaseline,
    RegressionBaselineCreate,
    RegressionConfirmation,
    RegressionConfirmationRequest,
    RegressionDuplicateRequest,
    RegressionPreflight,
    RegressionRun,
    RegressionRunCreate,
    RegressionRunDetail,
    RegressionSuiteCreate,
    RegressionSuiteDetail,
    RegressionSuiteStatusRequest,
    RegressionSuiteSummary,
    RegressionSuiteUpdate,
)
from services.sp_regression import comparison, exports, preflight, service
from services.sp_regression.manager import manager

router = APIRouter(prefix="/api/sp-regression", tags=["sp-regression"])
SessionHeader = Header(..., alias="X-Database-Session")


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, service.RegressionError):
        return HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "message": exc.message},
        )
    return HTTPException(
        status_code=500,
        detail={
            "code": "REGRESSION_OPERATION_FAILED",
            "message": "The regression operation failed safely.",
        },
    )


@router.get("/capabilities")
def capabilities(x_database_session: str = SessionHeader) -> dict:
    _identity, _info, binding = service.require(x_database_session)
    environment = str(binding["environment"])
    return {
        "available": True,
        "execution_mode": "rollback",
        "sequential_only": True,
        "production_allowed": False,
        "environment": environment,
        "environment_allowed": environment
        in {"development", "test", "staging"},
        "value_assertions": (
            get_settings().sp_regression_value_assertions_enabled
            and environment in {"development", "test"}
        ),
        "max_suites": 50,
        "max_cases": 100,
        "max_case_seconds": 300,
        "max_suite_seconds": 1800,
        "max_assertion_rows": 10_000,
        "rollback_notice": (
            "Rollback cannot undo every external, sequence, identity, "
            "session, or separately committed effect."
        ),
    }


@router.get("/suites", response_model=list[RegressionSuiteSummary])
def list_suites(x_database_session: str = SessionHeader):
    try:
        return service.list_suites(x_database_session)
    except Exception as exc:
        raise _error(exc) from exc


@router.post("/suites", response_model=RegressionSuiteDetail, status_code=201)
def create_suite(
    body: RegressionSuiteCreate, x_database_session: str = SessionHeader
):
    try:
        return service.create_suite(x_database_session, body)
    except Exception as exc:
        raise _error(exc) from exc


@router.get("/suites/{suite_id}", response_model=RegressionSuiteDetail)
def get_suite(suite_id: str, x_database_session: str = SessionHeader):
    try:
        return service.get_suite(x_database_session, suite_id)
    except Exception as exc:
        raise _error(exc) from exc


@router.put("/suites/{suite_id}", response_model=RegressionSuiteDetail)
def update_suite(
    suite_id: str,
    body: RegressionSuiteUpdate,
    x_database_session: str = SessionHeader,
):
    try:
        return service.update_suite(x_database_session, suite_id, body)
    except Exception as exc:
        raise _error(exc) from exc


@router.post(
    "/suites/{suite_id}/duplicate", response_model=RegressionSuiteDetail, status_code=201
)
def duplicate_suite(
    suite_id: str,
    body: RegressionDuplicateRequest,
    x_database_session: str = SessionHeader,
):
    try:
        return service.duplicate_suite(x_database_session, suite_id, body)
    except Exception as exc:
        raise _error(exc) from exc


@router.post("/suites/{suite_id}/status", response_model=RegressionSuiteDetail)
def set_suite_status(
    suite_id: str,
    body: RegressionSuiteStatusRequest,
    x_database_session: str = SessionHeader,
):
    try:
        return service.set_status(x_database_session, suite_id, body)
    except Exception as exc:
        raise _error(exc) from exc


@router.delete("/suites/{suite_id}", status_code=204)
def delete_suite(
    suite_id: str,
    expected_revision: int = Query(ge=1),
    x_database_session: str = SessionHeader,
):
    try:
        service.delete_suite(x_database_session, suite_id, expected_revision)
        return Response(status_code=204)
    except Exception as exc:
        raise _error(exc) from exc


@router.post("/suites/{suite_id}/preflight", response_model=RegressionPreflight)
def run_preflight(suite_id: str, x_database_session: str = SessionHeader):
    try:
        return preflight.run(x_database_session, suite_id)
    except Exception as exc:
        raise _error(exc) from exc


@router.post("/confirmations", response_model=RegressionConfirmation)
def confirm(
    body: RegressionConfirmationRequest,
    x_database_session: str = SessionHeader,
):
    try:
        return preflight.confirm(
            x_database_session, body.preflight_id, body.phrase
        )
    except Exception as exc:
        raise _error(exc) from exc


@router.post("/runs", response_model=RegressionRun, status_code=202)
def create_run(
    body: RegressionRunCreate, x_database_session: str = SessionHeader
):
    try:
        return manager.create(x_database_session, body)
    except Exception as exc:
        raise _error(exc) from exc


@router.get("/runs", response_model=list[RegressionRun])
def list_runs(
    suite_id: str | None = Query(default=None),
    x_database_session: str = SessionHeader,
):
    try:
        return manager.list(x_database_session, suite_id)
    except Exception as exc:
        raise _error(exc) from exc


@router.get("/runs/{run_id}", response_model=RegressionRunDetail)
def get_run(run_id: str, x_database_session: str = SessionHeader):
    try:
        return manager.get(x_database_session, run_id)
    except Exception as exc:
        raise _error(exc) from exc


@router.post("/runs/{run_id}/cancel", response_model=RegressionRun)
def cancel_run(run_id: str, x_database_session: str = SessionHeader):
    try:
        return manager.cancel(x_database_session, run_id)
    except Exception as exc:
        raise _error(exc) from exc


@router.get("/runs/{run_id}/events")
async def run_events(run_id: str, x_database_session: str = SessionHeader):
    # Ownership is verified before opening the stream.
    manager.get(x_database_session, run_id)

    async def stream():
        last = ""
        for _ in range(1800):
            value = manager.get(x_database_session, run_id).model_dump(mode="json")
            encoded = json.dumps(value, separators=(",", ":"))
            if encoded != last:
                yield f"event: run\ndata: {encoded}\n\n"
                last = encoded
            if value["status"] in {
                "passed",
                "failed",
                "partial",
                "cancelled",
                "interrupted",
            }:
                break
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/suites/{suite_id}/baselines",
    response_model=RegressionBaseline,
    status_code=201,
)
def create_baseline(
    suite_id: str,
    body: RegressionBaselineCreate,
    x_database_session: str = SessionHeader,
):
    try:
        identity, _info, _binding = service.require(x_database_session)
        run = sp_regression_store.get_run(
            body.run_id, identity["key"], detail=True
        )
        if (
            run is None
            or run["suite_id"] != suite_id
            or run["status"] not in {"passed", "failed"}
            or not run["rollback_verified"]
        ):
            raise service.RegressionError(
                409,
                "BASELINE_RUN_INELIGIBLE",
                "Use a completed, rollback-verified run from this suite.",
            )
        cases = [
            item
            for item in run["cases"]
            if body.case_id is None or item["case_id"] == body.case_id
        ]
        if not cases:
            raise service.RegressionError(
                404, "BASELINE_CASE_NOT_FOUND", "The selected case was not run."
            )
        capability = comparison.capability_fingerprint(
            {
                "profiler_settings": run["snapshot"].get("profiler_settings"),
                "capture_tiers": [item.get("capture_tier") for item in cases],
            }
        )
        payload = (
            {
                "total_ms": cases[0]["metrics"].get("total_ms"),
                "cpu_ms": cases[0]["metrics"].get("cpu_ms"),
                "logical_reads": cases[0]["metrics"].get("logical_reads"),
                "plan_fingerprint": cases[0].get("plan_fingerprint"),
                "shapes": cases[0].get("shapes") or [],
            }
            if body.case_id
            else {
                "cases": [
                    {
                        "case_id": item["case_id"],
                        "metrics": item.get("metrics") or {},
                        "plan_fingerprint": item.get("plan_fingerprint"),
                        "shapes": item.get("shapes") or [],
                    }
                    for item in cases
                ]
            }
        )
        value = sp_regression_store.create_baseline(
            suite_id=suite_id,
            suite_revision=run["suite_revision"],
            run_id=run["id"],
            case_id=body.case_id,
            definition_hash=str(run["snapshot"]["definition_hash"]),
            capability_fingerprint=capability,
            payload=payload,
        )
        return RegressionBaseline.model_validate(value)
    except Exception as exc:
        raise _error(exc) from exc


@router.get("/runs/{run_id}/export")
def export_run(
    run_id: str,
    format: Literal["json", "junit", "html", "csv"] = Query(default="json"),
    x_database_session: str = SessionHeader,
):
    try:
        run = manager.get(x_database_session, run_id).model_dump(mode="json")
        builders = {
            "json": (exports.export_json, "application/json", "json"),
            "junit": (exports.export_junit, "application/xml", "xml"),
            "html": (exports.export_html, "text/html; charset=utf-8", "html"),
            "csv": (exports.export_csv, "text/csv; charset=utf-8", "csv"),
        }
        builder, media_type, suffix = builders[format]
        return Response(
            content=builder(run),
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="sp-regression-{run_id}.{suffix}"',
                "Cache-Control": "no-store",
            },
        )
    except Exception as exc:
        raise _error(exc) from exc
