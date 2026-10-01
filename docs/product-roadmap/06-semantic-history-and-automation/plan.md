# Semantic History and Automation plan

Status: Proposed  
Deployment flags: `QUERY_HISTORY_V2_ENABLED=false`,
`QUERY_AUTOMATION_ENABLED=false`  
Principal preferences: `query_history_v2`, `query_automation`  
Owner: Query lifecycle and background tasks  
Plan version: 1.0

## 1. Outcome

Make daily query work searchable, comparable, recoverable, and repeatable:

- encrypted server-side query execution history;
- semantic and text revision comparison;
- one-click reopen/restore into a new workspace;
- reusable read-only tasks;
- bounded scheduled query exports in supported always-on environments.

History and automation share query identity but have separate flags. History can
ship without scheduling.

## 2. Current baseline and gap

Current product has:

- browser-local recent Query Builder executions;
- browser-local visual templates;
- encrypted database/workspace-scoped saved queries with revision history;
- revision open but no structured semantic query diff;
- internal background tasks for application work;
- no user-defined reusable/scheduled read-only query task.

This plan moves durable history to principal-scoped encrypted backend storage
and builds automation only on reviewed saved artifacts and typed parameter
profiles.

## 3. Goals

- Find a previous query by time, status, database, duration/row bucket, saved
  artifact, or structural feature.
- Compare exact source and semantic query structure.
- Restore safely without overwriting current work.
- Save reusable read-only task definitions and run on demand.
- Schedule bounded exports where the backend/desktop scheduler is reliably
  available.
- Prevent duplicate, stale, unauthorized, or mutation-capable runs.

## 4. Non-goals

- Retaining result rows in history.
- Search over raw parameter values.
- Automatic semantic merge.
- Unattended DML/DDL/EXEC.
- Arbitrary scripts, shell commands, URLs, email, Slack, or cloud destinations.
- Guaranteeing schedules when the desktop/service is not running unless the
  approved OS scheduler integration is installed.
- Distributed enterprise job orchestration in V1.

## 5. History functional requirements

### Capture

- `HIS-FR-001`: Record accepted execution attempt, start/finish, status,
  sanitized error code, duration bucket/exact encrypted detail as approved, row
  count/truncation, result-shape hash, source identity, binding, workspace/saved
  query revision, and parameter-profile reference.
- `HIS-FR-002`: Exact SQL history is encrypted and controlled by a privacy
  preference; metadata-only history remains useful when disabled.
- `HIS-FR-003`: Never retain result rows or raw parameter values.
- `HIS-FR-004`: Cancelled, timed-out, blocked, validation-failed, and successful
  attempts are distinct.
- `HIS-FR-005`: History capture failure never changes query execution outcome;
  it emits an operational warning/metric.

### Search and browse

- `HIS-FR-010`: Search/filter by date range, server/database, environment,
  status/error, duration/rows buckets, workspace/saved artifact, exact text
  search when owner permits decryption, and normalized query shape.
- `HIS-FR-011`: Cursor pagination and retention-aware totals.
- `HIS-FR-012`: Group repeated structural queries without claiming semantic
  equivalence.
- `HIS-FR-013`: History entry shows exact binding/revision/time and whether
  current schema/binding can still validate it.
- `HIS-FR-014`: Reopen creates a new or selected workspace dirty draft, clears
  results, reparses, and requires current validation.
- `HIS-FR-015`: Delete one/range/all personal history with explicit confirmation
  and audit metadata; team audit is separate.

### Semantic diff

- `HIS-FR-020`: Always provide line/token text diff for decryptable owner source.
- `HIS-FR-021`: Parser semantic diff compares statement/source nodes, aliases,
  joins/predicates/types, projections/order, filters, grouping, TOP/DISTINCT,
  set branches, parameters, consistency mode, and supported expression trees.
- `HIS-FR-022`: Changes are classified added/removed/modified/moved/unresolved
  with both source spans and stable node identity where available.
- `HIS-FR-023`: Alias-only/format-only changes are distinguished from structural
  changes when deterministically proven.
- `HIS-FR-024`: The diff never labels two queries equivalent unless the approved
  narrow equivalence rules prove it; otherwise use "no supported semantic change
  detected."
- `HIS-FR-025`: Restore old revision creates a new current revision through
  optimistic concurrency or opens as a copy; no history is rewritten.

### Migration

- `HIS-FR-030`: Browser-local history/template import is explicit, one-time,
  validates payloads, encrypts server-side, and shows imported/skipped counts.
- `HIS-FR-031`: Import never sends raw history to telemetry/logs and never
  deletes browser data until user confirms successful migration.

## 6. Automation functional requirements

### Definition

- `AUT-FR-001`: Automation references an approved saved query/team revision,
  typed parameter-profile revision, export profile, binding profile, schedule,
  limits, and owner.
- `AUT-FR-002`: Raw arbitrary SQL is not embedded separately in the task;
  immutable run snapshot records exact referenced revisions.
- `AUT-FR-003`: Task states: draft, enabled, paused, disabled_by_policy,
  needs_rebind, needs_profile_review, retired.
- `AUT-FR-004`: Preflight displays source/binding/environment, objects, result
  shape, parameters completeness, output destination, schedule/timezone, limits,
  permissions, and current validation.
- `AUT-FR-005`: Production tasks are disabled by default and require separate
  deployment policy and role.

### On-demand reusable tasks

- `AUT-FR-010`: User can Run now after current preflight.
- `AUT-FR-011`: Run reservation plus idempotency prevents accidental duplicate
  dispatch.
- `AUT-FR-012`: Run stages: reserved, connecting, validating, executing,
  exporting, finalizing, succeeded/partial/failed/cancelled.
- `AUT-FR-013`: Result rows stream directly to the approved export; they are not
  stored in automation history or ordinary SQLite.
- `AUT-FR-014`: User sees progress, output metadata, expiry/path policy, and
  sanitized failure.

### Scheduling

- `AUT-FR-020`: Support one-time and recurring schedules using a structured
  schedule model; cron text may be imported only after deterministic parsing.
- `AUT-FR-021`: Timezone is IANA/Windows-mapped, stored explicitly, and UI
  previews next runs across daylight-saving transitions.
- `AUT-FR-022`: Misfire policy is explicit: skip, run once when available, or
  pause for review. Catch-up never dispatches an unbounded backlog.
- `AUT-FR-023`: Concurrency policy is explicit: forbid overlap (default), queue
  one, or skip while running.
- `AUT-FR-024`: Durable uniqueness on `(automation_id, scheduled_for)` prevents
  duplicate runs after restart/clock changes.
- `AUT-FR-025`: Editing a task does not mutate already reserved run snapshots.
- `AUT-FR-026`: Clock rollback/forward and DST ambiguity tests are mandatory.

### Runtime environments

- `AUT-FR-030`: Web/Docker scheduling is available only while an approved
  always-on backend and durable SQLite volume are operating.
- `AUT-FR-031`: Packaged desktop V1 supports Run now while open. Closed-app
  scheduling requires a separately installed/signed OS scheduler entry that
  launches a headless task runner.
- `AUT-FR-032`: Desktop OS task setup displays credentials/profile/key
  prerequisites, uninstall/revoke, and last health check.
- `AUT-FR-033`: If reliable closed-app prerequisites are absent, UI states
  "Runs only while Visual SQL Builder is running"; it never implies otherwise.

### Revalidation and outputs

- `AUT-FR-040`: Every run reconnects through the current saved connection
  profile, re-resolves principal/binding/environment, and applies current
  feature/role/policy.
- `AUT-FR-041`: Reparse one read-only SELECT, validate parameters and result
  shape, check schema/catalog change, and enforce current limits before execute.
- `AUT-FR-042`: Changed query/profile/schema/permission can pause the task for
  review; user chooses strict or compatible-change policy within operator bounds.
- `AUT-FR-043`: Allowed outputs in V1: managed local server/desktop directory
  with CSV, JSON, Markdown, or XLSX after Result Workbench approval.
- `AUT-FR-044`: Filenames derive from sanitized templates with allowlisted time,
  task, and run variables; no arbitrary paths.
- `AUT-FR-045`: Atomic temp/final file, restrictive permissions, overwrite
  policy, size/retention cleanup, and formula injection controls are mandatory.
- `AUT-FR-046`: Email/cloud/network destinations are out of scope until separate
  credential, SSRF, delivery, and audit plans are approved.

## 7. Architecture

### History

- `routers/query_history.py`
- `services/query_history_service.py`
- `services/query_diff_service.py`
- `database/query_history_store.py`
- `models/query_history.py`

Parser service adds a versioned semantic-diff operation over two independently
parsed sources.

### Automation

- `routers/automations.py`
- `services/automation/manager.py`
- `services/automation/scheduler.py`
- `services/automation/preflight.py`
- `services/automation/runner.py`
- `services/automation/export.py`
- `database/automation_store.py`
- `models/automation.py`
- optional signed desktop headless entry point after separate packaging review.

Reuse:

- saved query revisions, workspace identity, typed parameters;
- Query Builder read-only validation and query run streaming;
- Result Workbench export profiles;
- runtime background task model, worker limits, backup/maintenance;
- connection profiles and encryption.

## 8. Data models

History uses shared `roadmap_query_history`.

`SemanticDiff`:

```text
left/right source identity and analyzer version,
text hunks,
semantic changes[{kind, category, before/after, spans, evidence_status}],
coverage{supported_nodes, unresolved_nodes},
summary without equivalence claim
```

`AutomationDefinition`:

```text
id/revision/owner/role,
query_artifact_id/revision,
parameter_profile_id/revision,
export_profile_id/revision,
connection_profile_id,
expected binding/environment,
schedule/timezone/misfire/concurrency,
limits/retention,
status/last_preflight,
created/updated
```

`AutomationRun` stores immutable referenced revisions, status, sanitized
metrics, output artifact metadata, and audit; not values or rows.

## 9. API

History:

- `GET /api/query-history`
- `GET /api/query-history/{id}`
- `DELETE /api/query-history/{id}`
- `POST /api/query-history/delete-range`
- `POST /api/query-history/{id}/reopen`
- `POST /api/query-history/diff`
- `POST /api/query-history/migrate-browser`

Automation:

- `GET/POST /api/automations`
- `GET/PUT/DELETE /api/automations/{id}`
- `POST /api/automations/{id}/preflight`
- `POST /api/automations/{id}/enable|pause|run`
- `GET /api/automations/{id}/runs`
- `GET/DELETE /api/automations/runs/{run_id}`
- `GET /api/automations/runs/{run_id}/events`
- `GET /api/automations/runtime-capabilities`

## 10. Accuracy and safety

- History status reflects the original run, but reopening always revalidates.
- Normalized shape groups candidates, not semantic equivalents.
- Semantic diff reports coverage and unresolved nodes.
- Automation run identity freezes artifact/profile/export revisions.
- Every scheduled run is a new observation; previous success does not authorize
  or validate it.
- Output row count may be unknown until stream completion; partial files never
  become final.
- Exact schedule guarantees are not made for unavailable desktops/services.

## 11. Security and privacy

- Exact history SQL is encrypted and preference-controlled.
- No parameter values or rows in history/search/audit.
- Search decrypts only owner-scoped bounded candidates or uses approved
  normalized metadata; avoid plaintext full-text SQL indexes.
- Automation can reference encrypted saved connection/profile data but never
  exports credentials to OS scheduler arguments/environment.
- Headless runner receives only opaque task ID and uses protected local backend
  storage/token.
- Managed output roots prevent traversal/symlink escapes and unsafe overwrite.
- Team automations require separate role and do not inherit commenters'
  permissions.
- Production enable/disable is audited.

## 12. Limits and performance

History defaults:

- 90 days/10,000 entries/principal;
- 100 entries/page;
- semantic diff source max 2 MB each and parser timeout;
- bounded decrypt/search candidates.

Automation defaults:

- 50 tasks/principal, 10 enabled;
- one active run/principal, bounded installation workers;
- minimum recurring interval 15 minutes;
- maximum one queued overlap;
- query/export timeout/row/byte ceilings from Result Workbench/operator;
- output retention seven days in managed storage.

Scheduler wakes from persisted next-run index, not a scan of all rows.

## 13. Failure and recovery

- History write failure does not fail a successful query.
- Semantic parser mismatch shows text diff plus unresolved semantic diff.
- Scheduler restart recomputes next run under explicit misfire policy.
- Reserved run is unique and terminal states are reconciled.
- Connection/profile/password/key failure pauses task after configured repeated
  failures and alerts owner locally.
- Changed environment to production cannot inherit non-production enablement.
- Disk full/cleanup error stops new exports before unsafe exhaustion.
- Feature disable pauses schedules, cancels queued jobs, and drains/cancels
  running read/export work safely.

## 14. Observability

Sanitized:

- history capture/search/reopen/diff/delete/migration counts and latency;
- semantic change category/coverage, not SQL;
- automation state/run/misfire/duplicate-prevented/timeout/cancel/cleanup;
- schedule delay and queue-age buckets;
- output format/size/row buckets;
- pause reason and capability.

No names, SQL, parameters, paths, values, or result data.

## 15. Tests

History:

- every run outcome and truncation;
- privacy preference and encryption;
- search filters/retention/pagination;
- browser migration invalid/duplicate/partial;
- semantic diff formatting/alias/structural/unsupported cases;
- restore/reopen/stale schema/database.

Automation:

- source/parameter/export revision freeze;
- read-only parser adversarial corpus;
- timezones/DST/clock changes/misfires/overlap;
- restart between reservation/stages/finalization;
- duplicate dispatch prevention;
- connection/permission/schema/environment changes;
- cancellation and temp-file cleanup;
- path traversal/symlink/reserved filenames/formula injection/disk full;
- desktop open-only messaging and optional OS runner install/uninstall;
- production policy denial;
- cross-principal IDOR;
- long soak with many tasks and bounded workers.

## 16. Rollout

1. History metadata capture.
2. Encrypted SQL history/search/reopen.
3. Semantic diff/revision restore.
4. Browser migration.
5. Automation definitions and Run now in non-production.
6. Always-on web/Docker scheduling.
7. Desktop open-app scheduling.
8. Optional signed OS scheduler integration after separate review.
9. Production read-only scheduling only after canary.

Rollback disables capture/scheduler, pauses tasks, cancels safe work, cleans temp
files, and retains encrypted history/definitions. Existing saved-query
revisions remain independent.

The final compatibility matrix keeps the pre-roadmap browser-local history
store independent of both roadmap flags, and its read/write regression passes
with `query_history_v2` and `query_automation` unavailable. Personal saved
query create/open/update compatibility is covered separately by the
flag-on/flag-off Daily Workspace regression.

## 17. Acceptance criteria

- [x] No result rows or parameter values enter history or automation records.
- [x] Reopen/restore never executes and always uses current validation.
- [x] Semantic diff states coverage and never overclaims equivalence.
- [x] Automation executes only frozen, current, read-only validated artifacts.
- [x] Duplicate scheduled runs are prevented across restart/DST/clock tests.
- [x] Closed-app scheduling claims match actual runtime capability.
- [x] Output path, formula injection, atomic file, cleanup, and disk controls pass.
- [x] Production policy and cross-principal authorization pass.
- [x] Scheduler disable/rollback drill leaves no new dispatch.
- [x] Existing browser history and saved queries remain usable with flags off.
