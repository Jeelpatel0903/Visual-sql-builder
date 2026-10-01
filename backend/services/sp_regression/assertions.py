"""Bounded, memory-only result contract and value assertions."""
from __future__ import annotations

import base64
import datetime as dt
import decimal
import hashlib
import hmac
import json
import math
from typing import Any

from config import get_settings

_ROW_LIMIT = 10_000


def _canonical_value(value: Any) -> bytes:
    if value is None:
        normalized: Any = {"type": "null", "value": None}
    elif isinstance(value, bool):
        normalized = {"type": "bool", "value": value}
    elif isinstance(value, int):
        normalized = {"type": "int", "value": str(value)}
    elif isinstance(value, float):
        normalized = {
            "type": "float",
            "value": repr(value) if math.isfinite(value) else str(value),
        }
    elif isinstance(value, decimal.Decimal):
        normalized = {"type": "decimal", "value": format(value, "f")}
    elif isinstance(value, (dt.datetime, dt.date, dt.time)):
        normalized = {"type": type(value).__name__, "value": value.isoformat()}
    elif isinstance(value, (bytes, bytearray, memoryview)):
        normalized = {
            "type": "bytes",
            "value": base64.b64encode(bytes(value)).decode("ascii"),
        }
    else:
        normalized = {"type": type(value).__name__, "value": str(value)}
    return json.dumps(
        normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _value_digest(suite_id: str, assertion_id: str, value: Any) -> str:
    purpose = f"sp-regression-value-v1\0{suite_id}\0{assertion_id}".encode()
    return hmac.new(
        get_settings().encryption_key.encode("utf-8"),
        purpose + b"\0" + _canonical_value(value),
        hashlib.sha256,
    ).hexdigest()


def _comparable(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return decimal.Decimal(str(value))
    return value


class ResultAssertionCollector:
    """Consumes synchronous provider events without retaining returned rows."""

    def __init__(
        self,
        suite_id: str,
        assertions: list[dict[str, Any]],
        *,
        value_assertions_allowed: bool,
    ) -> None:
        self.suite_id = suite_id
        self.assertions = assertions
        self.value_assertions_allowed = value_assertions_allowed
        self.columns: dict[int, list[dict[str, Any]]] = {}
        self.row_counts: dict[int, int] = {}
        self.result_set_count = 0
        self.message_count = 0
        self._seen_rows: dict[int, int] = {}
        self._failed: dict[str, str] = {}
        self._unique: dict[str, set[str]] = {}
        self._digests: dict[str, list[str]] = {}
        self._unresolved: dict[str, str] = {}

    def observe(self, event: dict[str, Any]) -> None:
        kind = event.get("kind")
        result_set = int(event.get("result_set") or 0)
        if kind == "result_set_started":
            self.columns[result_set] = [
                {
                    "ordinal": int(item.get("ordinal") or 0),
                    "name": str(item.get("name") or ""),
                    "type": str(item.get("type") or ""),
                    "nullable": item.get("nullable"),
                    "precision": item.get("precision"),
                    "scale": item.get("scale"),
                    "internal_size": item.get("internal_size"),
                }
                for item in event.get("columns") or []
            ]
            return
        if kind == "rows":
            rows = event.get("rows") or []
            seen = self._seen_rows.get(result_set, 0)
            for row in rows:
                seen += 1
                if seen > _ROW_LIMIT:
                    continue
                self._observe_row(result_set, row)
            self._seen_rows[result_set] = seen
            return
        if kind == "result_set_completed":
            self.row_counts[result_set] = int(event.get("row_count") or 0)
            return
        if kind == "execution_completed":
            self.result_set_count = int(event.get("result_set_count") or 0)
            self.message_count = int(event.get("message_count") or 0)

    def _observe_row(self, result_set: int, row: Any) -> None:
        for assertion in self.assertions:
            assertion_id = str(assertion["id"])
            kind = str(assertion["kind"])
            if int(assertion.get("result_set") or 0) != result_set:
                continue
            if kind not in {
                "value_null",
                "value_not_null",
                "value_equals",
                "value_range",
                "unique",
                "digest",
            }:
                continue
            if not self.value_assertions_allowed:
                self._unresolved[assertion_id] = "VALUE_ASSERTIONS_DISABLED"
                continue
            ordinal = assertion.get("column_ordinal")
            if not isinstance(ordinal, int) or ordinal < 0 or ordinal >= len(row):
                self._unresolved[assertion_id] = "COLUMN_ORDINAL_UNAVAILABLE"
                continue
            value = row[ordinal]
            try:
                if kind == "value_null" and value is not None:
                    self._failed[assertion_id] = "EXPECTED_NULL"
                elif kind == "value_not_null" and value is None:
                    self._failed[assertion_id] = "EXPECTED_NOT_NULL"
                elif kind == "value_equals" and value != assertion.get("expected"):
                    self._failed[assertion_id] = "VALUE_NOT_EQUAL"
                elif kind == "value_range":
                    candidate = _comparable(value)
                    minimum = _comparable(assertion.get("minimum"))
                    maximum = _comparable(assertion.get("maximum"))
                    if (
                        (minimum is not None and candidate < minimum)
                        or (maximum is not None and candidate > maximum)
                    ):
                        self._failed[assertion_id] = "VALUE_OUT_OF_RANGE"
                elif kind in {"unique", "digest"}:
                    digest = _value_digest(self.suite_id, assertion_id, value)
                    if kind == "unique":
                        seen = self._unique.setdefault(assertion_id, set())
                        if digest in seen:
                            self._failed[assertion_id] = "VALUE_NOT_UNIQUE"
                        seen.add(digest)
                    else:
                        self._digests.setdefault(assertion_id, []).append(digest)
            except (TypeError, ValueError, decimal.InvalidOperation):
                self._unresolved[assertion_id] = "TYPE_INCOMPATIBLE"

    @staticmethod
    def _shape_matches(
        actual: list[dict[str, Any]], expected: list[dict[str, Any]]
    ) -> bool:
        if len(actual) != len(expected):
            return False
        for ordinal, (left, right) in enumerate(zip(actual, expected)):
            if int(right.get("ordinal", ordinal)) != ordinal:
                return False
            for key in ("name", "type", "nullable", "precision", "scale"):
                if key in right and right[key] is not None:
                    if str(left.get(key)).casefold() != str(right[key]).casefold():
                        return False
        return True

    def finalize(self) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        for assertion in self.assertions:
            assertion_id = str(assertion["id"])
            kind = str(assertion["kind"])
            result_set = int(assertion.get("result_set") or 0)
            status = "passed"
            code = "ASSERTION_PASSED"
            if assertion_id in self._unresolved:
                status = "unresolved"
                code = self._unresolved[assertion_id]
            elif assertion_id in self._failed:
                status = "failed"
                code = self._failed[assertion_id]
            elif kind == "result_set_count":
                if self.result_set_count != int(assertion.get("expected") or 0):
                    status, code = "failed", "RESULT_SET_COUNT_MISMATCH"
            elif kind == "row_count":
                count = self.row_counts.get(result_set)
                if count is None:
                    status, code = "unresolved", "RESULT_SET_UNAVAILABLE"
                else:
                    expected = assertion.get("expected")
                    minimum = assertion.get("minimum")
                    maximum = assertion.get("maximum")
                    if (
                        (expected is not None and count != int(expected))
                        or (minimum is not None and count < int(minimum))
                        or (maximum is not None and count > int(maximum))
                    ):
                        status, code = "failed", "ROW_COUNT_MISMATCH"
            elif kind == "shape":
                actual = self.columns.get(result_set)
                if actual is None:
                    status, code = "unresolved", "RESULT_SET_UNAVAILABLE"
                elif not self._shape_matches(actual, assertion.get("columns") or []):
                    status, code = "failed", "RESULT_SHAPE_MISMATCH"
            elif kind == "no_messages" and self.message_count:
                status, code = "failed", "UNEXPECTED_MESSAGE"
            elif kind == "digest" and status == "passed":
                values = list(self._digests.get(assertion_id) or [])
                if self._seen_rows.get(result_set, 0) > _ROW_LIMIT:
                    status, code = "unresolved", "ASSERTION_ROW_LIMIT"
                else:
                    if not bool(assertion.get("ordered", True)):
                        values.sort()
                    observed = _value_digest(
                        self.suite_id, assertion_id, "\0".join(values)
                    )
                    if not hmac.compare_digest(
                        observed, str(assertion.get("expected") or "")
                    ):
                        status, code = "failed", "DIGEST_MISMATCH"
            if (
                kind.startswith("value_") or kind in {"unique", "digest"}
            ) and self._seen_rows.get(result_set, 0) > _ROW_LIMIT:
                status, code = "unresolved", "ASSERTION_ROW_LIMIT"
            results.append(
                {
                    "assertion_id": assertion_id,
                    "kind": kind,
                    "status": status,
                    "code": code,
                    "result_set": result_set,
                    "column_ordinal": assertion.get("column_ordinal"),
                    "required": bool(assertion.get("required", True)),
                }
            )
        return {
            "assertions": results,
            "shapes": [
                {
                    "result_set": index,
                    "columns": columns,
                    "row_count": self.row_counts.get(index),
                }
                for index, columns in sorted(self.columns.items())
            ],
            "result_set_count": self.result_set_count,
            "row_count": sum(self.row_counts.values()),
            "bounded_row_limit": _ROW_LIMIT,
            "raw_rows_retained": False,
        }
