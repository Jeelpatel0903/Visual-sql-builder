# Master production plan

Status: Proposed  
Owner: Product and platform leads  
Plan version: 1.0  
Last updated: 2026-07-29

## 1. Executive decision

Visual SQL Builder will evolve into an accuracy-first SQL Server workbench:

> Build queries quickly, prove what can be proved, disclose what cannot be
> proved, and optimize with database evidence before production use.

The release strategy deliberately separates:

- daily editor and result productivity;
- reusable typed execution;
- result-correctness evidence;
- performance evidence;
- reuse, automation, navigation, and collaboration;
- advanced visual SQL and stored-procedure regression.

This prevents a large cross-cutting rewrite and gives every capability an
independent feature flag and rollback boundary.

## 2. Current product baseline

The current product already provides:

- SQL Server/Azure SQL connection profiles and durable sessions;
- a single Query Builder workspace with lossless SQL source preservation;
- visual tables, projections, joins, filters, grouping, ordering, and safe
  result execution;
- encrypted saved queries with optimistic revisions;
- browser-local templates and recent execution history;
- bounded paged results and cancellation;
- dedicated guarded data mutation workflows;
- Schema Explorer snapshots, search, diagrams, relationships, profiling,
  history, impact, comparison, exports, notes, layouts, and sharing;
- SP Diagram, SP Viewer, SP Builder, and rollback-first SP Profiler;
- deterministic Insights and provider-neutral grounded AI;
- per-principal feature preferences, feature flags, audit, telemetry,
  background jobs, desktop Safe Mode, backups, and self-healing.

The roadmap must extend these systems rather than create parallel identity,
storage, task, parsing, validation, or permission frameworks.

## 3. Product outcomes

### O-01 Faster query creation

Users can move from an empty workspace to a database-validated query without
leaving the application, retyping known identifiers, or losing work.

### O-02 More accurate results

Users receive explicit evidence about query binding, output shape, join
cardinality, row multiplication, key/grain assumptions, and aggregate changes.

### O-03 Faster diagnosis

Users can connect a slow query to its plan operators, resource usage, history,
and Query Store regressions without manually moving among tools.

### O-04 Repeatable daily work

Users can save typed run profiles, recover workspaces, search history, compare
revisions, export results, and run approved read-only tasks consistently.

### O-05 Controlled team reuse

Teams can share reviewed query artifacts without exposing credentials, result
values, private drafts, or unauthorized database metadata.

### O-06 Operational safety

Every feature is bounded, observable, permission-scoped, cancellable,
recoverable, and independently disableable.

## 4. Non-goals

- Proving arbitrary business intent from SQL alone.
- Claiming exact cardinality from estimates or samples.
- Replacing SSMS administration, a full IDE, Git hosting, CI orchestration, or
  a business-intelligence platform.
- Unattended database mutation.
- Silent SQL rewriting.
- Automatic production index creation, Query Store plan forcing, or object
  deployment.
- Sending raw result rows, values, plans, or definitions to an AI provider
  without the existing explicit, scoped approval model.

## 5. Accuracy contract

Every new evidence-bearing response must carry one of:

| Status | Meaning | UI treatment |
|---|---|---|
| `database_verified` | SQL Server directly verified the claim against the current database state | Green verified label and evidence timestamp |
| `catalog_verified` | Current permission-scoped catalog metadata proves the claim | Green/blue catalog label |
| `statically_proven` | ScriptDOM and deterministic binding prove the claim, but SQL Server has no direct verification surface | Blue static label |
| `observed_exact` | A bounded runtime observation covered the complete defined population | Green observed label with scope |
| `observed_sampled` | A bounded sample supports the result but may miss cases | Amber sampled label and sample details |
| `estimated` | Optimizer/cardinality estimates only | Amber estimated label |
| `inferred` | A deterministic heuristic supports a candidate, not a fact | Amber inferred label and explanation |
| `unresolved` | Evidence is missing, inaccessible, dynamic, stale, or ambiguous | Grey/red unresolved label; risky actions blocked |

Global invariants:

1. An evidence status is assigned by backend code, never accepted from the UI or
   an AI provider.
2. Every status includes `source`, `scope`, `captured_at`, and database/catalog
   identity.
3. Evidence expires on database switch, principal change, permission change,
   schema stamp change, query source hash change, or configured TTL.
4. Exact and sampled observations are never aggregated into an unqualified
   "verified" total.
5. An optimization is not labelled better solely because estimated cost falls.
6. A query is not labelled business-correct solely because it parses, binds, or
   returns rows.

## 6. Priority model

### Release train A: Daily Workspace

1. Daily Workspace V3.
2. Result Workbench.
3. Typed Query Parameters.

Reason: these close the highest-frequency market gaps and create stable
workspace, result, and execution contracts needed by later features.

### Release train B: Evidence

4. Query Accuracy Gate.
5. Query Performance Lab.

Reason: these are the primary product differentiation and must build on typed
queries, stable source hashes, result models, and current catalog identities.

### Release train C: Reuse

6. Semantic History and Automation.
7. Global Navigation and Safe Refactoring.
8. Team Query Library.

Reason: safe automation and collaboration require stable artifact identity,
permissions, revisions, parameter profiles, and audit.

### Release train D: Advanced engineering

9. Complex Visual SQL.
10. SP Regression Testing.

Reason: these have the largest parser, validation, UI, and correctness surface
and should not block the high-frequency workflow improvements.

## 7. Dependency graph

```text
Shared models + production gates
        |
        +--> Daily Workspace V3
        |        |
        |        +--> Result Workbench
        |        +--> Typed Query Parameters
        |
        +--> Query Accuracy Gate <--- Parameters + current catalog snapshots
        |
        +--> Query Performance Lab <--- Parameters + plan parser + Query Store capability
        |
        +--> Semantic History/Automation <--- Workspace + Results + Parameters
        |        |
        |        +--> Team Query Library
        |
        +--> Global Navigation <--- current Schema Explorer snapshots
        |        |
        |        +--> Team Query Library
        |        +--> Complex Visual SQL
        |
        +--> SP Regression Testing <--- Parameters + Profiler + Performance evidence
```

## 8. Feature flag plan

Deployment flags default to `false`:

- `DAILY_WORKSPACE_V3_ENABLED`
- `RESULT_WORKBENCH_ENABLED`
- `QUERY_PARAMETERS_ENABLED`
- `QUERY_ACCURACY_GATE_ENABLED`
- `QUERY_PERFORMANCE_LAB_ENABLED`
- `QUERY_HISTORY_V2_ENABLED`
- `QUERY_AUTOMATION_ENABLED`
- `GLOBAL_NAVIGATION_ENABLED`
- `TEAM_QUERY_LIBRARY_ENABLED`
- `COMPLEX_VISUAL_SQL_ENABLED`
- `SP_REGRESSION_TESTING_ENABLED`

Principal preferences are exposed only when the deployment flag and required
backend capabilities are available. Backend routes enforce flags independently
of frontend visibility. Safe Mode allows only the SQL-only subset explicitly
listed in the production-readiness plan.

Each flag needs:

- backend ceiling;
- frontend build/runtime visibility;
- per-principal preference where appropriate;
- capability reason;
- metrics label;
- canary allowlist support;
- emergency disable test.

## 9. Canonical scope and identity

All durable artifacts are bound to:

- installation ID;
- SQL principal key;
- server identity;
- database identity;
- permission fingerprint where metadata is embedded;
- opaque workspace/team scope;
- artifact ID and revision;
- query source hash;
- schema/catalog stamp when evidence depends on metadata.

Names alone are not durable identity. Server/database/object renames, drop and
recreate, permission changes, and cross-environment imports must be detected and
shown as rebind operations.

## 10. API rules

- New routes are grouped under `/api/workspaces`, `/api/results`,
  `/api/query-parameters`, `/api/query-accuracy`, `/api/query-performance`,
  `/api/query-history`, `/api/automations`, `/api/navigation`,
  `/api/team-library`, `/api/visual-sql`, and `/api/sp-regression`.
- Every route returns typed Pydantic models.
- Errors use a stable envelope with `code`, safe `message`,
  `correlation_id`, `retryable`, and optional field diagnostics.
- Expensive operations return `202` jobs and support status, SSE where useful,
  cancellation, expiry, and idempotency.
- Mutation-like local actions use optimistic revisions and idempotency keys.
- Database operations accept the opaque database session in headers and verify
  it server-side; callers cannot submit connection strings or principal keys.
- Request bodies are bounded before parsing and outputs are bounded before
  serialization.
- Raw ODBC/parser/provider errors are logged only after sanitization and never
  returned directly.

## 11. Persistence rules

- Use the shared SQLite connection/transaction helpers.
- Add independent migration ledgers per subsystem or one approved common
  roadmap ledger; never use ad hoc schema mutation at request time.
- Migrations are additive in the first generally available version.
- SQL, query drafts, snippets with SQL, comments containing SQL, parameter
  values, plan XML, and result artifacts are encrypted as classified payloads.
- Hashes are salted or keyed where correlation could disclose user activity.
- Values and fetched result rows are not persisted unless a feature plan
  explicitly allows a bounded encrypted result artifact; the default is no
  persistence.
- Retention and maximum-count ceilings are enforced during writes and scheduled
  maintenance.
- Database foreign keys are enabled and orphan cleanup is tested.

## 12. Security and privacy principles

- Least-privilege SQL accounts remain the primary security boundary.
- The parser/AST policy is defense in depth.
- SQL identifiers are resolved against current permission-scoped metadata.
- User values are bound as ODBC parameters; they are not string-concatenated.
- Team sharing never expands recipient database permissions.
- Share links are opaque, revocable, expiring where configured, and contain no
  SQL or credentials.
- Logs and telemetry exclude SQL, values, rows, credentials, definitions,
  comments, plan XML, file paths, and user-entered names unless explicitly
  sanitized into bounded categories.
- Export and automation destinations are allowlisted and protected against path
  traversal, network credential leakage, and formula injection.
- Any AI action uses the existing provider boundary, evidence validation, and
  explicit result-sharing consent.

## 13. Reliability principles

- Database switch is atomic and invalidates dependent jobs/results/evidence.
- Workspace recovery is append-safe and cannot replace a newer revision.
- Expensive jobs have persisted state transitions but ephemeral sensitive
  payloads where possible.
- All operations are cancellable or have a documented non-cancellable commit
  point.
- Retries are limited to idempotent operations before output is emitted.
- Process restart reconciles abandoned jobs into retryable/failed states.
- UI state is keyed by artifact/session/database, preventing stale responses
  from updating a new context.
- Feature disablement stops new jobs, cancels safe-to-cancel jobs, and preserves
  durable data for rollback.

## 14. Performance test matrix

Every applicable feature is tested against:

| Dataset | Objects | Columns | Relationships | Result scale |
|---|---:|---:|---:|---:|
| Small | 100 | 1,000 | 200 | 10k rows |
| Medium | 1,000 | 20,000 | 5,000 | 1m rows |
| Large | 5,000 | 50,000 | 20,000 | 10m rows |
| Extreme safety | 20,000 | 250,000 | 100,000 | bounded synthetic stream |

The extreme tier proves limits and graceful partial behavior; it is not a
promise that every visualization renders the entire catalogue at once.

## 15. Test strategy

Required layers:

1. Pure unit tests for parsers, binders, hashes, evidence classification,
   calculations, reducers, formatters, and serializers.
2. Contract tests between Pydantic and TypeScript models.
3. SQLite migration/retention/concurrency/recovery tests.
4. Mocked SQL capability, permission, timeout, cancellation, and error tests.
5. SQL Server integration fixtures covering version and compatibility-level
   differences.
6. Parser corpus tests for valid, invalid, adversarial, dynamic, Unicode,
   quoted, nested, and very large T-SQL.
7. Frontend component and state-race tests.
8. Playwright desktop/responsive/keyboard/reconnect/database-switch workflows.
9. Performance, soak, memory, and cancellation tests.
10. Security tests for injection, IDOR, SSRF/path traversal, formula injection,
    secret leakage, stale approvals, replay, and permission downgrade.
11. Accessibility tests and manual assistive-technology acceptance.
12. Upgrade, downgrade compatibility, backup, restore, and rollback drills.

## 16. Release gates

No train advances unless:

- scope requirements and non-goals are approved;
- data classification and threat model are signed off;
- API/model review and migration review pass;
- test traceability has no uncovered release requirement;
- severity-1/2 defects are zero and accepted lower-severity defects are listed;
- performance and resource budgets pass;
- no sensitive-data leakage is found in logs, telemetry, exports, backups, or
  diagnostics;
- accessibility acceptance passes;
- canary metrics meet thresholds for the agreed observation window;
- operations confirms alerts, runbook, disable procedure, backup, and rollback;
- product confirms limitations and evidence labels are understandable.

## 17. Rollout model

For every release train:

1. Merge code with flags off.
2. Run migration on disposable copies and production-like backup restores.
3. Enable local developer fixtures.
4. Enable internal non-production principals.
5. Enable named canary principals in test/staging.
6. Enable read-only production canary if the feature permits it.
7. Expand by principal cohort.
8. Make available but preference-off.
9. Enable by default only after adoption, reliability, and support review.

Rollback order:

1. Disable frontend entry points.
2. Reject new backend work through the deployment flag.
3. Cancel or drain existing jobs according to the feature plan.
4. Keep additive tables dormant.
5. Restore the prior application version.
6. Restore SQLite only when migration/data corruption is confirmed; do not
   discard newer unrelated user data.

## 18. Success metrics

Metrics are local and privacy-safe:

- time from workspace open to first database-verified query;
- completion acceptance and invalid-identifier rate;
- recovered workspace count and unrecoverable draft rate;
- result-to-export completion time;
- parameter profile reuse;
- accuracy gates run, blocking findings, and acknowledged sampled findings;
- plan analysis completion and before/after comparison use;
- history reopen and semantic restore rate;
- automation success, timeout, cancellation, and stale-binding rate;
- navigation-to-open time;
- shared artifact access denied/success/revoked counts;
- crash-free sessions, memory pressure, p95/p99 latency, job queue age;
- feature disable and rollback drill success.

Productivity estimates must never be presented as exact time savings unless they
are calculated from a documented user baseline and labelled as estimates.

## 19. Governance and ownership

Every feature requires named owners for:

- product requirements;
- frontend;
- backend/API;
- parser/SQL semantics;
- persistence/migrations;
- security/privacy;
- performance;
- accessibility;
- operations/support;
- documentation;
- final release decision.

Unowned requirements block approval.

## 20. Master acceptance checklist

- [ ] Every feature has an approved `plan.md`.
- [ ] Shared models and production-readiness plans are approved first.
- [ ] Stable requirement IDs are imported into the delivery tracker.
- [ ] Dependency order and release trains are accepted.
- [ ] All deployment flags and principal preferences are specified.
- [ ] Schema migration names and retention policies are allocated.
- [ ] API route ownership and contract generation strategy are accepted.
- [ ] Threat models and data-flow diagrams exist.
- [ ] Reference SQL Server fixtures and performance corpora are available.
- [ ] Canary cohorts and rollback decision makers are named.
- [ ] Documentation and support handoff are included in every release.

## 21. Shared implementation work packages

These packages are completed once and consumed by feature trains:

| ID | Work package | Required before |
|---|---|---|
| `PLAT-001` | Checksummed roadmap migration runner, backup hook, retention worker | Any durable roadmap feature |
| `PLAT-002` | Canonical Pydantic contracts, OpenAPI/TypeScript drift check, stable error envelope | Any new public endpoint |
| `PLAT-003` | Deployment flag, principal preference, capability, canary cohort, emergency-disable framework | First internal enablement |
| `PLAT-004` | ScopeBinding and individual actor identity/capability | Durable artifacts; team features require strongest tier |
| `PLAT-005` | EvidenceRef/status/coverage/expiry and UI badge system | Accuracy, performance, regression |
| `PLAT-006` | Generic persisted job state, reservation, SSE, cancellation, restart reconciliation | Export, analysis, automation, regression |
| `PLAT-007` | Parser capability/version handshake and transformation equivalence harness | Formatter, parameters, accuracy probes, refactors, complex visual SQL |
| `PLAT-008` | Classified payload envelope/version/rotation metadata | Workspaces, profiles, history, team, plans |
| `PLAT-009` | Safe streaming export core, temp-file manager, formula protection | Result export, automation, reports |
| `PLAT-010` | Privacy-safe metrics, alert templates, support diagnostic registration | Canary |
| `PLAT-011` | Permission/version SQL Server capability test harness | Accuracy, performance, automation, regression |
| `PLAT-012` | Accessibility test harness for virtual grids, diagrams, palettes, and status | First feature UI acceptance |

Each package needs its own tests and owner. A feature must not copy an incomplete
package locally to bypass dependency order.

## 22. Cross-feature risk register

| Risk | Consequence | Required mitigation | Release blocker |
|---|---|---|---|
| Accuracy language overclaims proof | Users trust wrong business results | Shared evidence contract, copy review, adversarial user testing | Yes |
| Multiple features create separate query identities | History/evidence/automation mismatch | Canonical source/shape/revision models | Yes |
| Autosave loses or overwrites work | Direct user data loss | Optimistic revisions, checkpoints, crash/conflict corpus | Yes |
| Parameter value enters SQL/log/history | Injection or sensitive leak | Parser marker transform, bound values, leakage snapshots | Yes |
| Full export exhausts memory/disk | App/server outage | Streaming, hard ceilings, disk preflight, atomic cleanup | Yes |
| Accuracy probe changes semantics | False evidence | Parser-owned narrow transforms, fixture ground truth, unresolved fallback | Yes |
| SHOWPLAN/STATISTICS session state leaks | Later query behavior changes | Owned short-lived connection and forced discard on uncertain cleanup | Yes |
| Query Store candidate is misidentified | Wrong regression conclusion | Confidence model and explicit choice for ambiguity | Yes |
| Scheduler duplicates/misses work | Wrong reports or load | Durable reservations, timezone/misfire policy, restart/DST tests | Yes |
| Team IDOR/shared login | Cross-user SQL disclosure | Individual identity prerequisite and complete authorization matrix | Yes |
| Complex visual edit rewrites unrelated SQL | Semantic/source corruption | Minimal ScriptDOM patch, token/AST delta, undo, source-lock fallback | Yes |
| Rollback-first SP test has external effects | Non-production/production impact | Side-effect preflight, non-production GA, commit impossible | Yes |
| New migrations block startup | Service outage | Additive checksummed migrations, pre-backup, background backfill | Yes |
| Feature flags hide UI but not API | Unauthorized use | Backend flag/capability enforcement tests | Yes |
| High-cardinality telemetry leaks identity | Privacy and metrics instability | Allowlisted low-cardinality dimensions and snapshot tests | Yes |

Risk acceptance requires named approver, expiry/review date, affected cohorts,
and a documented user/operator limitation. Security, data-loss, unauthorized
execution, cross-principal disclosure, or false verified evidence cannot be
accepted for general availability.

## 23. Delivery and traceability rules

### Change-set size

- Land shared contracts and no-behavior refactors before feature behavior.
- Keep migrations, models, service behavior, UI, and flag enablement reviewable;
  avoid one cross-feature release commit.
- Parser changes include corpus fixtures and version bump in the same change.
- A feature flag remains off until its migration and disabled-path regression
  tests are deployed.

### Requirement traceability

Every implementation ticket and pull request references:

```text
Plan: docs/product-roadmap/<feature>/plan.md
Requirement IDs: <ID list>
Threats/risks: <risk list>
Models/migrations: <names>
Tests: <unit/integration/e2e/performance/security/accessibility>
Flag/capability behavior: <off/internal/canary>
Rollback impact: <statement>
```

The release evidence record maps each selected requirement to:

- code owner and implementation change;
- automated/manual tests and results;
- configuration/default;
- telemetry/alert;
- documentation;
- known limitation or deferred reason.

### Phase exit

A phase exits only when:

- selected requirements have no missing traceability;
- data flow and threat changes are reviewed;
- flag-off and rollback paths pass;
- performance has not regressed existing production features beyond the agreed
  budget;
- the next phase does not depend on an unresolved safety decision.

Shipping a lower phase is allowed. Quietly implementing later-phase behavior
without its gates is not.
