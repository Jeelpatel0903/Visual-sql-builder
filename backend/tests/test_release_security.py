"""Release-security manifest and deterministic SBOM tests."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "backend" / "scripts" / "generate_sbom.py"


def _load_script(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sbom_is_deterministic_complete_and_contains_no_secrets() -> None:
    generator = _load_script("generate_sbom", SCRIPT)
    first = generator.build_sbom(ROOT)
    second = generator.build_sbom(ROOT)

    assert first == second
    assert first["bomFormat"] == "CycloneDX"
    assert first["specVersion"] == "1.5"
    assert len(first["components"]) > 100
    purls = {item["purl"] for item in first["components"]}
    assert "pkg:pypi/fastapi@0.136.3" in purls
    assert "pkg:nuget/Microsoft.SqlServer.TransactSql.ScriptDom@180.37.3" in purls
    assert any(item.startswith("pkg:npm/next@") for item in purls)
    serialized = json.dumps(first).casefold()
    for prohibited in ("password=", "pwd=", "api_key", "connection_string"):
        assert prohibited not in serialized


def test_high_confidence_secret_scan_detects_credentials(
    tmp_path: Path,
) -> None:
    scanner = _load_script(
        "check_secrets",
        ROOT / "backend" / "scripts" / "check_secrets.py",
    )
    clean = tmp_path / "clean.py"
    clean.write_text("token = 'test-placeholder'\n", encoding="utf-8")
    assert scanner.findings(tmp_path) == []

    leaked = tmp_path / "leaked.env"
    leaked.write_text(
        "OPENAI_API_KEY=sk-" + ("A" * 40) + "\n",
        encoding="utf-8",
    )
    assert scanner.findings(tmp_path) == [
        "leaked.env:1: OpenAI API key"
    ]


def test_repository_contains_no_high_confidence_credentials() -> None:
    scanner = _load_script(
        "check_secrets_repository",
        ROOT / "backend" / "scripts" / "check_secrets.py",
    )
    assert scanner.findings(ROOT) == []
