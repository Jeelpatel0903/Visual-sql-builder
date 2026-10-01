"""Reject legacy company feed/product references in source and shipped runtime."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
PATTERN = re.compile(rb"brain[-_ ]?(?:" + b"payroll|nuget)", re.IGNORECASE)
EXCLUDED = {
    ".git", "node_modules", ".venv", ".pytest_cache", "__pycache__", ".next",
    ".cache", ".runtime", "coverage", "artifacts", "test-results",
    "playwright-report", "TestResults", "bin", "dist", "out",
}
TEXT_SUFFIXES = {
    ".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".json", ".xml", ".config",
    ".cs", ".csproj", ".yml", ".yaml", ".md", ".txt", ".ps1", ".html", ".css",
    ".sql", ".bat", ".toml", ".ini", ".props", ".targets", ".nsh",
}


def has_reference(path: Path) -> bool:
    with path.open("rb") as stream:
        tail = b""
        while chunk := stream.read(1024 * 1024):
            data = tail + chunk
            if PATTERN.search(data) or PATTERN.search(data.replace(b"\x00", b"")):
                return True
            tail = data[-128:]
    return False


def scan(directory: Path, runtime: bool = False) -> list[Path]:
    findings = []
    for child in directory.iterdir():
        if child.is_symlink():
            continue
        if child.is_dir():
            if not runtime and (child.name in EXCLUDED or child.name.startswith("release")):
                continue
            findings.extend(scan(child, runtime))
        elif runtime or child.suffix.lower() in TEXT_SUFFIXES:
            if has_reference(child):
                findings.append(child)
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path)
    args = parser.parse_args()
    findings = scan(ROOT)
    if args.runtime:
        findings.extend(scan(args.runtime.resolve(), runtime=True))
    for path in findings:
        print(f"Forbidden product reference: {path}")
    if findings:
        return 1
    print("Product reference scan passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
