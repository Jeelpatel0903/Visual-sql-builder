"""Client for the ScriptDOM profiler analysis endpoint."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

from config import get_settings


class ProfilerParserUnavailable(RuntimeError):
    pass


def analyze(
    source: str,
    object_name: str,
    *,
    temporary_name: Optional[str] = None,
    server_major_version: Optional[int] = None,
) -> dict[str, Any]:
    settings = get_settings()
    body = json.dumps(
        {
            "source": source,
            "object_name": object_name,
            "temporary_name": temporary_name,
            "server_major_version": server_major_version,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{settings.tsql_parser_url}/profile/analyze",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(
            request, timeout=settings.sp_viewer_parser_timeout_seconds
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as decode_exc:
            raise ProfilerParserUnavailable(
                "The T-SQL parser returned an invalid validation response."
            ) from decode_exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProfilerParserUnavailable(
            "The T-SQL parser service is unavailable."
        ) from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ProfilerParserUnavailable(
            "The T-SQL parser returned an invalid response."
        ) from exc
    if not isinstance(payload, dict) or "success" not in payload:
        raise ProfilerParserUnavailable(
            "The T-SQL parser response is missing its profiler status."
        )
    return payload
