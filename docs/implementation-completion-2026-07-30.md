# Roadmap implementation completion record

Date: 2026-07-30  
Scope: `docs/product-roadmap/00-master` through `12-production-readiness`

## Implemented product scope

- Daily Workspace V3: encrypted workspaces/revisions/checkpoints, tabs,
  autosave/recovery, conflict controls, scope rebind, parser-owned completion,
  snippets, and safe formatting.
- Result Workbench: exact coverage descriptors, virtualized grid, loaded-only
  transformations/aggregates/pivots/charts, loaded exports, and cancellable
  atomic full-rerun CSV/JSON exports.
- Typed Query Parameters: ScriptDOM occurrence discovery, typed definitions,
  marker binding, ODBC execution, strict list/null/range behavior, and
  encrypted revision-bound personal profiles.
- Query Accuracy Gate: evidence-labelled static checks plus a separately
  selected, typed-confirmed, non-production exact grain observation. The
  bounded asynchronous provider probe returns aggregate counts only, with
  timeout/cancellation/rollback and no global score or row-value retention.
- Query Performance Lab: static preflight, isolated estimated SHOWPLAN,
  encrypted history/comparison, separately confirmed bounded actual-plan
  capture, literal-free runtime counters, and ambiguity-safe Query Store
  runtime/wait aggregate matching.
- Semantic History and Automation: encrypted history/diff/reopen, frozen
  revision execution, scheduler/dedup/restart recovery, managed atomic exports,
  retention, and headless operation.
- Global Navigation: permission-scoped cross-surface palette, safe deep links,
  parser-owned parameter rename, and explicit ambiguous definition selection.
- Team Query Library: attributable identity gate, role enforcement, folders,
  immutable revisions/review, comments, invites, ownership/lifecycle,
  deterministic value-free bundles, search, sanitized audit, documented
  Maintainer powers, published-revision-only Viewer reads, recoverable team
  deletion, and bounded operator-configured retention.
- Team search: keyed non-plaintext trigram indexing, authorization-before-
  search, decrypted candidate confirmation, bounded results, and measured
  10,000-artifact coverage below the documented 300 ms p95 ceiling.
- Complex Visual SQL: V3 shadow graph, stable semantic IDs, exact span-owned
  nested edits, preview/stage/discard, parser revalidation, safe parameter
  refactor, fail-closed lexical/operator/nesting/node limits, and linear
  parent-scope resolution.
- Stored Procedure Regression: suites/cases/preflight/confirmation, isolated
  rollback runs, comparisons/assertions/coverage, retention, sanitized exports,
  restart recovery, and a fail-closed headless runner.
- Shared platform: canonical scope/artifact/evidence/job/error contracts,
  checksummed additive migrations, contract handshake/version headers, OpenAPI
  drift manifest, feature ceilings, and maintenance recovery.
- Release supply chain: current GitHub Actions CI, weekly dependency updates,
  Python/npm audits, repository secret scanning, deterministic CycloneDX SBOM,
  CodeQL, and automated axe WCAG A/AA coverage.
- Frontend consistency: all Builder dropdowns use the shared searchable,
  virtualized, keyboard/focus-aware component; the raw-control guard passes.

## Automated evidence from the final source state

| Gate | Result |
|---|---|
| Backend full pytest | 296 passed, 11 skipped, 87 subtests passed |
| Backend warning | One dependency deprecation warning in `google.genai.types` |
| Frontend Vitest | 36 files, 118 tests passed |
| Frontend TypeScript | `npx tsc --noEmit` passed |
| Frontend ESLint | Passed with zero warnings |
| Frontend production build | Next.js optimized build passed |
| Frontend Playwright | 19 passed, 4 opt-in feature/performance tests skipped; no retry required in the final run |
| Automated accessibility | axe WCAG A/AA connection-entry and Global Navigation modal scans passed |
| ScriptDOM parser | 70 Release tests passed |
| Desktop runtime | 11 tests passed |
| OpenAPI review manifest | Matches regenerated manifest |
| Python vulnerability audit | No known vulnerabilities |
| Frontend/desktop runtime npm audits | Zero vulnerabilities |
| Repository secret scan | Passed |
| CycloneDX SBOM | Deterministic manifest-derived inventory generated |

The new opt-in 5,000-object Global Navigation benchmark also passed once on
this workstation (palette-open/cached-search/cancellation budgets). That
diagnostic pass does not replace the required release-hardware measurement.

The eleven intentional backend skips are external-fixture gates:

- four SQL Server Schema Explorer provider/permission fixture cases;
- three typed-parameter describe/binding/driver fixture cases;
- three Query Accuracy exact ground-truth fixture cases;
- one opt-in large-catalogue performance benchmark.

The disposable SQL Server GitHub Actions job supplies the provider, parameter,
and accuracy fixture connection strings in CI. Docker remains unavailable on
this local workstation, so those eleven cases were not converted into a local
pass claim.

## External production acceptance still required

These items cannot be truthfully generated by a source-only workstation:

1. Run the SQL Server/Azure version, permission, timeout, cancellation, driver,
   Query Store, actual-plan, and limited-principal fixture matrix.
2. Run the opt-in large-catalogue, 100-tab, grid/pivot/chart, scheduler,
   memory, cancellation, restart, and soak budgets on release hardware.
3. Complete keyboard/screen-reader/contrast/manual accessibility acceptance.
4. Name canary cohorts, rollback decision makers, support ownership, and alert
   recipients; execute and record the canary.
5. Sign and record the exact tested artifacts after security/product approval.

Docker Compose validation was not executable on this workstation because the
Docker CLI is not installed. The backend export directory is mapped to
`/data/result-exports`, inside the existing `app-data:/data` volume.

No unchecked external approval or live-environment criterion was converted
into a passing claim.
