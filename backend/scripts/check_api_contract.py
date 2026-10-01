"""Check or refresh the reviewed backend/OpenAPI contract fingerprint."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

MANIFEST = ROOT / "docs" / "api-contract-manifest.json"
SCHEMAS = (
    "SpExecuteResponse",
    "ScopeBinding",
    "ArtifactIdentity",
    "QuerySourceIdentity",
    "EvidenceRef",
    "Diagnostic",
    "ApiErrorPayload",
    "BackgroundJob",
    "CanonicalContractBundle",
    "WorkspaceCreate",
    "WorkspaceDetail",
    "ParameterProfileCreate",
    "ParameterProfileDetail",
    "AccuracyPreflightRequest",
    "AccuracyPreflightResponse",
    "AccuracyConfirmationRequest",
    "AccuracyConfirmationResponse",
    "AccuracyRunCreate",
    "AccuracyRun",
    "AutomationDefinitionCreate",
    "AutomationDefinition",
    "TeamArtifactCreate",
    "TeamArtifact",
    "Team",
    "TeamMember",
    "TeamInvite",
    "VisualSqlParseRequest",
    "VisualSqlV3Response",
    "RegressionSuiteCreate",
    "RegressionSuiteDetail",
    "RegressionRunDetail",
)
PATHS = (
    "/api/sp/execute",
    "/api/platform/handshake",
    "/api/platform/contracts/example",
    "/api/workspaces",
    "/api/query-parameters/profiles",
    "/api/query-accuracy/preflight",
    "/api/query-accuracy/confirmations",
    "/api/query-accuracy/runs",
    "/api/query-accuracy/runs/{run_id}",
    "/api/query-accuracy/runs/{run_id}/report",
    "/api/automations",
    "/api/team-library/teams/{team_id}/artifacts",
    "/api/team-library/teams",
    "/api/team-library/teams/{team_id}/members",
    "/api/team-library/teams/{team_id}/delete",
    "/api/team-library/teams/{team_id}/restore-deleted",
    "/api/visual-sql/v3/parse",
    "/api/sp-regression/suites",
    "/api/sp-regression/runs/{run_id}",
)


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def build_manifest() -> dict[str, Any]:
    from contracts import API_CONTRACT_VERSION
    from main import app

    document = app.openapi()
    available = document["components"]["schemas"]
    missing = sorted(set(SCHEMAS) - set(available))
    if missing:
        raise RuntimeError("OpenAPI schemas missing: " + ", ".join(missing))
    missing_paths = sorted(set(PATHS) - set(document["paths"]))
    if missing_paths:
        raise RuntimeError("OpenAPI paths missing: " + ", ".join(missing_paths))
    schemas = {
        name: hashlib.sha256(_canonical(available[name])).hexdigest()
        for name in SCHEMAS
    }
    paths = {
        name: hashlib.sha256(_canonical(document["paths"][name])).hexdigest()
        for name in PATHS
    }
    payload = {
        "format": "visual-sql-builder.openapi-contract.v1",
        "api_contract_version": API_CONTRACT_VERSION,
        "openapi_version": document["openapi"],
        "schemas": schemas,
        "paths": paths,
    }
    payload["manifest_hash"] = hashlib.sha256(_canonical(payload)).hexdigest()
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    current = build_manifest()
    if args.write:
        MANIFEST.write_text(
            json.dumps(current, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"Wrote {MANIFEST}")
        return 0
    if not MANIFEST.exists():
        print("API contract manifest is missing. Run with --write.", file=sys.stderr)
        return 1
    expected = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if current != expected:
        print(
            "OpenAPI contract drift detected. Review it and run "
            "backend/scripts/check_api_contract.py --write.",
            file=sys.stderr,
        )
        return 1
    print("API contract manifest matches.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
