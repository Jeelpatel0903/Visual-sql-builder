# Query Builder V2 production runbook

## User workflow

1. Connect with a least-privilege SQL Server account and open **Query Builder**.
2. Build visually or type one `SELECT` in **SQL Workspace**. Comments, formatting, CTEs, scalar functions, window functions, subqueries, and set operations remain source-preserved.
3. Choose **Apply**. Blocking diagnostics must be fixed before Run.
4. Under the default client policy, choose **Fix NOLOCK** when a joined eligible physical source is missing the required hint. The operation patches source spans and does not regenerate the query.
5. Select an additional table-card column to append that projection safely. Use SQL mode for complex expression, join, filter, grouping, set-operation, or derived-source changes, then Apply again.
6. Choose **Validate** to compare the statement with the live database through `sys.sp_describe_first_result_set`, then **Run**.
7. Use **Save as** for a new database/workspace-scoped query. **Save** creates an optimistic revision; **History** can reopen an older source without deleting newer revisions.

### Procedure and view boundary

Query Builder accepts exactly one read-only `SELECT`. Pasted procedure or view definitions receive a blocking diagnostic and never create a Query Builder graph. Use the dedicated **SP Diagram**, **SP Viewer**, and **SP Builder** workspaces for stored-program workflows; their APIs remain separate from Query Builder.

## Accuracy and safety contract

- The original SQL string is the authority. Parsing never reformats it.
- Visual edits use a caller-provided SHA-256 base hash and fail on stale source.
- Execution reparses the exact applied source. Only one read-only `SELECT` is accepted.
- `SELECT INTO`, non-SELECT/additional statements, `OPENROWSET`, `OPENQUERY`, four-part linked-server sources, and `NEXT VALUE FOR` are blocked.
- The client NOLOCK policy traverses all query specifications, including nested queries and all set-operation branches. It requires hints only on joined eligible named physical sources; it does not invent hints for derived/function sources.
- Database validation is authoritative for deployed names, types, and permissions. Runtime-dependent behavior cannot be proven statically and returns a diagnostic/error instead of a guessed success.
- Decimal values are returned as exact text. Dates/times, UUIDs, binary values, and driver-specific scalars are converted to deterministic JSON-safe forms.
- Result truncation is explicit. Every column returned by SQL Server is preserved in ordinal order. Wide results reduce the bounded row count, and oversized individual cells fail with remediation instead of crashing the browser.
- Empty output selection is blocking: Query Builder does not silently substitute `SELECT *`.
- Procedure/view definitions, DDL, DML, and executable statements are blocked before graph creation or execution.

`NOLOCK`/`READUNCOMMITTED` permits dirty, missing, duplicated, or reordered data. This is an engine-level trade-off and conflicts with any promise of transactionally exact results. Keep the mandated client policy as the default only where that trade-off is accepted; use **Exact** mode for correctness-sensitive reports.

## Deployment

Generate and securely retain one Fernet key:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Place it in the root `.env` as `ENCRYPTION_KEY`. Losing or rotating this key without a migration makes stored sessions, connection secrets, and saved-query SQL unreadable. Back up the `app-data` Docker volume and the key through separate protected channels.

Set `ALLOWED_ORIGINS` to the real HTTPS frontend origin. Put TLS, application authentication/SSO, request-size limits, and network access controls at the reverse proxy. Do not expose ports 8000 or 8080 publicly; the browser needs the backend through the controlled gateway, while the parser should remain internal-only.

Use a dedicated read-only SQL principal for normal Query Builder users. Grant only access needed for selected data plus metadata validation; do not grant `db_owner`, DML, `EXECUTE`, linked-server, or ad-hoc distributed-query permissions.

Start the stack:

```powershell
docker compose up --build -d
docker compose ps
```

All images include health checks, and Compose waits for parser health before backend readiness and backend health before frontend startup.

Daily Workspace V3's additive tables and API contracts may be present in the
same build, but `DAILY_WORKSPACE_V3_ENABLED` defaults off. In that state the
current single Query Builder and saved-query paths are unchanged, V3 routes are
denied by the backend, and no V3 autosave or recovery UI is mounted.

Result Workbench may also be present, but
`RESULT_WORKBENCH_ENABLED` defaults off and the principal preference defaults
disabled. When both are enabled for internal testing, new query runs capture
database-verified output metadata and backend-resolved binding/context
identity. `GET /api/results/{run_id}/descriptor` returns metadata and coverage
only; rows continue through the bounded in-memory `/api/query-runs` pages. The
workbench adds loaded-only filter/sort/aggregate/pivot/chart tools and exports.
Full CSV/JSON is a separately labelled fresh rerun of an immutable workspace
revision with current validation/scope checks, one worker, hard ceilings,
formula neutralization, atomic finalization, cancellation, and partial cleanup.

Typed Query Parameters may be present, but
`QUERY_PARAMETERS_ENABLED` and its principal preference both default off.
When enabled, ScriptDOM discovers exact occurrences and owns the semantic
marker rewrite. Strict definitions and request-local values are type/range/
null/list validated, database-described, and bound through ODBC without SQL
concatenation. Empty lists fail closed. Optional personal parameter profiles
are encrypted and revision-bound; runtime values never enter history,
telemetry, URLs, or browser persistence.

Query Accuracy Gate's preflight contract may be present, but
`QUERY_ACCURACY_GATE_ENABLED` and its principal preference both default off.
When enabled for internal testing,
`POST /api/query-accuracy/preflight` revalidates the exact source and returns
evidence-labelled static findings from parser and visible catalog metadata.
The mounted panel never runs an observation automatically. With the additional
operator-default-off `QUERY_ACCURACY_OBSERVATION_ENABLED` policy,
development/test/staging users may separately select exact mode, declare a
grain, review resource/privacy limits, and type an exact confirmation phrase.
One provider-owned aggregate-only asynchronous probe then returns total,
distinct-grain, duplicate, NULL-grain, excess-row, and maximum-multiplicity
counts. It has a hard timeout, bounded worker capacity, cancellation, rollback,
single-use tokens, and principal/database ownership. Source SQL, row values,
and example keys are not returned or retained. Remediation, blocking policy,
sampled inference, and global scores remain unavailable.

Query Performance Lab's capability/static-preflight contract may be present,
but `QUERY_PERFORMANCE_LAB_ENABLED` and its principal preference both default
off. When enabled for internal testing,
`GET /api/query-performance/capabilities` distinguishes engine permission,
implementation state, operator policy, and exact limits.
`POST /api/query-performance/preflight` revalidates the exact source and emits
non-blocking findings only for AST-proven leading-wildcard literals and
explicit cross joins. For profiles classified as development, test, or
staging, `POST /api/query-performance/estimated-plan` repeats that preflight,
opens an owned read-only-intent connection, rechecks scope/catalog/SHOWPLAN,
and compiles the SELECT under `SHOWPLAN_XML`. The query is not executed. The
socket is reset when possible and always discarded; public output includes
bounded normalized estimates but no raw XML, statement text, predicate
literals, or result rows. Production/unclassified estimated capture remains
unavailable. Actual capture is a separate operator-default-off action using an
exact preflight, typed phrase, one-use token, fresh read-only-intent connection,
hard row/cell/timeout/plan ceilings, literal-free runtime counters, and zero
retained values. Query Store exact-text matching returns only bounded
historical runtime/wait aggregates; ambiguous identities never auto-link.
Successful estimated captures are retained as encrypted,
principal/database-scoped history with 30-day/200-run defaults. History detail
returns normalized evidence but never exact SQL. Comparison requires identical
source or strictly increasing revisions of the same workspace, preserves both
captures, and reports explicit selected-estimate, operator, warning, and
context deltas. It supplies no global score and never treats lower estimated
cost as verified improvement. The evidence-labelled panel exposes these
explicit actions and no performance path alters ordinary Validate/Run.

## Acceptance gate

Run before every release:

```powershell
cd backend
.venv\Scripts\python.exe -m pytest -q

cd ..\tsql-parser.tests
dotnet test

cd ..\frontend
npm test
npx tsc --noEmit
npm run build
npx playwright test e2e/query-builder-v2.spec.ts
npm audit
```

On a production-like SQL Server clone, additionally verify:

- manual SQL with comments and representative business functions round-trips byte-for-byte after Apply;
- every join in CTE/subquery/UNION scenarios receives or requires the client-approved NOLOCK behavior;
- syntax, missing-object, permission, timeout, session-expiry, parser-down, and database-down errors remain actionable and include an `X-Correlation-ID`;
- row, grid-cell, payload, individual-cell, wide-column, and timeout behavior matches the documented contract;
- saved-query database/workspace isolation, encrypted storage, revision conflicts, history restore, backup, and recovery;
- concurrent Run/Validate requests on the same session do not overlap the pyodbc connection;
- an SP with CTEs, temp tables, several result paths, and nullable joins remains analyzable in the dedicated SP Viewer/Diagram, while the same definition is rejected by Query Builder;
- the SQL account cannot perform write/DDL/EXEC operations even outside this application.

Roll back by deploying the previous known-good images together. Database additions are backward-compatible tables, so a code rollback does not require dropping saved-query data. Never delete or rewrite the SQLite volume during rollback.

## Known visual boundaries

The SQL editor supports arbitrary valid read-only expressions, but not every T-SQL construct has a lossless visual editing operation. Complex projections are displayed as source-locked. Join/filter/group/sort/set-operation/derived-source edits on imported SQL must be made in SQL mode. This is deliberate: unsupported visual changes are blocked rather than silently rewriting or dropping SQL.
