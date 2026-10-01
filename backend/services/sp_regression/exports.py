"""Value-free regression reports for people and CI."""
from __future__ import annotations

import csv
import html
import io
import json
from typing import Any


def _public(run: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": "visual-sql-builder.sp-regression-report.v1",
        "accuracy_notice": (
            "Coverage is observed for selected cases/capture capability; "
            "rollback is not proof of absence of all external side effects."
        ),
        "run": {
            key: run.get(key)
            for key in (
                "id",
                "suite_id",
                "suite_revision",
                "status",
                "case_count",
                "passed_cases",
                "failed_cases",
                "partial_cases",
                "assertion_failures",
                "observed_coverage",
                "rollback_verified",
                "message",
                "error_code",
                "created_at",
                "started_at",
                "completed_at",
            )
        },
        "binding": {
            key: (run.get("snapshot") or {}).get(key)
            for key in ("server", "database", "environment", "definition_hash")
        },
        "cases": [
            {
                key: case.get(key)
                for key in (
                    "case_id",
                    "case_ordinal",
                    "status",
                    "rollback_outcome",
                    "assertion_failures",
                    "started_at",
                    "completed_at",
                    "assertions",
                    "shapes",
                    "result_set_count",
                    "row_count",
                    "metrics",
                    "plan_fingerprint",
                    "plan_count",
                    "capture_tier",
                    "partial",
                    "comparison",
                    "accuracy_notices",
                    "infrastructure_code",
                )
            }
            for case in run.get("cases") or []
        ],
        "coverage": run.get("coverage") or [],
        "values_included": False,
        "raw_rows_included": False,
        "credentials_included": False,
    }


def export_json(run: dict[str, Any]) -> bytes:
    return json.dumps(_public(run), indent=2, ensure_ascii=False).encode("utf-8")


def export_junit(run: dict[str, Any]) -> bytes:
    report = _public(run)
    cases = report["cases"]
    failures = sum(1 for item in cases if item["status"] == "failed")
    errors = sum(1 for item in cases if item["status"] in {"partial", "cancelled"})
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<testsuite name="SP Regression {html.escape(str(run["suite_id"]))}" '
            f'tests="{len(cases)}" failures="{failures}" errors="{errors}">'
        ),
    ]
    for item in cases:
        name = html.escape(f"case-{int(item['case_ordinal']) + 1}")
        lines.append(f'  <testcase name="{name}">')
        if item["status"] == "failed":
            lines.append(
                '    <failure message="Configured regression assertion failed"/>'
            )
        elif item["status"] in {"partial", "cancelled"}:
            lines.append(
                '    <error message="Regression evidence was partial or cancelled"/>'
            )
        lines.append("  </testcase>")
    lines.append("</testsuite>")
    return "\n".join(lines).encode("utf-8")


def export_html(run: dict[str, Any]) -> bytes:
    report = _public(run)
    rows = "".join(
        "<tr>"
        f"<td>{int(item['case_ordinal']) + 1}</td>"
        f"<td>{html.escape(str(item['status']))}</td>"
        f"<td>{html.escape(str(item['rollback_outcome']))}</td>"
        f"<td>{int(item['assertion_failures'])}</td>"
        "</tr>"
        for item in report["cases"]
    )
    document = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>SP Regression report</title></head>
<body><h1>SP Regression report</h1>
<p>Status: {html.escape(str(report['run']['status']))}</p>
<p>Coverage is observed evidence, not proof of path completeness. No parameter,
expected, or returned values are included.</p>
<table><thead><tr><th>Case</th><th>Status</th><th>Rollback</th><th>Failures</th></tr></thead>
<tbody>{rows}</tbody></table></body></html>"""
    return document.encode("utf-8")


def export_csv(run: dict[str, Any]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        ["case_ordinal", "status", "rollback_outcome", "assertion_failures"]
    )
    for item in _public(run)["cases"]:
        writer.writerow(
            [
                int(item["case_ordinal"]) + 1,
                item["status"],
                item["rollback_outcome"],
                item["assertion_failures"],
            ]
        )
    return output.getvalue().encode("utf-8-sig")
