"""Fail CI when Cobertura line or branch coverage regresses."""
from __future__ import annotations

import argparse
from pathlib import Path
import xml.etree.ElementTree as ET


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--minimum-line", type=float, required=True)
    parser.add_argument("--minimum-branch", type=float, required=True)
    args = parser.parse_args()
    root = ET.parse(args.report).getroot()
    line = float(root.attrib["line-rate"]) * 100
    branch = float(root.attrib["branch-rate"]) * 100
    print(f"Coverage policy: line={line:.2f}% branch={branch:.2f}%")
    failures = []
    if line < args.minimum_line:
        failures.append(f"line {line:.2f}% < {args.minimum_line:.2f}%")
    if branch < args.minimum_branch:
        failures.append(f"branch {branch:.2f}% < {args.minimum_branch:.2f}%")
    if failures:
        print("Coverage regression: " + ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
