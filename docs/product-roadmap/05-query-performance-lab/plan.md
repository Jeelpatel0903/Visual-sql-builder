# Query Performance Lab plan

Status: In implementation  
Deployment flag: `QUERY_PERFORMANCE_LAB_ENABLED=false`  
Principal preference: `query_performance_lab`  
Owner: SQL Server performance engineering  
Plan version: 1.0

## 1. Outcome

Give users a safe, evidence-labelled workflow to understand and compare the
performance of ordinary read-only SELECT queries, complementing the existing
Stored Procedure Profiler.

Capabilities:

- estimated execution plan without query execution;
- explicitly approved actual plan capture;
- plan operator tree/diagram and source mapping;
- warnings for proven plan properties;
- parameter-profile comparisons;
- retained encrypted performance runs;
- Query Store candidate matching, history, regressions, and wait categories;
- reviewable optimization suggestions and before/after comparison.

## 2. Current baseline and gap

Current product validates output metadata before Run, measures elapsed time, and
offers simple deterministic query-health hints. SP Profiler captures procedure
plans, operations, findings, history, and comparisons. Ordinary Query Builder
SELECTs do not have an integrated plan/Query Store analysis workflow.

This feature should reuse SP Profiler plan parsing, exports, evidence models,
cursor paging, history, and comparison patterns while maintaining separate
execution policy and permissions.

## 3. Evidence tiers

### Tier 0: Static query analysis

- ScriptDOM structure;
- catalog keys/indexes/statistics metadata;
- deterministic warnings such as leading-wildcard predicate or implicit
  conversion candidate where types are proven.

### Tier 1: Estimated plan

- SQL Server SHOWPLAN XML;
- no query execution;
- optimizer estimates and compiled plan properties;
- labelled `estimated`.

### Tier 2: Actual bounded run

- executes the read-only query with explicit approval and current parameters;
- captures actual plan/runtime counters exposed by SQL Server;
- result rows remain subject to Query Builder limits and are not retained in the
  performance record;
- labelled `observed` with exact run scope.

### Tier 3: Query Store observation

- reads retained Query Store plan/runtime/wait aggregates when enabled and
  permitted;
- links only through evidence-scored candidate matching;
- historical/aggregated intervals are not presented as the current run.

No tier is silently substituted for another.

## 4. Goals

- Explain where estimated/observed work occurs.
- Connect plan operators to source spans and database objects.
- Compare query revisions and parameter profiles with normalized metrics.
- Detect plan changes/regressions using Query Store when available.
- Keep every capture bounded, cancellable, permission-aware, and reversible.
- Provide recommendations with evidence and risk, never auto-apply or deploy.

## 5. Non-goals

- Query Store plan forcing.
- Automatic index creation/drop.
- Automatic hints or query rewrites.
- Server-wide activity monitoring replacement.
- Claiming estimated cost predicts elapsed time.
- Executing DML/DDL/EXEC/batches.
- Retaining result rows.
- Guaranteed one-to-one Query Store matching from text alone.

## 6. Functional requirements

### Capabilities and preflight

- `QPL-FR-001`: Report SQL Server version/edition/compatibility, SHOWPLAN,
  actual-plan, Query Store, wait-stat, statistics/index visibility, and required
  permissions separately.
- `QPL-FR-002`: Report deployment/principal/environment policy and exact resource
  ceilings.
- `QPL-FR-003`: Preflight reparses/revalidates one read-only SELECT, binding,
  source hash, parameters, consistency mode, catalog stamp, and result shape.
- `QPL-FR-004`: Production actual-plan capture is disabled by default and
  requires operator policy plus explicit per-run confirmation.
- `QPL-FR-005`: Capability checks run again immediately before capture.

### Estimated plan

- `QPL-FR-010`: Capture SHOWPLAN XML without executing the user query.
- `QPL-FR-011`: SHOWPLAN session state is isolated and reliably reset/connection
  discarded after success, error, timeout, or cancellation.
- `QPL-FR-012`: Plan XML is size-capped before parsing/persistence.
- `QPL-FR-013`: Parse statements, operators, estimates, costs, predicates,
  object/index refs, warnings, memory grant, parallelism, and source positions
  available in the engine version.
- `QPL-FR-014`: Unknown XML namespaces/operators/attributes are preserved as
  unsupported diagnostics, not discarded into a false complete plan.
- `QPL-FR-015`: Estimated plan capture returns no result rows and is clearly
  labelled non-executing.

### Actual plan

- `QPL-FR-020`: Actual plan is a distinct Run with plan action, not a hidden
  side effect of ordinary Run.
- `QPL-FR-021`: Confirmation displays SQL hash/revision, binding/environment,
  accessed objects, parameter profile, timeout, row/result/plan caps, and
  transaction/isolation implications.
- `QPL-FR-022`: Execute through the existing read-only parser and ODBC parameter
  binding pipeline.
- `QPL-FR-023`: Capture actual plan/runtime counters, client elapsed, server
  execution/drain timing where available, and truncation/partial state.
- `QPL-FR-024`: Separate result sets from plan payload deterministically and
  reject unexpected shapes.
- `QPL-FR-025`: Cancellation best-effort interrupts ODBC and records partial
  evidence without calling it complete.
- `QPL-FR-026`: Actual plan capture never retains result values.
- `QPL-FR-027`: Running a query can affect cache, locks, tempdb, and server load;
  preflight/user guide state this explicitly.

### Plan UI

- `QPL-FR-030`: Tree/table and diagram views with virtualized operators.
- `QPL-FR-031`: Operator details include evidence tier, estimates vs actuals,
  row discrepancy, executions, cost, object/index, predicates, warnings, memory,
  spill/parallel properties where present.
- `QPL-FR-032`: Click operator navigates to exact SQL source span when SQL Server
  exposes a reliable statement/offset mapping.
- `QPL-FR-033`: Unknown/unmapped operators remain visible.
- `QPL-FR-034`: Plan XML download requires owner authorization and an explicit
  warning that plans may contain SQL, object names, and parameter information.
- `QPL-FR-035`: No red/green judgement relies only on relative estimated cost.

### Findings

- `QPL-FR-040`: Findings are deterministic rules over parsed plan/catalog/runtime
  evidence with stable code, severity, risk, explanation, recommendation, and
  evidence IDs.
- `QPL-FR-041`: Initial rules cover only well-defined evidence: scan/seek,
  missing-index suggestion presence, implicit conversion warning, spill,
  excessive memory grant warning, row-estimate discrepancy, repeated lookup,
  sort/hash warnings, parallelism, and timeout/partial capture.
- `QPL-FR-042`: Missing-index XML is an optimizer observation, cross-checked with
  existing indexes and write/usage evidence; it is never an unconditional
  create statement.
- `QPL-FR-043`: Recommendations never assert root cause from one signal.
- `QPL-FR-044`: AI explanation is optional and consumes the validated bounded
  evidence package; unsupported provider claims are removed as in current AI
  grounding.

### History and comparison

- `QPL-FR-050`: Retain encrypted runs with source identity, parameter-profile
  reference, plan identity, metrics, capabilities, findings, and partial state.
- `QPL-FR-051`: Comparison requires compatible query shape/binding and displays
  all environment/parameter/catalog differences.
- `QPL-FR-052`: Compare plan structure, operator properties, estimates/actuals,
  elapsed, rows, memory, warnings, and available I/O/CPU metrics.
- `QPL-FR-053`: Percentage delta handles zero/missing/incompatible metrics
  explicitly.
- `QPL-FR-054`: "Improved" requires a selected metric and evidence tier; the UI
  does not collapse all metrics into one score.
- `QPL-FR-055`: Before/after optimization workflow always uses a new query
  revision and preserves baseline.

### Query Store

- `QPL-FR-060`: Detect Query Store state, capture mode, read-only/error status,
  interval configuration, and wait-stat availability.
- `QPL-FR-061`: Candidate matching uses database ID, normalized query shape,
  exact/normalized text hashes when accessible, object context, and parameter
  metadata; ambiguous candidates require user selection.
- `QPL-FR-062`: Query Store query/plan/runtime/wait IDs are treated as
  database-local identities.
- `QPL-FR-063`: Show plan history, runtime intervals, execution count, duration,
  CPU, reads/writes, memory, row count, and wait categories only when present
  and permission-visible.
- `QPL-FR-064`: Detect a regression by an explicit user-selected metric,
  baseline window, comparison window, minimum execution count, and materiality
  threshold.
- `QPL-FR-065`: Query Store time zones/interval aggregation and resets are
  visible.
- `QPL-FR-066`: Plan force/unforce remains display-only and out of scope.

## 7. Architecture

New modules:

- `routers/query_performance.py`
- `services/query_performance/capabilities.py`
- `services/query_performance/manager.py`
- `services/query_performance/sqlserver_provider.py`
- `services/query_performance/plan_parser.py`
- `services/query_performance/query_store.py`
- `services/query_performance/findings.py`
- `services/query_performance/comparison.py`
- `database/query_performance_store.py`
- `models/query_performance.py`

Reuse candidates:

- SP Profiler manager/job/SSE/history/export patterns;
- SP Profiler plan XML parsing/operator models after extracting neutral shared
  code;
- Query Builder parse/validate/run/parameter binding;
- Schema Explorer index/statistics/usage snapshot;
- App Center background workers/observability.

Connection isolation:

- estimated-plan capture should use a short-lived owned read-only connection so
  SHOWPLAN state cannot contaminate the interactive session;
- actual-plan capture owns its connection/cursor for the run;
- Query Store reads use provider-owned static catalog queries;
- no connection is returned to a pool with SET state unverified.

## 8. Models

`PerformancePreflight`, `PerformanceRun`, `PerformancePlan`,
`PerformanceOperator`, `PerformanceMetric`, `PerformanceFinding`,
`PerformanceComparison`, `QueryStoreCandidate`, `QueryStoreInterval`.

Every metric includes:

```text
name, value, unit,
provenance: static | estimated_plan | actual_plan | client_observed |
            query_store_aggregate,
scope/interval/coverage,
available, limitation
```

Plan fingerprint is a deterministic canonical structure hash for comparison, not
proof of identical behavior.

## 9. API

- `GET /api/query-performance/capabilities`
- `POST /api/query-performance/preflight`
- `POST /api/query-performance/confirmations`
- `POST /api/query-performance/runs` -> `202`
- `GET/PATCH/DELETE /api/query-performance/runs...`
- `GET /api/query-performance/runs/{id}/events`
- `GET /api/query-performance/runs/{id}/plans`
- `GET /api/query-performance/runs/{id}/plans/{plan_id}`
- `GET /api/query-performance/runs/{id}/operators`
- `GET /api/query-performance/runs/{id}/findings`
- `POST /api/query-performance/comparisons`
- `POST /api/query-performance/query-store/candidates`
- `GET /api/query-performance/query-store/queries/{id}/intervals`
- `GET /api/query-performance/runs/{id}/export`

Cursor paging is required for large operator/history/interval sets.

## 10. Accuracy contract

- Estimated rows/costs are always `estimated`.
- Actual operator counters are observed for that one execution and parameter
  set, not universal.
- Query Store metrics are historical aggregates for named intervals.
- Client elapsed includes network/drain overhead unless a separate server metric
  is available.
- Missing metric is unavailable, never zero.
- XML missing an attribute does not imply false.
- Query Store match confidence is exposed; ambiguous match blocks automatic
  correlation.
- Lower estimated cost alone is not a verified improvement.
- A plan recommendation is not a correctness-preserving rewrite guarantee.

## 11. Security and privacy

- Plans and exact SQL are encrypted at rest.
- Plan XML may contain literals/parameter values; parser scrubs configured
  sensitive properties from public models, and raw download is explicit.
- Raw XML, SQL, object/index names, parameter values, and Query Store text are
  excluded from logs/telemetry/support bundles.
- SHOWPLAN/DMV/Query Store permissions are checked; no privilege escalation.
- Actual runs require current source/binding/parameter confirmation and existing
  read-only policy.
- Production actual plans and raw plan download are separately policy-gated.
- AI receives only bounded sanitized evidence through existing provider controls.

## 12. Limits and performance

Defaults:

- plan XML 10 MB/run;
- 100,000 operators/run extreme ceiling, paged/aggregated above UI threshold;
- estimated capture timeout 15 seconds;
- actual capture timeout 60 seconds or lower deployment ceiling;
- Query Store history window 30 days and 1,000 intervals/request;
- 200 retained runs/principal, 30 days;
- one active performance run/principal, two workers/installation.

Plan parsing occurs off the request/UI thread. Large diagrams use progressive
rendering and an accessible list fallback.

## 13. Failure handling

- SHOWPLAN reset failure discards/closes the owned connection.
- Unsupported/corrupt/oversized XML returns partial diagnostics and no false
  complete plan.
- Actual result success with plan parse failure keeps result behavior separate
  and labels performance run partial.
- Query Store off/permission denied is a capability state, not a product error.
- Query Store reset/cleanup and plan eviction are visible limitations.
- Cancellation/restart reconciles run and capture resources.
- Feature disable prevents new captures and cancels/drains active work; ordinary
  Query Builder remains available.

## 14. Observability

Sanitized:

- tier/capability/status/error;
- capture/parse duration, plan bytes/operators buckets;
- finding codes and provenance;
- Query Store candidate count/confidence bucket/interval count;
- comparison use and metric category;
- cancel/resource cleanup.

No plan IDs from customer databases, SQL, values, XML, identifiers, or exact
metrics in telemetry.

## 15. Test matrix

- SQL Server/Azure versions and compatibility levels.
- SHOWPLAN allowed/denied/state reset/error/cancel.
- Actual plan with zero/multiple result sets, wide/large results, timeout.
- Parameter profiles causing different plans.
- Serial/parallel, scans/seeks, lookups, sorts/hashes, spills, memory grants,
  implicit conversions, missing-index entries.
- New/unknown plan XML operators and namespaces.
- Source span mapping.
- Query Store off/on/read-only/error, multiple candidates, plan changes, reset,
  intervals, waits, low execution counts.
- Comparison zero/missing/incompatible metrics.
- Sensitive literal/value scrubbing.
- Plan XML bomb/oversize/adversarial content.
- Restart/cancellation/resource cleanup.
- Large operator virtualization/accessibility.
- Existing SP Profiler regression after shared parser extraction.

## 16. Rollout

1. Extract/test shared plan parser without behavior change.
2. Static analysis and capabilities.
3. Estimated plan internal.
4. Estimated history/comparison.
5. Query Store read-only internal/canary.
6. Actual plan on isolated development/test.
7. Non-production canary.
8. Production estimated/Query Store read-only.
9. Production actual plan only after separate approval.
10. Optional grounded AI explanation last.

Rollback disables lab routes, cancels captures, retains encrypted history, and
does not alter ordinary Query Builder or SP Profiler.

### Phase 1 implementation progress (2026-07-29)

Rollout step 1 is complete as a behavior-preserving internal extraction:

- SHOWPLAN XML parsing now lives in the neutral
  `services/query_plan/plan_parser.py` package. It owns no connection,
  capture, authorization, persistence, recommendation, or execution policy;
- the existing Stored Procedure Profiler normalization delegates plan XML to
  the shared parser while retaining its current plan/operator/operation output
  shape, statement matching, partial-state semantics, and encrypted storage;
- the parser applies the configured UTF-8 byte ceiling before XML parsing and
  retains no raw payload for oversized or malformed plans;
- it extracts statement text, complete `RelOp` hierarchy, physical/logical
  operator names, object/index references, estimates, available runtime
  counters, selected SQL Server warning elements, and missing-index
  observations;
- estimated plans leave absent actual counters unavailable (`None`), never
  zero. Unknown operator names remain visible. Untested namespaces and
  unsupported roots produce explicit diagnostics and cannot be labelled
  complete;
- malformed numeric node identity or XML returns an invalid partial result
  rather than a false complete plan;
- no `/api/query-performance` route, SQL capture, Query Store read, feature
  preference, UI, or new persistence is present in this slice.
  `QUERY_PERFORMANCE_LAB_ENABLED` therefore remains an unconsumed, default-off
  rollout declaration until step 2 introduces backend-enforced capabilities.

Initial requirement traceability:

| Requirement | Phase 1 evidence | Remaining work |
|---|---|---|
| `QPL-FR-012` | Shared parser enforces the caller's byte ceiling before XML parsing/retention | Capture-side streaming/transport ceiling |
| `QPL-FR-013` | Statements, operator hierarchy, estimates, runtime counters, object/index refs, missing-index observations, and selected warnings are normalized | Predicates, memory grants, parallel details, source positions, broader engine matrix |
| `QPL-FR-014` | Unknown operator text remains visible; untested namespace/root state emits incomplete diagnostics | Attribute/element preservation model and version corpus |
| Accuracy contract | Missing runtime attributes remain unavailable, not zero | Typed metric provenance/scope models in rollout step 2 |

The new parser corpus covers nested operators, multi-thread counter
aggregation, object/index identity, missing-index column groups, duplicate
warning normalization, estimated-plan absence, unknown namespaces/operators,
oversize rejection, malformed XML, and SP Profiler semantic parity. The full SP
Profiler regression suite remains the behavior-change gate.

### Phase 2 implementation progress (2026-07-29)

Rollout step 2 is complete as a default-off capability and static-preflight
foundation:

- `QUERY_PERFORMANCE_LAB_ENABLED=false` is now a backend-enforced deployment
  ceiling, paired with the disabled `query_performance_lab` SQL-principal
  preference and the matching frontend build flag. The capability does not own
  Query Builder navigation;
- `GET /api/query-performance/capabilities` reports SQL Server
  version/edition/platform/compatibility, parser state, SHOWPLAN and metadata/
  performance-state permissions, Query Store state when visible,
  implementation state, operator policy, and exact configured limits as
  separate typed fields;
- reported permission never implies implementation or authorization. Estimated
  plans, Query Store/waits, and actual plans remain unavailable or
  `not_implemented`; actual capture also remains disabled by operator policy;
- `POST /api/query-performance/preflight` checks the exact SHA-256 source,
  current principal/database/context generation, live database result
  description, catalog stamp, and current capabilities before returning
  request-local evidence;
- bounded ScriptDOM discovery covers only literal LIKE patterns whose first
  effective character is a wildcard and explicit `CROSS JOIN` nodes throughout
  the parsed statement. These produce non-blocking static findings with exact
  spans, risk, recommendation, evidence IDs, and limitations;
- escaped/prefix-only wildcard literals are not reported. Parameter values are
  never inspected. Implicit conversion and index coverage are returned as
  `not_supported`, rather than guessed;
- this step enables no SHOWPLAN state, performs no performance execution or
  probe, reads no result rows, accepts no runtime parameter values or plan XML,
  persists no performance report, and does not modify ordinary Validate/Run.

Step 2 requirement traceability:

| Requirement | Phase 2 evidence | Remaining work |
|---|---|---|
| `QPL-FR-001` | Typed capability snapshot separates engine state, parser, SHOWPLAN, performance/metadata permissions, Query Store state, and implementation availability | Capture-specific permission rechecks when later capture paths exist |
| `QPL-FR-002` | Deployment/principal policy and clamped plan/operator/timeout/history limits are returned | Environment-specific administrative policy UI |
| `QPL-FR-003` | Static preflight checks exact source identity, consistency mode, scope/context, live result description, and catalog stamp | Typed parameter profiles and richer result-shape evidence |
| `QPL-FR-004` | Actual plan is default-off by operator policy, unimplemented, and documented as requiring later explicit confirmation | Isolated capture and signed per-run confirmation |
| `QPL-FR-005` | Capabilities are read under the session lock after validation and context-race checks | Repeat immediately before each future estimated/actual capture |
| Tier 0 static findings | ScriptDOM-proven leading-wildcard literals and explicit cross joins, with bounded evidence and explicit unsupported checks | Deterministic binding for implicit conversions and catalog-backed index coverage |

### Phase 3 implementation progress (2026-07-29)

Rollout step 3 is complete as a request-local internal estimated-plan path:

- capability discovery now marks estimated capture implemented and available
  only when the parser is healthy, the current principal has `SHOWPLAN`, and
  the connection profile is classified as development, test, or staging.
  Production and unclassified connections are denied independently of the
  default-off deployment/principal controls;
- `POST /api/query-performance/estimated-plan` repeats exact-source preflight
  and live result-description validation. It then holds the session operation
  lock, rechecks principal/server/database/context identity, and rejects a
  catalog-stamp race before enabling SHOWPLAN;
- capture opens a short-lived connection from server-owned session parameters
  with a dedicated application name and `ApplicationIntent=ReadOnly`. On that
  same socket it rechecks the active database and `SHOWPLAN` permission
  immediately before `SET SHOWPLAN_XML ON`;
- the validated single read-only `SELECT` is compiled only. The provider
  consumes exactly one XML result shape, attempts `SET SHOWPLAN_XML OFF` after
  success/error/timeout, closes the cursor, and the service always discards the
  owned connection. A reset failure is explicit and cannot contaminate the
  interactive session;
- plan bytes and normalized operators use the configured ceilings. Oversized,
  malformed, unknown-namespace/attribute, and operator-truncated plans are
  partial/invalid evidence, never false-complete;
- the neutral parser now extracts statement estimates/cost, operator hierarchy,
  IO/CPU estimates, rebind/rewind estimates, object/index identity, predicate
  presence and column identity, warning kinds, memory-grant estimates,
  parallelism, missing-index observations, and bounded unsupported-attribute
  names while preserving SP Profiler compatibility;
- public models carry provenance, scope, unit, availability, and limitation for
  every estimate. They omit raw XML, SQL/statement text, scalar/predicate
  literals, actual counters, and result rows. Missing estimates remain
  unavailable rather than zero;
- this step is synchronous and ephemeral: no history, comparison, raw-plan
  download, Query Store correlation, actual execution, persistence, or UI is
  introduced. Ordinary Query Builder Validate/Run remains unchanged.

Step 3 requirement traceability:

| Requirement | Phase 3 evidence | Remaining work |
|---|---|---|
| `QPL-FR-005` | Capability/catalog/context and SHOWPLAN permission are rechecked on the owned socket immediately before capture | Apply the same rule to later actual capture |
| `QPL-FR-010` | Validated SELECT is issued only while `SHOWPLAN_XML` is enabled and response is labelled non-executing with zero result rows | Live SQL Server/Azure acceptance matrix |
| `QPL-FR-011` | Dedicated read-only-intent socket, reset attempt on every enabled path, cursor cleanup, unconditional socket discard | Driver/server cancellation acceptance |
| `QPL-FR-012` | UTF-8 byte ceiling precedes XML parsing/retention; raw XML is absent from the public projection | Driver-level streaming/transport ceiling |
| `QPL-FR-013` | Typed statement/operator/object/predicate-column/warning/memory/parallel estimate evidence | Broader engine-version/operator fixture corpus and exact operator-to-source spans |
| `QPL-FR-014` | Unknown namespace/root and bounded unrecognized attribute names force partial diagnostics; unknown operator text stays visible | Broader tested attribute/namespace matrix |
| `QPL-FR-015` | Contract fixes `non_executing=true`, `result_rows_returned=0`, estimated provenance, and no runtime metrics | Live permission/timeout verification |

### Phase 4 implementation progress (2026-07-29)

Rollout step 4 is complete as encrypted estimated history and deterministic
comparison:

- each successful internal estimated capture is stored under its opaque
  principal/server/database ownership keys. Exact source plus the normalized
  plan, capability snapshot, static checks/findings/coverage, partial state,
  and source/plan/revision identity are compressed and Fernet-encrypted in one
  private envelope;
- only opaque ownership keys, source and plan hashes, workspace HMAC,
  environment, query revision, status/counts, and timestamps remain indexable.
  Raw SHOWPLAN XML, statement/predicate text, result rows, credentials, and
  parameter values are neither stored nor returned;
- retention defaults to 30 days and 200 captures per principal, is clamped by
  deployment settings, and runs both during scheduled maintenance and inside
  capture/list/detail flows. Pruning deletes oldest captures and never mutates
  a retained baseline;
- `GET /api/query-performance/runs` uses a bounded 100-item page and an
  encrypted cursor bound to the current principal/database.
  `GET/DELETE /api/query-performance/runs/{capture_id}` use the same scope and
  return not-found for cross-principal/database access;
- `POST /api/query-performance/comparisons` loads only owned captures.
  Identical source is compatible. Changed source additionally requires the
  same workspace plus a strictly greater right-side query revision, ensuring a
  new revision and preserving the left baseline;
- comparison reports plan fingerprint status, statement cost/row estimates,
  serial desired memory, degree of parallelism, operator count, aligned
  operator row/cost/IO/CPU estimates, parallel changes, introduced/resolved
  warnings, and environment/catalog/source/workspace/revision differences;
- every delta carries estimated-plan provenance, unit, availability, absolute
  and percentage values where defined. Zero baselines, missing values,
  non-finite/overflow values, and incompatible unit/provenance have explicit
  states. Large operator comparisons are bounded and expose truncation;
- callers must select one supported metric, but the response fixes
  `assessment=not_verified` and `no_global_score=true`. Lower estimated cost is
  described only as a lower estimate, never verified improvement;
- this phase adds no actual execution, Query Store, raw-plan download,
  parameter values, comparison persistence, or UI. Ordinary Query Builder
  Validate/Run remains unchanged.

Step 4 requirement traceability:

| Requirement | Phase 4 evidence | Remaining work |
|---|---|---|
| `QPL-FR-050` | Encrypted owner-scoped capture envelope retains exact source identity, plan identity/evidence, capabilities, static findings, and partial state under bounded retention | Typed parameter-profile reference and later actual/Query Store metrics |
| `QPL-FR-051` | Comparison enforces database ownership plus exact-source or ordered workspace-revision lineage and exposes environment/catalog/source/revision differences | Parameter-profile compatibility when runtime parameters exist |
| `QPL-FR-052` | Estimated statement/operator/memory/parallel/warning evidence and structural fingerprint changes are compared | Actual elapsed/rows/I/O/runtime metrics after separately approved actual capture |
| `QPL-FR-053` | Zero baseline, missing, non-finite/overflow, and incompatible metrics return explicit states and nullable percentage | UI formatting/accessibility |
| `QPL-FR-054` | Selected metric and estimated evidence tier are mandatory; assessment remains unverified and global score is structurally absent | Later user-selected observed/Query Store metrics |
| `QPL-FR-055` | Changed source requires a strictly newer revision of the same workspace; captures are append-only and baseline-preserving | Query Builder comparison workflow UI |

### Phase 5 implementation progress (2026-07-30)

Actual capture is now a separately confirmed action behind the operator-default-
off ceiling. It repeats exact-source/live database preflight, discovers the
accessed objects, rejects unclassified and currently unsupported parameterized
source, displays scope/revision/environment/timeout/row/plan limits and server
impact, and requires an exact phrase. Confirmation produces a two-minute
one-use token stored only as a hash. Capture repeats context/catalog/capability
checks, executes the validated SELECT on a fresh read-only-intent connection
under `STATISTICS XML`, drains bounded rows without retaining values, parses
actual rows/executions/elapsed/CPU/read/write counters, omits raw XML/text/
literals, resets state, rolls back, and discards the connection.

Query Store matching now repeats preflight and capability checks under the
session operation lock, binds exact SQL as a predicate, bounds history,
intervals, candidates, and waits, and returns database-local aggregate
candidates without stored query text or plan XML. One exact candidate is
unique; multiple candidates are structurally ambiguous and never auto-linked.
The UI presents provenance and historical-aggregate limitations and requires
explicit selection when ambiguous.

## 17. Acceptance criteria

- [x] Estimated capture is proven non-executing.
- [x] Connection SET state cannot leak after capture failure.
- [x] Actual capture uses current read-only validation and explicit approval.
- [x] Result values are not retained in performance storage.
- [x] Metrics always state provenance, scope, and availability.
- [x] Query Store ambiguous matches cannot auto-link.
- [ ] Findings match reviewed fixtures with accepted false-positive thresholds.
- [x] No plan/value/source leakage occurs.
- [ ] Large plan, timeout, cancellation, restart, and rollback tests pass.
- [x] Shared plan-parser extraction does not regress SP Profiler.
