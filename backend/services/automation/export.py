"""Atomic exports constrained to the operator-managed automation directory."""
from __future__ import annotations

import csv
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from openpyxl import Workbook

from config import get_settings

_UNSAFE_FORMULA_PREFIXES = ("=", "+", "-", "@")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class AutomationExportError(RuntimeError):
    pass


def _managed_root() -> Path:
    configured = Path(get_settings().automation_output_dir)
    if not configured.is_absolute():
        configured = Path(get_settings().sqlite_path).resolve().parent / configured
    configured.mkdir(parents=True, exist_ok=True)
    root = configured.resolve()
    if not root.is_dir():
        raise AutomationExportError(
            "The managed automation output directory is unavailable."
        )
    return root


def _cell(value: Any, *, spreadsheet_safe: bool) -> Any:
    if value is None:
        return None
    if isinstance(value, bytes):
        return f"0x{value.hex()}"
    if isinstance(value, (str, int, float, bool)):
        if (
            spreadsheet_safe
            and isinstance(value, str)
            and value.startswith(_UNSAFE_FORMULA_PREFIXES)
        ):
            return f"'{value}"
        return value
    return str(value)


def _filename(
    template: str,
    task_name: str,
    run_id: str,
    output_format: str,
) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    values = {
        "task": _SAFE_NAME.sub("_", task_name).strip("._-") or "automation",
        "run_time": timestamp,
        "run_id": run_id,
    }
    try:
        rendered = template.format_map(values)
    except (KeyError, ValueError) as exc:
        raise AutomationExportError(
            "The filename template contains an unsupported variable."
        ) from exc
    safe = _SAFE_NAME.sub("_", rendered).strip("._-")
    if not safe or safe in {".", ".."}:
        raise AutomationExportError(
            "The filename template did not produce a safe filename."
        )
    extension = {"csv": ".csv", "json": ".json", "markdown": ".md", "xlsx": ".xlsx"}[
        output_format
    ]
    return f"{safe[:180]}{extension}"


def _write_csv(path: Path, columns: list[str], rows: Iterable[list[Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([
                _cell(value, spreadsheet_safe=True) for value in row
            ])


def _write_json(path: Path, columns: list[str], rows: Iterable[list[Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write("[\n")
        first = True
        for row in rows:
            if not first:
                handle.write(",\n")
            first = False
            record = {
                (columns[index] if index < len(columns) else f"column_{index + 1}"):
                _cell(value, spreadsheet_safe=False)
                for index, value in enumerate(row)
            }
            handle.write(json.dumps(record, ensure_ascii=False, default=str))
        handle.write("\n]\n")


def _markdown(value: Any) -> str:
    rendered = "" if value is None else str(
        _cell(value, spreadsheet_safe=True)
    )
    return rendered.replace("\\", "\\\\").replace("|", "\\|").replace(
        "\r", " "
    ).replace("\n", "<br>")


def _write_markdown(
    path: Path, columns: list[str], rows: Iterable[list[Any]]
) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write("| " + " | ".join(_markdown(item) for item in columns) + " |\n")
        handle.write("| " + " | ".join("---" for _ in columns) + " |\n")
        for row in rows:
            handle.write(
                "| "
                + " | ".join(_markdown(value) for value in row)
                + " |\n"
            )


def _write_xlsx(path: Path, columns: list[str], rows: Iterable[list[Any]]) -> None:
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Results")
    sheet.append(columns)
    for row in rows:
        sheet.append([
            _cell(value, spreadsheet_safe=True) for value in row
        ])
    workbook.save(path)


def write_export(
    *,
    task_name: str,
    run_id: str,
    filename_template: str,
    output_format: str,
    columns: list[str],
    rows: list[list[Any]],
    max_bytes: int,
) -> tuple[str, int]:
    root = _managed_root()
    filename = _filename(
        filename_template, task_name, run_id, output_format
    )
    final_path = (root / filename).resolve()
    if final_path.parent != root:
        raise AutomationExportError(
            "The output filename escaped the managed directory."
        )
    if final_path.exists():
        raise AutomationExportError(
            "An output with this filename already exists; overwrite is disabled."
        )
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{run_id}-", suffix=".tmp", dir=root
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        writers = {
            "csv": _write_csv,
            "json": _write_json,
            "markdown": _write_markdown,
            "xlsx": _write_xlsx,
        }
        writers[output_format](temporary_path, columns, rows)
        size = temporary_path.stat().st_size
        if size > max_bytes:
            raise AutomationExportError(
                "The output exceeded the configured byte limit."
            )
        os.replace(temporary_path, final_path)
        try:
            os.chmod(final_path, 0o600)
        except OSError:
            pass
        return filename, size
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def delete_managed_export(filename: str) -> bool:
    """Delete only a previously stored basename inside the managed root."""
    if not filename or Path(filename).name != filename:
        raise AutomationExportError("The retained output filename is invalid.")
    root = _managed_root()
    target = (root / filename).resolve()
    if target.parent != root:
        raise AutomationExportError(
            "The retained output escaped the managed directory."
        )
    if not target.exists():
        return False
    if target.is_symlink() or not target.is_file():
        raise AutomationExportError(
            "The retained output is not a regular managed file."
        )
    target.unlink()
    return True
