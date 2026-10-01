# Production reliability and App Center runbook

## Release security gates

The repository release workflows enforce:

- pinned Python dependency auditing and locked frontend/desktop runtime audits;
- a high-confidence source scan for private keys and common production token
  formats, with generated/runtime/dependency directories excluded;
- deterministic CycloneDX 1.5 SBOM generation from the reviewed Python, npm,
  and NuGet manifests, uploaded as a CI artifact;
- CodeQL extended security analysis for Python, JavaScript/TypeScript, and C#;
- an automated Playwright/axe WCAG A/AA scan of the connection entry surface.

The SBOM generator fails on unpinned Python or NuGet dependencies. Automated
accessibility checks supplement rather than replace the required manual
keyboard, zoom, contrast, NVDA, and VoiceOver release matrix.

## Scope and production objective

The Next.js and FastAPI implementation is shared by web and Windows. Electron
only owns OS integration: DPAPI session storage, process supervision, power and
network lifecycle, process metrics, crash recovery, diagnostics, and signed
updates. No SQL business rule is duplicated in the desktop host.

The reliability objective is recovery, not an impossible promise that a process
can never crash:

- backend/parser health is sampled every five seconds and recovery begins after
  three consecutive failures;
- queries and mutations are never automatically replayed;
- renderer recovery recreates the window without restoring workspace contents;
- repeated failures enter Safe Mode;
- the release SLO is at least 99.8% crash-free sessions.

Connection, Feature Settings, and App Center are system workspaces and are always
available. Safe Mode additionally exposes Query Builder in SQL-only mode with a
100-row result ceiling.

## App Center and privacy boundary

App Center contains Overview, My Productivity, Activity Timeline, Background
Tasks, Privacy and Data, and Updates. Health/Performance and Recovery surfaces
are intentionally hidden; the header exposes task progress only.

Analytics is local and isolated by the stable hash of the connected SQL Server
principal. The first-use notice explains collection. A user can pause, resume,
export, or delete their own analytics. Deletion does not remove security mutation
audits, connection profiles, saved queries, or preferences.

Only allow-listed outcomes and measurements are accepted. The event models reject
arbitrary dictionaries, dynamic API paths, unknown event kinds, and oversized
fields. Stored context can include workspace, server, database, object display
name, outcome, correlation ID, duration, and count. It must never include:

- credentials, connection strings, session/resume tokens, or encryption keys;
- SQL source, procedure/view definitions, draft text in telemetry, or parameters;
- mutation filters, assignments, selected keys, or entered values;
- query result rows, profile sample values, keystrokes, or mouse coordinates.

Raw activity and performance records are retained for 90 days. Daily aggregates
are retained for 400 days. Daily idle maintenance applies retention. Telemetry is
best effort: an analytics failure cannot fail the user operation.

Active time is measured from visibility and coarse interaction pulses. A heartbeat
is sent every 30 seconds and five minutes without interaction is idle by default.
Productivity savings are explicitly labelled **Estimated** and use:

`max(0, configured baseline - measured active workflow time)`

The same workflow/object signature cannot receive another credit for 30 minutes.
Users can edit or reset all versioned baselines.

## Workspace recovery defaults off

The supported single Query Builder does not autosave, store, list, or restore
workspace recovery drafts. The legacy workspace-draft API and frontend recovery
dialogs remain absent. Startup drops the two legacy recovery tables, which
permanently purges older encrypted snapshots. The legacy browser-local SP
Builder recovery key is also deleted.

Daily Workspace V3 now has a Phase 1 encrypted persistence/API foundation behind
`DAILY_WORKSPACE_V3_ENABLED=false` and a disabled principal preference. With the
deployment flag off, `/api/workspaces` operations return a backend-enforced
denial and the existing behavior above is unchanged. Enabling the deployment
flag alone does not enable a principal or add an autosave timer/UI.

For controlled internal testing, the V3 API stores only versioned SQL,
document/canvas/editor state, consistency mode, and an optional parameter-profile
reference. It never stores result rows or transient evidence. Restore only
creates a recoverable revision; it does not parse, validate, format, rebind,
contact AI, or execute SQL.

Explicit user saves—such as saved queries and templates—remain separate product
features. Query results, mutation forms, and database values are still never
persisted for recovery.

Result Workbench also defaults off through `RESULT_WORKBENCH_ENABLED=false` and
the disabled `result_workbench` principal preference. Its Phase 1 endpoint
exposes only an owned ephemeral run descriptor: backend-derived source and
scope identity, stable ordinal columns, database-verified SQL types, coverage,
timing, and expiry. It never returns or persists result rows. Truncated runs
report an unknown total and unresolved evidence; only a completely fetched run
is labelled `observed_exact`. Disabling the flag leaves the existing result
grid and `/api/query-runs` behavior unchanged.

The enabled workbench adds client-only loaded filtering, sorting, exact-decimal
aggregates, bounded pivot/chart views, and loaded exports. A full CSV/JSON
export is explicitly labelled as a fresh rerun, requires an immutable workspace
revision, repeats source/scope/database validation, uses one worker and a
managed `RESULT_EXPORT_DIR`, enforces row/cell/byte/disk ceilings, writes
`.tmp`, fsyncs, and atomically replaces the final file. CSV formula prefixes are
neutralized. Cancellation, failure, shutdown, and 15-minute expiry remove
managed artifacts; no partial file is downloadable.

Typed Query Parameters defaults off through `QUERY_PARAMETERS_ENABLED=false`
and the disabled `query_parameters` principal preference. When enabled,
ScriptDOM proves parameter occurrences and owns the marker rewrite; comments,
strings, quoted identifiers, unsupported contexts, missing values, overflow,
ambiguous types, and empty lists fail closed. Structured definitions are
database-validated and converted to typed values before ODBC binding, never
concatenated into SQL. Optional personal profiles are Fernet-encrypted,
principal/server/query/revision scoped, and keep sensitive values out of
history, telemetry, URLs, and browser persistence. Existing literal validation
and execution remain unchanged while the flag is off.

Query Accuracy Gate defaults off through
`QUERY_ACCURACY_GATE_ENABLED=false` and the disabled
`query_accuracy_gate` principal preference. Phase 1 is a static, request-local
preflight over the current parser document, database result description, and
visible catalog metadata. It may identify cross joins, catalog-supported
one-to-many fan-out risk, untrusted relationships, unresolved cardinality, and
declared-grain key coverage. All findings are non-blocking. It executes no
probe, reads or stores no row value, emits no global accuracy score, and never
claims business correctness. Ordinary validation and Run remain unchanged.

Query Performance Lab defaults off through
`QUERY_PERFORMANCE_LAB_ENABLED=false` and the disabled
`query_performance_lab` principal preference. The current rollout performs
permission-aware capability discovery, request-local static preflight, and
internal estimated-plan capture.
It reports AST-proven leading-wildcard literals and explicit cross joins as
non-blocking findings; implicit conversion and index coverage remain
unsupported. Estimated capture is allowed only for connection profiles marked
development, test, or staging. It repeats exact-source/live-database preflight,
uses an owned read-only-intent socket, rechecks the catalog and SHOWPLAN
permission immediately before capture, and closes the socket after success,
error, timeout, or reset failure. `SHOWPLAN_XML` compiles but never executes the
SELECT. Public output contains bounded normalized estimates and structure, not
raw XML, statement text, scalar literals, or rows.
Successful captures are retained in a compressed Fernet-encrypted envelope
containing exact source, normalized plan/capabilities, and static preflight
evidence. Only opaque owner/scope keys, source/plan hashes, bounded counts,
status, environment, and timestamps remain indexable. History defaults to 30
days and 200 runs per principal; scheduled maintenance and capture-time pruning
apply both ceilings. Opaque cursors are encrypted and bound to the requesting
principal/database. Detail/delete/comparison operations repeat that ownership
scope and do not expose exact source.

Estimated comparisons require exact source or a strictly newer revision of the
same workspace. They report provenance-labelled statement/operator/memory
deltas, plan fingerprint changes, warnings, and environment/catalog/revision
differences. Zero, missing, overflow, and incompatible values have explicit
states. Lower estimated cost is never called a verified improvement and no
global score exists.

Actual plans are implemented as a distinct action behind the default-off
`QUERY_PERFORMANCE_ACTUAL_PLAN_ENABLED` operator ceiling. Preflight repeats
current validation, rejects unclassified connections and parameterized source,
displays source/revision/binding/objects and all ceilings, and requires an exact
typed phrase. The resulting token is short-lived and one-use. Capture rechecks
context, catalog, capability, and SHOWPLAN on a fresh read-only-intent socket,
then executes under `STATISTICS XML` while draining no more than the configured
rows/cell size. It retains zero result values, projects literal-free runtime
counters, attempts reset/rollback, and always discards the connection. Actual
captures are request-local and are not mixed into estimated history.

Query Store matching is read-only and permission-aware. It uses the exact
validated SQL only as a bound predicate inside the current database, bounds the
time window, intervals, candidates, and wait categories, and returns historical
aggregates without stored query text or plan XML. A unique exact candidate can
be selected automatically; multiple identities are labelled ambiguous and
require explicit user selection. Query Store aggregates never claim to be the
current run. Ordinary Run remains unchanged.

## Internal health supervision

Health uses `healthy`, `degraded`, `recovering`, `unavailable`, and `unknown`.
FastAPI, ScriptDOM parser, SQLite, SQL Server session, background tasks, frontend,
desktop host, and updater report independent status.

The seven-day score (with a 30-day comparison) is transparent:

- 50 points: crash-free session ratio;
- 20 points: healthy component sample ratio;
- 20 points: API/UI samples within response budgets;
- 10 points: successful automatic recovery ratio.

Health and reliability scoring are not shown in the header or App Center. These
signals remain internal for process supervision, diagnostics, and production
acceptance so hiding the feature does not weaken crash protection.

Every API response receives a correlation ID. New errors use `code`, `message`,
`correlation_id`, `retryable`, `remediation`, and optional safe field errors.
Legacy endpoint behavior remains compatible.

## Query runs, catalogues, and resource ceilings

The original `/api/schema` and `/api/run-query` contracts remain available.
Shared UI uses incremental catalogue search/table-detail endpoints for large
databases and cancellable async query runs:

1. `POST /api/query-runs` validates and starts one bounded read.
2. `GET /api/query-runs/{id}` returns state and timing.
3. `GET /api/query-runs/{id}/pages` returns a bounded page.
4. `DELETE /api/query-runs/{id}` requests cursor cancellation and releases data.

Runs expire after five idle minutes and are interrupted on process restart.
Values are held only in bounded process memory and are never spooled to SQLite.
SQL time is reported separately from application/network overhead. Mutations use
their confirmation-token transaction path and never enter this task system.

Incremental catalogue cache scope includes principal permissions, server,
database, and schema/DDL version. UI shows loaded and total counts separately.
Large-database mode activates at 1,000 objects or 20,000 columns by default.
Virtualized lists, lazy workspaces, request cancellation, stale-response guards,
Web Worker layouts, and inactive-workspace timer suspension protect responsiveness.

Desktop memory limits are dynamic:

- soft: the smaller of 1 GiB or 15% physical RAM;
- critical: the smaller of 1.5 GiB or 25% physical RAM.

Soft pressure releases old results/caches and pauses speculative work. Critical
pressure cancels nonessential work, records an incident, and offers a safe
reload with an explicit unsaved-work warning. A process is not killed solely
because one sample crossed a threshold.

## Background tasks

The shared task registry exposes `queued`, `running`, `cancelling`, `completed`,
`failed`, `cancelled`, and `interrupted`. It stores progress, stage, elapsed time,
estimated remaining time, retryability, and correlation ID.

There are at most two heavy workers per installation and one active task per
principal/database. Schema Explorer refreshes and related long jobs are mirrored
into this registry. Cancellation propagates to the owning job and must close SQL
cursors/file handles. Startup changes unfinished tasks to `interrupted`; only an
explicitly idempotent task may offer retry. Mutations are never tasks.

## Windows self-healing and Safe Mode

Electron supervises backend and parser child processes. Health probes use a
two-second timeout. Restart backoff is 1, 2, 5, then 10 seconds, with no more than
three automatic recovery attempts in five minutes. Parser failure restarts only
the parser; backend failure restores durable session connectivity.

Only idempotent metadata GET requests may be retried after reconnect. Interrupted
reads become stale. A mutation with a lost response is `unknown outcome`; the user
must use its audit/correlation ID to verify the result before starting another
operation.

Safe Mode triggers after:

- three abnormal starts in ten minutes;
- two renderer crashes in five minutes;
- failed SQLite recovery;
- repeated critical memory or GPU incidents.

It disables graph animation, prewarming, automatic heavy layouts and background
workspaces. Its banner states the exact trigger and exposes normal restart and
App Center access; logs remain directly available. Failure counters clear only
after 60 healthy seconds.

The renderer can be recreated at most twice in five minutes. Unresponsive UI
offers Wait, Reload safely, and Diagnostics. Crash reporter storage is local only;
up to ten minidumps or 30 days are retained. Dumps are excluded from support
packages unless separately approved.

## SQLite durability

All stores use the shared connection factory:

- WAL journal mode;
- foreign keys enabled;
- 30-second busy timeout;
- bounded transient-lock retries;
- explicit commit/rollback.

Startup applies additive transactional migrations and `PRAGMA quick_check`.
Managed desktop maintenance creates verified daily, weekly, pre-migration and
pre-update backups with bounded rotation. Corruption recovery stops writers,
quarantines the database, restores the newest compatible verified backup, reruns
migrations/checks, and enters Safe Mode if no verified recovery exists. It never
silently replaces recoverable user data with an empty database.

Web operators must configure their own protected backup directory/schedule or set
`VSB_MANAGED_BACKUP_ENABLED=true` after validating filesystem permissions.

## Diagnostics and support

The application-generated package includes only a manifest, versions, health,
aggregated performance, sanitized incident/migration/update state, and non-secret
configuration keys. The desktop package can also include rotating sanitized logs.
It excludes SQLite, encryption keys, credentials, tokens, SQL, parameters,
filters, values, rows, and crash dumps by default. Paths and Windows usernames are
normalized. The preview/confirmation identifies the included classes before
export.

## Signed update operations

Installed production builds require an HTTPS generic feed whose host is explicitly
allow-listed, an expected Authenticode publisher, and complete Azure Trusted
Signing configuration. Missing configuration fails the production build.
Portable builds never auto-install.

Checks begin 30 seconds after interactive startup, repeat every 24 hours, and can
be manually requested. A downloaded update installs on exit; Restart now requires
a safe activity checkpoint and verified pre-update SQLite backup. Active mutations,
queries, and non-cancellable work block a forced restart. Release metadata supports
5%, 25%, and 100% staging.

Publish `portable-latest.json` beside `latest.yml`. The signed release build
generates it with the portable EXE name, SHA-256, version, and staging percentage.
Portable clients use a stable installation cohort, open only an allow-listed
HTTPS EXE, and never invoke the automatic installer.

Before publishing, retain the prior signed installer and its manifest in the update
channel. A new version is healthy only after renderer, backend, parser, and SQLite
remain stable for 60 seconds. Three failed starts require an operator-tested
rollback offer to that retained installer and restoration of the compatible
pre-update backup.

Required signed-build variables:

- `VSB_UPDATE_FEED_URL`
- `VSB_UPDATE_ALLOWED_HOSTS`
- `VSB_UPDATE_STAGING_PERCENTAGE` (`5`, `25`, or `100`)
- `VSB_AZURE_SIGN_ENDPOINT`, `VSB_AZURE_SIGN_ACCOUNT`,
  `VSB_AZURE_SIGN_PROFILE`, `VSB_AZURE_SIGN_PUBLISHER`
- `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`

## API inventory

App Center:

- `GET/PUT /api/observability/preferences`
- `GET/DELETE /api/observability/my-data`
- `POST /api/observability/events`
- `GET /api/productivity/summary`
- `GET/PUT /api/productivity/baselines`
- `GET /api/activity`
- `GET /api/performance/summary`
- `GET /api/health/details`
- `GET/DELETE /api/tasks[/{task_id}]`
- `POST /api/runtime/incidents` (desktop-authorized)
- `POST /api/diagnostics/export`

Performance data paths:

- `GET /api/catalogue/tables`
- `GET /api/catalogue/table?schema={schema}&table={table}`
- `POST/GET/DELETE /api/query-runs[/{run_id}]`
- `GET /api/query-runs/{run_id}/pages`

## Release acceptance

No artifact is called production-ready solely because unit tests pass. A release
candidate must pass backend, frontend, accessibility, web E2E, Electron unit,
packaged desktop E2E, parser, and live SQL Server integration suites. The signed
candidate must additionally pass clean Windows 10/11 VM install/update/rollback,
publisher/hash verification, staged-feed testing, disk-full/locked/corrupt SQLite,
network/sleep/process-kill chaos, an eight-hour memory soak, and a 24-hour runtime
soak.

CI must fail if sensitive-field scans find any forbidden value, a production EXE
is unsigned, the update host/publisher is wrong, bundle budgets regress, or the
published SLO evidence is missing. Unsigned `-UNSIGNED` artifacts are internal
test builds and must never be promoted.
