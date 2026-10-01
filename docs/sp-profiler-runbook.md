# Stored Procedure Profiler runbook

## Scope and safety contract

The profiler supports SQL Server 2019/2022, Azure SQL Database, and Azure SQL
Managed Instance. It is additive: the existing SP Viewer, SP Diagram, Query
Builder, and `/api/sp/execute` remain independent. The profiler is available and
enabled by default on web, Docker, and Windows desktop builds. Disable both
deployment flags to remove profiler availability without deleting history:

```text
SP_PROFILER_ENABLED=false
NEXT_PUBLIC_SP_PROFILER_ENABLED=false
```

Every connection profile and resumed session has one of `development`, `test`,
`staging`, `production`, or `unclassified`. Migrated profiles are
`unclassified`, and cannot profile until a user classifies them.

Preflight is mandatory. Its signed request expires and is bound to the SQL
principal, opaque database session, server, database, environment, source hash,
parameters, transaction mode, and requested capture tier. Catalog definitions
are hashed again on a separate connection immediately before execution.
Production commit requires:

- `SP_PROFILER_ALLOW_COMMIT=true`;
- a `profiler_operator` or `profiler_admin` role;
- a single-use approval; and
- the exact phrase `PRODUCTION <database> <procedure>`.

Production defaults to an enclosing rollback. Preflight removes that choice
when ScriptDOM finds transaction control or effects for which rollback cannot
be guaranteed, including external/linked-server activity, unsafe dynamic SQL,
mail, or Service Broker. No result-row value is retained.

## Rollout

1. Back up the SQLite application database and encryption key using the existing
   managed maintenance flow.
2. Deploy the default-enabled profiler build. Startup applies only additive,
   idempotent tables and connection-environment columns. Set both flags to
   `false` only when an emergency rollback must hide and block the feature.
3. Set `PROFILER_ADMIN_PRINCIPALS` to comma-separated SQL login SID identity
   keys or login names. Restart and verify Feature Settings shows the intended
   bootstrap administrators.
4. Confirm the backend and frontend profiler flags remain `true` in development.
   Classify test profiles and verify the default-enabled principal preference.
5. Validate Basic and Plan tiers on a restored non-production database. Then
   grant only the additional permissions needed for Observed or Full.
6. Run the live matrix below on SQL Server 2019 and 2022 and the Azure staging
   targets. Review downgrade explanations, capture overhead, and cleanup audit.
7. Canary production in rollback mode. Leave committed profiling disabled
   unless the operational owner explicitly approves it.

Feature Settings never grants SQL Server permissions. Deployment flags and the
connected login's effective database/server permissions are hard ceilings.

## Capability tiers

| Tier | Additional SQL permission/capability |
|---|---|
| Basic | Procedure `EXECUTE` and ordinary connection access |
| Plan | Database `SHOWPLAN`; uses connection-local `SET STATISTICS XML` |
| Observed | Performance-state access for bounded DMV sampling |
| Full | Event-session permission; one run per server by default |

SQL Server 2022 can use `VIEW SERVER PERFORMANCE STATE` or
`VIEW DATABASE PERFORMANCE STATE`; compatible state permissions are detected
for older targets. Azure SQL Database uses database-scoped Extended Event
sessions and `ALTER ANY DATABASE EVENT SESSION`. SQL Server and Managed
Instance use server-scoped sessions and `ALTER ANY EVENT SESSION`.

The provider selects the highest permitted tier unless the user requests a
lower-overhead tier. Preflight lists every downgrade before a run can start.
Actual plans come from session-local `STATISTICS XML`; the profiler does not
enable global post-execution showplan.

SHOWPLAN normalization is implemented by the shared, non-executing
`services/query_plan` parser used by the Query Performance roadmap. This
extraction does not alter profiler capture tiers, connection state, public
models, persistence, findings, or exports. Oversized and malformed plans retain
the existing partial-run behavior, while parser diagnostics remain internal to
the shared boundary.

## Draft definitions

Pasted and client-read `.sql` definitions are decoded and limited to 2,000,000
characters on both client and server. ScriptDOM must parse exactly one
compatible procedure definition. The parser rewrites only its name and
resolvable static self-calls to a unique local temporary procedure and returns
an offset map to the original source. The object exists only on the dedicated
connection and is never deployed.

Reject drafts that depend on module signing, ownership-chain equivalence,
`EXECUTE AS`, native/CLR modules, or dynamic self-reference. Even accepted
drafts are labelled with fidelity warnings because temporary procedure
security and plan-cache identity can differ from deployed modules. See
[Microsoft's temporary procedure contract](https://learn.microsoft.com/en-us/sql/t-sql/statements/create-procedure-transact-sql?view=sql-server-ver17).

## Runtime, cancellation, and recovery

Each run owns a dedicated, application-named ODBC connection with pinned server
and database identity. The worker applies its hard query timeout, calls
`cursor.cancel()` on cancellation, rolls back cleanup where possible, and
closes the connection. Result sets are drained in batches of 512 to count rows
and finish server execution; values are discarded. Server ODBC-call time and
client drain time are stored separately.

`SP_PROFILER_ALLOW_TERMINATE=false` is the default. When explicitly enabled,
the cancellation fallback opens a separate connection and issues `KILL` only
after the target still matches the recorded integer SPID, exact profiler
application name, server, and database. A mismatch or missing performance-state
permission results in no termination and an audit record.

Full capture creates a random `vsbp_<24 hex>` non-startup event session with an
exact profiler SPID predicate. Available events, actions, and fields are
discovered at runtime. A `finally` path stops and drops the session. Ownership
is persisted before execution so startup recovery can drop only exact resources
created by this application.

On backend restart, queued/running/cancelling records become `interrupted`.
Existing events, plans, and operations remain available and are marked partial;
the SQL call is never reported as resumed. Failed, cancelled, and timed-out
runs also persist defensible evidence collected before termination.

If cleanup is questioned:

1. Check profiler run audit and `profiler_capture_resources` for a pending exact
   resource name.
2. Confirm the recorded server, database, scope, and session identity.
3. Restart the backend to invoke ownership-scoped cleanup.
4. Do not use wildcard event-session deletion. Escalate manual cleanup only
   after the exact name and target are independently verified.

## Data protection and retention

SQL source, plan XML/operator object names, masked parameter metadata, and notes
are compressed and Fernet-encrypted in SQLite. Parameter display values are
masked and equality uses a keyed fingerprint; values cannot be recovered from
history. Credentials, connection strings, and result rows are not stored in
profiler tables or SSE events.

History is scoped to SQL login SID identity plus server/database/environment,
with cascading run deletion. Cleanup runs hourly and applies the 30-day and
200-run defaults. Export and deletion require operator/admin role. CSV, JSON,
XLSX, and PDF exports remain bounded; raw `.sqlplan` export requires the same
role.

## Interpretation

Metric values always include value/unit, provenance, scope, precision, and an
unavailable reason when absent. Parser-only statements are `not observed`;
they are not presented as skipped or executed without runtime proof. Nested and
parallel intervals are unioned, exclusive wall contribution drives
percentages, and unexplained time is `unattributed_ms`.

After the configured raw-operation ceiling, repeated occurrences are aggregated
by stable statement identity with count, first/last occurrence, min/max/mean,
and p95; the run is partial because exact chronology was truncated. Capture
setup, sampling, ingestion, normalization/plan parsing, persistence, cleanup,
and payload sizes are recorded as overhead. Execution perturbation remains
unknown without a separately approved paired benchmark.

Findings are deterministic advice with evidence, provenance, recommendation,
and risk. The profiler never executes suggested SQL or creates an index.

## Verification

Run the credential-free checks:

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -q
Pop-Location

Push-Location tsql-parser.tests
dotnet test
Pop-Location

Push-Location frontend
npm test
npx tsc --noEmit
npm run lint
npm run build
npm run test:e2e
npm audit
Pop-Location

docker compose config
docker compose build
```

The opt-in live matrix must cover SQL Server 2019 and 2022 with basic, limited,
and full-permission logins, plus Azure SQL Database and Managed Instance
staging. Include TVPs/output parameters, nested modules/triggers, dynamic SQL,
parallel work, blocking/deadlock, spills, rollback DML, caller transaction
control, high row counts, cancellation, timeout, and restart. The performance
fixture must reach 100,000 normalized operations and oversized plans while
verifying 500-row paging, bounded browser/backend memory, aggregation, no
cross-run event leakage, and recorded overhead.

Useful platform references:

- [`SET STATISTICS XML`](https://learn.microsoft.com/en-us/sql/t-sql/statements/set-statistics-xml-transact-sql?view=sql-server-ver17)
- [`sys.dm_exec_query_profiles` permissions](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-exec-query-profiles-transact-sql?view=sql-server-ver17)
- [Azure SQL Extended Event scope differences](https://learn.microsoft.com/en-us/azure/azure-sql/database/xevent-db-diff-from-svr?view=azuresql)

## Known limitations

IF/WHILE outcomes, inlined functions, cursor fetches, block-local memory, and
nested/dynamic work appear only when SQL Server exposes defensible evidence.
Rollback cannot reverse external effects or a procedure that commits the
caller's transaction. Temporary drafts do not perfectly reproduce deployed
security or plan identity. Browser refresh reconnects through replayable SSE;
backend restart preserves partial history but cannot resume an in-flight ODBC
call.
