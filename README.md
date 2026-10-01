# Visual SQL Builder

Visual SQL Builder connects to Microsoft SQL Server, builds queries visually, and inspects stored procedures and views. SP Viewer V2 uses Microsoft ScriptDOM plus live, read-only SQL Server metadata; the selected procedure is never executed during analysis.

## Main features

- Connection profiles with encrypted passwords.
- One server connection exposes every online database available to the login; the global database selector switches the durable session atomically and refreshes every database-scoped workspace.
- Lossless Query Builder V2 with editable manual SQL, ScriptDOM reverse parsing, source-aware column edits, enforced joined-source NOLOCK policy, live database validation, bounded execution, and encrypted revisioned saved queries.
- SP Diagram for control-flow exploration.
- SP Viewer V2 for result paths, output columns, lineage, exact explicit joins, source spans, diagnostics, and standalone HTML export.
- Feature-flagged Stored Procedure Profiler with signed preflight, rollback-first isolated execution, capability-based plans/waits/Extended Events, encrypted persistent history, SSE progress, synchronized source/timeline/plan analysis, deterministic findings, and comparisons.
- Output-column search across name, source, data type, and expression, with kind/status filters, sorting, counts, `/` focus, and `Esc` clear.
- Database Schema Explorer with indexed table/column/constraint/index search, permission-scoped metadata snapshots, progressive relationship graphs, impact analysis, profiling controls, comparisons, exports, saved/shared layouts, annotations, and schema history.
- Per-SQL-principal Feature Settings with guarded tabs, deep links, lazy workspaces, and backend endpoints.
- Confirmed, parameterized Query Builder UPDATE/DELETE workflows with key/filter targeting, permission checks, stale-count protection, transactions, and sanitized auditing.
- Atomic multi-table canvas insertion and scroll-stable join anchors for long table cards and composite joins.
- Privacy-first App Center with productivity estimates, activity, background tasks,
  privacy controls, and update state.
- Cancellable paged query runs, incremental catalogues, and Windows
  Safe Mode/self-healing. Workspace recovery drafts are intentionally disabled.

Detailed production plans for the next productivity release trains are indexed
in [docs/product-roadmap/README.md](docs/product-roadmap/README.md). They cover
Daily Workspace V3, Result Workbench, typed parameters, Query Accuracy Gate,
Query Performance Lab, history/automation, navigation, team reuse, complex
visual SQL, SP regression testing, shared models, and production release gates.

## SP Viewer accuracy contract

SP Viewer never guesses and labels a guess as verified:

- `Database verified`: parsed first-result metadata agrees with SQL Server metadata.
- `Statically resolved`: ScriptDOM structure and live catalog binding are complete, but SQL Server cannot directly verify that claim.
- `Unresolved`: dynamic, ambiguous, inaccessible, or unsupported logic remains.
- Overall object state is `verified`, `partial`, or `failed`.

Live mode fetches the deployed definition, object ID, modification time, server version, catalog DDL timestamp, and definition hash. Draft mode is always labelled `Draft - not database verified`. Literal or safely constant-foldable dynamic SQL is parsed recursively. Static same-database nested procedures are expanded with recursion-cycle detection; variable/data-driven SQL, inaccessible children, and calls inside dynamic literals remain diagnostic-backed unknowns. Cache keys are session/permission scoped and include database/object identity, modification/catalog time, source mode, definition hash, and analyzer version. Refresh can bypass the cache.

The analyzer only issues source/catalog/dependency/result-description `SELECT` queries. It does not issue `EXEC` for the object being viewed. Arbitrary runtime-dependent T-SQL cannot always be statically determined, so production accuracy means every verified claim is proven and every known uncertainty is disclosed.

## Architecture

```text
Next.js 15 / React 18
        | REST
        v
FastAPI ---- pyodbc ---- SQL Server (read-only metadata for SP Viewer)
   |
   +---- ScriptDOM parser service (.NET 8)
   +---- SQLite (encrypted profiles/sessions/queries/profiler history, feature preferences, confirmations, and audit)
```

## Query Builder V2

Write any valid scalar T-SQL expression/function in the SQL workspace and choose **Apply** to reverse-map the query onto the canvas without reformatting its source. Direct imported projections can be removed, and selecting a new column on a table card applies a minimal source patch. Complex expressions, set-operation branches, derived sources, filters, grouping, and joins remain fully preserved but source-locked; edit those in SQL and Apply again.

Query Builder intentionally accepts exactly one read-only `SELECT`. Procedure and view definitions are rejected there with an actionable diagnostic; use the dedicated **SP Diagram**, **SP Viewer**, or **SP Builder** workspace for stored-program analysis and authoring. Query Builder contains no object deployment path.

The dedicated **Data changes** dialog is the only result-data editing surface.
It supports selected primary/non-null-unique keys (including composites) or a
required validated filter, server-generated parameter previews, and explicit
single-use confirmation. Full-table deletes are prohibited. See
[feature controls and data changes](docs/feature-controls-and-data-mutations.md)
for the API and security contract.

The default **NOLOCK** policy requires `WITH (NOLOCK)` (or the SQL Server-equivalent `READUNCOMMITTED`) on every joined eligible physical source across nested queries and set-operation branches. **Fix NOLOCK** patches only missing joined sources. The root source is not changed automatically. **Exact** mode rejects SQL that still contains dirty-read hints.

Every execution is parsed again as exactly one read-only `SELECT`, database-described before Run, protected by row/cell/payload/time limits, and serialized per pyodbc session. All columns returned by SQL Server are preserved in ordinal order; wide results reduce the bounded row count instead of dropping columns. `SELECT INTO`, extra statements, executable/DML statements, external rowsets, linked servers, and state-changing sequence expressions are blocked. Saved queries are scoped to the active database plus opaque browser workspace, encrypted at rest, and updated with optimistic revisions.

`NOLOCK` can return dirty, missing, or duplicate rows by SQL Server design; it cannot provide result accuracy equivalent to normal isolation. Use Exact mode whenever correctness is more important than avoiding read blocking. For deployment, use a SQL login that only has the required `SELECT`/metadata permissions—the AST guard is defense in depth, not a replacement for least privilege. See [the Query Builder V2 production runbook](docs/query-builder-v2.md).

## Prerequisites

- Python 3.11+
- Node.js 20+
- .NET 8 SDK/runtime for local SP Viewer development, or Docker
- Microsoft ODBC Driver 17 or 18 for SQL Server
- A reachable SQL Server or Azure SQL database
- `VIEW DEFINITION` and sufficient catalog/dependency metadata access for database verification

## Local start

On Windows, `start.bat` validates dependencies and starts the parser on port 8010, backend on 8000, and frontend on 3000.

Manual startup:

```powershell
# Terminal 1 - ScriptDOM parser
dotnet run --project tsql-parser/TsqlParserService.csproj --urls http://127.0.0.1:8010

# Terminal 2 - backend
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Set a generated Fernet ENCRYPTION_KEY in .env
$env:SP_VIEWER_V2="true"  # local controlled enablement
uvicorn main:app --reload --port 8000

# Terminal 3 - frontend
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. API documentation is available at http://localhost:8000/docs and parser health at http://localhost:8010/health.

## Windows desktop builds

The `desktop` package produces Windows 10/11 x64 Setup and Portable EXEs while
keeping the existing web/Docker application intact. It exports the same Next.js
UI, freezes the FastAPI backend, publishes the ScriptDOM parser self-contained,
stores fresh per-user data under `%LOCALAPPDATA%\Visual SQL Builder`, and bundles
the Microsoft ODBC 18 prerequisite installer.

```powershell
cd desktop
npm ci
npm run dist:dev       # explicitly named UNSIGNED internal artifacts
# npm run dist:signed  # production; requires configured Azure Trusted Signing secrets
```

See [the desktop build and signing runbook](desktop/README.md).
Operational behavior, privacy boundaries, recovery procedures, release gates,
and new API contracts are documented in the
[production reliability runbook](docs/production-reliability.md).

## Docker

Create a root `.env` containing a Fernet key, then start all three services:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
docker compose up --build
```

`SP_VIEWER_V2` defaults to `false` in Compose. Set `SP_VIEWER_V2=true` in the root `.env` only for the controlled staging/canary rollout.

Frontend is exposed on port 3000 and backend on 8000. The parser is internal to the Compose network. Use `host.docker.internal` to reach SQL Server on the Docker host.

## SP Viewer API

`POST /api/sp-viewer/analyze`

```json
{
  "session_id": "active-session",
  "object_kind": "procedure",
  "object_name": "dbo.usp_Report",
  "source_mode": "live",
  "force_refresh": false
}
```

Draft mode additionally requires `source`. The response includes object/hash identity, analyzer version, status, coverage totals, ordered result paths, output lineage, scoped joins, structured diagnostics, cache state, and elapsed time.

Expected errors: `401` session expired, `403` definition/metadata denied, `404` object missing, `409` concurrent object change, `422` invalid request/draft, and `503` parser unavailable or feature disabled. The UI never falls back to old regex output as verified data.

## Database Schema Explorer

The independent **Schema Explorer** tab uses the active SQL Server connection but does not reuse the Query Builder's all-at-once schema payload. It builds a permission-fingerprinted, versioned SQLite catalogue and exposes progressive search/detail/graph endpoints under `/api/schema-explorer`. Session IDs and opaque browser workspace IDs are sent only in `X-Database-Session` and `X-Workspace-ID` headers.

The Explorer issues static, allow-listed catalogue queries. Profiling is disabled by default, bounded by a strict timeout and sample ceiling when enabled, and blocked for classified or name-detected sensitive columns. Generated SQL is displayed but never executed. See [the production runbook](docs/schema-explorer.md) for architecture, permissions, configuration, acceptance checks, rollout, and rollback.

## AI Assistant

The independent **AI Assistant** tab is a provider-neutral, database-grounded T-SQL copilot. It supports OpenAI, Anthropic, Google Gemini, GitHub Models, Meta Model API, Microsoft Foundry/Azure, and operator-approved OpenAI-compatible endpoints. Provider setup discovers the provider's live model catalog, persists the selected default, and refreshes the catalog every ten minutes while open, so newly launched compatible models require no hard-coded application update. Manually entered model IDs must pass a provider test before selection.

The backend builds bounded context from authoritative SQL Server metadata. Result rows, sample values, credentials, connection strings, saved-query history, and unrelated definitions are excluded. Prompts plus explicitly attached SQL and metadata are transmitted to the selected provider, while conversation history remains Fernet-encrypted in local SQLite and is deleted after 30 days.

Grounded mode checks a live catalogue stamp before every question, reuses Schema Explorer's permission-scoped metadata, investigates through allowlisted backend tools, and requires database evidence for factual claims. It returns clickable citations and ambiguity choices; progressive relationship/impact graphs are displayed only for explicit `graph`, mind-map, or `/graph` requests. Follow-up turns reuse only conversation-scoped object names after resolving them again against the fresh snapshot, and validated claims can be rendered as tables or point lists when requested. Any generated SQL passes through the existing ScriptDOM parser and SQL Server result-description validation. “Open in Query Builder” only stages an unapplied draft. Optional data reads require a separate, expiring one-time confirmation and strict local/provider result caps; DML, DDL, `EXEC`, linked servers, and external rowsets remain blocked. See [the AI Assistant runbook](docs/ai-assistant.md).

## Configuration

Backend variables:

| Variable | Default | Purpose |
|---|---:|---|
| `ENCRYPTION_KEY` | required | Encrypt saved connection passwords |
| `SQLITE_PATH` | `app.db` | Saved-profile database |
| `ALLOWED_ORIGINS` | `http://localhost:3000` | CORS origins |
| `MAX_QUERY_ROWS` | `1000` | Query result cap |
| `MAX_QUERY_RESULT_BYTES` | `5000000` | Maximum JSON-sized query result payload before an explicitly truncated response |
| `MAX_QUERY_CELL_BYTES` | `500000` | Maximum individual result cell size; larger cells return an actionable validation error |
| `MAX_QUERY_CELLS` | `100000` | Maximum result-grid cells before an explicitly truncated response |
| `QUERY_PARSER_TIMEOUT_SECONDS` | `10` | Query-document parser request timeout |
| `QUERY_TIMEOUT_SECONDS` | `30` | Query timeout |
| `DAILY_WORKSPACE_V3_ENABLED` | `false` | Backend deployment ceiling for the additive Daily Workspace V3 persistence/API foundation |
| `RESULT_WORKBENCH_ENABLED` | `false` | Backend deployment ceiling for Result Workbench descriptor metadata; row pages remain ephemeral |
| `RESULT_EXPORT_DIR` | `./data/result-exports` | Managed temporary/full-result export root; use a protected persistent volume in containers |
| `RESULT_EXPORT_MAX_ROWS` | `100000` | Hard full-rerun export row ceiling |
| `RESULT_EXPORT_MAX_BYTES` | `52428800` | Hard full-rerun export artifact byte ceiling |
| `QUERY_PARAMETERS_ENABLED` | `false` | Backend deployment ceiling for AST-based Typed Query Parameter discovery |
| `QUERY_ACCURACY_GATE_ENABLED` | `false` | Backend deployment ceiling for the non-blocking Query Accuracy Gate |
| `QUERY_ACCURACY_OBSERVATION_ENABLED` | `false` | Separate operator ceiling for confirmed exact grain observation in development, test, or staging |
| `QUERY_ACCURACY_EXACT_TIMEOUT_SECONDS` | `30` | Hard cursor timeout for the single provider-owned exact aggregate probe |
| `QUERY_ACCURACY_WORKERS` | `2` | Bounded exact-observation worker capacity |
| `QUERY_PERFORMANCE_LAB_ENABLED` | `false` | Backend deployment ceiling for Query Performance capabilities, static preflight, and internal estimated plans |
| `QUERY_PERFORMANCE_ACTUAL_PLAN_ENABLED` | `false` | Operator policy ceiling for separately confirmed actual-plan execution |
| `QUERY_PERFORMANCE_MAX_PLAN_BYTES` | `10485760` | Estimated/actual plan XML byte ceiling applied before normalization |
| `QUERY_PERFORMANCE_MAX_OPERATORS` | `100000` | Estimated/actual normalized operator ceiling |
| `QUERY_PERFORMANCE_ESTIMATED_TIMEOUT_SECONDS` | `15` | Estimated SHOWPLAN cursor timeout ceiling |
| `QUERY_PERFORMANCE_ACTUAL_TIMEOUT_SECONDS` | `60` | Actual-plan execution/cursor timeout ceiling |
| `QUERY_PERFORMANCE_QUERY_STORE_DAYS` | `30` | Query Store aggregate lookup window |
| `QUERY_PERFORMANCE_MAX_INTERVALS` | `1000` | Query Store runtime/wait interval ceiling |
| `QUERY_PERFORMANCE_HISTORY_RETENTION_DAYS` | `30` | Encrypted estimated-plan history retention |
| `QUERY_PERFORMANCE_HISTORY_MAX_RUNS` | `200` | Maximum retained estimated captures per SQL principal |
| `TEAM_LIBRARY_DRAFT_DELETE_RETENTION_DAYS` | `30` | Soft-deleted unpublished team artifact retention before bounded hard deletion |
| `TEAM_LIBRARY_PUBLISHED_DELETE_RETENTION_DAYS` | `365` | Longer retention for soft-deleted artifacts that have a published revision |
| `TEAM_LIBRARY_TEAM_DELETE_RETENTION_DAYS` | `365` | Recoverable soft-deleted team retention before cascading hard deletion |
| `TEAM_LIBRARY_AUDIT_RETENTION_DAYS` | `365` | Team audit-event retention, processed in bounded cleanup batches |
| `WORKSPACE_MAX_PAYLOAD_BYTES` | `2500000` | Maximum encrypted workspace payload before a `413` response |
| `WORKSPACE_MAX_RETAINED` | `500` | Maximum retained workspaces per SQL principal |
| `WORKSPACE_CHECKPOINT_RETENTION` | `20` | Newest autosave checkpoints retained per workspace; explicit revisions are protected |
| `SP_VIEWER_V2` | `false` | V2 rollout/rollback flag; enable only for controlled staging/canary |
| `TSQL_PARSER_URL` | `http://127.0.0.1:8010` | ScriptDOM service URL |
| `SP_VIEWER_PARSER_TIMEOUT_SECONDS` | `10` | Parser request timeout |
| `SP_VIEWER_CACHE_TTL_SECONDS` | `300` | Analysis cache lifetime |
| `SP_VIEWER_CACHE_SIZE` | `128` | Maximum cached analyses |
| `SP_PROFILER_ENABLED` | `true` | Deployment ceiling for the Stored Procedure Profiler API and workspace; set `false` for an emergency rollback |
| `SP_PROFILER_ALLOW_COMMIT` | `false` | Hard ceiling for committed profiler execution; role and confirmation checks still apply |
| `SP_PROFILER_ALLOW_TERMINATE` | `false` | Permit cancellation fallback only after exact profiler SPID/app/server/database re-verification |
| `PROFILER_ADMIN_PRINCIPALS` | empty | Comma-separated SQL login SID keys or names bootstrapped as profiler administrators |
| `SP_PROFILER_MAX_EXECUTION_SECONDS` | `300` | Hard execution timeout ceiling |
| `SP_PROFILER_HISTORY_RETENTION_DAYS` | `30` | Encrypted profiler history retention |
| `SP_PROFILER_HISTORY_MAX_RUNS` | `200` | Maximum retained runs per principal |
| `SP_PROFILER_MAX_STATEMENTS` | `100000` | Raw operation chronology ceiling before aggregation |
| `SP_PROFILER_MAX_PLAN_BYTES` | `10485760` | Maximum retained bytes per execution plan |
| `SP_PROFILER_SAMPLE_INTERVAL_MS` | `250` | Minimum observer sampling interval |
| `SP_PROFILER_WORKERS` | `2` | Installation-wide asynchronous profiler worker ceiling |
| `SCHEMA_EXPLORER_ENABLED` | `false` | Enable the independent Schema Explorer API/tab after staged rollout approval |
| `SCHEMA_EXPLORER_CACHE_TTL_SECONDS` | `300` | Fresh snapshot window before the UI labels it stale |
| `SCHEMA_EXPLORER_SNAPSHOT_RETENTION` | `20` | Maximum retained snapshots per database scope |
| `SCHEMA_EXPLORER_SNAPSHOT_RETENTION_DAYS` | `30` | Time-based snapshot retention |
| `SCHEMA_EXPLORER_MAX_GRAPH_NODES` | `500` | Server-side graph node safety limit |
| `SCHEMA_EXPLORER_MAX_GRAPH_EDGES` | `1500` | Server-side graph edge safety limit |
| `SCHEMA_EXPLORER_INITIAL_GRAPH_NODES` | `13` | Readable initial table-relationship overview before progressive expansion |
| `SCHEMA_EXPLORER_MAX_EXPAND_NODES` | `100` | New objects returned by one progressive expansion |
| `SCHEMA_EXPLORER_REFRESH_TIMEOUT_SECONDS` | `120` | Metadata refresh query timeout |
| `SCHEMA_EXPLORER_PROFILING_ENABLED` | `false` | Permit explicit bounded column profiling |
| `SCHEMA_EXPLORER_SAMPLE_VALUES_ENABLED` | `false` | Permit non-sensitive sample values during profiling |
| `SCHEMA_EXPLORER_PROFILE_TIMEOUT_SECONDS` | `5` | Profiling query timeout |
| `SCHEMA_EXPLORER_PROFILE_SAMPLE_ROWS` | `10000` | Sampling ceiling for large-table profiles |
| `SCHEMA_EXPLORER_SEARCH_RATE_PER_MINUTE` | `120` | Search/detail request limit per session |
| `SCHEMA_EXPLORER_EXPORT_RATE_PER_MINUTE` | `10` | Export request limit per session |
| `SCHEMA_EXPLORER_PROFILE_RATE_PER_FIVE_MINUTES` | `5` | Profile/validation limit per session |
| `SCHEMA_EXPLORER_REFRESH_RATE_PER_FIVE_MINUTES` | `2` | Forced refresh limit per session |
| `SCHEMA_EXPLORER_SHARING_ENABLED` | `true` | Permit revocable layout share tokens |
| `SCHEMA_EXPLORER_TELEMETRY_ENABLED` | `true` | Record sanitized Explorer performance events |
| `SCHEMA_EXPLORER_SENSITIVE_PATTERNS` | built-in list | Comma-separated sensitive column-name patterns |
| `AI_ASSISTANT_ENABLED` | `false` | Deployment availability flag; Safe Mode always disables AI |
| `AI_ALLOWED_CUSTOM_HOSTS` | empty | Comma-separated HTTPS host allowlist for custom OpenAI-compatible profiles |
| `AI_HISTORY_RETENTION_DAYS` | `30` | Encrypted conversation/message retention |
| `AI_MAX_CONCURRENT_PER_PRINCIPAL` | `1` | Active AI request ceiling per SQL Server principal |
| `AI_RATE_LIMIT_PER_MINUTE` | `10` | Accepted AI requests per principal per minute |
| `AI_DAILY_REQUEST_LIMIT` | `200` | Accepted AI requests per principal per rolling day |
| `AI_REQUEST_TIMEOUT_SECONDS` | `90` | Provider request timeout |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` | empty | Optional environment-managed first-party provider credentials |
| `GITHUB_MODELS_TOKEN`, `META_API_KEY`, `AZURE_OPENAI_API_KEY` | empty | Optional environment-managed provider credentials |
| Provider endpoint/deployment variables | provider defaults/empty | Optional operator-managed endpoints; see `backend/.env.example` |
| `OBSERVABILITY_ENABLED` | `true` | Master switch for principal-scoped local App Center analytics |
| `OBSERVABILITY_RAW_RETENTION_DAYS` | `90` | Raw activity/performance retention |
| `OBSERVABILITY_AGGREGATE_RETENTION_DAYS` | `400` | Daily productivity aggregate retention |
| `BACKGROUND_TASK_WORKERS` | `2` | Installation-wide heavy task worker ceiling |
| `QUERY_RUN_TTL_SECONDS` | `300` | Idle lifetime of an async query result |
| `QUERY_RUN_PAGE_SIZE` | `100` | Default bounded result page size |
| `LARGE_DATABASE_OBJECT_THRESHOLD` | `1000` | Automatic incremental-catalogue object threshold |
| `LARGE_DATABASE_COLUMN_THRESHOLD` | `20000` | Automatic incremental-catalogue column threshold |
| `CATALOGUE_PAGE_SIZE` | `100` | Incremental table search page size |
| `VSB_MANAGED_BACKUP_ENABLED` | desktop: `true`, web: `false` | Enable scheduled SQLite backup maintenance |
| `VSB_BACKUP_DIRECTORY` | managed LocalAppData on desktop | Protected SQLite backup destination |
| `VSB_SAFE_MODE` | `false` | Desktop-host controlled temporary backend feature restriction |
| `VSB_ROADMAP_FEATURES_DEFAULT_ENABLED` | `false` | When true, defaults available roadmap modules on; saved principal choices still win |

Frontend uses `NEXT_PUBLIC_API_URL`, defaulting to `http://localhost:8000`.
The matching frontend rollout switch is
`NEXT_PUBLIC_ROADMAP_FEATURES_DEFAULT_ENABLED`. Desktop release `1.2.2` keeps
both default switches off while making all roadmap modules available outside
Safe Mode. Users can opt in per database principal; separate execution-risk
ceilings remain off.
Set `NEXT_PUBLIC_DAILY_WORKSPACE_V3_ENABLED=true` only with
`DAILY_WORKSPACE_V3_ENABLED=true`; Docker Compose maps the backend flag to both
surfaces. Both default off, so the existing single Query Builder remains the
only workspace path until an approved internal rollout.
Set `NEXT_PUBLIC_RESULT_WORKBENCH_ENABLED=true` only with
`RESULT_WORKBENCH_ENABLED=true`. The flag exposes the disabled principal
preference, coverage-aware loaded grid/pivot/chart tools, and bounded exports.
Loaded transforms never rerun SQL. Full CSV/JSON export is a distinct fresh
rerun of an immutable Daily Workspace revision: it repeats parser/database
validation and exact principal/server/database binding, streams through one
worker to a managed temporary file, neutralizes CSV formulas, atomically
finalizes, and deletes partial output on failure or cancellation.
Set `NEXT_PUBLIC_QUERY_PARAMETERS_ENABLED=true` only with
`QUERY_PARAMETERS_ENABLED=true`. The enabled workflow uses parser-owned marker
binding, typed ODBC values, explicit empty-list rejection, live result-shape
validation, and optional encrypted revision-bound personal profiles. Runtime
values never enter SQL text, history, telemetry, URLs, or browser persistence.
Set `NEXT_PUBLIC_QUERY_ACCURACY_GATE_ENABLED=true` only with
`QUERY_ACCURACY_GATE_ENABLED=true`. Static/catalog preflight remains
non-executing. A separately selected exact covered-grain observation is
available only when `QUERY_ACCURACY_OBSERVATION_ENABLED=true`, only for
development/test/staging connections, and only after an exact-source
preflight and typed one-use confirmation. It executes one provider-owned,
aggregate-only probe with a hard timeout and bounded workers, rolls back the
probe transaction, returns six counts without row keys or values, and does not
change ordinary query execution.
Set `NEXT_PUBLIC_QUERY_PERFORMANCE_LAB_ENABLED=true` only with
`QUERY_PERFORMANCE_LAB_ENABLED=true`. The current rollout exposes a disabled
principal preference, permission-aware capabilities, and a static preflight
for AST-proven leading-wildcard literals and explicit cross joins. In
development, test, and staging only, `POST /api/query-performance/estimated-plan`
repeats preflight and compiles the validated SELECT on a short-lived
read-only-intent connection under `SHOWPLAN_XML`; it never executes the query
or returns raw XML, statement text, predicate literals, or result rows.
Production/unclassified estimated capture remains unavailable. Actual plans
are a separate operator-default-off action with a five-minute exact-source
preflight, typed phrase, two-minute one-use token, fresh read-only-intent
connection, row/cell/timeout/plan ceilings, and no retained result values.
Unclassified connections always fail closed. Query Store matching reads
bounded historical runtime/wait aggregates by exact stored text and current
database; query text is not returned and ambiguous candidates never auto-link.
Successful estimated captures are
stored as principal/database-scoped encrypted history for 30 days and 200 runs
by default. `/api/query-performance/runs` exposes bounded metadata/detail/
delete operations, while `/api/query-performance/comparisons` accepts only
compatible exact-source captures or strictly ordered revisions of the same
workspace. Comparison reports selected estimated deltas, structure, warnings,
and context changes, but no global score or verified-improvement claim. The
evidence-labelled panel exposes these explicit actions; ordinary Run behavior
is unchanged.
For non-Docker builds, set `NEXT_PUBLIC_SCHEMA_EXPLORER_ENABLED=true` alongside the enabled backend flag; Docker Compose maps `SCHEMA_EXPLORER_ENABLED` to both surfaces. Both default off.
Likewise, set `NEXT_PUBLIC_AI_ASSISTANT_ENABLED=true` with `AI_ASSISTANT_ENABLED=true`; the deployment flag only makes the principal-scoped Feature Setting available, and the user must still enable it. Web/Docker defaults off. Packaged desktop exposes it outside Safe Mode but keeps the principal preference off until enabled.
The profiler backend, frontend workspace, and principal preference are enabled by
default. Set both `NEXT_PUBLIC_SP_PROFILER_ENABLED=false` and
`SP_PROFILER_ENABLED=false` only when the deployment needs to hide and block the
feature. Connection profiles must still be classified as development, test,
staging, or production before execution. See the
[Stored Procedure Profiler runbook](docs/sp-profiler-runbook.md).

## Verification commands

```powershell
# Backend accuracy/security unit tests (no live DB required)
cd backend
.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v

# ScriptDOM golden parser tests
cd ..\tsql-parser.tests
dotnet test

# Frontend unit, accessibility interaction, E2E, and production checks
cd ..\frontend
npm test
npm run test:e2e
npx tsc --noEmit
npm run lint
npm run build
npm audit
```

Schema Explorer live-database and large-catalogue acceptance uses the checklist and SQL Server fixture described in `docs/schema-explorer.md`; unit fixtures intentionally do not require production credentials.

Stored Procedure Profiler live SQL Server/Azure acceptance, permission tiers, production controls, cleanup checks, and opt-in performance fixtures are documented in `docs/sp-profiler-runbook.md`. Unit fixtures do not assert live DMV or Extended Event permissions.

Before enabling V2 by default in production, run it against a read-only staging/clone corpus and review every `partial` or `failed` diagnostic. Live-database acceptance cannot be replaced by exported definitions alone.

## Security notes

- Viewer analysis is static and read-only; it never executes the selected object.
- Source SQL, credentials, and parameter values are not written to analyzer logs.
- Standalone export HTML-escapes database content.
- Query execution is a separate feature and enforces configured row/time limits.
- Put application authentication and network access controls in front of the service before public exposure.
