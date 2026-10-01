# Complex Visual SQL plan

Status: Proposed  
Deployment flag: `COMPLEX_VISUAL_SQL_ENABLED=false`  
Principal preference: `complex_visual_sql`  
Owner: ScriptDOM and visual query architecture  
Plan version: 1.0

## 1. Outcome

Expand visual editing from the current core SELECT surface to carefully supported
complex T-SQL while retaining exact source, minimal source patches, and explicit
source-locked fallback for anything that cannot be transformed safely.

Target constructs:

- non-recursive and recursive CTE visualization;
- derived tables and scalar/EXISTS subqueries;
- UNION/UNION ALL/INTERSECT/EXCEPT branches;
- nested boolean predicate groups and HAVING;
- CASE and supported scalar expression trees;
- window functions and named window components where SQL Server supports them;
- advanced grouping structures in later phases.

## 2. Current baseline and gap

Current Query Builder accepts one read-only SELECT and preserves manual SQL
losslessly. QueryDocument exposes nodes, projections, joins, clauses, source
spans, and limited source-aware projection edits. Complex expressions,
set-operation branches, derived sources, filters, grouping, and joins may be
preserved but source-locked.

The goal is not to regenerate all SQL from a canvas. It is to make more specific
nodes safely editable through parser-owned minimal patches.

## 3. Design doctrine

1. Exact source remains authoritative.
2. Visual state is a view/edit projection of a versioned QueryDocument.
3. Every editable control advertises capability for that exact node.
4. All edits are parser-service transformations against a base source hash.
5. Transformations return minimal changed ranges and are reparsed.
6. Unsupported or ambiguous constructs remain visible and source-locked.
7. Whole-document regeneration is not used for imported/manual SQL.
8. Run remains exactly one read-only SELECT.

## 4. Goals

- Visualize nested query structure without flattening semantics.
- Edit common complex constructs safely.
- Make capability/lock reasons clear at node and property level.
- Preserve comments, hints, aliases, literals, formatting, and unrelated source.
- Keep manual SQL and visual navigation synchronized.
- Supply accurate structure to Accuracy, Performance, Navigation, and History.

## 5. Non-goals

- Universal visual editing for all T-SQL.
- Stored procedure/DML/DDL editing in Query Builder.
- Reformatting the entire source after every visual edit.
- Automatic correlated-to-join rewrites.
- Automatic recursive CTE generation.
- Visual execution of multiple statements.
- Claiming equivalent performance after a semantics-preserving transformation.

## 6. Capability model

Every QueryDocument node/property returns:

```text
view: supported | partial | summary | hidden
edit: supported | preview_only | source_locked
operations: stable allowlist
reason_code/message
coverage/evidence
```

Capability depends on exact syntax, parser version, SQL Server compatibility,
binding, source hash, and parent context. A construct type being generally
supported does not make every instance editable.

## 7. Functional requirements

### Structure and navigation

- `CVS-FR-001`: QueryDocument represents query expressions as a tree/graph with
  stable IDs, parent/child relation, scope, output schema, source spans, and
  capabilities.
- `CVS-FR-002`: Canvas supports drill-in breadcrumbs for root, CTE, derived
  source, subquery, and set branch without rendering every nested node at once.
- `CVS-FR-003`: Overview shows data flow among query expressions and set
  branches; clause canvas shows current scope detail.
- `CVS-FR-004`: Selecting source text focuses the closest visual node and
  selecting a node highlights exact source.
- `CVS-FR-005`: Parser reparse maps stable structural identities where possible;
  ambiguous remapping resets only affected layout.

### CTEs

- `CVS-FR-010`: View CTE name, column aliases, dependencies, recursive status,
  query body, output schema, and reference sites.
- `CVS-FR-011`: Add/remove/reorder non-recursive CTE only when dependency and
  source-patch rules prove safety.
- `CVS-FR-012`: Rename CTE through all bound references using Safe Refactoring.
- `CVS-FR-013`: Edit CTE body through nested supported canvas.
- `CVS-FR-014`: Recursive CTE initially view-only with anchor/recursive-member
  visualization and recursion diagnostics.
- `CVS-FR-015`: Removing referenced CTE is blocked with exact references.

### Derived tables and subqueries

- `CVS-FR-020`: View/edit supported derived-table body and alias/column aliases.
- `CVS-FR-021`: View correlated references and outer scope explicitly.
- `CVS-FR-022`: Correlated subquery edits are property-level only where binding
  remains deterministic; otherwise source-locked.
- `CVS-FR-023`: Add/edit/remove EXISTS/NOT EXISTS predicate through nested
  subquery canvas for supported cases.
- `CVS-FR-024`: Scalar subquery output must be exactly one output expression;
  cardinality at runtime remains a SQL Server concern and is not guessed.
- `CVS-FR-025`: Converting subquery to join is preview-only and out of initial
  release unless a narrow transformation proof is approved.

### Set operations

- `CVS-FR-030`: Represent ordered UNION, UNION ALL, INTERSECT, and EXCEPT branch
  tree with operator source spans.
- `CVS-FR-031`: Edit each supported branch independently.
- `CVS-FR-032`: Add/remove/reorder branch only through parser-owned patch and
  explicit precedence/parenthesis handling.
- `CVS-FR-033`: Validate equal output count and show SQL Server-resolved output
  type/nullability/collation compatibility.
- `CVS-FR-034`: Output names derive from SQL Server/T-SQL first-branch semantics
  and are not silently normalized.
- `CVS-FR-035`: Top-level ORDER BY/OFFSET binds to final set result and remains
  separate from branch-local clauses.

### Predicate tree

- `CVS-FR-040`: Represent WHERE/HAVING/ON as nested AND/OR/NOT groups preserving
  parentheses and order.
- `CVS-FR-041`: Support comparison, null, BETWEEN, IN, LIKE, EXISTS, and approved
  scalar expressions with typed literal/parameter mode.
- `CVS-FR-042`: Add/remove/move predicate preserves explicit grouping; UI
  preview shows changed logical tree and source diff.
- `CVS-FR-043`: Moving predicate between ON/WHERE/HAVING is never treated as a
  simple move; it requires a specialized preview and is initially out of scope.
- `CVS-FR-044`: Unsupported predicates display exact text summary and lock only
  that subtree where safe.

### Expressions and CASE

- `CVS-FR-050`: Parse projections/order/group/predicate operands into typed
  expression nodes with source spans and binding.
- `CVS-FR-051`: Supported expression editor builds column refs, constants,
  parameters, approved functions, arithmetic, concatenation, casts, COALESCE/
  NULLIF, and searched/simple CASE.
- `CVS-FR-052`: Function metadata includes SQL Server compatibility and typed
  arguments; arbitrary raw expression remains available in source.
- `CVS-FR-053`: Alias/edit/remove operations use minimal patches.
- `CVS-FR-054`: Expression preview displays resolved output type when database
  description succeeds.

### Window functions

- `CVS-FR-060`: View function, arguments, PARTITION BY, ORDER BY, and ROWS/RANGE
  frame.
- `CVS-FR-061`: Edit approved ranking/aggregate/window functions with
  compatibility-aware controls.
- `CVS-FR-062`: Frame boundary combinations are structured and validated.
- `CVS-FR-063`: Window output is never treated as a base grain/key.
- `CVS-FR-064`: QUALIFY is not generated for SQL Server; filtering window output
  requires an explicit outer query transformation preview.

### Advanced grouping

- `CVS-FR-070`: HAVING uses predicate tree and aggregate binding.
- `CVS-FR-071`: ROLLUP/CUBE/GROUPING SETS are view-only first, then editable only
  after output/grouping semantics tests.
- `CVS-FR-072`: GROUPING/GROUPING_ID expression support follows the same staged
  capability.

### Edit protocol

- `CVS-FR-080`: Every edit request includes base source hash, node/property ID,
  operation, structured payload, parser version, and expected document version.
- `CVS-FR-081`: Response includes new exact source, changed ranges, new
  QueryDocument, diagnostics, capability changes, and semantic/token
  equivalence for the intended operation.
- `CVS-FR-082`: Stale base returns conflict and never attempts fuzzy application.
- `CVS-FR-083`: UI shows diff for high-risk structural changes and supports undo.
- `CVS-FR-084`: Apply/database validation is required before Run.

## 8. Phased syntax matrix

### Phase 1

- nested predicate groups;
- HAVING;
- non-recursive CTE view/edit;
- derived table view/edit;
- set-operation view and branch drill-in.

### Phase 2

- set branch add/remove/reorder;
- EXISTS/NOT EXISTS;
- CASE/expression builder;
- scalar subquery view/limited edit;
- window function view/edit.

### Phase 3

- recursive CTE visualization;
- correlated subquery limited edits;
- grouping sets view/edit;
- narrow reviewed structural transformations.

Each phase has independent parser capability version and UI enablement.

## 9. Architecture

### Parser

Create QueryDocument V3 alongside V2:

- query-expression tree;
- scope/binding graph;
- expression/predicate nodes;
- output schema per scope;
- capability descriptors;
- stable structural IDs;
- fine-grained edit operations.

V2 remains for compatibility until V3 corpus and migrations pass. No in-place
wire-contract break.

### Frontend

- nested canvas router/breadcrumb state;
- overview flow plus scoped clause canvas;
- node-specific configuration panels loaded by capability;
- unified source selection/highlight mapping;
- versioned nested layout keyed by stable node IDs;
- worker auto-layout for large overviews.

### Backend

- extend `query_document_service` with V3 endpoints;
- new `services/visual_sql_capabilities.py`;
- use existing schema binding/validation;
- persist exact SQL plus versioned layout, not a competing generated SQL copy.

## 10. Models and API

Models:

- `QueryDocumentV3`
- `QueryExpressionNode`
- `QueryScope`
- `ExpressionNode`
- `PredicateNode`
- `SetOperationNode`
- `VisualCapability`
- `VisualEditOperation/Response`

Routes:

- `POST /api/visual-sql/v3/parse`
- `POST /api/visual-sql/v3/edit`
- `POST /api/visual-sql/v3/capabilities`
- `POST /api/visual-sql/v3/validate`
- `POST /api/visual-sql/v3/layout/migrate`

Execution continues through existing Query Builder endpoints after Apply.

## 11. Accuracy contract

- Visual structure is `statically_proven` only for represented ScriptDOM nodes.
- Database output/binding is `database_verified` after current description.
- A visual edit is called source-preserving only when unintended token inventory
  and intended AST delta checks pass.
- Parser cannot prove all semantic equivalences for arbitrary transformations;
  unsupported operations remain locked.
- Output type compatibility from SQL Server does not prove identical runtime
  values/performance.
- Source-locked is a valid safe result, not a failure to hide.

## 12. Security

- All source is untrusted and size bounded.
- No DML/DDL/EXEC or extra statement becomes allowed.
- Identifiers resolve through current catalog and are safely quoted.
- Values use literals under existing generation policy or Typed Parameters.
- Parser diagnostics are sanitized.
- Source/layout encrypted through workspace storage.
- No SQL, expressions, identifiers, or layout names in telemetry.

## 13. Performance

- Parse ordinary 100 KB supported query p95 below one second on reference
  desktop; 2 MB remains within configured parser timeout.
- Render only current nested scope; overview limits/progressively summarizes
  thousands of nodes.
- Editing one property does not regenerate/re-layout unrelated scopes.
- Source highlight/navigation below 100 ms from indexed spans.
- Layout payload and node count are bounded.
- Parser service memory and denial-of-service corpus thresholds are set before
  release.

## 14. Failure handling

- V3 parse failure falls back to exact SQL/source-locked V2 diagnostics, never to
  regex visual claims.
- Partial capability leaves unaffected subtrees editable if isolation is proven.
- Stale edit preserves both source/revision.
- Database/schema change invalidates binding capabilities but not source.
- Unknown payload/parser version opens SQL-only until migrated.
- Feature disable opens exact source in existing Query Builder and ignores V3
  layout without deleting it.

## 15. Testing

Build a versioned T-SQL corpus covering:

- every target construct and nesting/precedence combination;
- comments/hints/whitespace/quoted/Unicode identifiers;
- CTE dependency order/recursion/cycles/column aliases;
- derived/correlated/scalar/EXISTS subqueries;
- all set operators, parentheses, TOP/ORDER/OFFSET, type/collation mismatch;
- AND/OR/NOT precedence and outer-join predicates;
- CASE, casts, functions, literals, parameters;
- windows/frames and invalid combinations;
- grouping sets;
- very large/deep/adversarial syntax;
- source-lock capability boundaries.

For every edit:

- exact expected source diff;
- token/comment preservation;
- intended AST delta;
- reparse stability;
- SQL Server result-description compatibility;
- undo/redo;
- source/visual selection mapping.

Also run Query Builder, Accuracy, Performance, Navigation, History, AI staging,
and saved-query regression suites.

## 16. Rollout

1. V3 parser read-only shadow mode; compare V2 structures.
2. Internal structure visualization.
3. Phase 1 edits behind sub-capability flags.
4. Corpus expansion and canary.
5. Phase 2 then Phase 3 independently.
6. Keep SQL-only/source-lock fallback permanently.

Rollback disables V3 endpoints/UI and reopens exact source through V2.

## 17. Acceptance criteria

- [x] Exact SQL remains authoritative and recoverable.
- [x] Every editable property has parser-proven capability.
- [x] No edit uses regex or whole-document regeneration for imported SQL.
- [x] Comments/hints/literals/unrelated formatting survive corpus edits.
- [x] Unsupported constructs remain visible/source-locked with reason.
- [x] Stale edits cannot apply.
- [x] One read-only SELECT safety remains unchanged.
- [x] Large/deep query performance and parser DoS limits pass.
- [x] V2 fallback/rollback preserves source and existing behavior.
- [x] Cross-feature regression matrix passes.

### Implementation progress (2026-07-30)

- V3 rejects source above 2,000,000 characters, 100,000 lexical tokens, 4,096
  chained expression operators, 128 syntactic/CASE nesting levels, or 20,000
  visual nodes. Bounds are scanned while ignoring quoted identifiers, strings,
  and comments before recursive AST traversal.
- A node-limit breach returns a non-lossless error document; it never silently
  truncates while claiming losslessness.
- Parent-scope resolution uses an ordered containment stack instead of the
  former quadratic all-node scan.
- Derived-table alias rename remains source-locked because changing only the
  declaration cannot prove complete qualified-reference coverage.
