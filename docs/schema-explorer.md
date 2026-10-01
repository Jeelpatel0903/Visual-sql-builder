# Database Schema Explorer production runbook

## Architecture and feature map

The Schema Explorer is independent from the Query Builder schema sidebar. The frontend lazy-loads a dedicated Zustand store, resizable search/graph/details workspace, React Flow renderer, and an ELK layout Web Worker. The FastAPI router delegates to a database-neutral `MetadataProvider` contract; the first provider is SQL Server/Azure SQL.

Metadata refresh opens a separate bounded connection, reads allow-listed `sys.*` and `INFORMATION_SCHEMA` metadata, checks the catalogue stamp before and after collection, and atomically publishes a SQLite snapshot. Each snapshot is keyed by server/database identity and a fingerprint of the connected principal, roles, and effective metadata permissions. A weaker principal can therefore never reuse a stronger principal's snapshot.

Stable UUIDv5 identifiers use database scope plus SQL Server `object_id`, `column_id`, `index_id`, or constraint ID. Rename operations preserve identity; drop/recreate operations receive a new identity. Foreign-key column order is preserved, composite and self-referencing keys are first-class, one-to-one cardinality requires a unique referencing key, and many-to-many edges are explicitly labelled as derived through an association table.

Implemented user flows include:

- Exact, prefix, contains, fuzzy, qualified-name, description, type, table, column, constraint, index, relationship, routine, and trigger search with cancellation and cursor pagination.
- Current-database auto-indexing, explicit indexing by choosing another accessible database, and an all-indexed-databases search scope that revalidates each principal fingerprint before combining cached results.
- Context details for tables, views, columns, constraints, indexes, triggers, procedures/functions, relationships, dependencies, partitions, row/size data, classifications, and evidence-labelled warnings.
- Depth-limited progressive graphs with pan/zoom, minimap, column-rich nodes, edge selection, inbound/outbound filters, dependency filters, graph search, focus mode, accessible list view, fullscreen, manual positioning, ELK auto-layout, and PNG/SVG/PDF export.
- JSON, CSV, XLSX, Markdown, HTML, and PDF documentation exports; qualified-name copy; non-executing SELECT/join/path SQL generation.
- Table and schema comparison APIs, snapshot history/change detection, impact analysis, missing-PK/isolated/circular/duplicate-index findings, observation-labelled index usage/missing-index findings, and low-confidence undocumented relationship candidates.
- Browser-workspace favourites, recent/saved searches, notes, tags, saved graph layouts, and revocable share tokens. Shared layouts contain positions/filters only, require a live connection to the same database scope, and are re-resolved through the recipient's permissions.

## API and persistence

All endpoints are under `/api/schema-explorer`. Except for `/metrics`, calls require:

```text
X-Database-Session: <active opaque connection session>
X-Workspace-ID: <opaque per-browser workspace ID>
```

Core routes are `/context`, `/refresh`, `/refresh/{id}`, `/jobs/{id}`, `/search`, `/objects/{id}`, `/graph`, `/graph/expand`, `/impact/{id}`, `/profile`, `/profile/{id}`, `/compare`, `/history`, `/changes`, `/diagnostics`, `/sql`, `/exports/metadata`, `/layouts`, `/artifacts`, `/telemetry`, and `/metrics`. Errors use:

```json
{
  "code": "STABLE_MACHINE_CODE",
  "message": "Safe user-facing explanation",
  "correlation_id": "trace identifier",
  "retryable": false
}
```

The additive `schema_explorer_001` through `schema_explorer_004` SQLite migrations create snapshot/object/column/relationship/dependency/constraint/index/search/job/change/layout/artifact/audit tables and FTS5 search when supported. Migration 002 backfills normalized constraints and indexes, migration 003 permission-scopes retained change history, and migration 004 repairs legacy padded SQL Server object type codes in retained snapshots. If FTS5 is unavailable, indexed `LIKE` search remains functional. Existing connection profiles are untouched. Snapshots retain at most 20 versions and 30 days by default.

Interactive exploration defaults to tables, views, columns, and physical foreign-key relationships. Column selections open only their parent table at depth zero. Code dependencies remain available to backend impact-analysis consumers but are intentionally excluded from the ordinary graph. The initial graph returns 13 table nodes by default and represents high-degree remainder as a progressive continuation cluster so hub tables remain readable.

## SQL Server permissions and security

Use a dedicated read-only database principal. Basic exploration follows SQL Server metadata visibility and needs permission on the objects being explored. `VIEW DEFINITION` improves definitions/dependency completeness. Performance and usage insights additionally require the engine/version-appropriate database or server performance-state permission. Sensitivity metadata may require `VIEW ANY SENSITIVITY CLASSIFICATION` on supported versions.

Do not grant data `SELECT` solely for Explorer metadata. Grant it only if profiling is intentionally enabled. The deployment must also set both `SCHEMA_EXPLORER_PROFILING_ENABLED=true` and, separately, `SCHEMA_EXPLORER_SAMPLE_VALUES_ENABLED=true` before values can be returned.

Security invariants:

- The provider owns every query template; client identifiers are resolved from a current permission-scoped snapshot and SQL Server identifiers are bracket-quoted.
- Credentials, connection strings, SQL text, profile samples, and source values are excluded from logs and audit rows.
- Classified/name-sensitive columns cannot be profiled. Sample values are held in process memory for at most five minutes and are not stored in SQLite, layouts, exports, telemetry, or audit events.
- Profiling uses a five-second default timeout, exact aggregation only below the configured row threshold, and `TABLESAMPLE` above it. Estimated results are labelled.
- Generated SQL is returned with `executable=false`; the Explorer has no execution endpoint.
- Search/detail are limited to 120 requests/minute/session, export to 10/minute, profiling to 5/5 minutes, and forced refresh to 2/5 minutes.
- Browser workspace IDs provide artifact separation, not authentication. Put upstream authentication and network controls in front of any shared or multi-user deployment.

## Performance and observability

Search is served from SQLite rather than repeatedly scanning SQL Server. The frontend debounces input by 250 ms and aborts stale searches/details/graphs. Graph APIs default to depth 1, cap depth at 5, enforce 500-node/1,500-edge limits, and return at most 100 new nodes per expansion; actionable continuation clusters page through wider branches. Nodes initially contain no more than 20 visible columns, React Flow renders visible elements only, and ELK runs off the main thread.

Structured request logs include correlation ID, route, status, and elapsed time without query text. `/api/schema-explorer/metrics` exposes Prometheus request counts/latency plus process metrics. Audit rows record refresh, artifact, export, and sanitized frontend performance events. Monitor:

- Search/detail/graph/refresh/profile/export latency and error/timeout/rate-limit counts.
- Snapshot age, refresh failures, object/column/relationship volume, cache freshness, and concurrent-DDL retries.
- Browser graph load/render duration, loaded node/edge count, and memory on large graphs.
- SQL Server connection failures and DMV capability-denied warnings.

Reference performance acceptance is cached search below 250 ms p95, cached details below 500 ms p95, graph API below 750 ms p95, and a 200-node graph interactive within two seconds on the agreed reference desktop. Validate with at least 5,000 tables, 50,000 columns, 20,000 relationships, circular/self/composite keys, and concurrent users before production enablement.

Run the deterministic 5,000-table/50,000-column/20,000-relationship backend corpus with:

```powershell
Push-Location backend; $env:RUN_SCHEMA_EXPLORER_PERF='1'; .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_schema_explorer_performance.py -v; Pop-Location
Push-Location frontend; $env:RUN_SCHEMA_EXPLORER_PERF='1'; npx playwright test e2e/schema-explorer.performance.spec.ts; Pop-Location
```

The repository also includes a disposable SQL Server 2022 fixture with composite/self/many-to-many keys, routines, triggers, partitions, duplicate/filtered/included indexes, classifications, restricted principals, and circular/dynamic dependencies:

```powershell
Push-Location integration\schema-explorer
docker compose up -d --wait sqlserver
docker compose run --rm seed
Pop-Location
$env:SCHEMA_EXPLORER_INTEGRATION_CONNECTION_STRING='DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost,14333;DATABASE=SchemaExplorerFixture;UID=sa;PWD=SchemaExplorer_Test!2026;Encrypt=yes;TrustServerCertificate=yes'
$env:SCHEMA_EXPLORER_LIMITED_CONNECTION_STRING='DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost,14333;DATABASE=SchemaExplorerFixture;UID=explorer_limited;PWD=Explorer_Limited!2026;Encrypt=yes;TrustServerCertificate=yes'
Push-Location backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_schema_explorer_sqlserver_integration.py -v
Pop-Location
```

Run `integration/schema-explorer/concurrent-ddl.sql` during a forced refresh to exercise the catalogue-stamp retry/failure path. Override all fixture passwords outside isolated local/CI environments.

## Deployment, acceptance, and rollback

1. Back up the SQLite volume containing `app.db`.
2. Deploy the new backend/frontend together. Startup applies the additive SQLite migration transactionally.
3. Start with `SCHEMA_EXPLORER_ENABLED=false` if using a staged rollout, then enable it on a read-only staging clone.
4. Keep profiling and sample values false. Confirm limited principals see only authorized objects and capability warnings are accurate.
5. Refresh a large catalogue; verify atomic completion, search latency, progressive expansion, partial-limit warnings, reconnect behavior, and no raw driver/SQL errors in responses.
6. Test duplicate column names, composite/self/cascade keys, views/routines/triggers, inaccessible/dynamic dependencies, table/schema comparison, change history after controlled DDL, impact analysis, every metadata/graph/documentation export, generated SQL review, saved layout restore, share/revoke, notes/tags/favourites, keyboard navigation, list view, dark/light themes, fullscreen, and responsive panel toggles.
7. Validate classified/name-sensitive columns, profile timeouts/sampling labels, disabled sample controls, sanitized logs/audits, rate limits, correlation IDs, metrics, and stale snapshot messages.
8. Run backend unit/integration tests, parser tests, frontend unit/E2E tests, TypeScript, lint, production build, `npm audit`, bundle review, and the large-catalogue performance corpus.
9. Enable production for a canary group, monitor latency/error/cache/graph metrics, then broaden rollout.

Rollback sets `SCHEMA_EXPLORER_ENABLED=false` and redeploys the previous frontend if the tab must disappear immediately. Existing query/SP features and connection tables are independent. Explorer SQLite tables may remain dormant; removing them requires a separately reviewed destructive migration and is not part of operational rollback.

## Known limitations

- SQL Server and Azure SQL are the only implemented provider in this release.
- Dynamic SQL, encrypted modules, inaccessible cross-database objects, and ambiguous dependencies are returned as partial/unresolved rather than guessed.
- SQL Server does not expose independent creation/modification timestamps for every column.
- `TABLESAMPLE` profiles are estimates, and DMV usage/missing-index observations reset with engine/database lifecycle events; they are never unconditional create/drop recommendations.
- Graph safety limits intentionally return a partial view for extreme hubs.
- SQL Server catalogue changes must be refreshed before saved stable IDs resolve to new/recreated objects.
