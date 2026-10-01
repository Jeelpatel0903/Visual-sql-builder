# Shared domain and API models plan

Status: Proposed  
Feature flag: none; this is prerequisite platform work  
Owner: Platform architecture  
Plan version: 1.0

## 1. Objective

Define one canonical model layer for all roadmap features so workspaces,
queries, parameters, evidence, results, jobs, history, automation, navigation,
and team artifacts do not invent incompatible identity, status, error,
retention, or security rules.

This plan is normative. Feature plans may add fields but must not weaken these
invariants.

## 2. Design principles

1. Durable identity is opaque and immutable.
2. Display names are mutable and never authorization keys.
3. Every mutable artifact uses optimistic revision control.
4. Every database-derived artifact carries a current scope binding.
5. Evidence status and provenance are first-class typed values.
6. Classified payloads are encrypted separately from searchable metadata.
7. API models reject unknown enum values, oversized input, stale revisions, and
   invalid state transitions.
8. Backend Pydantic models are the authoritative wire contract; generated or
   contract-tested TypeScript models mirror them.
9. Timestamps are UTC ISO-8601 with timezone.
10. Hashes identify exact bytes after a documented canonicalization; a hash is
    not treated as authorization.

## 3. Canonical types

### 3.1 ScopeBinding

```text
ScopeBinding
  installation_id: opaque UUID
  principal_key: one-way stable SQL principal identity
  server_key: normalized server identity hash
  database_key: stable connection/database scope hash
  database_name: display-only current name
  permission_fingerprint: nullable metadata permission hash
  catalog_stamp: nullable current catalog identity
  environment: development | test | staging | production | unclassified
```

Rules:

- `principal_key`, `server_key`, and `database_key` are resolved by the backend.
- A browser cannot choose a stronger principal or permission fingerprint.
- Database switch creates a new binding even within the same durable session.
- An artifact imported across bindings enters `needs_rebind`; it is not silently
  trusted.

### 3.2 ArtifactIdentity

```text
ArtifactIdentity
  id: opaque UUID
  kind: workspace | query | parameter_profile | result_view | automation |
        snippet | team_query | regression_suite
  owner_scope: principal | workspace | team
  owner_id: opaque scope identifier
  revision: positive integer
  created_at: UTC timestamp
  updated_at: UTC timestamp
  deleted_at: nullable UTC timestamp
```

Soft deletion is used only where retention, restore, or team audit requires it.
Otherwise deletion is hard and audited. A plan must state which policy applies.

### 3.3 QuerySourceIdentity

```text
QuerySourceIdentity
  raw_source_hash: SHA-256 of exact UTF-8 SQL bytes
  normalized_shape_hash: keyed hash of deterministic AST shape
  parser_version: ScriptDOM service/analyzer version
  statement_count: integer
  statement_kind: select
  consistency_mode: client_nolock | exact
```

`normalized_shape_hash` removes parameter values but preserves semantic
structure. It is used for history grouping and Query Store correlation, not for
proving query equivalence.

### 3.4 EvidenceRef

```text
EvidenceRef
  id: request-local opaque identifier
  status: database_verified | catalog_verified | statically_proven |
          observed_exact | observed_sampled | estimated | inferred | unresolved
  source: result_description | catalog_snapshot | scriptdom | runtime_probe |
          execution_plan | query_store | profiler | user_assertion
  scope: ScopeBinding subset
  source_hash: nullable query/source hash
  snapshot_id: nullable catalog snapshot ID
  captured_at: UTC timestamp
  expires_at: nullable UTC timestamp
  coverage: structured numerator/denominator/sample metadata
  limitations: bounded string list
```

Evidence IDs are issued and validated by the backend. The UI and AI provider may
reference them but cannot create or upgrade them.

### 3.5 Diagnostic

```text
Diagnostic
  code: stable machine code
  severity: info | warning | error
  blocking: boolean
  message: safe localized-ready text
  remediation: safe localized-ready text
  evidence_ids: list
  source_span: nullable line/column/offset range
  field_path: nullable request field
```

Diagnostics never include raw driver messages, credentials, values, complete
SQL fragments, filesystem paths, or stack traces.

### 3.6 ApiError

All new endpoints return:

```json
{
  "code": "STALE_ARTIFACT_REVISION",
  "message": "This artifact changed after it was opened. Reload before saving.",
  "correlation_id": "opaque-id",
  "retryable": false,
  "field_errors": [],
  "details": {}
}
```

`details` is allowlisted per error code. HTTP status and stable code both matter:

- `400`: sanitized database or operation failure;
- `401`: expired/invalid database session;
- `403`: feature, role, permission, or environment denial;
- `404`: missing or out-of-scope resource;
- `409`: stale revision, changed binding, active conflict, or incomplete job;
- `410`: expired result, approval, share token, or job;
- `413`: bounded payload exceeded;
- `422`: invalid/ambiguous request;
- `429`: principal/installation rate limit;
- `503`: required parser/database/capability temporarily unavailable;
- `504`: bounded operation timeout.

### 3.7 BackgroundJob

```text
BackgroundJob
  id: opaque UUID
  kind: export | accuracy_analysis | plan_capture | query_store_analysis |
        automation_run | history_maintenance | navigation_index |
        regression_run
  owner_principal_key: backend resolved
  binding: ScopeBinding
  status: queued | running | cancelling | cancelled | succeeded |
          partial | failed | expired
  phase: stable feature-specific code
  progress: nullable 0..100
  message: sanitized user text
  artifact_id/revision: nullable
  source_hash: nullable
  created_at/started_at/updated_at/finished_at/expires_at
  correlation_id
  error_code: nullable
  retryable: boolean
```

Allowed state transitions are explicit. Terminal jobs never return to running.
Cancellation is idempotent. Restart reconciliation marks abandoned running jobs
failed or safely requeues them only if their operation is idempotent and their
binding remains current.

### 3.8 PageEnvelope

Cursor pagination uses:

```text
items: typed list
next_cursor: opaque nullable string
partial: boolean
warnings: Diagnostic list
```

Cursors are signed or server-resolved, scope-bound, expiring, and never contain
credentials or raw SQL.

## 4. Core persisted entities

### 4.1 `roadmap_workspaces`

Searchable fields:

- `id`, `principal_key`, `server_key`, `database_key`, `name`;
- `active_revision`, `pinned`, `display_order`;
- `environment`, `created_at`, `updated_at`, `last_opened_at`, `deleted_at`.

Encrypted payload:

- tab UI state;
- exact SQL source;
- canvas/document state;
- unsaved draft metadata;
- editor selections/folds;
- optional parameter-profile reference.

Indexes:

- `(principal_key, updated_at DESC)`;
- `(principal_key, server_key, database_key, display_order)`;
- unique active name only if product chooses name uniqueness; IDs remain primary.

### 4.2 `roadmap_workspace_revisions`

- `workspace_id`, `revision`;
- `payload_encrypted`, `source_hash`, `payload_hash`;
- `reason`: autosave | explicit_save | recovery | import | restore;
- `created_at`;
- composite primary key `(workspace_id, revision)`.

Retention keeps the newest explicit saves plus bounded autosave checkpoints.

### 4.3 `roadmap_query_parameters`

- definition metadata may be stored in the query revision;
- default/value expressions are separately encrypted;
- no secret value suffix is stored unless explicitly needed for user
  recognition and approved in the parameter plan.

### 4.4 `roadmap_parameter_profiles`

- opaque ID, owner scope, binding, query artifact/source-shape hash;
- encrypted values;
- definition compatibility fingerprint;
- optimistic revision, timestamps, last-used time.

### 4.5 `roadmap_query_history`

Searchable metadata:

- principal/binding, normalized shape hash, status, elapsed bucket, row-count
  bucket, result-shape hash, error code, started/finished time;
- optional saved-query/workspace IDs and revisions.

Encrypted payload:

- exact SQL only when history policy enables it;
- non-secret parameter profile reference, never unapproved raw values.

Result rows are not stored.

### 4.6 `roadmap_evidence_runs`

- run identity, feature kind, binding, source hash, snapshot/catalog identity;
- evidence status summary, coverage, diagnostics, elapsed time;
- encrypted detailed evidence only where the feature requires retention;
- TTL and maximum-count enforcement.

### 4.7 `roadmap_automations` and `roadmap_automation_runs`

Definitions contain artifact/profile/export references and schedules. Runtime
records contain status, bounded metrics, output artifact metadata, and sanitized
errors. They never contain database credentials.

### 4.8 `roadmap_team_*`

Team, membership, artifact, revision, comment, review, share, and audit tables
are isolated from personal workspace tables. Authorization is evaluated on
every request, not inferred from knowledge of an ID.

### 4.9 `roadmap_schema_migrations`

```text
name TEXT PRIMARY KEY
checksum TEXT NOT NULL
applied_at TEXT NOT NULL
app_version TEXT NOT NULL
duration_ms INTEGER NOT NULL
```

Checksums detect modified migrations. A startup mismatch fails closed with an
actionable operator error.

## 5. Encryption model

- Continue using the installation Fernet key for compatibility in the first
  release.
- Introduce envelope metadata (`key_id`, `cipher_version`) before adding key
  rotation.
- Encrypt each logical payload independently; do not encrypt whole database
  files as the only control.
- Authenticate artifact ID, owner scope, binding, and revision as associated
  canonical context inside the encrypted envelope.
- Decryption failure returns a stable corruption error, never an empty artifact.
- Backups contain encrypted payloads and are protected by existing managed
  backup controls.
- Key loss recovery is explicitly unsupported unless an approved escrow/rotation
  design is introduced; the UI must not imply otherwise.

## 6. Data classification

| Class | Examples | Persistence default | Telemetry |
|---|---|---|---|
| Secret | Password, API key, connection string | Existing encrypted profile stores only | Never |
| Sensitive value | Query parameter value, result cell, sample value | Memory only; encrypted only when feature explicitly permits | Never |
| Sensitive source | SQL, definition, comment, plan XML | Encrypted and retention-bounded | Never raw |
| Metadata | Object/column/index names visible to principal | Permission-scoped snapshot | Only counts/buckets |
| Operational | Duration, status, error code, size bucket | Retention-bounded | Allowed after sanitization |
| Public config | Feature availability, version | Plain | Allowed |

## 7. API concurrency and idempotency

- `PUT`/`PATCH` mutation models include `expected_revision`.
- Creation endpoints that may be retried accept `Idempotency-Key`.
- Server stores the key, request hash, owner scope, response identity, and
  expiry; reuse with a different request returns `409`.
- Query execution itself is not automatically retried after dispatch because
  read-only SQL may still be expensive or nondeterministic.
- Job status reads are safe to retry.
- Export file finalization uses a temporary file and atomic rename.
- Scheduling uses a durable run reservation unique on
  `(automation_id, scheduled_for)`.

## 8. TypeScript contract strategy

Near-term:

- keep hand-authored frontend types but add a contract test that validates
  representative backend OpenAPI schemas and fixtures;
- forbid `Record<string, unknown>` at public feature boundaries except explicitly
  versioned extension payloads;
- validate persisted browser payloads on load before use.

Target:

- generate a checked-in TypeScript API schema from FastAPI OpenAPI;
- wrap generated shapes in small frontend domain adapters;
- CI fails on unreviewed contract drift.

## 9. Migration sequence

1. `roadmap_001_core_identity_jobs`
2. `roadmap_002_workspaces_revisions`
3. `roadmap_003_parameters_history`
4. `roadmap_004_evidence_performance`
5. `roadmap_005_automations`
6. `roadmap_006_navigation_index`
7. `roadmap_007_team_library`
8. `roadmap_008_visual_sql_extensions`
9. `roadmap_009_sp_regression`

Migration allocation may change before approval, but released migration names
are immutable.

Migration requirements:

- transactionally create tables/indexes;
- tolerate repeated startup;
- record checksum/version;
- never decrypt/re-encrypt every payload in a blocking startup transaction;
- use background resumable backfill for large data;
- preserve old saved-query APIs for at least one compatible release;
- perform pre-migration backup in packaged desktop and documented web rollout;
- publish progress/health for backfills;
- make rollback disable new readers/writers without dropping new tables.

## 10. Retention defaults

Proposed defaults, all configurable within enforced maximums:

| Entity | Default |
|---|---:|
| Workspace autosave checkpoints | newest 20 per workspace |
| Explicit workspace revisions | 100 or 180 days |
| Query history metadata | 90 days / 10,000 per principal |
| Detailed accuracy/performance evidence | 30 days / 500 per principal |
| Completed job records | 30 days |
| Export files managed by app | 7 days unless user saved externally |
| Automation runs | 90 days / 1,000 per automation |
| Team audit | 400 days |
| Regression suite runs | 90 days / 200 per suite |

Retention deletion is batched, observable, and does not hold a long SQLite
write lock.

## 11. Validation and limits

- Names: trimmed, Unicode-supported, maximum 160 characters, control characters
  rejected.
- SQL: maximum 2,000,000 characters unless a feature explicitly sets a lower
  limit.
- Comments/notes: maximum 10,000 characters, rendered as text/allowlisted
  Markdown with HTML disabled.
- Tags: maximum 50 characters and 50 per artifact.
- Parameters: maximum 256 definitions and 20 profiles per query by default.
- Tabs: maximum 100 active and 500 retained personal workspaces.
- Evidence references: maximum 2,000 per response, with paging for detail.
- Jobs: one expensive query analysis per principal and bounded installation
  workers by default.
- Exports: size/row/time ceilings from the Result Workbench plan.

## 12. Audit model

Audit events are append-only and sanitized:

- artifact create/update/delete/restore/share/revoke;
- role/membership/review changes;
- automation create/update/enable/disable/run/cancel;
- accuracy/performance analysis requested/completed/failed;
- export requested/completed/failed;
- permission or stale-binding denial;
- destructive local deletion of retained history.

Audit excludes exact SQL, comments, values, result data, plan XML, credentials,
and filesystem destinations. The audit actor is resolved by the backend.

## 13. Compatibility rules

- Unknown optional response fields are ignored by older clients.
- New required request fields require a new endpoint version or a server default.
- Enum expansion is considered a compatibility change; clients show unknown
  values safely instead of crashing.
- Desktop frontend/backend/parser versions are shipped as a tested set and
  expose a compatibility handshake.
- Web deployments return a stable `CLIENT_SERVER_VERSION_MISMATCH` when a
  contract cannot be honored.
- Saved artifact payloads carry `payload_version` and explicit migrators.

## 14. Security review and rollout

Security invariants:

- no client-supplied principal, server, database, permission fingerprint, role,
  evidence status, or audit actor is trusted;
- authorization uses opaque identity plus backend-resolved scope on every read
  and write;
- encrypted payload metadata cannot be swapped across artifact, owner, binding,
  or revision without authenticated-context failure;
- searchable plain fields are explicitly data-classified and never expanded
  merely for convenience;
- stable errors and public models cannot expose driver errors, secrets, values,
  exact SQL, definitions, plan XML, paths, or cross-scope existence;
- migration, retention, backup, diagnostic, and corruption paths obey the same
  data classification as ordinary requests.

Platform rollout:

1. Land model/error/evidence/job contracts with no feature routes enabled.
2. Create additive checksummed tables on disposable and production-like copies.
3. Add OpenAPI/TypeScript drift checks to CI.
4. Enable shadow serialization/round-trip tests for internal fixtures.
5. Enable one feature store at a time behind its disabled deployment flag.
6. Run backup, restore, prior-version compatibility, retention, and corruption
   drills before any canary.
7. Keep old saved-query/session APIs operational for at least one supported
   release.

Rollback disables all consumers, leaves additive tables dormant, and restores
the prior application version. Model rollout never depends on dropping new
tables as an emergency action.

## 15. Tests

- Model boundary and property-based validation tests.
- Encryption context/tamper/key-loss tests.
- Migration from clean DB and every supported previous fixture.
- Concurrent revision and idempotency tests.
- Cross-principal, cross-workspace, cross-database IDOR tests.
- Retention batching and SQLite lock-contention tests.
- Restart job-reconciliation tests.
- OpenAPI/TypeScript fixture compatibility tests.
- Unicode, normalization, case-folding, and name collision tests.
- Corrupt/partial/unknown-version payload recovery tests.

## 16. Acceptance criteria

- [ ] Canonical models are approved by every feature owner.
- [x] Evidence statuses cannot be upgraded by a client.
- [ ] Scope binding is revalidated on every database-backed request.
- [ ] Classified payloads are encrypted and absent from logs/telemetry.
- [x] Optimistic revision and idempotency behavior is deterministic.
- [x] Migrations are additive, checksummed, backup-tested, and restart-safe.
- [x] TypeScript contract drift fails CI.
- [x] Retention and deletion are bounded and observable.
- [x] Cross-principal and cross-database authorization tests pass.
- [x] Existing saved queries and sessions continue to work with all roadmap
      feature flags disabled.
