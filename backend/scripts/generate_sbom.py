"""Generate a deterministic CycloneDX SBOM from reviewed lock manifests."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
MANIFESTS = (
    Path("backend/requirements.txt"),
    Path("frontend/package-lock.json"),
    Path("desktop/package-lock.json"),
    Path("tsql-parser/TsqlParserService.csproj"),
)


def _component(
    ecosystem: str,
    name: str,
    version: str,
    *,
    scope: str = "required",
) -> dict[str, str]:
    normalized_name = name
    if ecosystem == "pypi":
        normalized_name = re.sub(r"[-_.]+", "-", name).lower()
    encoded_name = quote(normalized_name, safe="/")
    purl = f"pkg:{ecosystem}/{encoded_name}@{quote(version, safe='')}"
    return {
        "type": "library",
        "bom-ref": purl,
        "name": normalized_name,
        "version": version,
        "scope": scope,
        "purl": purl,
    }


def _python_components(path: Path) -> list[dict[str, str]]:
    components: list[dict[str, str]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(
            r"(?P<name>[A-Za-z0-9_.-]+)(?:\[[^\]]+\])?==(?P<version>[^\s;]+)",
            line,
        )
        if match is None:
            raise ValueError(f"Unpinned Python requirement: {line}")
        components.append(
            _component(
                "pypi",
                match.group("name"),
                match.group("version"),
            )
        )
    return components


def _npm_components(path: Path) -> list[dict[str, str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    components: list[dict[str, str]] = []
    for package_path, package in payload.get("packages", {}).items():
        if not package_path or "node_modules/" not in package_path:
            continue
        version = package.get("version")
        if not isinstance(version, str) or not version:
            raise ValueError(f"Unpinned npm package: {package_path}")
        name = package.get("name")
        if not isinstance(name, str) or not name:
            name = package_path.rsplit("node_modules/", 1)[-1]
        components.append(
            _component(
                "npm",
                name,
                version,
                scope="optional" if package.get("dev") else "required",
            )
        )
    return components


def _nuget_components(path: Path) -> list[dict[str, str]]:
    root = ET.parse(path).getroot()
    components: list[dict[str, str]] = []
    for reference in root.findall(".//PackageReference"):
        name = reference.attrib.get("Include", "").strip()
        version = reference.attrib.get("Version", "").strip()
        if not name or not version:
            raise ValueError("Every NuGet PackageReference must pin Include and Version.")
        components.append(_component("nuget", name, version))
    return components


def build_sbom(root: Path = ROOT) -> dict[str, object]:
    manifest_paths = [root / relative for relative in MANIFESTS]
    digest = hashlib.sha256()
    properties: list[dict[str, str]] = []
    for relative, path in zip(MANIFESTS, manifest_paths, strict=True):
        content = path.read_bytes()
        digest.update(relative.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(content)
        properties.append(
            {
                "name": f"visual-sql-builder:manifest-sha256:{relative.as_posix()}",
                "value": hashlib.sha256(content).hexdigest(),
            }
        )

    all_components = [
        *_python_components(root / MANIFESTS[0]),
        *_npm_components(root / MANIFESTS[1]),
        *_npm_components(root / MANIFESTS[2]),
        *_nuget_components(root / MANIFESTS[3]),
    ]
    components = {
        component["bom-ref"]: component for component in all_components
    }
    serial = uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"visual-sql-builder:{digest.hexdigest()}",
    )
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{serial}",
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "bom-ref": "visual-sql-builder",
                "name": "visual-sql-builder",
            },
            "properties": properties,
        },
        "components": sorted(
            components.values(),
            key=lambda item: item["bom-ref"],
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts" / "visual-sql-builder.cdx.json",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(build_sbom(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
