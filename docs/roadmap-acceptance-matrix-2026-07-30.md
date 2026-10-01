# Roadmap acceptance and release-evidence matrix

Date: 2026-07-30  
Scope: `docs/product-roadmap/00-master` through `12-production-readiness`

## Traceability convention

Every acceptance bullet has a stable derived ID:

```text
<plan number>-AC-<one-based acceptance-bullet ordinal>
```

For example, `09-AC-08` is the Complex Visual SQL large/deep-query parser
limit. The source plan checkbox remains authoritative. A checked item means
deterministic source-controlled evidence exists; an unchecked item is not
silently treated as complete by this matrix.

## Current acceptance state

| Plan | Verified in plan | Open | Current evidence or boundary |
|---|---:|---:|---|
| 00 Master | 0 | 11 | Plans, flags, migrations, route ownership, threat model, fixtures, and runbooks exist. Formal approval, delivery-tracker import, release-train acceptance, and named canary/rollback owners require organization decisions. |
| 01 Daily Workspace V3 | 7 | 3 | Encrypted/idempotent revisions, conflicts, acknowledged restart recovery, rebind, format equivalence, browser-storage minimization, saved-query flag compatibility, and current-scope checks have automated coverage. Reference 100-tab memory/UI budgets, complete accessibility journeys, and prior-version rollback remain release-environment gates. |
| 02 Result Workbench | 8 | 2 | Coverage, privacy, bounded rerun export, formula protection, cleanup, duplicate columns, and flag-off regression are automated. Loaded-grid/pivot/chart performance and manual accessibility remain external gates. |
| 03 Typed Query Parameters | 8 | 2 | AST occurrence binding, structured ODBC values, type coercion, list/null limits, encrypted profiles, stale revisions, and flag-off behavior are automated. A live supported-driver/version matrix and complete accessibility/rollback acceptance remain open. |
| 04 Query Accuracy Gate | 9 | 1 | Static and exact observation paths, provider-owned aggregate probes, seeded SQL fixture, stale/timeout/cancel/rollback behavior, privacy, and evidence language are automated. `04-AC-10` requires product/user language review. |
| 05 Query Performance Lab | 8 | 2 | Estimated/actual/Query Store safety, provenance, privacy, and parser regression are automated. Reviewed false-positive thresholds plus release-hardware large-plan/restart/rollback budgets remain external. |
| 06 Semantic History and Automation | 10 | 0 | Encrypted value-free history, semantic coverage labels, frozen artifacts, restart deduplication, atomic safe exports, retention, owner scope, production/cross-principal policy, scheduler disable, and legacy browser/saved-query compatibility have automated tests. |
| 07 Global Navigation | 8 | 1 | Permission-scoped federated search, stale-generation discard, request abort, explicit ambiguity, parser-owned parameter rename preview, safe push-state object links, Back/focus restoration, axe WCAG coverage, flag gating, and an opt-in 5,000-object budget suite are automated. The benchmark still requires execution on reference hardware. No database rename execution endpoint exists. |
| 08 Team Query Library | 9 | 1 | Identity, encryption, immutable review, revocation, deterministic bundles, draft-only import, recipient database revalidation, centralized roles/IDOR, lifecycle, and keyed 10,000-artifact search are automated. A real prior-version rollback drill remains open. |
| 09 Complex Visual SQL | 10 | 0 | Exact-source span edits, capabilities, source-lock fallback, stale checks, one-SELECT safety, V2 fallback, adversarial parser bounds, and the full source-state cross-feature matrix are automated. |
| 10 SP Regression Testing | 9 | 1 | Non-production/rollback-only policy, value-free persistence, fixture comparison, observed coverage, immutable baselines, fail-closed cleanup, restricted headless execution, restart, retention, and shared SP parser behavior have automated coverage. Full live SQL Server cancellation/security/rollback drills remain release-fixture evidence. |
| 11 Shared Domain/API | 7 | 3 | Canonical strict models, server-owned evidence, current scope, encrypted payloads, deterministic revisions/idempotency, checksummed migrations, OpenAPI drift, retention, and authorization are automated. Cross-owner approval plus exhaustive every-request scope/privacy assertions remain governance/engineering gates. |
| 12 Production Readiness | 3 | 9 | Source-controlled threat model, privacy tests, authorization tests, adversarial parser tests, migration/backup/restart tests, observability/support diagnostics, dependency audits, secret scan, CycloneDX SBOM, CodeQL, and an automated WCAG scan exist. Formal security/product review, reference performance/soak, complete manual accessibility, named alert ownership, canary execution, defect review, and artifact signing remain external release gates. |

Totals are read from the source plans: 96 checked and 36 unchecked acceptance
bullets after the implementation work recorded on this date.

## Open work that can still be automated in this repository

1. Add cursor envelopes for Team Library list surfaces beyond the now-bounded
   and target-tested search result.
2. Extend the disposable SQL Server pipeline from the new parameter-binding
   matrix to live performance, automation, and SP cancellation/rollback drills.
3. Execute the opt-in Global Navigation reference-catalog latency/cancellation
   benchmark on release hardware and attach its measurements.
4. Extend opt-in release-hardware suites for the remaining 100-tab,
   grid/pivot/chart, large-plan, scheduler, cancellation, and soak budgets.

The final backend, frontend unit/E2E/build, parser, desktop, OpenAPI, SBOM,
secret-scan, and dependency suites have been run from the exact source state
recorded by the completion document.

## Gates that cannot be completed truthfully by source code alone

- formal architecture, security, product-language, evidence-language, and
  support-owner approval;
- reference-hardware latency, memory, cancellation-storm, and soak budgets;
- full SQL Server/Azure/driver/version/permission/failover matrix;
- manual NVDA/VoiceOver, contrast, zoom, high-contrast, and reduced-motion
  acceptance;
- named canary cohorts, alert recipients, rollback decision makers, and
  observed canary duration;
- severity-1/2 defect sign-off and signed, immutable release artifacts.

Those items remain unchecked until their real evidence is attached. A local
test pass, generated document, or implementation claim must never substitute
for an external approval or executed production-like drill.
