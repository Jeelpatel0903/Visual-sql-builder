# Query Accuracy Gate plan

Status: In implementation  
Deployment flag: `QUERY_ACCURACY_GATE_ENABLED=false`  
Principal preference: `query_accuracy_gate`  
Owner: Query semantics and data quality  
Plan version: 1.0

## 1. Outcome

Help users detect structurally valid but logically dangerous result shapes before
they trust totals, counts, or one-row-per-entity assumptions.

The gate evaluates:

- declared/derived result grain;
- key coverage and duplicate rows;
- join cardinality and fan-out;
- foreign-key/orphan evidence;
- nullable-side loss;
- aggregate multiplication risk;
- filter placement effects;
- exact, sampled, estimated, static, and unresolved coverage.

It does not claim to understand arbitrary business intent. Users may declare an
expected grain and important measures; the system proves or disproves only what
the available evidence supports.

## 2. Current baseline and gap

Current product:

- validates parse, one-SELECT safety, binding, output metadata, and NOLOCK policy;
- suggests joins from foreign keys and key/name heuristics;
- Schema Explorer identifies key/cardinality metadata and can validate declared
  FK orphan references;
- exposes deterministic query risk/performance hints.

Missing:

- query-level proof of row multiplication;
- expected-grain uniqueness checks;
- per-join before/after row evidence;
- aggregate sensitivity to fan-out;
- a unified evidence-labelled pre-trust gate.

## 3. Critical product language

Allowed:

- "This query is database-valid."
- "The selected grain is unique in all 82,431 observed rows."
- "This sampled join multiplied rows by 3.7x."
- "Metadata declares many-to-one, but the FK is untrusted."
- "Aggregate multiplication could not be resolved."

Forbidden:

- "This query is 100% correct."
- "The business answer is accurate."
- "No duplicates exist" when only sampled.
- "This index/join will fix the query" without current validation.
- A single unqualified accuracy percentage.

## 4. Modes

### Static

Default and non-executing:

- ScriptDOM structure and source lineage;
- keys, unique constraints/indexes, FK trust, nullability;
- declared vs inferred cardinality;
- aggregate/source relationships;
- unsupported/dynamic/ambiguous diagnostics.

### Estimated

Optional non-executing SQL Server optimizer evidence:

- estimated row counts at supported join boundaries;
- plan cardinality warnings;
- no claim about actual data.

### Sampled observation

Explicit permission/policy controlled:

- provider-owned probes over bounded/TABLESAMPLE-compatible sources;
- returns counts only, no raw values;
- may miss rare duplicates/orphans and is labelled sampled.

### Exact observation

Explicit user action, permission, time, and resource limits:

- count/group probes over the full defined supported population;
- can still become timeout/partial;
- exact refers to covered rows under current isolation and query scope, not
  future data or business meaning.

## 5. Goals

- Detect common wrong-total and duplicate-row risks.
- Tell the user exactly which join or grain assumption produced the risk.
- Reuse current catalog identity, parser, profiler, and validation evidence.
- Keep static analysis fast and probes optional.
- Return only aggregate counts/ratios and structural evidence.
- Offer reviewable fixes that stage a dirty query and require revalidation.

## 6. Non-goals

- Universal semantic equivalence or business-rule proof.
- Reading/displaying example duplicate keys in V1.
- Executing arbitrary model-generated probes.
- Automatically adding `DISTINCT`.
- Automatically changing join type, grouping, or aggregation.
- Long-running unrestricted exact profiling.
- Treating optimizer estimates as observations.

## 7. User declarations

Optional `AccuracyIntent`:

```text
expected_grain:
  output ordinals and/or database-resolved source columns
measures:
  output ordinals with expected aggregation/source grain
required_entities:
  sources that must not lose rows
checks:
  uniqueness, fanout, orphan, null_extension, aggregate_delta
observation_mode:
  static | estimated | sampled | exact
```

If intent is absent, the gate may suggest candidate grains from keys and output
columns but labels them inferred and never silently selects business meaning.

## 8. Functional requirements

### Preflight

- `QAG-FR-001`: Require current successful query parse and database validation.
- `QAG-FR-002`: Bind every selected grain/measure to current output/source
  identities; ambiguous names block the affected check.
- `QAG-FR-003`: Capture source hash, query revision, binding, principal,
  permission fingerprint, catalog stamp, consistency mode, and analyzer version.
- `QAG-FR-004`: Return supported checks, required permissions, estimated probe
  cost/limits, and reasons for unsupported checks before runtime observation.
- `QAG-FR-005`: Query/source change invalidates the preflight and prior evidence.

### Static checks

- `QAG-FR-010`: Determine whether declared grain contains a known primary or
  unique key for each deterministically bound base grain.
- `QAG-FR-011`: Report missing, nullable, filtered, disabled, or untrusted key/FK
  limitations.
- `QAG-FR-012`: Classify supported join edges as one-to-one, many-to-one,
  one-to-many, many-to-many, cross, ambiguous, or unresolved.
- `QAG-FR-013`: Identify projected measures located on the one-side of a later
  one-to-many/many-to-many join as multiplication risks.
- `QAG-FR-014`: Identify outer-join predicates in `WHERE` that can reject the
  nullable side, with exact source spans.
- `QAG-FR-015`: Identify `DISTINCT` that may mask fan-out, not label it a fix.
- `QAG-FR-016`: Identify aggregate/nonaggregate grain mismatch, missing GROUP BY
  coverage, and nested/set-operation limitations.
- `QAG-FR-017`: Static results include evidence paths and unresolved coverage.

### Probe generation

- `QAG-FR-020`: Only the ScriptDOM service/provider generates probe templates
  from a supported parsed QueryDocument.
- `QAG-FR-021`: Probes are separately parsed and pass an allowlist stricter than
  ordinary Query Builder execution.
- `QAG-FR-022`: Probes return counts/ratios/booleans only; selected source values
  and example keys are forbidden in V1.
- `QAG-FR-023`: Each probe has purpose, covered source/join/grain, exact/sampled
  mode, timeout, row/sample ceiling, and expected scalar schema.
- `QAG-FR-024`: Unsupported transformations return unresolved; regex SQL rewrite
  or unsafe wrapping is forbidden.
- `QAG-FR-025`: `ORDER BY`, TOP/OFFSET, set operations, window functions,
  grouping, CTEs, correlated subqueries, and outer joins are handled only when
  deterministic transformation rules and corpus tests exist.
- `QAG-FR-026`: Parameterized queries reuse the exact current parameter
  definitions/values through the typed binding pipeline.

### Grain checks

- `QAG-FR-030`: Compute total rows, distinct grain groups, duplicate groups,
  duplicate excess rows, null-grain rows, and maximum multiplicity where
  supported.
- `QAG-FR-031`: Multi-column grain uses `GROUP BY`, never collision-prone string
  concatenation or checksum equality.
- `QAG-FR-032`: Exact uniqueness requires all covered rows, no timeout/limit, and
  current exact consistency policy.
- `QAG-FR-033`: Sampled uniqueness can find a violation but cannot prove global
  uniqueness; UI language reflects this asymmetry.

### Join fan-out

- `QAG-FR-040`: For each supported join prefix/edge, compute or estimate input
  rows, matched rows, output rows, unmatched preserved/lost rows, and fan-out
  ratio.
- `QAG-FR-041`: Ratios define denominator and null/zero behavior explicitly.
- `QAG-FR-042`: Composite predicates and additional ON filters are included in
  the exact edge definition.
- `QAG-FR-043`: Self joins and repeated aliases are identified by node identity,
  not table name.
- `QAG-FR-044`: A declared FK does not override observed violations; evidence
  shows both catalog and observation.
- `QAG-FR-045`: Orphan results reuse Schema Explorer provider logic only when
  scope, filter, columns, and observation mode match; otherwise run a
  query-specific probe.

### Aggregate risk/delta

- `QAG-FR-050`: Map supported SUM/COUNT/AVG measures to their source grain.
- `QAG-FR-051`: Report static multiplication risk across downstream joins.
- `QAG-FR-052`: Observed aggregate delta compares only semantically defined
  before/after populations generated by approved transformations.
- `QAG-FR-053`: Never recommend `SUM(DISTINCT value)` as a generic fan-out fix.
- `QAG-FR-054`: Proposed remedies include pre-aggregate child, change grain,
  change join, count distinct key, or inspect duplicates, each with limitations.
- `QAG-FR-055`: Applying a remedy opens a diff and stages dirty SQL; Apply,
  database validation, and a new accuracy run are required.

### Findings and gate

- `QAG-FR-060`: Findings have stable codes, severity, evidence status, scope,
  source span, explanation, remediation, and limitations.
- `QAG-FR-061`: Gate states are `not_run`, `running`, `passed_supported_checks`,
  `warning`, `blocked`, `partial`, and `stale`.
- `QAG-FR-062`: `passed_supported_checks` lists exactly which checks and
  coverage passed; it never means overall correctness.
- `QAG-FR-063`: User/team policy may make specific findings blocking before
  export/share/automation, but ordinary read Run policy changes require separate
  approval.
- `QAG-FR-064`: Evidence can be exported as a sanitized report without row
  values.

## 9. Supported-query rollout

### V1

- one SELECT query block;
- physical tables/views;
- inner/left/right/full joins with deterministic equality predicates;
- WHERE filters;
- selected outputs and basic aggregates/grouping;
- typed scalar parameters;
- no set operation, recursive CTE, correlated subquery, or window-dependent
  probe.

### V2

- non-recursive CTEs and derived tables with deterministic output binding;
- supported set-operation branch analysis;
- window expression grain warnings;
- supported pre-aggregation transformations.

Unsupported queries still receive static coverage and unresolved diagnostics.

## 10. Architecture

New modules:

- `routers/query_accuracy.py`
- `services/query_accuracy/service.py`
- `services/query_accuracy/static_analysis.py`
- `services/query_accuracy/probe_planner.py`
- `services/query_accuracy/provider.py`
- `services/query_accuracy/findings.py`
- `database/query_accuracy_store.py`
- `models/query_accuracy.py`

Parser service additions:

- accuracy structure model;
- safe probe-generation operations;
- transformation equivalence and source mapping;
- candidate remediation diff generation.

Execution:

- use a dedicated bounded analysis worker pool;
- use the active session serialization by default;
- secondary read connection only after explicit architecture approval;
- set query timeout and appropriate transaction/isolation policy;
- drain only expected scalar result shapes;
- cancel and close safely.

## 11. Models

`AccuracyPreflight`, `AccuracyIntent`, `AccuracyCheck`, `AccuracyProbe`,
`AccuracyMetric`, `AccuracyFinding`, and `AccuracyReport`.

Metric example:

```json
{
  "code": "JOIN_FANOUT_RATIO",
  "value": "3.7000",
  "unit": "ratio",
  "numerator": 3700,
  "denominator": 1000,
  "evidence_id": "ev-...",
  "coverage": {
    "mode": "observed_sampled",
    "tested_rows": 1000,
    "population_known": false
  }
}
```

Decimal ratios are serialized exactly as strings plus integer components.

## 12. API

- `POST /api/query-accuracy/preflight`
- `POST /api/query-accuracy/runs` -> `202`
- `GET /api/query-accuracy/runs/{id}`
- `GET /api/query-accuracy/runs/{id}/events`
- `DELETE /api/query-accuracy/runs/{id}`
- `GET /api/query-accuracy/runs/{id}/report`
- `POST /api/query-accuracy/remediations/{finding_id}/preview`
- `POST /api/query-accuracy/remediations/{finding_id}/stage`
- `GET/PUT /api/query-accuracy/policies`

All calls verify feature, principal, binding, source hash, revision, and catalog
stamp. Runtime confirmation is required for sampled/exact modes according to
deployment policy.

## 13. Security and privacy

- Probes are provider-owned and identifier-resolved.
- No raw row or example key leaves SQL Server in V1.
- Counts can still be sensitive; reports are owner-scoped, encrypted when
  retained, and absent from ordinary telemetry.
- Classified columns may participate in equality/count checks only if policy
  permits; their names/values are not exported beyond current metadata rights.
- Exact probes require data SELECT permission and rate/concurrency/time limits.
- Dynamic SQL, external rowsets, linked servers, cross-database sources, DML,
  DDL, EXEC, and user-supplied probe SQL are blocked.
- AI may explain validated findings but cannot generate evidence, probes, or
  status and receives no values.

## 14. Performance and safeguards

Defaults:

- static analysis p95 below 500 ms after parse/catalog cache;
- preflight below two seconds excluding catalog refresh;
- sampled probe timeout five seconds and configured sample ceiling;
- exact probe timeout 30 seconds maximum by default and disabled in production
  until explicitly enabled;
- maximum 20 probes/run, 10 joins, 10 grain columns, 20 measures;
- one active accuracy run/principal and bounded installation workers;
- estimated cost/plan preflight may block obviously unsafe exact probes.

An exact request can return partial/timeout; exact mode selection is not a
guarantee of completion.

## 15. Failure handling

- Any changed source/binding/catalog makes report stale.
- One failed probe yields partial report if independent evidence remains.
- Unexpected result shape fails closed.
- Cancellation stops future probes and best-effort cancels active ODBC work.
- Permission loss returns partial/unresolved without exposing SQL errors.
- Parser unavailable blocks probe generation.
- Feature disable cancels queued runs and prevents new runs; retained reports
  remain hidden/read-only according to operator policy.

## 16. Observability

Sanitized:

- mode, check/finding codes, evidence status, supported/unresolved count;
- probe count/duration/timeout/cancel and row-count buckets;
- fan-out ratio bucket, never exact counts in telemetry;
- remediation preview/stage/revalidate outcome;
- stale reason and capability denial.

No SQL, values, identifiers, exact counts, or report payloads.

## 17. Test corpus

- PK/UQ/composite/nullable/filtered/untrusted/disabled keys.
- One-to-one, many-to-one, one-to-many, many-to-many, self, composite, circular.
- Orphans, duplicates, skew, nulls, zero-row denominators.
- Extra ON predicates and outer-join WHERE collapse.
- Fan-out across multiple joins.
- Aggregate on one-side vs many-side, count variants, AVG, pre-aggregation.
- DISTINCT masking.
- Parameters and all supported filters.
- Sample finding asymmetry: violation proves presence, no violation does not
  prove absence.
- Concurrent DDL/data changes and isolation implications.
- Unsupported CTE/set/window/correlation coverage.
- Restricted principal and classified columns.
- Probe injection/adversarial SQL and result-shape tampering.
- Timeout/cancel/restart/stale evidence.
- Remediation diff, reparse, and revalidation.

Expected outcomes are generated from deterministic seeded fixtures and manually
reviewed SQL, not from the implementation under test.

## 18. Rollout

1. Static-only internal release.
2. Static canary with findings non-blocking.
3. Sampled probes in isolated test database.
4. Exact probes for named non-production principals.
5. Remediation preview only.
6. Production static canary.
7. Production sampled/exact only after separate security/performance approval.
8. Policy blocking only after false-positive/coverage review.

Rollback disables runs/remediation, cancels jobs, and leaves ordinary query
validation and Schema Explorer unaffected.

### Phase 1 implementation progress (2026-07-29)

Rollout step 1 is implemented behind the default-off deployment ceiling and
default-disabled SQL-principal preference:

- `POST /api/query-accuracy/preflight` requires an exact SHA-256 source
  identity, current successful ScriptDOM parse, and successful SQL Server
  result-description validation before analysis;
- the request accepts only static intent (bounded output ordinals and check
  codes). Unknown fields, runtime values, user probe SQL, and scores are
  rejected;
- request-local evidence captures parser/database/catalog status, authoritative
  principal/database binding, context generation, catalog stamp when visible,
  consistency mode, analyzer version, coverage, timestamps, and limitations;
- deterministic equality joins are matched to visible composite FK mappings by
  parser node identity. Supported results distinguish one-to-one, many-to-one,
  one-to-many, cross, ambiguous, and unresolved; absence of metadata is never
  guessed to mean many-to-many;
- cross products, one-to-many fan-out risk, and untrusted FKs produce
  evidence-labelled, source-spanned, non-blocking findings with stable codes;
- a declared grain can check visible primary-key or single-column unique-key
  coverage. Missing coverage is labelled structural risk, never proof of
  duplicate rows;
- outer-join filter collapse, DISTINCT masking, aggregate multiplication,
  probes, observed duplicate/orphan counts, remediation, persistence, and
  policy blocking are explicitly not supported in this slice;
- responses expose no SQL, row values, example keys, observed counts, or global
  accuracy score. Runtime observation reports zero probes and an explicit
  unsupported reason;
- TypeScript contracts and an API client method are present, but no Accuracy
  UI or automatic Run-path behavior is mounted.

Initial requirement traceability:

| Requirement | Phase 1 evidence | Remaining work |
|---|---|---|
| `QAG-FR-001` | Preflight reparses and requires live database-verified output metadata | Cache/reuse policy for later async runs |
| `QAG-FR-003` | Source, revision, binding, principal, context, catalog, consistency, and analyzer identity are returned | Permission fingerprint generation |
| `QAG-FR-004` | Every check reports supported/unresolved status; runtime capability reports required permissions, zero probes, and unsupported reason | Estimated/sample/exact cost planning |
| `QAG-FR-010` | Deterministically bound declared grain checks visible PK/single-column UQ coverage | Composite UQ, filtered/disabled/nullable key matrix |
| `QAG-FR-012` | Parser-node join edges match complete visible FK column mappings | Heuristic/many-to-many and broader query shapes |
| `QAG-FR-017` | Evidence references, scope, coverage, and limitations accompany static results | Dedicated accuracy parser structures |
| `QAG-FR-060` | Findings include stable codes, severity, evidence, scope, span, explanation, remediation, and limitations | Retained finding lifecycle |
| `QAG-FR-061` | Request-local states cover passed supported checks, warning, and partial | Async not-run/running/blocked/stale lifecycle |
| `QAG-FR-062` | Passed response enumerates exactly which supported checks passed and carries an explicit correctness disclaimer | UI language review |

Backend tests cover FK direction, cross joins, unresolved metadata, grain key
coverage, unsupported future checks, strict input boundaries, flag/principal
denial, stale source, required database validation, parser outage, privacy, and
the single Phase 1 route. Frontend tests keep the capability from owning Query
Builder navigation.

### Exact grain observation progress (2026-07-30)

Rollout step 4 now has a narrow, default-off implementation for named
non-production principals:

- exact mode requires a current verified source, exact consistency, declared
  grain, development/test/staging binding, and the separate operator policy;
- the provider planner fails closed for parameters, cross-database and
  non-physical sources, ambiguous/unnamed grain outputs, lossy or non-read-only
  statements, and clauses that cannot be safely wrapped;
- preflight publishes one exact confirmation phrase, timeout, probe count, and
  permission/resource warning without executing SQL;
- the phrase yields a two-minute, one-use, session/principal/database-bound
  token; jobs are capacity-bounded and can be read or cancelled only in the
  same owner scope;
- the single provider-owned query groups on separately quoted columns and
  returns only six integer aggregates. Its result shape is verified, extra
  rows fail closed, the cursor is cancellable, and the transaction is rolled
  back;
- the mounted UI keeps static preflight and exact execution as distinct
  actions, requires the full phrase, polls the asynchronous run, supports
  cancellation, and labels exact population/time coverage and limitations;
- adversarial tests cover unsafe planning, duplicate identifiers, parameter
  refusal, result-shape tampering, rollback, phrase mismatch, token replay,
  owner isolation, stale-source UI clearing, and absence of public row values.

Sampled/estimated modes, orphan measures, remediation, saved reports, policies,
restart persistence, SSE events, production observation, and live SQL Server
ground-truth/performance matrices remain outside this slice.

## 19. Acceptance criteria

- [x] No report uses a global/unqualified accuracy score.
- [x] Every claim has evidence status, scope, coverage, and limitations.
- [x] Sampled absence is never labelled exact absence.
- [x] Probe SQL is parser/provider-owned, read-only, bounded, and corpus-tested.
- [x] No row values/example keys leave SQL Server.
- [x] Fan-out/grain metrics match seeded ground truth.
- [x] Unsupported semantics are unresolved, never guessed.
- [x] Remediation cannot run or silently apply.
- [x] Permission, stale-state, timeout, cancellation, and rollback tests pass.
- [ ] User-language review confirms `passed_supported_checks` cannot be mistaken
      for business correctness.
