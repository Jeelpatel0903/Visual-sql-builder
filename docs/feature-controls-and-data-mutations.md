# Feature controls and Query Builder data changes

The web and Windows applications use the same Next.js feature state and FastAPI
authorization services. The desktop host does not contain a second copy of this
business logic.

## Feature preferences

The connected SQL Server login is the application identity. FastAPI resolves
the server name, login name, database user, and login SID from the live session,
then derives a stable server-scoped user key. SQLite stores preferences under
that key; passwords, connection strings, and login SIDs are not stored in the
preference table.

The defaults are:

| Workspace | Default |
|---|---|
| Query Builder | Enabled |
| SP Diagram | Enabled |
| SP Viewer | Enabled |
| SP Builder | Disabled |
| Stored Procedure Profiler | Enabled |
| Schema Explorer | Disabled |
| Insights | Disabled |
| Daily Workspace V3 | Not exposed unless its deployment flag is on; then disabled |
| Result Workbench | Not exposed unless its deployment flag is on; then disabled |
| Typed Query Parameters | Not exposed unless its deployment flag is on; then disabled |
| Query Accuracy Gate | Not exposed unless its deployment flag is on; then disabled |
| Query Performance Lab | Not exposed unless its deployment flag is on; then disabled |

Connection and Feature Settings are system tabs and cannot be disabled.
Deployment availability is applied after the user preference, so an unavailable
feature cannot be enabled from the UI or API. Navigation state, URL/deep links,
lazy workspace rendering, and session-bound APIs all use the effective setting.
Changing principals resets client feature state before the new preferences are
loaded.

Endpoints:

- `GET /api/features/preferences`
- `PUT /api/features/preferences`

Both require `X-Database-Session`. Connect and resume responses also include
optional `user` and `features` fields for clients that can consume them.
`daily_workspace_v3`, `result_workbench`, `query_parameters`, and
`query_accuracy_gate`, and `query_performance_lab` are omitted entirely while
their deployment flags are false, preventing a principal from pre-enabling a
future rollout. When
available, every `/api/workspaces`, `/api/results/{run_id}/descriptor`,
`/api/query-parameters`, `/api/query-accuracy`, and
`/api/query-performance` request rechecks the effective setting on the
backend. These rollout capability preferences do not own Query Builder
navigation.

Query Accuracy Gate starts with `POST /api/query-accuracy/preflight`. It
requires a current source hash and successful live database validation, then
evaluates parser structure and visible key/foreign-key metadata without
executing the query. When the separate observation policy is enabled,
development/test/staging users can explicitly request one exact covered-grain
probe. The preflight must prove a losslessly parsed read-only SELECT with safe,
unambiguous output identifiers and exact consistency. A typed phrase creates
a short-lived one-use token; `POST /api/query-accuracy/runs` then starts a
bounded asynchronous provider-owned aggregate query. Status/report and
cancellation are owner- and database-scoped. The public result contains six
counts and exact coverage but no source SQL, row keys, or row values.
Unsupported semantics remain unresolved and ordinary Query Builder Run
behavior is unchanged.

Query Performance Lab's current rollout surfaces are
`GET /api/query-performance/capabilities` and
`POST /api/query-performance/preflight`, plus the internal-only
`POST /api/query-performance/estimated-plan`. Capabilities report engine,
permission, implementation, operator policy, and exact resource ceilings as
separate fields. Preflight requires the current source hash and successful
live database validation, then reports only AST-proven leading-wildcard
literal and explicit-cross-join findings. Implicit-conversion and index
coverage checks are explicitly `not_supported`. Estimated capture is denied
for production and unclassified connections. In development, test, or staging
it repeats preflight, opens a short-lived read-only-intent connection, rechecks
database/catalog/SHOWPLAN state on that socket, enables `SHOWPLAN_XML`, and
always attempts reset and discards the socket. The normalized response omits
raw XML, statement text, predicate literals, and result rows. Nothing is
persisted outside encrypted Query Performance history and ordinary Query
Builder Run behavior is unchanged. Successful captures retain encrypted exact
source, normalized plan/capabilities, and static preflight evidence under the
current principal/database scope. `GET /api/query-performance/runs`,
`GET/DELETE /api/query-performance/runs/{capture_id}`, and
`POST /api/query-performance/comparisons` enforce that ownership. Comparisons
require exact source or a strictly newer revision of the same workspace, keep
both baselines immutable, handle zero/missing values explicitly, and never
return a global score or verified-improvement claim.

## Data changes

Query Builder's **Data changes** dialog supports one physical table at a time.
It obtains catalog-resolved column/key metadata and effective `SELECT`,
`UPDATE`, and `DELETE` permissions before showing a record preview.

An operation must target either:

- one to 200 selected preview records using a primary or non-null unique key,
  including composite keys; or
- at least one complete, typed filter predicate.

UPDATE excludes identity, computed, generated, and rowversion columns. DELETE
never permits an empty `WHERE`. UI validation is repeated by FastAPI for NULL,
length, numeric range/precision/scale, boolean, date/time, UUID, and binary
values.

The workflow is deliberately two-phase:

1. `/api/data-mutations/preview` resolves identifiers from the catalog, builds
   bound-parameter SQL, counts exact matches, and returns a readable `@p1`
   preview plus a five-minute confirmation token.
2. `/api/data-mutations/execute` binds the token to the principal, database
   session, normalized request, and preview count. It rechecks metadata,
   permissions, and the locked match count, consumes the token once, and
   executes in a transaction. Changed counts return `409`; no mutation is
   committed.

Endpoints:

- `GET /api/data-mutations/capabilities`
- `POST /api/data-mutations/rows`
- `POST /api/data-mutations/preview`
- `POST /api/data-mutations/execute`

Identifiers are bracket-quoted only after an exact catalog lookup. User values
are never interpolated into executable SQL. SQL Server remains the final
authorization authority.

Successful, failed, and denied attempts write structured SQLite audit records
with principal display/key, server/database/table, operation, status, affected
count, timestamp, and correlation ID. The audit schema has no fields for
values, filters, SQL text, passwords, or credentials.

After success the mutation preview grid refreshes. An existing applied result
query is validated and rerun through the normal Query Builder execution path.
If its SQL draft changed or refresh fails, the previous grid is retained and
marked stale.

## Canvas behavior

Schema search results can be checked and added as one atomic selection.
Canonical `schema.table` duplicates are skipped. New cards are placed on a
deterministic grid to the right of current bounds; existing node positions,
joins, selected columns, SQL, and results are preserved. Single-table drag/drop
remains available for deliberate self joins.

Join edges use card-relative proxy handles. A visible joined column is aligned
with its row; an off-screen row is clamped to the nearest visible table
boundary with a compact indicator. Composite anchors are spaced at a clamped
boundary. Measurements and React Flow node-internal refreshes are batched with
`requestAnimationFrame` across scroll, search, resize, drag, layout, pan, and
zoom events.

## Operational notes

- Preference, confirmation, and audit tables are additive
  `CREATE TABLE IF NOT EXISTS` SQLite objects. Target SQL Server schemas are not
  changed.
- Confirmation tokens expire after five minutes and cannot be replayed.
- Use least-privilege SQL Server grants. Application checks supplement, but do
  not replace, SQL Server authorization.
- SQL Server integration tests require a configured test database and remain
  opt-in; unit and mocked browser suites do not require production credentials.
