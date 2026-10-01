"""Fail CI on high-confidence credential material in repository source files."""
from __future__ import annotations

import argparse
import re
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXCLUDED_PARTS = {
    ".git",
    ".next",
    ".runtime",
    ".venv",
    "__pycache__",
    "artifacts",
    "bin",
    "node_modules",
    "obj",
    "release",
    "test-results",
}
EXCLUDED_NAMES = {
    "package-lock.json",
}
TEXT_SUFFIXES = {
    ".cjs",
    ".cs",
    ".csproj",
    ".css",
    ".env",
    ".example",
    ".html",
    ".js",
    ".json",
    ".jsx",
    ".md",
    ".mjs",
    ".ps1",
    ".py",
    ".sh",
    ".sql",
    ".svg",
    ".ts",
    ".tsx",
    ".txt",
    ".yml",
    ".yaml",
}
RULES = {
    "private key": re.compile(
        rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"
    ),
    "AWS access key": re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(
        rb"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b"
    ),
    "Google API key": re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b"),
    "OpenAI API key": re.compile(
        rb"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b"
    ),
    "Slack token": re.compile(
        rb"\bxox[baprs]-[0-9A-Za-z-]{20,}\b"
    ),
    "Stripe live secret": re.compile(
        rb"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b"
    ),
}


def source_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if any(
            part in EXCLUDED_PARTS
            or part.startswith((".next-", "release-"))
            for part in relative.parts
        ):
            continue
        if path.name in EXCLUDED_NAMES:
            continue
        if path.suffix.casefold() not in TEXT_SUFFIXES:
            continue
        yield path


def findings(root: Path = ROOT) -> list[str]:
    result: list[str] = []
    for path in source_files(root):
        content = path.read_bytes()
        for rule_name, pattern in RULES.items():
            for match in pattern.finditer(content):
                line = content.count(b"\n", 0, match.start()) + 1
                result.append(
                    f"{path.relative_to(root).as_posix()}:{line}: {rule_name}"
                )
    return sorted(result)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    detected = findings(args.root.resolve())
    if detected:
        print("High-confidence credential material detected:")
        for item in detected:
            print(f"- {item}")
        raise SystemExit(1)
    print("High-confidence repository secret scan passed.")


if __name__ == "__main__":
    main()
