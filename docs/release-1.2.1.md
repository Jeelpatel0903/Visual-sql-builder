# Visual SQL Builder Desktop 1.2.1

Date: 2026-08-04  
Release type: unsigned internal Windows x64 validation build

## Default-off roadmap correction

All roadmap modules remain packaged and available outside Safe Mode, but now
start disabled for database principals without a saved preference:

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

Users can enable individual modules from Feature Settings after connecting.
Stored principal choices still take precedence. Stored Procedure Profiler keeps
its established visible/default behavior and is not part of this roadmap rollout
switch.

## Safety ceilings retained

The separate higher-risk operator ceilings for exact accuracy observation,
actual-plan capture, production automation, SP regression value assertions, and
committed profiler execution remain disabled. Safe Mode continues to disable the
roadmap deployment switches and use the protected recovery workspace.

## Verification

- Backend feature-policy and mutation tests: 14 passed.
- Frontend feature-store tests: 9 passed.
- Frontend TypeScript, ESLint, and production build: passed during packaging.
- Desktop unit tests: 13 passed.
- Packaged desktop end-to-end tests: 9 passed, including all 11 roadmap modules
  available and unchecked with `Disabled by default` policy.
- Release artifact validation and SHA-256 verification: passed.

## Artifacts

- `Visual-SQL-Builder-Setup-1.2.1-win-x64-UNSIGNED.exe`
  - Size: 202,596,736 bytes
  - SHA-256: `90bdc7a10b995acfda903fd287d52706b17595647d06f193a4933bccc967c0a8`
- `Visual-SQL-Builder-Portable-1.2.1-win-x64-UNSIGNED.exe`
  - Size: 202,378,069 bytes
  - SHA-256: `d076b532e11e3d8bac019d774cb38121f6c1fdf32b32caed03015aab9d893cf8`

Azure Trusted Signing and update-feed credentials were not available on this
workstation, so these artifacts are explicitly labelled unsigned and are not a
production-signed release.
