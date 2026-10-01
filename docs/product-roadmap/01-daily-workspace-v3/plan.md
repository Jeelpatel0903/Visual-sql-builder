# Daily Workspace V3 plan

Status: In implementation  
Deployment flag: `DAILY_WORKSPACE_V3_ENABLED=false`  
Principal preference: `daily_workspace_v3`  
Owner: Query Builder frontend/backend  
Plan version: 1.0

## 1. Outcome

Turn Query Builder from one transient canvas into a fast, recoverable,
keyboard-first multi-query workspace while preserving the current lossless SQL
and database validation guarantees.

The feature combines:

- multiple independently bound query tabs;
- encrypted autosave and crash/session recovery;
- schema- and alias-aware SQL completion;
- safe SQL formatting;
- parameterized snippets;
- command/keyboard actions;
- persistent, unmistakable server/database/environment context.

## 2. Current baseline and gap

Current Query Builder has one Zustand canvas store and one SQL/canvas/results
workspace. Saved queries have encrypted revisions, but unsaved recovery drafts
are intentionally disabled. The CodeMirror editor loads the SQL language
extension without a current-schema completion source or product formatting and
snippet services.

This plan must preserve:

- exact source until the user explicitly applies a transformation;
- one read-only SELECT execution policy;
- ScriptDOM parsing and SQL Server result-description validation;
- current consistency modes and NOLOCK handling;
- atomic database switching;
- stale response guards and bounded result execution;
- existing saved-query compatibility.

## 3. Goals

- A user can keep several queries open and switch without losing context.
- A restart restores tabs, order, binding, and last acknowledged content.
- Completion understands current tables, aliases, columns, functions, and
  visible CTE names.
- Formatting is explicit, undoable, and cannot silently change semantic tokens.
- Snippets remove repetitive typing without bypassing validation.
- Keyboard paths cover common daily actions.
- Every tab visibly identifies server, database, and environment.
- Inactive tabs do not retain heavy canvas/results memory.

## 4. Non-goals

- Running multiple statements or batches.
- Cross-database execution.
- Offline plaintext SQL persistence in browser storage.
- Automatic conflict merging of two SQL revisions.
- Full IDE project/file/VCS behavior.
- Server object rename/deployment.
- AI autocomplete in the initial release.

## 5. Personas and primary journeys

### Analyst

Opens three queries for the same database, uses completion and snippets, runs
one, compares results manually, closes the app, and resumes next day.

### SQL developer

Pins a diagnostic query, opens a saved revision in a new tab, formats a selected
clause, and navigates among query, schema, and SP workspaces.

### Production support user

Opens a read-only query on a production-classified connection and always sees a
red production context without relying on tab title or memory.

### Recovery journey

After a process crash, the app lists recoverable tabs with last checkpoint time,
binding, clean/dirty state, and conflict status. Nothing runs automatically.

## 6. Functional requirements

### Workspace and tabs

- `DWS-FR-001`: Create, rename, duplicate, pin, reorder, close, reopen, and
  discard query tabs.
- `DWS-FR-002`: Every tab has opaque workspace ID, revision, source hash,
  server/database binding, environment, and context generation.
- `DWS-FR-003`: Tabs support states `empty`, `loading`, `clean`, `dirty`,
  `saving`, `conflict`, `unavailable`, and `recoverable`.
- `DWS-FR-004`: Closing a dirty tab requires Save, Keep recoverable, or Discard;
  browser/desktop shutdown uses a consolidated unsaved-work warning.
- `DWS-FR-005`: Maximum 100 active tabs and 500 retained workspaces per
  principal by default; limits are visible and actionable.
- `DWS-FR-006`: Tab titles disambiguate duplicates using database/server context
  in accessible text and tooltips.
- `DWS-FR-007`: Inactive heavy canvas/result state is serialized and released;
  opening restores it lazily.

### Binding and database switching

- `DWS-FR-010`: A tab is bound to the exact backend-resolved server/database and
  never silently follows a global switch.
- `DWS-FR-011`: Global database switch offers Close, Rebind copy, or Keep
  unavailable for tabs bound to the old context.
- `DWS-FR-012`: Rebind creates a new revision/copy, reloads schema, reparses,
  validates object binding, clears results/evidence, and shows all unresolved
  identifiers.
- `DWS-FR-013`: Server, database, login display, and environment are persistently
  visible in the workspace chrome; production cannot be represented by color
  alone.
- `DWS-FR-014`: Unclassified connections show an explicit warning; operations
  governed by existing policies stay blocked.

### Autosave and recovery

- `DWS-FR-020`: Dirty work checkpoints to encrypted backend persistence after a
  two-second idle debounce and at least every 30 seconds while editing.
- `DWS-FR-021`: Explicit save flushes immediately and returns the committed
  revision before showing clean.
- `DWS-FR-022`: Checkpoint contains exact SQL, QueryDocument/canvas version,
  layout, editor selection/folds, consistency mode, and parameter-profile
  reference; it excludes result rows and transient evidence.
- `DWS-FR-023`: No raw SQL draft is written to `localStorage`, session storage,
  telemetry, logs, URL, or crash report.
- `DWS-FR-024`: Browser storage contains only opaque workspace ID, last known
  revision, tab order, and non-sensitive display preferences.
- `DWS-FR-025`: Revision conflict never overwrites either side. UI offers Open
  latest, Open both, Copy SQL, or Discard local.
- `DWS-FR-026`: Recovery does not execute, validate, format, rebind, or contact
  an AI provider automatically.
- `DWS-FR-027`: Autosave retention keeps bounded checkpoints and protects
  explicit revisions from checkpoint cleanup.
- `DWS-FR-028`: When backend is unavailable, editing remains in memory and a
  visible "not saved" state persists; navigation/close warns the user.

### Smart completion

- `DWS-FR-030`: Completion suggests T-SQL keywords/functions, current
  permission-visible schemas/objects, aliases, columns, CTE names, and saved
  snippets.
- `DWS-FR-031`: Suggestions are position/context aware: `FROM` prefers sources,
  `alias.` only lists bound columns, function calls show parameter help, and
  ambiguous unqualified columns show their source.
- `DWS-FR-032`: Completion sources use current context generation and catalog
  stamp; stale responses are discarded.
- `DWS-FR-033`: Metadata origin and state are visible:
  current catalog, quick catalogue, stale snapshot, or unavailable.
- `DWS-FR-034`: Selecting completion inserts safely bracketed identifiers
  according to a user/team option without changing existing source.
- `DWS-FR-035`: Completion remains usable during an incomplete statement using a
  bounded lexical/partial parse fallback, clearly separate from verified
  binding.
- `DWS-FR-036`: Completion never shows objects hidden from the current SQL
  principal.
- `DWS-FR-037`: Index build and filtering are cancellable and worker-backed for
  large catalogs.

### Formatting

- `DWS-FR-040`: Format document and format selection are explicit actions with
  preview/undo.
- `DWS-FR-041`: Formatting supports personal and team profiles for case,
  indentation, wrapping, commas, joins, aliases, and identifier quoting.
- `DWS-FR-042`: Parser service returns formatted source, diagnostics, changed
  ranges, parser version, source hash, and a semantic-token equivalence result.
- `DWS-FR-043`: Formatting is blocked if exact tokens for statements,
  identifiers, operators, literals, hints, comments, or directives would be
  lost or reordered outside approved whitespace/comment layout rules.
- `DWS-FR-044`: Formatted output is reparsed through the existing query policy;
  it becomes a dirty draft and requires Apply before Run.
- `DWS-FR-045`: Unsupported constructs are left unchanged or block the action;
  there is no best-effort silent rewrite.

### Snippets

- `DWS-FR-050`: Create, edit, duplicate, delete, search, import, and export
  personal snippets.
- `DWS-FR-051`: Snippets support named placeholders, choices, tab order,
  selected-text wrapping, and a final cursor position.
- `DWS-FR-052`: Snippet expansion is pure editor text insertion and never runs.
- `DWS-FR-053`: Snippets are encrypted because they may contain SQL or comments.
- `DWS-FR-054`: Team snippets are read-only or revision-controlled according to
  Team Query Library roles.
- `DWS-FR-055`: Snippets cannot define executable macros, filesystem access, or
  network actions.

### Keyboard and command actions

- `DWS-FR-060`: Command palette exposes tab, save, format, Apply, Validate, Run,
  cancel, schema search, navigation, parameter, result, and feature handoff
  actions.
- `DWS-FR-061`: Default shortcuts are documented, discoverable, conflict-aware,
  and keyboard-remappable where feasible.
- `DWS-FR-062`: `Ctrl+Enter` behavior is unambiguous and configurable between
  Validate and Run; default must not bypass Apply/validation.
- `DWS-FR-063`: Destructive local actions require confirmation and cannot be
  triggered by a single ambiguous shortcut.

## 7. UX specification

Workspace chrome:

- top tab strip with pin, dirty, conflict, saving, and binding indicators;
- overflow/search menu instead of rendering hundreds of tabs;
- permanent connection ribbon with environment text, server, database, and
  principal display;
- mobile workspace switcher replacing a full tab strip;
- status bar for catalog freshness, parser status, save state, cursor position,
  and active parameter profile.

Recovery center:

- lists workspace name, binding, last checkpoint, source size, and reason;
- bulk restore is allowed but lazy;
- incompatible/corrupt entries remain downloadable as encrypted-support metadata
  only where safe; raw recovery SQL requires the authenticated owner and normal
  decryption path.

Completion:

- keyboard-first list with type icons, qualified name, data type, key/index
  markers, and evidence freshness;
- no sensitive samples/descriptions beyond current metadata permission;
- loading does not block typing.

## 8. Architecture

### Frontend

Replace the singleton-only assumption with:

- `workspace-index-store`: lightweight tab identities/order/status/binding;
- `workspace-runtime-store`: active/lazily loaded Query Builder state keyed by
  workspace ID;
- serializer/migrator for versioned canvas/editor payloads;
- `useWorkspaceGeneration` stale-response guard;
- CodeMirror completion, parameter help, snippet, command, and formatting
  extensions;
- web worker for catalog indexing and completion filtering.

Only the active workspace owns mounted React Flow and result-grid resources.
Switching serializes the old runtime state, aborts its UI requests, and loads the
new state.

### Backend

New modules:

- `routers/workspaces.py`
- `services/workspace_service.py`
- `database/workspace_store.py`
- `models/workspace.py`

Parser additions:

- completion context endpoint only if frontend partial parsing is insufficient;
- formatting endpoint in the ScriptDOM service;
- deterministic token inventory/equivalence result.

Reuse:

- `feature_access_service` for availability;
- `connection_service` session/binding;
- `schema_service`/Schema Explorer snapshots for metadata;
- existing query parse/edit/validate/run endpoints;
- common SQLite transaction/encryption and runtime telemetry.

## 9. Data model

Use shared `roadmap_workspaces` and `roadmap_workspace_revisions`.

Workspace encrypted payload version 1:

```json
{
  "payload_version": 1,
  "sql": "SELECT ...",
  "consistency_mode": "exact",
  "document": {"analyzer_version": "...", "source_hash": "..."},
  "canvas": {"version": 3, "state": {}, "positions": {}},
  "editor": {"anchor": 0, "head": 0, "folds": []},
  "active_parameter_profile_id": null,
  "ui": {"panel_sizes": {}, "mobile_view": "canvas"}
}
```

Results, rows, validation evidence, completion lists, and transient errors are
not persisted in the workspace payload.

## 10. API plan

- `GET /api/workspaces`
- `POST /api/workspaces`
- `GET /api/workspaces/{id}`
- `PUT /api/workspaces/{id}`
- `POST /api/workspaces/{id}/checkpoint`
- `GET /api/workspaces/{id}/revisions`
- `GET /api/workspaces/{id}/revisions/{revision}`
- `POST /api/workspaces/{id}/restore`
- `DELETE /api/workspaces/{id}`
- `POST /api/workspaces/{id}/rebind/preview`
- `POST /api/workspaces/{id}/rebind`
- `GET/POST/PUT/DELETE /api/workspaces/snippets...`
- `POST /api/query/format`

Headers carry database session and opaque browser workspace. Save/checkpoint
requests include expected revision, source hash, context generation, and
idempotency key.

## 11. Accuracy and safety

- Completion is a productivity hint, not database verification.
- A completion item carries catalog freshness and object identity.
- Formatting equivalence covers deterministic token/AST invariants but is not
  called database verified.
- Rebind always reparses and database-validates; unresolved items block Run.
- Recovery source is labelled by checkpoint time/revision and may be stale
  relative to schema.
- Run remains controlled exclusively by current Query Builder validation.
- Production binding is textually persistent and logged only as an environment
  category.

## 12. Performance budgets

- 100 tabs listed without mounting 100 editors/canvases.
- Active tab switch p95 below 100 ms when runtime is cached and below 500 ms
  when decrypted from local backend on reference desktop.
- Typing introduces no main-thread task over 50 ms.
- Completion first response p95 below 150 ms from cached catalog and below
  500 ms during incremental large-catalog search.
- Checkpoint payload maximum 2.5 MB and p95 acknowledgement below 250 ms on
  reference desktop.
- Completion index supports 250,000 columns within a bounded worker memory
  target established before implementation approval.

## 13. Security and privacy

- Exact SQL, snippets, and editor state are encrypted at rest.
- Raw SQL never enters browser persistence or telemetry.
- Completion uses only current principal-visible metadata.
- Snippet import validates size/encoding and treats content as untrusted text.
- No HTML execution in snippet names/descriptions.
- Workspace IDs are not authorization.
- Recovery/deletion endpoints verify owner principal and binding.
- Production environment color cannot be user-overridden per tab.

## 14. Failure and recovery

- Backend save failure leaves tab dirty with retry action.
- SQLite busy uses bounded retry outside UI main path.
- Corrupt payload opens a safe error without clearing other tabs.
- Unknown payload version is preserved and blocked, not rewritten.
- Parser unavailable permits editing/saving but blocks Apply/format/Run as
  existing policy requires.
- Catalog unavailable disables metadata completion but keeps keyword/snippet
  completion.
- Feature flag off falls back to the existing single Query Builder using an
  explicitly selected/exported workspace; no data is deleted.

## 15. Observability

Record sanitized:

- workspace created/opened/checkpointed/recovered/conflicted/deleted;
- tab count bucket and checkpoint payload-size bucket;
- completion latency/source/result-count bucket/acceptance;
- formatting success/block/undo;
- stale response discarded;
- rebind success/unresolved/failure;
- crash recovery outcome.

Never record SQL, names, cursor content, snippets, object identifiers, or raw
diagnostics.

## 16. Test plan

- Workspace serialization round-trip and version migration.
- Revision conflict, idempotency, autosave debounce, and retention.
- Rapid tab switching with out-of-order parse/schema/run responses.
- Database switch/rebind and principal/permission change.
- Crash/restart/browser refresh/desktop Safe Mode.
- Completion contexts for aliases, joins, CTEs, subqueries, incomplete SQL,
  Unicode/quoted identifiers, duplicate column names, and large catalogs.
- Completion authorization against restricted principals.
- Formatter golden corpus, token/comment preservation, undo, and unsupported
  syntax block.
- Snippet placeholder/navigation/import limits/XSS.
- Keyboard, screen reader, focus, mobile, high contrast.
- Existing Query Builder V2 E2E suite with flag off and on.
- Memory test with 100 tabs and a large active canvas.

## 17. Rollout

1. Add schemas/store/API with flag off.
2. Ship read-only workspace list/import compatibility.
3. Internal enable with autosave but existing editor.
4. Enable multi-tab runtime.
5. Enable completion.
6. Enable formatting and snippets after parser corpus passes.
7. Canary recovery across deliberate crashes/restarts.
8. Expand by principal; keep existing Builder fallback for one release.

Rollback disables V3, leaves encrypted workspace tables dormant, and opens the
chosen workspace as an existing Query Builder draft after explicit user action.

### Implementation progress — 2026-07-29

Phase 1 (schemas/store/API with the flag off) is implemented:

- `DAILY_WORKSPACE_V3_ENABLED` defaults to `false`; routes independently enforce
  the deployment ceiling and `daily_workspace_v3` principal preference.
- checksummed `roadmap_001_core_identity_jobs` and
  `roadmap_002_workspaces_revisions` additive migrations run through the shared
  SQLite transaction/WAL path;
- the backend resolves installation, principal, server, database, environment,
  and context generation rather than accepting those identities from clients;
- version-1 workspace payloads are bounded, context-authenticated, encrypted
  independently, and exclude result/evidence data by contract;
- create, list, read, explicit save, checkpoint, revision read, restore, and
  delete routes use stable errors, optimistic revisions, and idempotency keys;
- autosave retention keeps the newest configured checkpoints without deleting
  explicit revisions;
- database switching now persists and increments a context generation so later
  tab/runtime work can discard stale responses;
- matching TypeScript contracts/API methods are checked in, but no V3 tab
  runtime, autosave timer, recovery UI, completion, formatting, snippet, or
  command behavior is enabled in this phase.

Initial requirement traceability:

| Requirement | Phase 1 evidence | Remaining work |
|---|---|---|
| `DWS-FR-002` | Backend identity, revision, source hash, binding, environment, and context generation | Tab/runtime presentation |
| `DWS-FR-005` | Configurable hard ceiling of 500 retained principal workspaces | 100-active-tab UI ceiling |
| `DWS-FR-010` | Persisted backend-resolved exact binding; cross-principal/server reads fail closed | Switch/rebind UX |
| `DWS-FR-020`–`DWS-FR-022` | Encrypted bounded checkpoint/save API and versioned payload | Debounce/periodic frontend scheduler |
| `DWS-FR-023`–`DWS-FR-024` | No browser persistence was added; list contracts contain metadata only | Opaque browser index implementation and scans |
| `DWS-FR-025`–`DWS-FR-027` | Deterministic conflicts, non-executing restore, bounded checkpoint retention | Conflict/recovery UI |

Focused backend tests cover migrations, encryption-at-rest, authenticated
binding context, cross-scope isolation, idempotency, stale revisions, retention,
restore, source-hash races, flag-off behavior, and public-model boundaries.

## 18. Acceptance criteria

- [x] No acknowledged checkpoint is lost across supported crash/restart tests.
- [x] A stale/conflicting checkpoint never overwrites a newer revision.
- [x] Raw SQL/snippets are absent from browser storage, logs, and telemetry.
- [x] Completion never leaks objects hidden from the current principal.
- [x] Formatting never applies when token/equivalence checks fail.
- [x] Rebound workspaces cannot Run before current validation.
- [ ] 100-tab performance and memory budgets pass.
- [ ] All keyboard/accessibility journeys pass.
- [x] Existing saved queries open and save correctly with flag on/off.
- [ ] Emergency disable and prior-version rollback drills pass.
