# Result Workbench plan

Status: In implementation  
Deployment flag: `RESULT_WORKBENCH_ENABLED=false`  
Principal preference: `result_workbench`  
Owner: Query execution and result UX  
Plan version: 1.0

## 1. Outcome

Make query results immediately usable without forcing users to copy data into
another tool for routine inspection, calculation, filtering, grouping, export,
pivot, or lightweight visualization.

The workbench must preserve a precise distinction between:

- operations over rows currently fetched into the bounded result;
- a new server execution used to export or calculate a larger result;
- exact full-population results;
- truncated or sampled results.

## 2. Current baseline and gap

Current Query Builder shows a virtualized, paged, bounded table with row/column
counts, elapsed time, truncation reason, cancellation, and stale-after-mutation
state. It does not expose dedicated result sort/filter/group/calculation/export,
pivot, chart, or result-comparison workflows.

Schema Explorer and SP Profiler already implement several export formats. Their
formatting, sanitization, file delivery, and background-task patterns should be
shared rather than duplicated.

## 3. Goals

- Inspect loaded results through fast sort, filter, search, hide, pin, resize,
  copy, and calculation actions.
- Export loaded or explicitly rerun full results in common formats.
- Create bounded pivots and bar/line/pie charts without becoming a BI product.
- Keep the UI responsive on wide/large bounded results.
- Make coverage and truncation impossible to overlook.
- Never persist result rows in history, workspaces, telemetry, or support data.

## 4. Non-goals

- Full dashboard/report authoring.
- Automatic scheduled mutation or import.
- Editing arbitrary multi-table result sets.
- Claiming loaded-row calculations represent the full query when truncated.
- Silent server-side rewrite of user SQL.
- Unlimited exports.
- Provider sharing of result data through this feature.

## 5. Functional requirements

### Grid

- `RWB-FR-001`: Resize, reorder, pin, hide, and restore columns.
- `RWB-FR-002`: Select cells, rows, columns, or rectangular ranges using mouse
  and keyboard.
- `RWB-FR-003`: Copy value, row, column, range, or all loaded data with optional
  headers in TSV, CSV, JSON, Markdown, or SQL-literal display formats.
- `RWB-FR-004`: Preserve duplicate output column names using stable ordinals;
  display names never become internal keys.
- `RWB-FR-005`: Distinguish `NULL`, empty string, whitespace, binary, truncated
  cell, and unavailable value.
- `RWB-FR-006`: Value viewer handles large text/binary safely within cell limits
  and never interprets HTML.
- `RWB-FR-007`: Find text within loaded cells with next/previous navigation,
  case option, and bounded worker search.

### Loaded-result transformations

- `RWB-FR-010`: Sort loaded rows by multiple columns with null/collation caveat.
- `RWB-FR-011`: Filter loaded rows using typed operators appropriate to returned
  SQL types.
- `RWB-FR-012`: Group loaded rows and calculate count, distinct count, sum,
  average, min, max, and null count.
- `RWB-FR-013`: Footer calculations operate on selected cells or visible loaded
  rows and show coverage.
- `RWB-FR-014`: Every transformation displays
  `Loaded result: N of M/unknown rows`; truncated results remain amber.
- `RWB-FR-015`: Client transformations never alter SQL, rerun the query, or
  change the persisted workspace unless user chooses "Create query from view".
- `RWB-FR-016`: Create-query-from-view generates a reviewable dirty SQL draft
  through a parser-owned transformation and never runs automatically.

### Export

- `RWB-FR-020`: Export loaded selection/result to CSV, TSV, JSON, Markdown,
  HTML, and XLSX.
- `RWB-FR-021`: Optional Parquet requires an approved pinned dependency and is
  deferred behind its own capability flag.
- `RWB-FR-022`: User explicitly chooses `loaded rows` or `rerun complete bounded
  export`.
- `RWB-FR-023`: Full export reparses/revalidates current source and binding,
  displays that it is a new execution whose data may differ, and requires a
  configured row/byte/time ceiling.
- `RWB-FR-024`: Export streams rows and writes a temporary file followed by
  atomic finalization; it does not materialize the full file in browser memory.
- `RWB-FR-025`: Background export exposes progress, cancellation, expiry,
  output size, row count, truncation/partial reason, and sanitized failure.
- `RWB-FR-026`: Export configuration profiles save format/options but not result
  values.
- `RWB-FR-027`: Column selection, ordering, header, encoding, delimiter, null
  representation, date/time, numeric, binary, and line-ending options are
  explicit and previewable.
- `RWB-FR-028`: Spreadsheet exports neutralize formula injection by default and
  document the transformation.
- `RWB-FR-029`: Desktop destinations use a user-selected file dialog or managed
  export directory. Web exports use an expiring authenticated download.

### Pivot

- `RWB-FR-030`: One or more row dimensions, one column dimension, one or more
  measures, and standard aggregates.
- `RWB-FR-031`: Pivot runs only over loaded bounded rows in V1 and shows coverage.
- `RWB-FR-032`: Cardinality preflight estimates cells and blocks over configured
  row/column/cell limits.
- `RWB-FR-033`: Pivot computation runs in a worker, is cancellable, and handles
  null/type errors deterministically.
- `RWB-FR-034`: Pivot configuration may be saved in workspace view state; pivot
  values are not persisted.

### Charts

- `RWB-FR-040`: Bar, line, and pie charts over loaded rows or pivot output.
- `RWB-FR-041`: User explicitly selects dimensions/measures/aggregation; defaults
  are suggestions, not hidden decisions.
- `RWB-FR-042`: Charts cap categories/series/points, label omitted categories,
  and offer top-N/other aggregation.
- `RWB-FR-043`: Chart tooltips and accessible table alternative show exact
  loaded values and coverage.
- `RWB-FR-044`: Export chart as PNG/SVG only after visual/accessibility/security
  validation.
- `RWB-FR-045`: No automatic chart is presented as analysis or business insight.

### Result lifecycle

- `RWB-FR-050`: Every result has opaque run ID, source hash, binding, context
  generation, output schema, coverage, created time, and expiry.
- `RWB-FR-051`: Editing SQL, Apply, parameter change, database switch, data
  mutation, or expiry marks/clears result according to the existing stale rule.
- `RWB-FR-052`: Multiple workspaces keep at most one active bounded result each;
  inactive/pressure eviction is visible and does not affect SQL.
- `RWB-FR-053`: Reopen history reruns; it never pretends old rows are retained.

## 6. UX

Result toolbar:

- coverage badge, elapsed time, source hash/revision, stale/truncated label;
- Find, Filter, Sort, Columns, Calculate, Group/Pivot, Chart, Copy, Export;
- job/cancel status and result expiry.

Coverage banner examples:

- `Exact loaded result: all 842 rows`
- `Loaded 1,000 rows; query result was truncated by row limit`
- `Pivot covers 726 visible rows after local filter`
- `Full export is a new execution and may not match the displayed rows`

The default remains a simple grid. Advanced panels open on demand and are lazy
loaded.

## 7. Architecture

### Frontend

- Extend result state with stable column IDs by ordinal and SQL type metadata.
- TanStack table controls loaded sort/filter/visibility/selection.
- Virtualize rows and columns; retain accessible off-screen semantics.
- Use dedicated Web Workers for find, group, pivot, and chart aggregation.
- Store view configuration in workspace payload, never result values.
- Lazy-load chart/pivot libraries after dependency and bundle review.

### Backend

New modules:

- `routers/results.py`
- `services/result_export_service.py`
- `services/result_format_service.py`
- `database/result_artifact_store.py` for metadata/jobs only
- `models/results.py`

Reuse and extend `query_run_service`:

- carry richer output type metadata;
- support a streaming export consumer under existing read-only validation;
- maintain cancellation and session ownership;
- optionally open a separately owned read-only export connection only through
  connection service and capability policy.

## 8. Models

`ResultDescriptor`:

```text
run_id, workspace_id, workspace_revision, source_hash, binding,
columns[{id, ordinal, name, sql_type, nullable, sensitivity}],
coverage{status, fetched_rows, total_rows, total_known, truncation_reason},
elapsed_ms, created_at, expires_at, stale_reason
```

`ResultViewDefinition`:

```text
hidden/pinned/order/widths,
loaded_filters, loaded_sorts,
grouping/pivot/chart configuration,
view_version
```

`ExportDefinition`:

```text
source: loaded_selection | loaded_result | rerun_query,
run/workspace/source identity,
format, selected ordinals, formatting options,
limits, destination policy, expected binding/revision
```

No result row is stored in these durable models.

## 9. API

- `GET /api/results/{run_id}/descriptor`
- `GET /api/results/{run_id}/pages`
- `DELETE /api/results/{run_id}`
- `POST /api/results/exports`
- `GET /api/results/exports/{job_id}`
- `DELETE /api/results/exports/{job_id}`
- `GET /api/results/exports/{job_id}/download`
- `GET/POST/PUT/DELETE /api/results/export-profiles...`
- `POST /api/query/transform-from-result-view`

Loaded result export may upload selected bounded rows only if the server does not
already retain the run page, with a strict byte limit and no telemetry/logging.
Preferred flow reads the owned ephemeral query run server-side.

## 10. Accuracy contract

- Local sort/filter/group/pivot/chart labels use `observed_exact` only when the
  result descriptor proves all rows were fetched.
- A complete result with cell truncation is not exact.
- Full export is tied to its own execution and metrics, not the displayed run.
- Client-side string comparison may differ from SQL Server collation; local sort
  and filter show this limitation.
- Numeric aggregations use documented decimal rules and surface overflow/type
  coercion instead of silently falling back to floating point.
- Date/time display preserves original offset/type metadata where available.
- "Create query from view" is statically transformed and must pass current
  database validation.

## 11. Security and privacy

- Result values remain memory/ephemeral-run only.
- Clipboard is an explicit user action and warns for very large/sensitive data.
- Classified/sensitive columns are marked using current metadata and may require
  extra export confirmation/policy.
- CSV/XLSX formula injection, HTML escaping, JSON encoding, binary handling, and
  Unicode are tested.
- Downloads require principal/session ownership and short expiry.
- Temporary files use safe generated names, restrictive permissions, cleanup,
  and approved directories.
- Export profiles never retain destination credentials.
- Automation uses a separate plan and cannot inherit arbitrary interactive file
  destinations.

## 12. Limits and performance

Proposed defaults:

- interactive result: existing 1,000 rows and configured byte/cell limits;
- loaded local transform ceiling: 100,000 cells;
- pivot: 50,000 input rows when available, 10,000 output cells;
- chart: 5,000 points before aggregation, 100 categories, 20 series;
- full export: disabled by default until operator sets row/byte/time ceilings;
- download expiry: 15 minutes;
- temporary artifact retention: 24 hours maximum, normally deleted after
  successful download.

Budgets:

- grid scroll target 60 fps;
- local filter/sort 10k rows p95 below 250 ms in worker where needed;
- initial toolbar adds below 50 KB compressed before lazy modules;
- cancellation acknowledgement below one second, database interruption best
  effort and visible.

## 13. Failure handling

- A failed transform leaves original result intact.
- A failed/cancelled export deletes incomplete temp output.
- Disk full/path denied returns stable error and no partial download.
- Lost SQL session terminates rerun export; loaded export may continue from
  existing ephemeral pages if ownership remains valid.
- Source or binding change before dispatch returns `STALE_RESULT_SOURCE`.
- Expired result offers rerun, not an empty success.
- Unsupported type displays/exports through an explicit safe representation or
  blocks with affected ordinals.
- Feature disable cancels queued exports and drains/cancels running exports
  according to safe file cleanup.

## 14. Observability

Sanitized metrics:

- grid rows/columns/cells buckets and interaction latency;
- filter/sort/group/pivot/chart action and duration;
- export format/source/status/rows/bytes/duration buckets;
- truncation, formula-neutralization, type-block, cancellation, cleanup error;
- result eviction/expiry/stale reason.

No values, column names, SQL, filenames, or paths.

## 15. Tests

- Duplicate/empty/Unicode column names and stable ordinals.
- Null, empty, binary, decimal, money, float, date/time/offset, GUID, XML, JSON,
  spatial, hierarchy, and LOB cells.
- Local collation caveat and deterministic numeric aggregation.
- Truncated/partial/exact coverage labels across every view.
- Selection/copy keyboard and clipboard size limits.
- CSV/JSON/Markdown/HTML/XLSX golden exports.
- Formula injection and HTML/JSON escaping.
- Streaming export cancellation, timeout, restart, disk full, temp cleanup.
- Database switch/source edit/stale result races.
- Pivot/chart cardinality and memory limits.
- Restricted/sensitive column export policy.
- Accessibility of virtual grid, toolbar, pivot, chart alternative, and status.
- Existing query-run paging/cancellation regression tests.

## 16. Rollout

1. Rich descriptor and stable ordinal model behind flag.
2. Column/selection/copy/find.
3. Loaded sort/filter/calculation.
4. Loaded grouping/pivot.
5. Loaded export formats.
6. Streaming rerun export after security/ops approval.
7. Charts last and lazy.

Rollback hides workbench actions, cancels jobs, cleans temporary outputs, and
keeps the existing result grid/query run behavior.

### Phase 1 implementation progress (2026-07-29)

Rollout step 1 is implemented behind the default-off deployment ceiling and
default-disabled SQL-principal preference:

- `models/results.py` defines a strict, metadata-only result descriptor with
  stable zero-based ordinals and IDs that never use display names as keys;
- query-run creation retains database-verified `sp_describe_first_result_set`
  metadata, a source hash, backend-resolved scope binding, context generation,
  workspace/browser identity when supplied, timing, and expiry;
- `GET /api/results/{run_id}/descriptor` rechecks deployment, preference,
  exact principal, and exact live-session ownership and returns stable
  structured errors;
- exact coverage is emitted only for completed, non-truncated runs. Row, byte,
  or cell-ceiling truncation reports an unknown total and unresolved evidence;
- duplicate and empty names remain ordinal-addressed, and verified binary SQL
  types declare their existing hex representation;
- result pages remain bounded in process memory under the existing
  `/api/query-runs` lifecycle. No result row/cell value, SQL text, or parameter
  was added to SQLite, history, telemetry, or descriptor output. Column names
  appear only in the explicitly requested descriptor, never durable storage or
  telemetry;
- shared scope binding moved to a canonical model/service reused by Daily
  Workspace V3 and Result Workbench;
- TypeScript contracts and an API client method are present, but the current
  grid, toolbar, paging, and navigation remain unchanged when the flag is off
  or on.

Initial requirement traceability:

| Requirement | Phase 1 evidence | Remaining work |
|---|---|---|
| `RWB-FR-004` | Stable ordinal IDs; duplicate display names covered by tests | Grid actions must consume IDs |
| `RWB-FR-005` | JSON preserves null/empty/whitespace; binary type declares hex encoding; truncation is explicit coverage | Dedicated cell-unavailable/truncated display and value viewer |
| `RWB-FR-014` | Descriptor distinguishes exact, pending, failed, cancelled, and bounded-prefix coverage | Coverage toolbar/banner on every view |
| `RWB-FR-050` | Opaque run ID, source hash, binding, context generation, schema, timestamps, and expiry | V3 workspace revision integration and stale transitions |

Focused tests cover flag-off behavior, exact session ownership, duplicate names,
stable ordinals, SQL type/binary metadata, exact versus truncated coverage,
absence of values from the descriptor, server-verified creation context, route
registration, and existing query-run/Daily Workspace regressions.

### Phase 2 implementation progress (2026-07-30)

The enabled Result Workbench now provides coverage-labelled virtualized grid
navigation, loaded-only filter/sort/search, exact-decimal column aggregates,
bounded user-configured pivots and accessible chart alternatives, and
CSV/TSV/JSON/Markdown/HTML loaded exports. Loaded operations do not rewrite or
rerun SQL and state their client-collation and bounded-prefix limitations.

Full CSV/JSON export is implemented as a separate rerun job. It accepts only an
owned completed result bound to an immutable Daily Workspace revision, reloads
the encrypted exact revision, compares the source hash, rejects unavailable
runtime parameters, rechecks principal/server/database scope, and repeats
current database validation. One worker streams from a fresh connection under
row/cell/byte/disk ceilings into a managed `.tmp` file, fsyncs and atomically
renames it, neutralizes spreadsheet formulas, supports cancellation, and
removes partial/expired output. JSON uses column and row arrays so duplicate or
empty display names cannot overwrite values.

## 17. Acceptance criteria

- [x] Every view displays correct result coverage and truncation.
- [x] No result rows are stored in workspace/history/telemetry/SQLite.
- [x] Loaded transformations never silently rerun or rewrite SQL.
- [x] Full export reparses, revalidates, rechecks binding, and is bounded.
- [x] Formula injection and temp-file controls pass security tests.
- [x] Cancellation and cleanup leave no usable partial artifact.
- [ ] Grid/pivot/chart performance and memory budgets pass.
- [x] Duplicate columns and supported SQL types round-trip correctly.
- [ ] Accessibility acceptance passes.
- [x] Existing result grid remains healthy with flag disabled.
