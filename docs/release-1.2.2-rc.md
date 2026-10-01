# Visual SQL Builder Desktop 1.2.2 internal RC

Date: 2026-08-05  
Promotion status: **BLOCKED for external/client production release**  
Artifact status: unsigned Windows x64 internal release candidate

## Implemented hardening

- All eleven roadmap modules remain deployment-available outside Safe Mode but
  principal-level default-off. The packaged desktop test verifies every toggle
  is unchecked and labelled `Disabled by default`.
- Global Navigation now memoizes one normalized catalogue index, does not
  materialize object results for an empty query, defers catalogue search until
  two characters, caps rendered matches at 100, and retains stale-request
  cancellation. The 5,000-object browser benchmark measures inside the renderer.
- PostCSS is pinned to `8.5.25`; frontend and desktop runtime dependency audits
  contain zero moderate-or-higher findings.
- `cryptography` is pinned to `50.0.0`. Legacy Fernet tokens, Unicode round trips,
  tampering, malformed input, wrong keys, and invalid installation keys have
  dedicated regression tests. The encryption wrapper has 100% line and branch
  coverage.
- SQLite handles opened by the backend test harness are deterministically closed;
  the complete non-live backend suite passes with `ResourceWarning` treated as
  an error.
- The roadmap browser journey applies and runs a typed parameter query, verifies
  Result Workbench grid/pivot/chart views, expands the governed panels, and runs
  a WCAG A/AA axe scan. SP Regression has an explicit default-off opt-in browser
  journey.
- Accessibility defects found by that journey were fixed: SQL editor naming,
  workspace control semantics, icon-button labels, touch target size,
  keyboard-focusable options scrolling, and light-theme contrast.
- CI now gates backend/frontend/parser/desktop coverage, zero-retry browser
  performance tests, disposable SQL Server integration, OpenAPI compatibility,
  runtime dependency audits, secret scanning, deterministic CycloneDX SBOM,
  CodeQL, packaged Electron E2E, and release hash validation.
- Signed promotion additionally requires an immutable `v1.2.2` tag, actual
  client staging SQL credentials, signing/update credentials, Win10/Win11 VM
  evidence, 8-hour memory and 24-hour runtime soak evidence, rollback/manual
  accessibility/security/defect evidence, and named canary, monitoring, and
  rollback owners. Missing evidence hard-fails before production packaging.

## Local automated evidence

| Gate | Result |
|---|---:|
| Backend non-live tests | 305 passed, 0 failed, 0 skipped; 92 subtests passed |
| Backend coverage | 59.36% lines, 38.05% branches; non-regression gate passed |
| Encryption release-critical coverage | 100% lines and branches |
| Frontend unit tests | 119 passed, 0 failed |
| Frontend coverage | 30.03% lines, 23.34% branches, 26.43% functions, 28.75% statements |
| Global Navigation component coverage | 74.07% lines, 61.29% branches, 62.19% functions, 71.60% statements |
| Browser E2E | 25 passed, 0 failed, 0 skipped, zero retries |
| ScriptDOM parser | 70 passed; 72.71% lines, 63.44% branches, 75.94% methods |
| Desktop runtime | 13 passed; 97.73% lines, 83.33% branches, 100% functions |
| Packaged Electron | 9 passed, 0 failed |
| Frontend/desktop runtime audits | 0 vulnerabilities |
| Python runtime audit | 0 known vulnerabilities |
| Secret scan / API contract / SBOM | passed / matched / validated |
| Release manifest, artifact hashes and SBOM hash | passed |

The measurable 100% production coverage gate is **not satisfied** across all
new/changed release-critical roadmap modules. Current measured coverage is
recorded above rather than represented as 100%. The non-regression thresholds
prevent silent reduction while the remaining targeted coverage is added.

## Internal RC artifacts

- `Visual-SQL-Builder-Setup-1.2.2-win-x64-UNSIGNED.exe`
  - Size: 202,660,204 bytes
  - SHA-256: `ccdd078baf0e572f138f699cc180546648073b9f481a7b42e55b302faa5e0bd0`
- `Visual-SQL-Builder-Portable-1.2.2-win-x64-UNSIGNED.exe`
  - Size: 202,441,519 bytes
  - SHA-256: `c1778e9bcb896e582e886c02f6ce73544c5d8397ad8c9b26d8ebd49cdd1939ab`
- `visual-sql-builder.cdx.json`
  - SHA-256: `b467c81f796b0ac4baf8857b5ef022ff8c62469b542ffbe220e2d4c710e3cc5a`

The exact values are independently recorded in `desktop/release/SHA256SUMS.txt`
and `desktop/release/release-manifest.json`.

## Unresolved production blockers

1. `.git` is empty/invalid, so no authoritative remote, clean reviewed commit,
   provenance, or immutable tag can be proven.
2. Docker is not installed and neither client staging SQL connection string is
   present. The 10 live SQL Server integration tests were therefore not run on
   this workstation.
3. Azure signing, publisher, and update-feed credentials are absent. Both EXEs
   report `NotSigned`; auto-update metadata is intentionally disabled.
4. No clean Windows 10 and Windows 11 VM evidence, prerequisite/UAC/offline/
   disk-full/corruption/upgrade/rollback drill evidence, or last signed
   known-good rollback artifact was supplied.
5. The eight-hour memory soak and 24-hour runtime soak are incomplete.
6. Manual NVDA, 200% zoom, high-contrast, and reduced-motion acceptance evidence
   was not supplied. Automated axe coverage passed but does not replace it.
7. CodeQL is configured as a mandatory workflow but cannot produce authoritative
   hosted results without a valid reviewed Git repository.
8. Canary, monitoring, and rollback owners and the zero-open-P0/P1/P2 defect
   approval were not supplied.

Until every blocker is closed, these files are for internal validation only and
must not be delivered as the client production release.
