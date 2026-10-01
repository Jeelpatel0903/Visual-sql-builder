# Global Navigation and Safe Refactoring plan

Status: Proposed  
Deployment flag: `GLOBAL_NAVIGATION_ENABLED=false`  
Principal preference: `global_navigation`  
Owner: Schema intelligence and editor experience  
Plan version: 1.0

## 1. Outcome

Let users reach any relevant database object, query artifact, definition,
reference, or product action in seconds without manually switching tabs and
repeating searches.

Provide:

- global command palette;
- permission-scoped object and column search;
- recent/favourite queries and objects;
- go-to-definition and peek definition;
- find references/impact;
- cross-workspace handoffs;
- safe local SQL refactoring with preview;
- database-object rename impact/script preview only.

## 2. Current baseline and gap

Schema Explorer already has indexed, permission-scoped search, object details,
dependencies, impact graphs, history, and deep links. Query Builder has a schema
sidebar, and Insights has simpler loaded-schema search. Navigation is fragmented
by workspace; editor identifiers do not consistently offer go-to-definition or
references, and there is no application-wide command registry/palette.

The plan must use Schema Explorer's authoritative snapshots and stable IDs,
rather than build a second catalog.

## 3. Goals

- Open object/query/action with one keyboard flow.
- Resolve the identifier at the cursor using current ScriptDOM scope.
- Distinguish exact, ambiguous, inferred, inaccessible, and stale targets.
- Navigate across Builder, Explorer, SP Viewer/Diagram/Builder/Profiler,
  Performance Lab, Accuracy Gate, history, and team library.
- Preview every refactor and verify source transformation before Apply.
- Keep search fast on the existing large-catalog corpus.

## 4. Non-goals

- Unauthenticated cross-principal global search.
- Full-text indexing of result values or parameter values.
- Automatic database object rename/deployment.
- Guessing dynamic SQL references.
- Treating dependency catalog rows as complete where SQL Server cannot prove
  them.
- Replacing Schema Explorer.

## 5. Functional requirements

### Command palette

- `NAV-FR-001`: Open through a documented shortcut and accessible button.
- `NAV-FR-002`: Search registered actions, open workspaces, saved/team queries,
  recent history, favourites, and current permission-visible database objects.
- `NAV-FR-003`: Action availability reflects connection, feature flags,
  permissions, environment, active workspace state, and keyboard context.
- `NAV-FR-004`: Results are grouped and labelled by type/scope/database with
  icons plus text.
- `NAV-FR-005`: Search never executes an action until user selects it; destructive
  actions retain their normal confirmation.
- `NAV-FR-006`: Recent actions improve local ordering without exposing user
  activity to telemetry.
- `NAV-FR-007`: Commands have stable IDs, title, keywords, shortcut, required
  capabilities, handler, and safe disabled reason.

### Global search

- `NAV-FR-010`: Search exact, prefix, fuzzy, qualified name, description, type,
  column, index, constraint, routine, trigger, saved query, and team artifact.
- `NAV-FR-011`: Current database is default; all indexed databases is an explicit
  scope and revalidates permission fingerprints.
- `NAV-FR-012`: Search uses cancellation, debounce, cursor pagination, and stale
  generation guards.
- `NAV-FR-013`: Each result carries object/artifact identity, binding, evidence
  freshness, match reason, and permitted actions.
- `NAV-FR-014`: No result from a stronger principal/snapshot is returned.
- `NAV-FR-015`: Search index excludes SQL text, comments, values, result rows,
  encrypted definitions, and private artifacts unless a separately authorized
  owner-only search path decrypts bounded candidates.
- `NAV-FR-016`: Selecting an object opens the best feature based on explicit
  object kind, with a menu to choose alternatives.

### Cursor resolution

- `NAV-FR-020`: ScriptDOM returns identifier/reference at cursor with scope,
  alias resolution, candidate stable IDs, source spans, and ambiguity.
- `NAV-FR-021`: Resolve table/view/column/CTE/alias/parameter/function/procedure
  references supported by current QueryDocument.
- `NAV-FR-022`: Incomplete source may use a lexical fallback labelled inferred;
  go-to-definition requiring certainty asks user to choose.
- `NAV-FR-023`: Database/catalog stamp and source hash bind resolution.
- `NAV-FR-024`: Cross-database, dynamic, temp, inaccessible, encrypted, or
  ambiguous references are unresolved with remediation.

### Go-to and peek

- `NAV-FR-030`: Go to table/view/column opens Schema Explorer detail.
- `NAV-FR-031`: Go to procedure opens SP Viewer by default; user may choose
  Diagram, Builder import, Profiler, or source.
- `NAV-FR-032`: Go to local alias/CTE/parameter moves within editor.
- `NAV-FR-033`: Peek shows bounded metadata/definition excerpt only when current
  permissions allow it and identifies source/evidence.
- `NAV-FR-034`: Navigation preserves origin so Back returns focus/cursor/scroll.
- `NAV-FR-035`: Deep links contain only opaque IDs and requested view, not SQL,
  values, credentials, or definitions.

### Find references and impact

- `NAV-FR-040`: Local query references use ScriptDOM exact spans.
- `NAV-FR-041`: Database references reuse current Schema Explorer dependencies,
  module analysis, and impact graph.
- `NAV-FR-042`: Results group incoming/outgoing, schema-bound/catalog,
  statically-resolved, dynamic/unresolved, and artifact references.
- `NAV-FR-043`: Coverage and permission limitations remain visible.
- `NAV-FR-044`: Clicking a reference opens exact source span where available.
- `NAV-FR-045`: Team/personal query references are visible only to authorized
  actors and searched through encrypted-owner/team indexes without exposing SQL.

### Local safe refactoring

- `NAV-FR-050`: Rename local table alias, CTE name, output alias where safe,
  and typed query parameter across deterministically bound occurrences.
- `NAV-FR-051`: Extract supported expression/subquery to CTE may be added only
  after Complex Visual SQL transformation equivalence gates.
- `NAV-FR-052`: Parser service owns transformations and returns exact changed
  ranges, text diff, semantic/token equivalence, and diagnostics.
- `NAV-FR-053`: Preview lists every occurrence and unresolved lookalike;
  user may cancel but cannot partially apply a transformation whose consistency
  requires all occurrences.
- `NAV-FR-054`: Applied refactor creates dirty SQL, preserves undo, and requires
  Apply/database validation.
- `NAV-FR-055`: Comments/string literals are unchanged unless user chooses a
  separate textual replace action.

### Database-object rename preview

- `NAV-FR-060`: Preview resolves exact object identity and current dependencies,
  permissions, schema-bound blockers, dynamic/unresolved references, team/query
  artifacts, and estimated blast radius.
- `NAV-FR-061`: Generate a reviewable script/report only; no execution endpoint.
- `NAV-FR-062`: SQL Server rename limitations and non-updated module definitions
  are prominently documented.
- `NAV-FR-063`: Generated script is database/object identity-bound, timestamped,
  labelled unexecuted, and invalidated by catalog change.

## 6. UX

Palette result example:

```text
Object
  dbo.Customers          Table · Sales · catalog verified
  dbo.CustomerSummary    View  · Sales · definition available

Query
  Monthly revenue        Personal saved query · rev 12

Action
  Validate current query Ctrl+Shift+V
```

Identifier context menu:

- Go to definition
- Peek definition
- Find references
- Open impact graph
- Rename locally
- Copy qualified name

Ambiguity opens a chooser with candidate qualified name, kind, database, and
evidence. It never selects by shortest name silently.

## 7. Architecture

### Frontend

- global command registry with feature-owned lazy registrations;
- palette store independent of active feature;
- navigation history stack with opaque origin descriptors;
- CodeMirror cursor-resolution and refactor extensions;
- lazy peek/reference panels;
- worker-backed local filtering for cached results.

### Backend

New modules:

- `routers/navigation.py`
- `services/navigation_service.py`
- `services/reference_service.py`
- `services/refactor_service.py`
- `database/navigation_store.py` for recents/favourites/index metadata
- `models/navigation.py`

Reuse:

- Schema Explorer search/object/impact and permission fingerprint;
- AI grounding module analysis only as deterministic backend functionality,
  without requiring an AI provider;
- ScriptDOM QueryDocument/source spans;
- saved query/history/team authorization;
- existing deep-link and feature access handling.

Avoid calling internal HTTP endpoints from services; extract shared domain
services with direct typed calls.

## 8. Index and models

`NavigationTarget`:

```text
id, kind, display_name, qualified_name,
binding, parent_id, match_reason/score,
evidence_status/snapshot/catalog_stamp,
available_actions, unavailable_reason
```

`SourceReference`:

```text
reference_kind, target identity/candidates,
source identity/span, binding,
resolution status/evidence/limitations
```

`RefactorPreview`:

```text
operation, base_source_hash, parser_version,
new_source, changed_ranges, semantic_changes,
unresolved_occurrences, diagnostics, expires_at
```

Navigation search reuses Explorer FTS/LIKE indexes. A small separate index stores
opaque artifact names/types only after authorization design; encrypted SQL is
not indexed in plaintext.

## 9. API

- `GET /api/navigation/search`
- `POST /api/navigation/resolve-at-position`
- `POST /api/navigation/references`
- `POST /api/navigation/peek`
- `POST /api/navigation/refactors/preview`
- `POST /api/navigation/refactors/apply`
- `POST /api/navigation/database-rename-preview`
- `GET/PUT /api/navigation/favourites`
- `GET/DELETE /api/navigation/recents`
- `GET /api/navigation/commands/capabilities`

Refactor preview tokens are source/binding/revision-bound, short-lived, and
single-use or revalidated on apply.

## 10. Accuracy contract

- Catalog object identity: `catalog_verified`.
- Query reference resolved by ScriptDOM/current catalog: `statically_proven` or
  `catalog_verified` as appropriate.
- SQL dependency catalog alone includes its catalog evidence/known limitations.
- Name/fuzzy candidates: `inferred`.
- Dynamic SQL or inaccessible definitions: `unresolved`.
- Local refactor applies only when all semantic occurrences are proven.
- Database rename preview never claims complete impact when dynamic/inaccessible
  references exist.

## 11. Security and privacy

- Backend authorizes every target and action.
- Search caches are permission-fingerprint scoped.
- Private/team artifact names may be sensitive and never appear cross-scope.
- Peek definitions are bounded, permission-checked, encrypted in transit/local
  process, and excluded from logs/telemetry.
- Deep links/share URLs contain opaque IDs.
- Refactor inputs are treated as untrusted SQL and size bounded.
- Generated database rename scripts are never executable through this API.
- Recents are principal-scoped, retention-bounded, and locally deletable.

## 12. Performance

- Palette open below 100 ms with local actions/recents.
- Cached current-database search p95 below 200 ms.
- Cursor resolve p95 below 300 ms for ordinary supported query and below one
  second with current catalog lookup.
- First 50 results only, cursor pagination for more.
- Cancel stale searches within one event loop/request boundary.
- Large reference sets page and graph progressively.
- Global search does not trigger full catalog refresh on each keystroke.

## 13. Failure handling

- Stale snapshot result prompts refresh/re-resolution.
- Target drop/recreate invalidates stable identity.
- Parser unavailable keeps global catalog search but disables cursor/refactor.
- Feature target disabled offers settings/capability reason rather than dead link.
- Refactor conflict/source edit returns stale preview and preserves source.
- Navigation origin missing falls back safely to target workspace.
- Flag disable unregisters commands and leaves existing features searchable
  through their native UI.

## 14. Tests

- Exact/prefix/fuzzy/Unicode/quoted/duplicate names.
- Restricted principals and permission fingerprint changes.
- Cursor resolution for aliases, CTEs, columns, parameters, subqueries,
  ambiguous/unqualified identifiers, incomplete source.
- Dynamic/inaccessible/encrypted/cross-database references.
- Back/forward focus and deep-link safety.
- Local rename token/comment/string preservation and stale preview.
- Database rename impact limitations and non-executing script.
- Artifact/team authorization and IDOR.
- Large catalog p95/cancellation/memory.
- Keyboard, screen reader, focus, mobile palette.
- Feature-disabled and parser/catalog outage paths.

## 15. Rollout

1. Global action palette.
2. Schema Explorer object search.
3. Saved/history targets.
4. Cursor go-to/peek.
5. Find references/impact.
6. Local alias/parameter refactor.
7. Database rename impact/script preview.
8. Team targets after Team Library approval.

Rollback unregisters global surfaces and preserves native feature navigation.

Implementation evidence now includes generation-bound cancellation for both
catalog and federated result sources, explicit capability/evidence text on
every registered target, and a browser-history-safe object navigation state.
Remote catalog debounce is 75 ms and each query change aborts the prior request;
an opt-in 5,000-object browser benchmark enforces the 100 ms palette-open and
200 ms cached-search budgets on reference hardware.
The shared modal is named, traps focus, restores its opener on Escape and
browser Back, and passes an axe WCAG A/AA scan in the connected application.
Ambiguous parser resolution remains in the palette until the user selects one
catalog-verified candidate.

## 16. Acceptance criteria

- [x] Search never leaks cross-principal or stale stronger-snapshot objects.
- [x] Every target/action includes current capability and evidence.
- [x] Ambiguous resolution requires explicit choice.
- [x] Local refactor applies only with proven occurrence coverage and preview.
- [x] Database rename has no execution path.
- [x] Deep links contain no sensitive source/value content.
- [ ] Large-catalog latency/cancellation budgets pass.
- [x] Back/focus/accessibility flows pass.
- [x] Native Explorer/Builder/SP workflows remain unchanged with flag disabled.
