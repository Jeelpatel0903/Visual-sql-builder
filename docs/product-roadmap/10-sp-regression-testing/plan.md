# Stored Procedure Regression Testing plan

Status: Proposed  
Deployment flag: `SP_REGRESSION_TESTING_ENABLED=false`  
Principal preference: `sp_regression_testing`  
Owner: SP Profiler and test engineering  
Plan version: 1.0

## 1. Outcome

Build repeatable, rollback-first stored-procedure test suites on top of SP
Viewer/Profiler evidence:

- encrypted parameter test cases;
- deterministic preflight and capability checks;
- sequential rollback-first execution;
- result-set shape and row-count assertions;
- optional in-memory value assertions without retained raw values;
- observed statement/branch coverage;
- execution-plan and resource regression;
- baseline comparison, reports, and CI-friendly status.

## 2. Current baseline and gap

SP Profiler already provides:

- deployed/draft source selection;
- typed parameters and preflight;
- rollback-first isolated execution;
- capability tiers, plans, waits/events, timeline/source mapping;
- deterministic findings, encrypted history, comparisons, exports;
- environment/role/confirmation and commit controls.

Missing:

- named multi-case suites;
- expected assertions;
- suite-level coverage;
- baseline policy and regression thresholds;
- repeatable headless/non-production validation workflow.

## 3. Isolation truth

SQL transaction rollback does not undo every possible side effect. Examples may
include:

- external systems, linked servers, CLR/network calls;
- email, Service Broker, queues;
- sequences/identity allocation and cache effects;
- session/server state;
- nondeterministic time/random/external reads;
- autonomous or separately committed work.

Therefore:

- `rollback_first` is not called side-effect-free;
- preflight must detect/block known unsafe capabilities;
- suites run only in approved isolated non-production environments by default;
- production suite execution is out of scope for general availability.

## 4. Goals

- Re-run important parameter scenarios consistently.
- Catch result contract, plan, performance, and control-flow changes.
- Preserve masked/encrypted handling of parameters and results.
- Reuse the exact profiler capture and evidence pipeline.
- Produce stable pass/fail/partial/unresolved outcomes.
- Support developer/CI use without paid AI or production credentials.

## 5. Non-goals

- Proving absence of all side effects.
- Production load testing.
- Committed suite execution.
- Persisting raw result rows.
- Comparing sensitive values in telemetry/reports.
- Full T-SQL debugger with arbitrary breakpoints/variable mutation.
- Automatic procedure deployment.
- Treating uncovered static branches as defects without user policy.

## 6. Suite lifecycle

```text
draft -> validated -> enabled
  -> running -> passed | failed | partial | cancelled
  -> needs_review (source/schema/capability change)
  -> archived
```

Every run freezes:

- suite/case revision;
- object/draft definition hash;
- server/database/environment/principal;
- catalog stamp;
- parameter definition/profile revisions;
- profiler settings/capability tier;
- assertion and threshold policy;
- analyzer versions.

## 7. Functional requirements

### Suite and cases

- `SPR-FR-001`: Create, rename, duplicate, archive, and delete personal/team
  suites with revision control.
- `SPR-FR-002`: Bind suite to exact deployed object stable identity or explicit
  encrypted draft definition.
- `SPR-FR-003`: Add ordered cases with encrypted parameter values, case tags,
  timeout/capture tier, setup assumptions, and assertions.
- `SPR-FR-004`: Parameter definitions come from current SP metadata/parser;
  values use existing profiler typed binding.
- `SPR-FR-005`: Source/parameter/schema/capability change marks suite
  needs-review and runs compatibility preflight.
- `SPR-FR-006`: Secret parameter values remain masked and are never copied to
  team artifacts without explicit secure owner action/policy.

### Preflight

- `SPR-FR-010`: Perform all existing SP Profiler preflight checks per case and a
  suite aggregate preflight.
- `SPR-FR-011`: Block unclassified environment and committed mode.
- `SPR-FR-012`: Detect known transaction breakers/external side effects/dynamic
  uncertainty and assign block/warning per policy.
- `SPR-FR-013`: Display estimated total duration, cases, capability degradation,
  capture overhead, required permissions, and concurrency.
- `SPR-FR-014`: User signs exact suite revision/definition hash before manual
  run; CI uses an operator-approved non-production policy identity.

### Execution

- `SPR-FR-020`: Execute cases sequentially by default to reduce contention and
  preserve deterministic server load.
- `SPR-FR-021`: Every case uses a fresh owned connection/session and begins
  rollback-first transaction through the existing provider.
- `SPR-FR-022`: Verify rollback outcome and cleanup capture resources after each
  case before continuing.
- `SPR-FR-023`: Fail-fast or continue policy is explicit.
- `SPR-FR-024`: Cancellation prevents new cases and best-effort cancels active
  case; completed evidence remains partial.
- `SPR-FR-025`: Parallel cases are out of V1 unless isolation/load semantics are
  separately approved.
- `SPR-FR-026`: Setup/teardown arbitrary SQL is not allowed in V1. Test data is
  prepared outside the suite through approved fixtures.

### Result contract assertions

- `SPR-FR-030`: Assert result-set count and per-result column ordinal/name/type/
  nullability/source evidence.
- `SPR-FR-031`: Assert row count exact/range/maximum where complete drain remains
  within configured limits; otherwise unresolved/partial.
- `SPR-FR-032`: Assert no unexpected extra result set/message/error.
- `SPR-FR-033`: Duplicate output names use ordinal identity.
- `SPR-FR-034`: Shape baseline can be accepted from a completed verified run and
  remains immutable for that suite revision.

### Optional value assertions

- `SPR-FR-040`: Disabled by default and allowed only in approved non-sensitive
  test data environments.
- `SPR-FR-041`: Supported assertions operate in process while draining bounded
  rows: null/not-null, type-compatible predicate, equality/range against
  encrypted expected value, uniqueness on selected ordinals, and ordered/
  unordered keyed digest.
- `SPR-FR-042`: Raw rows are never persisted; failures identify assertion and
  row/column ordinal without actual value by default.
- `SPR-FR-043`: Digests use keyed HMAC over canonical typed values and suite
  scope, preventing portable rainbow/correlation use; key/version and ordering
  policy are explicit.
- `SPR-FR-044`: Digest equality proves canonical observed result equality for
  the covered bounded result under the same algorithm, not business correctness.
- `SPR-FR-045`: Sensitive/classified results block value assertions/digests
  unless an explicit test-environment policy permits, with no raw export.

### Coverage

- `SPR-FR-050`: Build static statement/control-flow inventory from ScriptDOM with
  stable source spans.
- `SPR-FR-051`: Map observed profiler operations/events to inventory and mark
  observed, not observed, ambiguous, dynamic, or unavailable.
- `SPR-FR-052`: Branch/statement coverage denominator excludes or separately
  reports statically unreachable/unresolvable/dynamic items.
- `SPR-FR-053`: Coverage is observed for the selected cases/capture tier, never a
  proof that a branch cannot run.
- `SPR-FR-054`: Aggregate suite coverage shows which cases cover each statement/
  branch and source navigation.
- `SPR-FR-055`: User policy may set minimum observed coverage only for compatible
  proven inventory; capability degradation yields partial, not false failure.

### Plan and performance regression

- `SPR-FR-060`: Reuse Performance/Profiler metric provenance and plan parser.
- `SPR-FR-061`: Baseline is exact suite/case/source/binding/capability revision.
- `SPR-FR-062`: Thresholds support absolute/percentage change, minimum
  materiality, and selected metrics: elapsed, server execution, CPU/I/O/memory
  where available, row count, plan fingerprint, warnings/findings.
- `SPR-FR-063`: Missing/incompatible metrics are unresolved, not zero/fail unless
  policy explicitly requires availability.
- `SPR-FR-064`: Warm-up/repetition and aggregate statistic policy may be added
  after runtime/cost review; single-run differences are labelled noisy.
- `SPR-FR-065`: Plan change is reported, not automatically a regression.
- `SPR-FR-066`: Environment/catalog/parameter/capture differences are shown in
  every comparison.

### Reports and CI

- `SPR-FR-070`: Suite report includes cases, source/binding, assertions,
  coverage, plans/metrics, findings, partial/unresolved evidence, and durations.
- `SPR-FR-071`: Export JSON/JUnit-style status, HTML/PDF/CSV summary without
  values/credentials/raw sensitive plan by default.
- `SPR-FR-072`: Machine exit: pass, assertion failure, infrastructure failure,
  partial/unresolved policy failure, cancelled.
- `SPR-FR-073`: Headless runner requires approved non-production connection
  profile, individual/service identity, encryption key access, feature policy,
  and bounded concurrency.
- `SPR-FR-074`: CI never uses production credentials by default and cannot enable
  commit.

## 8. Architecture

New modules:

- `routers/sp_regression.py`
- `services/sp_regression/manager.py`
- `services/sp_regression/preflight.py`
- `services/sp_regression/assertions.py`
- `services/sp_regression/coverage.py`
- `services/sp_regression/comparison.py`
- `services/sp_regression/exports.py`
- `database/sp_regression_store.py`
- `models/sp_regression.py`

Reuse/refactor:

- SP Profiler SQL Server provider, manager resources, SSE, plan parser, findings,
  history, exports, roles, confirmations;
- SP Viewer/Diagram static control-flow/source inventory;
- Typed Parameter codecs/profile concepts;
- Performance evidence model;
- App Center workers and desktop headless packaging only after approval.

Do not call profiler HTTP endpoints internally. Extract shared typed services
with regression tests proving profiler behavior unchanged.

## 9. Data model

Tables:

- `sp_regression_suites`
- `sp_regression_suite_revisions`
- `sp_regression_cases`
- `sp_regression_case_values`
- `sp_regression_assertions`
- `sp_regression_baselines`
- `sp_regression_runs`
- `sp_regression_case_runs`
- `sp_regression_assertion_results`
- `sp_regression_coverage`
- `sp_regression_audit`

Encrypted:

- draft source, parameter values, assertion expected values, detailed evidence,
  HMAC digests, report payload.

Plain sanitized:

- IDs, statuses, revision, timestamps, counts, stable error/finding codes,
  metric buckets.

Raw result rows are absent.

## 10. API

- suite CRUD/revision/case/assertion/baseline endpoints;
- `POST /api/sp-regression/suites/{id}/preflight`
- `POST /api/sp-regression/confirmations`
- `POST /api/sp-regression/runs` -> `202`
- run status/SSE/cancel endpoints;
- paged case/assertion/coverage/plan/finding endpoints;
- comparison endpoint;
- export endpoint;
- capabilities/policies endpoints.

Every operation verifies profiler and regression feature flags, role, binding,
environment, revision, definition hash, and capability.

## 11. Accuracy contract

- Result shape database evidence uses actual returned metadata plus static/live
  metadata status.
- Row/value assertion applies only to rows completely covered within limits.
- Coverage means observed mapped execution, not path impossibility/completeness.
- Rollback outcome is reported but not called absence of external side effects.
- Performance metrics keep provenance and noise/interval limitations.
- Plan fingerprint change is structural evidence only.
- Suite pass means configured assertions/checks passed with required evidence;
  it does not prove all procedure behavior.

## 12. Security and safety

- Non-production rollback-first only for GA.
- Commit path is prohibited even if ordinary profiler deployment allows it.
- Existing unsafe-side-effect preflight is strengthened and fail-closed.
- Parameters/expected values encrypted, masked, never logged/exported.
- Raw results memory-only and bounded.
- Plans/source encrypted and export-controlled.
- Suite roles integrate profiler/team roles without privilege escalation.
- Rate/concurrency/runtime/resource limits.
- Capture resources are uniquely named, owned, audited, and cleaned on restart.
- Headless runner accepts opaque suite ID, not arbitrary SQL/connection string.

## 13. Limits and performance

Defaults:

- 50 suites/principal, 100 cases/suite;
- 30-minute suite ceiling, five-minute case ceiling or lower profiler limit;
- 10,000 drained assertion rows/result set and existing byte/cell limits;
- 100,000 static statements/suite source ceiling;
- sequential execution, one suite/principal, bounded installation workers;
- 200 retained runs/suite or 90 days;
- plan/source limits inherit SP Profiler.

Suite preflight estimates limits and blocks a configuration exceeding hard caps.

## 14. Failure handling

- Case infrastructure failure is distinct from assertion failure.
- Cleanup/rollback verification failure halts suite by default.
- Parser/capture capability loss yields partial/unresolved policy outcome.
- Process restart marks active suite interrupted, cleans known resources, and
  never automatically reruns completed/active cases.
- Source/schema/parameter change marks needs-review.
- Feature disable cancels queued work and active work through profiler-safe
  cancellation, preserving encrypted evidence.

## 15. Observability

Sanitized:

- suite/case/run status and durations;
- assertion/coverage/finding codes and counts;
- capture tier/capability/partial reason;
- plan-change and metric-delta buckets;
- cleanup/rollback/cancel/infrastructure error;
- headless runner health.

No source, object names, parameter/expected/result values, plan XML, or exact
digests in telemetry.

## 16. Test strategy

- Procedures with multiple result sets, outputs, return codes, errors/messages.
- Parameter types/null/defaults/table types unsupported paths.
- Branches, loops, TRY/CATCH, RETURN/THROW, dynamic SQL, nested procedures,
  temp/table variables.
- Data changes rolled back and known external/transaction-breaking constructs
  blocked.
- Shape/row/value/uniqueness/digest assertions and sensitive policy.
- Coverage mapping exact/ambiguous/dynamic/capability degraded.
- Plan changes, parameter sensitivity, missing/incompatible metrics, noisy runs.
- Source/schema/catalog changes and baseline invalidation.
- Sequential cases, fail-fast/continue, cancellation, timeout, restart, cleanup.
- Restricted roles, cross-principal suite access, production denial.
- JUnit/JSON/HTML/PDF/CSV secret leakage snapshots.
- Headless non-production runner and commit impossibility.
- Existing SP Profiler/SP Viewer regression after shared extraction.

Integration uses disposable SQL Server fixtures and known external-side-effect
stubs; no paid AI or production database.

## 17. Rollout

1. Extract shared profiler services with no behavior change.
2. Suite/case model and shape assertions.
3. Manual non-production runs.
4. Coverage.
5. Plan/performance baselines.
6. Optional bounded value assertions.
7. Exports.
8. Headless/CI internal.
9. Named non-production canary.
10. GA remains non-production rollback-first; production stays unavailable.

Rollback disables suite routes/runner, cancels work, cleans capture resources,
retains encrypted history, and leaves SP Profiler unchanged.

## 18. Acceptance criteria

- [x] Suite commit/production execution is impossible in GA configuration.
- [x] Rollback limitations are explicit in preflight, UI, and docs.
- [x] Raw result rows and values are never persisted/logged/telemetried.
- [x] Shape/assertion/coverage outcomes match reviewed fixtures.
- [x] Coverage is labelled observed and reports ambiguous/dynamic denominator.
- [x] Baselines freeze exact source/case/binding/capability revisions.
- [x] Cleanup/rollback failure halts safely.
- [x] Headless runner accepts no arbitrary SQL/credentials and cannot commit.
- [x] SP Profiler/Viewer regression suites pass after shared refactor.
- [ ] Cancellation, restart, retention, security, and rollback drills pass.
