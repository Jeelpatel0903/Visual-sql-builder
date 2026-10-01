"""Headless, rollback-only SP regression client for approved CI identities.

The CLI accepts only an opaque suite ID. Connection details, SQL, parameter
values, and credentials are deliberately not accepted on the command line.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

_TERMINAL = {
    "passed", "failed", "partial", "cancelled", "interrupted"
}
_MAX_RESPONSE = 20 * 1024 * 1024


class HeadlessError(RuntimeError):
    pass


def _request(
    base_url: str,
    session: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    raw: bool = False,
) -> Any:
    body = (
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
        if payload is not None
        else None
    )
    request = urllib.request.Request(
        urllib.parse.urljoin(base_url.rstrip("/") + "/", path.lstrip("/")),
        data=body,
        method=method,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Database-Session": session,
            "X-VSB-Contract-Version": "roadmap-api-v1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            length = int(response.headers.get("Content-Length") or 0)
            if length > _MAX_RESPONSE:
                raise HeadlessError("The server response exceeds 20 MB.")
            value = response.read(_MAX_RESPONSE + 1)
            if len(value) > _MAX_RESPONSE:
                raise HeadlessError("The server response exceeds 20 MB.")
    except urllib.error.HTTPError as exc:
        value = exc.read(64 * 1024)
        try:
            detail = json.loads(value).get("message")
        except (json.JSONDecodeError, AttributeError):
            detail = None
        raise HeadlessError(
            detail or f"The regression API returned HTTP {exc.code}."
        ) from exc
    except urllib.error.URLError as exc:
        raise HeadlessError(
            "The configured regression API is unavailable."
        ) from exc
    if raw:
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        raise HeadlessError("The regression API returned invalid JSON.") from exc


def _write_atomic(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}-", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    finally:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass


def execute(
    base_url: str,
    session: str,
    suite_id: str,
    *,
    timeout_seconds: int,
    report: Path | None,
    report_format: str,
) -> tuple[int, dict[str, Any]]:
    preflight = _request(
        base_url,
        session,
        "POST",
        f"/api/sp-regression/suites/{urllib.parse.quote(suite_id, safe='')}/preflight",
    )
    if not preflight.get("safe_to_run"):
        raise HeadlessError(
            "Regression preflight is blocked; no case was executed."
        )
    confirmation = _request(
        base_url,
        session,
        "POST",
        "/api/sp-regression/confirmations",
        {
            "preflight_id": preflight["preflight_id"],
            "phrase": preflight["confirmation_phrase"],
        },
    )
    run = _request(
        base_url,
        session,
        "POST",
        "/api/sp-regression/runs",
        {
            "preflight_id": preflight["preflight_id"],
            "confirmation_token": confirmation["token"],
        },
    )
    run_id = str(run["id"])
    deadline = time.monotonic() + timeout_seconds
    while run.get("status") not in _TERMINAL:
        if time.monotonic() >= deadline:
            try:
                _request(
                    base_url,
                    session,
                    "POST",
                    f"/api/sp-regression/runs/{urllib.parse.quote(run_id, safe='')}/cancel",
                )
            finally:
                raise HeadlessError(
                    "The headless timeout elapsed; cancellation was requested."
                )
        time.sleep(1)
        run = _request(
            base_url,
            session,
            "GET",
            f"/api/sp-regression/runs/{urllib.parse.quote(run_id, safe='')}",
        )
    if report is not None:
        content = _request(
            base_url,
            session,
            "GET",
            (
                f"/api/sp-regression/runs/{urllib.parse.quote(run_id, safe='')}"
                f"/export?format={report_format}"
            ),
            raw=True,
        )
        _write_atomic(report, content)
    status = run["status"]
    if status == "passed":
        code = 0
    elif status == "failed" and int(run.get("assertion_failures") or 0) > 0:
        code = 1
    elif status == "partial":
        code = 3
    elif status == "cancelled":
        code = 4
    else:
        code = 2
    return code, run


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(
        description=(
            "Run one stored, approved SP regression suite using the "
            "environment-configured API session."
        )
    )
    value.add_argument("suite_id", help="Opaque stored suite ID")
    value.add_argument(
        "--confirm-rollback-limitations",
        action="store_true",
        help=(
            "Acknowledge that rollback cannot undo external systems, "
            "identity/sequence allocation, session state, or separate commits"
        ),
    )
    value.add_argument("--timeout-seconds", type=int, default=1800)
    value.add_argument("--report", type=Path)
    value.add_argument(
        "--format", choices=("json", "junit", "html", "csv"), default="junit"
    )
    return value


def main(argv: list[str] | None = None) -> int:
    arguments = parser().parse_args(argv)
    if not arguments.confirm_rollback_limitations:
        print(
            "Refusing to run without --confirm-rollback-limitations.",
            file=sys.stderr,
        )
        return 2
    base_url = os.getenv("VSB_HEADLESS_API_URL", "").strip()
    session = os.getenv("VSB_HEADLESS_SESSION", "").strip()
    if not base_url or not session:
        print(
            "VSB_HEADLESS_API_URL and VSB_HEADLESS_SESSION are required.",
            file=sys.stderr,
        )
        return 2
    parsed_url = urllib.parse.urlparse(base_url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        print("VSB_HEADLESS_API_URL must be an HTTP(S) origin.", file=sys.stderr)
        return 2
    if not 30 <= arguments.timeout_seconds <= 1800:
        print("--timeout-seconds must be between 30 and 1800.", file=sys.stderr)
        return 2
    try:
        code, run = execute(
            base_url,
            session,
            arguments.suite_id,
            timeout_seconds=arguments.timeout_seconds,
            report=arguments.report,
            report_format=arguments.format,
        )
        print(json.dumps({
            "run_id": run.get("id"),
            "status": run.get("status"),
            "assertion_failures": run.get("assertion_failures", 0),
            "rollback_verified": run.get("rollback_verified", False),
        }, separators=(",", ":")))
        return code
    except HeadlessError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
