# Production readiness plan

Status: Proposed  
Feature flag: applies to every roadmap flag  
Owner: Security, reliability, QA, and operations  
Plan version: 1.0

## 1. Objective

Provide a non-negotiable release framework for every roadmap feature. A feature
is production ready only when it is safe under incorrect input, stale state,
permission changes, large databases, slow networks, SQL Server errors, process
restarts, partial upgrades, cancellation, and operator rollback.

## 2. Production principles

- Backend enforcement is authoritative; disabled UI is never a security control.
- Least-privilege database permissions are required.
- Work is bounded by time, rows, cells, bytes, objects, edges, files, jobs, and
  concurrency.
- Every long operation is cancellable or documents its commit point.
- Partial evidence is useful only when explicitly labelled.
- Stale data never silently updates a current workspace.
- Classified data never enters ordinary logs or telemetry.
- Additive migrations and feature flags are the default rollback method.
- A release is a tested frontend/backend/parser/desktop set, not independent
  unverified binaries.

## 3. Threat model

### 3.1 Assets

- SQL Server credentials and active database sessions;
- query SQL, drafts, snippets, comments, definitions, plan XML;
- parameter and result values;
- principal-scoped metadata snapshots;
- team membership and shared artifacts;
- exports and scheduled outputs;
- encryption key, desktop bearer token, AI provider keys;
- audit, backups, and support bundles.

### 3.2 Adversaries and failure actors

- an authenticated lower-privilege principal attempting IDOR;
- a recipient of a revoked or leaked share link;
- malicious SQL/value/comment content attempting injection or prompt injection;
- a compromised/custom AI endpoint;
- a local process reading app storage or temp files;
- an operator misconfiguration;
- a browser race after session/database change;
- oversized/adversarial parser input;
- spreadsheet formula payloads in exports;
- path traversal or unsafe scheduled destinations;
- dependency or migration failure.

### 3.3 Required controls

- resolve actor/scope from session on every request;
- parameterize values and quote allowlisted identifiers;
- ScriptDOM parse and read-only policy before query dispatch;
- permission-scoped metadata and cache keys;
- authenticated encryption for persisted classified payloads;
- allowlisted export roots and safe filenames;
- spreadsheet formula neutralization with explicit user override only if
  approved;
- no credential-bearing redirects or unapproved network destinations;
- CSRF-equivalent protection through existing origin controls and desktop token;
- rate limits and concurrency reservations;
- stable audit without sensitive payloads;
- dependency pinning, SBOM, vulnerability scanning, and signed desktop builds.

## 4. Safety invariants

1. Roadmap query execution remains exactly one read-only `SELECT`.
2. Scheduled work never executes DML, DDL, `EXEC`, linked servers, or external
   rowsets.
3. Performance actual-plan collection is opt-in, environment/permission gated,
   time bounded, and revalidates SQL immediately before execution.
4. Accuracy probes use provider-owned query templates and resolved identifiers.
5. Team access cannot grant database visibility the recipient lacks.
6. Query Store plan forcing and index creation are display-only recommendations.
7. Restored/recovered drafts do not run automatically.
8. Imports never bind automatically to a different server/database.
9. Result values are memory-only unless an explicit export writes them to a
   user-approved destination.
10. AI never upgrades evidence or bypasses Apply/Validate/Run.

## 5. Capability and permission matrix

Each feature exposes a capability response containing:

- deployment availability;
- principal preference;
- environment classification;
- SQL Server version/edition/compatibility level;
- required database/server permissions;
- parser availability/version;
- current limits;
- reasons for unavailable/partial operations.

Capabilities are checked again at execution time. A cached green capability
does not authorize a later operation after reconnect or permission change.

Minimum roles are feature-specific. Privileged capabilities such as Query Store
visibility, actual plan capture, profiling, scheduled file writes, and team
administration are never assumed.

## 6. Reliability state machines

### 6.1 Jobs

```text
queued -> running -> succeeded | partial | failed
   |          |
   +-> cancelled
              |
              +-> cancelling -> cancelled | failed
```

Restart rules:

- queued jobs may be reloaded if their binding and feature flag remain valid;
- running database jobs are marked interrupted unless resumability is proven;
- export jobs remove incomplete temporary files;
- scheduled run reservation prevents duplicate dispatch;
- clients receive a terminal stable error and may intentionally retry.

### 6.2 Workspace saves

```text
dirty client state
  -> local encrypted checkpoint
  -> server revision reservation
  -> encrypted payload write
  -> revision commit
  -> acknowledged clean state
```

An unacknowledged save never replaces a newer revision. Recovery presents the
newer source and alternatives instead of silently merging SQL.

### 6.3 Database switch

1. Freeze new bound operations.
2. Identify active critical operations.
3. Ask for confirmation when drafts or jobs would be invalidated.
4. Cancel/release safe work.
5. Switch backend connection atomically.
6. Increment context generation.
7. Clear results/evidence and rebind or close tabs.
8. Load fresh capabilities/catalog.

Responses with an old generation are ignored.

## 7. Failure-mode requirements

Every feature tests:

- parser unavailable/timeout/wrong version;
- SQL Server connection loss and failover;
- permission denied and permission removed mid-session;
- database dropped/offline/renamed;
- schema changes between analysis and execution;
- SQL object drop/recreate identity change;
- SQLite busy, full disk, corrupt payload, and key mismatch;
- background worker crash and app restart;
- browser refresh, tab close, desktop termination, and Safe Mode;
- result/plan/export limit exceeded;
- cancellation before start, during fetch, and near completion;
- stale revision and simultaneous edit;
- invalid/expired job, cursor, approval, share link, or session;
- feature disabled while open;
- clock skew for schedules/expiry;
- Unicode and locale/timezone differences.

## 8. Performance budgets

Initial budgets; feature plans may set stricter values:

| Interaction | Target |
|---|---:|
| Local tab switch | p95 below 100 ms |
| Editor keystroke/render | p95 below 16 ms main-thread work |
| Local completion filtering | p95 below 50 ms |
| Cached schema completion request | p95 below 150 ms |
| Workspace checkpoint acknowledgement | p95 below 250 ms |
| Result sort/filter on 10k loaded rows | p95 below 250 ms |
| Result viewport interaction | 60 fps target, no task over 100 ms |
| Cached navigation search | p95 below 200 ms |
| Job status read | p95 below 250 ms |
| Cancel acknowledgement | p95 below 1 s, database stop best effort |

Long database operations have explicit timeouts and progress. UI responsiveness
is measured independently from database duration.

Memory ceilings:

- loaded result data remains under configured cell/byte limits;
- plan XML and parsed plans have independent byte/operator caps;
- workspace tabs lazy-load inactive heavy state;
- graph/chart/pivot views virtualize or aggregate;
- pressure events release expired results/evidence before active drafts.

## 9. Scalability and concurrency

- Installation worker pools are bounded and separated for interactive queries,
  analysis, exports, automation, and maintenance where contention requires it.
- One expensive analysis per principal by default.
- Per-session pyodbc operations retain serialization unless a feature opens an
  explicitly owned secondary read connection.
- Exports may use a new read-only connection only after revalidation and with a
  documented consistency implication.
- SQLite writes are short transactions; large payload construction happens
  outside the transaction.
- Pagination and streaming avoid full materialization.
- Load tests cover concurrent principals, slow clients, cancellation storms,
  and database switching.

## 10. Observability

### 10.1 Required metrics

- requests/jobs by feature, status, stable error code, and capability tier;
- p50/p95/p99 latency and queue age;
- active workers and reservations;
- result rows/cells/bytes buckets;
- plan bytes/operators buckets;
- export rows/bytes/duration and cleanup failures;
- workspace save/recovery/conflict/corruption counts;
- evidence status and partial/unresolved counts;
- permission/stale-binding/rate-limit denials;
- SQLite busy duration and migration/maintenance status;
- frontend render/input latency and memory-pressure events.

Labels are low cardinality and exclude principal, SQL, names, IDs, paths, or
values.

### 10.2 Logs

Structured logs include:

- timestamp, component, route/operation, status;
- correlation ID and job ID only where safe;
- stable error code, retryability, elapsed bucket;
- feature version/capability tier.

Logs exclude classified content. Debug logging cannot override this rule in
production.

### 10.3 Alerts

- elevated 5xx/timeout/cancellation failure;
- job queue age or worker saturation;
- workspace save failure/corruption;
- migration mismatch/failure;
- export cleanup failure or disk pressure;
- repeated permission/scope denial anomaly;
- parser/backend/database health failure;
- memory pressure/Safe Mode entry;
- scheduled-run duplicate or missed-run threshold.

Each alert names an owner, severity, initial checks, disable flag, and rollback
procedure.

## 11. Data retention and deletion

- Retention runs incrementally with a maximum batch/time budget.
- User deletion removes encrypted content and dependent artifacts according to
  ownership rules.
- Team deletion requires owner/admin authorization and audit.
- Active exports/jobs are cancelled before owned artifacts are deleted.
- Backup retention is documented separately; UI accurately states that a
  recently deleted encrypted record may remain in protected backups until
  backup expiry.
- Support bundles contain configuration and sanitized diagnostics only.

## 12. Accessibility

Required:

- full keyboard operation and visible focus;
- semantic tabs, dialogs, grids, tables, trees, menus, and status regions;
- focus restoration after dialogs and asynchronous operations;
- no color-only status; evidence includes text/icon;
- WCAG AA contrast in light and dark modes;
- screen-reader announcement of run, cancellation, error, stale, and completion;
- virtualized grids expose row/column counts and current position;
- zoom to 200%, responsive layout, reduced motion, and high contrast;
- shortcuts are discoverable and remappable where they conflict with platform
  assistive technology.

Automated checks supplement, not replace, manual NVDA/VoiceOver acceptance on
the supported platform matrix.

## 13. Security validation

- Static dependency and secret scans.
- Python and npm audit with reviewed suppressions.
- SBOM comparison and license review.
- API authorization fuzzing.
- SQL injection corpus for values and identifiers.
- Parser differential/adversarial corpus.
- Export CSV/XLSX formula injection tests.
- File path, symlink, reserved-name, and traversal tests.
- Share-token entropy, expiry, revoke, replay, and enumeration tests.
- Stored XSS/Markdown/comment tests.
- Sensitive-data snapshot tests for logs, telemetry, SQLite plain columns,
  temp files, exports, backups, and diagnostics.
- AI prompt-injection boundary tests when AI explanations are offered.

## 14. Test environments

SQL Server matrix:

- supported SQL Server releases declared by the product;
- Azure SQL Database;
- representative compatibility levels;
- Query Store off/on/read-only/error states;
- limited metadata principal;
- read-only data principal;
- profiling-capable principal;
- deliberately restricted team recipient;
- production-classified connection.

Data fixtures include:

- composite/self/circular/many-to-many keys;
- missing/untrusted/disabled foreign keys;
- duplicate and orphan data;
- skew, stale statistics, spills, implicit conversions, parameter sensitivity;
- temporal, partitioned, encrypted, sparse, computed, JSON/XML, spatial, and
  very wide tables where supported;
- dynamic SQL and inaccessible/encrypted modules;
- Unicode identifiers and duplicate output names;
- large LOB/binary cells;
- concurrent DDL and long-running/cancellable queries.

## 15. CI release pipeline

Required stages:

1. formatting/lint/type checks;
2. frontend/backend/parser unit tests;
3. API contract generation/drift check;
4. migration tests from supported database fixtures;
5. deterministic SQL Server integration tests;
6. frontend component and Playwright tests;
7. accessibility checks;
8. security/dependency/secret/SBOM scans;
9. production builds for web, Docker, and desktop;
10. packaged desktop smoke and prerequisite tests;
11. performance corpus on scheduled/release pipelines;
12. signed artifact verification;
13. backup/restore and rollback rehearsal for release candidates.

Paid AI calls are not required for CI; roadmap evidence logic is deterministic
and mocked-provider compatible.

## 16. Canary policy

Canary entry:

- all CI gates pass;
- no open severity-1/2 defects;
- runbook and dashboards live;
- exact feature/version/build recorded;
- named cohort and observation duration approved.

Canary abort examples:

- any cross-principal or cross-database disclosure;
- any unapproved query/data mutation;
- classified data in logs/telemetry/temp/support bundle;
- workspace data loss/corruption;
- repeated application crash or parser/backend instability;
- p95 latency or memory exceeds budget materially;
- accuracy status is mislabelled;
- automation duplicates or misses runs beyond approved threshold.

## 17. Rollback drills

Before general availability:

- disable each feature while idle, open, and running;
- cancel queued/running jobs;
- open the prior frontend against the additive schema;
- restore prior app version without dropping new tables;
- restore a pre-migration SQLite backup;
- verify unrelated sessions, connections, saved queries, profiler history, AI
  history, and Schema Explorer snapshots remain intact;
- verify the desktop enters Safe Mode if required components cannot start.

Destructive down-migrations are not an operational rollback.

## 18. Documentation package

Every feature ships:

- user guide and evidence-label explanation;
- permissions/capability table;
- configuration reference;
- security/privacy boundary;
- performance limits;
- error and remediation guide;
- deployment, canary, monitoring, rollback, backup, and recovery runbook;
- known limitations;
- API examples and model schema;
- release notes and upgrade compatibility.

## 19. Final production checklist

- [ ] Threat model approved and high-risk findings closed.
- [x] Data classification verified by storage/log/export tests.
- [x] Backend permission, flag, scope, and revision controls pass.
- [x] Parser and SQL safety invariants pass adversarial tests.
- [ ] Migrations, backup, restore, restart, and rollback pass.
- [ ] Performance/soak/memory/cancellation budgets pass.
- [ ] Accessibility acceptance passes.
- [ ] Dashboards, alerts, ownership, and support diagnostics exist.
- [ ] Canary completes without abort condition.
- [ ] Evidence labels and limitations pass product/user review.
- [ ] No severity-1/2 defects remain.
- [ ] Exact tested artifact versions are signed and recorded.
