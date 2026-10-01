"""Bounded profiler exports that never include credentials or result-row values."""
from __future__ import annotations

import csv
import io
import json
from typing import Any

from openpyxl import Workbook


def json_export(
    run: dict[str, Any],
    operations: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    plans: list[dict[str, Any]],
) -> bytes:
    document = {
        "schema": "visual-sql-builder.sp-profiler.v1",
        "run": run,
        "operations": operations,
        "findings": findings,
        "plans": plans,
        "notice": "Parameter values are masked and result-row values are never captured.",
    }
    return json.dumps(
        document, ensure_ascii=False, indent=2, default=str
    ).encode("utf-8")


def csv_export(operations: list[dict[str, Any]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "sequence",
            "statement_id",
            "kind",
            "label",
            "status",
            "execution_count",
            "start_offset_ms",
            "duration_ms",
            "exclusive_ms",
            "percent_total",
            "cpu_ms",
            "logical_reads",
            "physical_reads",
            "writes",
            "warning",
        ]
    )
    for operation in operations:
        metrics = operation.get("metrics", {})
        writer.writerow(
            [
                operation.get("sequence"),
                operation.get("statement_id"),
                operation.get("kind"),
                operation.get("label"),
                operation.get("status"),
                operation.get("execution_count"),
                operation.get("start_offset_ms"),
                operation.get("duration_ms"),
                operation.get("exclusive_ms"),
                operation.get("percent_total"),
                _metric(metrics, "cpu_time"),
                _metric(metrics, "logical_reads"),
                _metric(metrics, "physical_reads"),
                _metric(metrics, "writes"),
                operation.get("warning"),
            ]
        )
    return buffer.getvalue().encode("utf-8-sig")


def xlsx_export(
    run: dict[str, Any],
    operations: list[dict[str, Any]],
    findings: list[dict[str, Any]],
) -> bytes:
    workbook = Workbook(write_only=True)
    summary = workbook.create_sheet("Summary")
    summary.append(["Stored Procedure Profiler"])
    for key in (
        "id",
        "object_name",
        "server",
        "database",
        "environment",
        "status",
        "execution_mode",
        "capture_tier",
        "created_at",
        "completed_at",
        "partial",
    ):
        summary.append([key, _safe_cell(run.get(key))])
    for key in (
        "total_elapsed",
        "cpu_time",
        "wait_time",
        "logical_reads",
        "physical_reads",
        "writes",
        "memory",
        "rows_returned",
        "rows_affected",
    ):
        metric = run.get(key, {})
        summary.append(
            [
                key,
                _safe_cell(metric.get("value")),
                _safe_cell(metric.get("unit")),
                _safe_cell(metric.get("provenance")),
            ]
        )

    operation_sheet = workbook.create_sheet("Operations")
    operation_sheet.append(
        [
            "sequence",
            "statement_id",
            "kind",
            "label",
            "status",
            "execution_count",
            "start_offset_ms",
            "duration_ms",
            "exclusive_ms",
            "percent_total",
            "warning",
        ]
    )
    for operation in operations:
        operation_sheet.append(
            [
                _safe_cell(operation.get(key))
                for key in (
                    "sequence",
                    "statement_id",
                    "kind",
                    "label",
                    "status",
                    "execution_count",
                    "start_offset_ms",
                    "duration_ms",
                    "exclusive_ms",
                    "percent_total",
                    "warning",
                )
            ]
        )

    finding_sheet = workbook.create_sheet("Findings")
    finding_sheet.append(
        [
            "severity",
            "code",
            "title",
            "explanation",
            "recommendation",
            "risk",
            "statement_id",
        ]
    )
    for finding in findings:
        finding_sheet.append(
            [
                _safe_cell(finding.get(key))
                for key in (
                    "severity",
                    "code",
                    "title",
                    "explanation",
                    "recommendation",
                    "risk",
                    "statement_id",
                )
            ]
        )
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def pdf_export(
    run: dict[str, Any],
    operations: list[dict[str, Any]],
    findings: list[dict[str, Any]],
) -> bytes:
    lines = [
        "Stored Procedure Profiler",
        f"Procedure: {run.get('object_name', '')}",
        f"Server / database: {run.get('server', '')} / {run.get('database', '')}",
        f"Environment: {run.get('environment', '')}",
        f"Status: {run.get('status', '')} ({run.get('capture_tier', '')} capture)",
        f"Elapsed: {_display_metric(run.get('total_elapsed', {}))}",
        f"CPU: {_display_metric(run.get('cpu_time', {}))}",
        f"Wait: {_display_metric(run.get('wait_time', {}))}",
        f"Rows returned: {_display_metric(run.get('rows_returned', {}))}",
        "",
        "Most expensive operations",
    ]
    for operation in sorted(
        operations,
        key=lambda value: float(value.get("exclusive_ms") or 0),
        reverse=True,
    )[:12]:
        lines.append(
            f"{operation.get('exclusive_ms', 0):.2f} ms  "
            f"{operation.get('label', 'Statement')}"
        )
    lines.append("")
    lines.append("Ranked findings")
    for finding in findings[:12]:
        lines.append(
            f"[{finding.get('severity', 'info')}] "
            f"{finding.get('title', finding.get('code', 'Finding'))}"
        )
    lines.append("")
    lines.append("Parameter values are masked. Result-row values are never captured.")
    return _minimal_pdf(lines)


def _metric(metrics: dict[str, Any], key: str) -> Any:
    value = metrics.get(key)
    return value.get("value") if isinstance(value, dict) else None


def _display_metric(metric: dict[str, Any]) -> str:
    if metric.get("provenance") == "unavailable":
        return "unavailable"
    return (
        f"{metric.get('value', 0)} {metric.get('unit', '')} "
        f"({metric.get('provenance', '')})"
    ).strip()


def _safe_cell(value: Any) -> Any:
    if isinstance(value, str) and value[:1] in {"=", "+", "-", "@"}:
        return "'" + value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return value


def _minimal_pdf(lines: list[str]) -> bytes:
    commands = ["BT", "/F1 10 Tf", "42 800 Td", "13 TL"]
    for index, line in enumerate(lines[:54]):
        safe = (
            str(line)
            .encode("ascii", errors="replace")
            .decode("ascii")
            .replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        commands.append(f"({safe}) Tj")
        if index < len(lines) - 1:
            commands.append("T*")
    commands.append("ET")
    stream = "\n".join(commands).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
        + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    document = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, item in enumerate(objects, 1):
        offsets.append(len(document))
        document.extend(f"{index} 0 obj\n".encode("ascii"))
        document.extend(item)
        document.extend(b"\nendobj\n")
    xref = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    document.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        document.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    document.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(document)
