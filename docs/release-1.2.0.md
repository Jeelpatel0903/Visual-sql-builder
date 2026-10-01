# Visual SQL Builder Desktop 1.2.0

Date: 2026-07-30  
Release type: unsigned internal Windows x64 validation build

## Enabled rollout

Outside Safe Mode, this release enables and defaults on the available roadmap
modules for principals without a saved preference:

- Daily Workspace V3
- Result Workbench
- Typed Query Parameters
- Query Accuracy Gate
- Query Performance Lab
- Semantic Query History
- Read-only Query Automation
- Global Navigation
- Team Query Library
- Complex Visual SQL
- SP Regression Testing

Stored Procedure Profiler is visible again. Schema Explorer and the existing
grounded AI workflow remain available under their established deployment and
principal controls.

Team Query Library uses `unique_sql_principal` attribution in the packaged
desktop runtime. A shared SQL login must not be used for team actions.

## Safety ceilings retained

The all-features rollout does not enable the separate higher-risk operator
ceilings for exact accuracy observation, actual-plan capture, production
automation, SP regression value assertions, or committed profiler execution.
Safe Mode disables the roadmap deployment switches and returns to the protected
SQL-only recovery workspace.

## Verification

- Backend: 297 passed, 11 external-fixture skips, 87 subtests passed.
- Frontend Vitest: 36 files, 118 tests passed.
- Frontend TypeScript, ESLint, and production build: passed.
- Frontend Playwright: 21 passed, 2 opt-in performance tests skipped.
- SP Profiler browser coverage: 3 passed.
- ScriptDOM parser: 70 passed.
- Desktop unit tests: 13 passed.
- Packaged desktop launch/smoke: 8 passed.
- Release artifact validation and SHA-256 verification: passed.

## Artifacts

- `Visual-SQL-Builder-Setup-1.2.0-win-x64-UNSIGNED.exe`
  - SHA-256: `6010ea1a6b62f2a0fa4dc41491969cd82b969c44b91bbc303b6a63b47879adf4`
- `Visual-SQL-Builder-Portable-1.2.0-win-x64-UNSIGNED.exe`
  - SHA-256: `b03e34f9a222ff7212a70c1ffb5eb92ccf8180ae3c240d1f878c1a939eb04992`

Azure Trusted Signing and update-feed credentials were not available on this
workstation, so these artifacts are explicitly labelled unsigned and are not a
production-signed release.
