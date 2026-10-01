"""Result Workbench descriptor access and stable error semantics."""
from __future__ import annotations

from models.results import ResultDescriptor
from services import query_run_service


class ResultError(RuntimeError):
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


def get_descriptor(session_id: str, run_id: str) -> ResultDescriptor:
    try:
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
    if descriptor is None:
        raise ResultError(
            404,
            "RESULT_NOT_FOUND",
            "The result was not found, is not owned by this session, or has expired.",
        )
    return ResultDescriptor.model_validate(descriptor)
