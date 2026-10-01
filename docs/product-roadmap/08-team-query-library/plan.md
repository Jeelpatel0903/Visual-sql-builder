# Team Query Library plan

Status: Proposed  
Deployment flag: `TEAM_QUERY_LIBRARY_ENABLED=false`  
Principal preference: `team_query_library`  
Owner: Collaboration, identity, and governance  
Plan version: 1.0

## 1. Outcome

Enable controlled team reuse of reviewed query artifacts while preserving each
recipient's database permissions and keeping personal values, private drafts,
credentials, and result data private.

Capabilities:

- teams and role-based membership;
- shared query folders/tags/ownership;
- immutable revisions and review approvals;
- comments and change requests;
- safe share/deep links;
- semantic/text diff;
- Git-compatible export/import bundles;
- optional CI validation contract.

## 2. Production identity prerequisite

Team collaboration is unsafe if multiple humans share one indistinguishable SQL
login or if an upstream shared web deployment has no individual application
identity.

The feature is available only when the backend can prove an individually
attributable actor through one of:

- unique SQL principal per human plus protected session; or
- approved upstream application authentication mapped to the SQL principal.

If identity is shared/ambiguous:

- personal saved queries may continue under current behavior;
- team create/edit/review/admin actions are blocked;
- UI explains the identity requirement.

Browser workspace IDs are artifact separators, not authentication.

## 3. Goals

- Share query definitions without sharing personal parameter values/results.
- Enforce least privilege and revision-safe review.
- Revalidate every artifact in the recipient's current database context.
- Provide an auditable path from draft to approved team query.
- Export deterministic files suitable for Git review.
- Avoid building a Git host or database deployment system.

## 4. Non-goals

- Public anonymous SQL links.
- Sharing credentials, connection profiles, personal values, results, raw plans,
  or AI conversations.
- Bypassing recipient metadata/data permissions.
- Real-time character-by-character collaborative editing in V1.
- Automatic semantic merge.
- Direct GitHub/GitLab write operations in V1.
- CI execution against production credentials.
- DDL/DML deployment.

## 5. Roles

| Role | Capabilities |
|---|---|
| Owner | Team settings, membership, transfer ownership, retention, delete team |
| Maintainer | Folders, policies, publish/archive, assign reviewers |
| Editor | Create/edit drafts, propose revisions, respond to review |
| Reviewer | View, comment, approve/request changes according to policy |
| Viewer | View approved artifacts and create personal copies |

Rules:

- membership and role checks occur on every request;
- owner cannot remove the last owner without transfer;
- approval cannot be self-approved when policy requires independent review;
- role change invalidates active authorization caches/share tokens as required;
- SQL/database permission is separate from team role.

## 6. Artifact lifecycle

```text
personal draft
  -> team draft
  -> in_review
  -> changes_requested | approved
  -> published
  -> superseded | archived
```

Revisions are immutable after submission to review. Editing creates a new draft
revision. Published revisions remain reproducible even when a newer draft
exists.

## 7. Functional requirements

### Team administration

- `TQL-FR-001`: Create, rename, describe, archive, transfer, and delete team with
  explicit authorization/audit.
- `TQL-FR-002`: Add/remove members and change roles using backend-resolved actor
  identities.
- `TQL-FR-003`: Optional policies: reviewer count, independent approval,
  production validation requirement, expiration/review cadence, allowed
  databases/environments, sharing, Git bundle import/export.
- `TQL-FR-004`: Capability denies team mode when individual identity is not
  trustworthy.

### Folders and artifacts

- `TQL-FR-010`: Folder hierarchy has bounded depth, stable IDs, names, tags, and
  optional owners.
- `TQL-FR-011`: Team query artifact contains exact SQL, consistency mode,
  parameter definitions, visual layout, description, intended grain/usage,
  binding requirements, and optional non-sensitive evidence references.
- `TQL-FR-012`: Personal parameter profile values, result rows, run history,
  private comments, credentials, and local UI state are excluded.
- `TQL-FR-013`: Create from personal query copies an explicit revision and shows
  exactly what will be shared.
- `TQL-FR-014`: Open team artifact creates a read-only view or personal working
  copy; direct edit creates a team draft only for authorized roles.
- `TQL-FR-015`: Recipient must bind/revalidate against current permitted database
  before Apply/Run.
- `TQL-FR-016`: Search/filter by folder, tag, owner display, status, database
  requirement, parameterized state, review state, and updated time.

### Revision and conflict

- `TQL-FR-020`: Every write requires expected artifact/draft revision.
- `TQL-FR-021`: Conflict opens both revisions and semantic/text diff; no silent
  last-write-wins.
- `TQL-FR-022`: Duplicate/fork preserves ancestry.
- `TQL-FR-023`: Restore/publish creates a new revision; immutable history is not
  rewritten.
- `TQL-FR-024`: Delete follows soft-delete/retention policy, with published
  revision/audit retention defined by operator.

### Review

- `TQL-FR-030`: Submit exact immutable revision with required reviewers/checks.
- `TQL-FR-031`: Review shows text and semantic diff from selected baseline,
  binding, parameters, expected grain, validation/evidence freshness, and known
  unresolved limitations.
- `TQL-FR-032`: Comment threads attach to revision, semantic item, or source
  span; comments are encrypted and sanitized for display.
- `TQL-FR-033`: Approve/request changes is revision-bound and audited.
- `TQL-FR-034`: New commit after approval invalidates approval for the new
  revision.
- `TQL-FR-035`: Published status requires current policy checks; approval is not
  database correctness and UI does not imply it.
- `TQL-FR-036`: Production-ready policy may require validation in a named
  non-production/production binding, but no automated execution is introduced.

### Sharing

- `TQL-FR-040`: Authenticated deep link contains opaque team/artifact/revision.
- `TQL-FR-041`: Recipient must have active membership; link possession grants no
  role.
- `TQL-FR-042`: Optional share invitations are opaque, expiring, single-purpose,
  revocable, and still require authenticated identity/acceptance.
- `TQL-FR-043`: Revocation/membership removal takes effect immediately for new
  requests; cached open data is cleared on next authorization failure.
- `TQL-FR-044`: No anonymous/public raw SQL endpoint.

### Git-compatible bundle

- `TQL-FR-050`: Export deterministic directory/archive:

```text
artifact-name/
  query.sql
  visual-query.json
  parameters.json
  manifest.json
  README.md
```

- `TQL-FR-051`: Manifest contains schema version, artifact/revision IDs,
  checksums, binding requirements, analyzer version, evidence summaries, and
  no secrets/values/results.
- `TQL-FR-052`: Output ordering, newline, encoding, timestamps, and JSON
  canonicalization are deterministic.
- `TQL-FR-053`: Import verifies paths, checksums, schema versions, size, SQL
  policy, parameter definitions, and binding status before creating a draft.
- `TQL-FR-054`: Archive extraction prevents traversal/symlink/device-name abuse.
- `TQL-FR-055`: Import never publishes automatically.
- `TQL-FR-056`: A future CLI may validate bundle syntax/contracts and generate
  reports, but cannot access production credentials by default.

## 8. Architecture

New modules:

- `routers/team_library.py`
- `services/team_library/identity.py`
- `services/team_library/authorization.py`
- `services/team_library/artifacts.py`
- `services/team_library/reviews.py`
- `services/team_library/bundles.py`
- `database/team_library_store.py`
- `models/team_library.py`

Frontend:

- lazy Team Library workspace;
- team/folder navigation, artifact list, revision/diff/review panels;
- handoff into Daily Workspace personal/team draft;
- authorization failure listener clears revoked team state.

Reuse:

- `feature_access_service` principal identity as one input;
- future upstream identity adapter;
- saved query/workspace QueryDocument;
- Semantic History diff;
- Typed Parameter definitions;
- Accuracy/Performance evidence references;
- Global Navigation;
- Schema Explorer sharing token patterns only after strengthening them for team
  authorization.

## 9. Data model

Tables:

- `roadmap_teams`
- `roadmap_team_members`
- `roadmap_team_folders`
- `roadmap_team_artifacts`
- `roadmap_team_revisions`
- `roadmap_team_comments`
- `roadmap_team_reviews`
- `roadmap_team_review_checks`
- `roadmap_team_invites`
- `roadmap_team_audit`

Encrypted:

- SQL, visual payload, parameter definitions/descriptions, artifact description,
  comments, evidence detail.

Plain/searchable with data-classification review:

- opaque IDs, role/status, revision, timestamps, stable scope hashes, bounded
  names/tags if operator accepts metadata visibility within authenticated app.

Searchable names may themselves be sensitive; at rest encryption plus a
principal/team-scoped keyed search index should be evaluated before approval.

## 10. API

- `GET/POST /api/team-library/teams`
- `GET/PUT/DELETE /api/team-library/teams/{id}`
- membership/role endpoints
- folder CRUD endpoints
- artifact CRUD/list/search endpoints
- revision get/diff/fork/restore endpoints
- review submit/comment/approve/request-changes endpoints
- publish/archive endpoints
- authenticated link/invite/revoke endpoints
- bundle export/import/preflight endpoints
- capability/current-actor endpoint

Every response is filtered by authorization. Bulk endpoints check every target,
not only the container.

## 11. Accuracy contract

- Published/approved means process approval, not business correctness.
- Validation/evidence is tied to exact query revision, binding, principal,
  catalog stamp, parameter definitions, analyzer version, and capture time.
- Recipient revalidation can downgrade or invalidate prior evidence.
- Semantic diff states coverage/unresolved constructs.
- Bundle checksum proves file integrity, not author trust or SQL correctness.
- Imported artifact is untrusted draft until parser, policy, authorization, and
  review gates pass.

## 12. Security and privacy

- Individual attributable identity is a hard prerequisite.
- Deny by default, centralized authorization, exhaustive IDOR tests.
- Share/invite tokens have at least 128 bits entropy, hashes at rest, expiry,
  purpose, recipient/team binding, and revocation.
- SQL/comments are encrypted; values/results/credentials are forbidden.
- Reviews/comments are rendered as text or allowlisted Markdown with HTML off.
- Bundle export protects formula/path/archive issues and excludes secrets by
  construction plus snapshot tests.
- Team audit is append-only and sanitized.
- Upstream auth/logout and SQL session disconnect both invalidate team access as
  policy requires.
- Rate limits on search, invites, comments, exports/imports, membership changes.

## 13. Limits and performance

Proposed:

- 20 teams/actor, 500 members/team;
- folder depth 10, 10,000 artifacts/team;
- 500 revisions/artifact with retention/archival;
- 10,000 comments/artifact, paged;
- bundle 20 MB/2 MB SQL;
- search p95 below 300 ms for 10,000 artifacts;
- authorization lookup cached briefly with membership version and immediate
  invalidation on change.

Large team lists, revisions, comments, and audit are cursor-paged.

## 14. Failure handling

- Identity becomes ambiguous/unavailable: team feature fails closed.
- Membership removal while open: next request denies and UI clears team payload.
- Revision conflict preserves both drafts.
- Corrupt encrypted revision remains isolated and auditable.
- Partial bundle import creates nothing until full preflight transaction passes.
- Feature disable blocks new access; operator policy determines read-only admin
  export for recovery.
- Prior app version ignores additive team tables.

## 15. Observability and audit

Metrics:

- team/artifact/review/bundle action status and latency;
- authorization denial reason category;
- conflict, stale evidence, revalidation outcome;
- membership/invite/revoke counts;
- bundle bytes/file-count/version buckets.

Audit:

- membership/role/policy;
- artifact/revision/review/publish/archive/delete;
- invite/share/revoke;
- bundle import/export.

No SQL, comments, names, tags, values, paths, or bundle contents in telemetry or
audit.

## 16. Tests

- Identity prerequisite including shared SQL login denial.
- Role/action permission matrix and last-owner rules.
- Cross-team/principal/database IDOR over every endpoint and bulk target.
- Revision conflict/fork/restore/approval invalidation.
- Independent reviewer policy.
- Membership revoke while open and cache invalidation.
- Recipient database permission downgrade/revalidation.
- Comments XSS/Markdown limits.
- Token entropy/expiry/replay/revoke/enumeration.
- Bundle deterministic golden output, checksum, unknown version, zip-slip,
  symlink, device paths, oversize, secret/value exclusion.
- Search encryption/index authorization.
- Migration/retention/team deletion/audit.
- 10,000-artifact performance and pagination.
- Keyboard/screen reader/review diff/mobile.

## 17. Rollout

1. Identity capability only; deny unsafe deployments.
2. Internal teams, membership, read-only artifacts.
3. Draft revisions and personal copy.
4. Review/comments/publish.
5. Authenticated deep links/invites.
6. Bundle export.
7. Bundle import into draft.
8. Canary with selected teams.
9. CI validator only after bundle schema stabilizes.

Rollback disables team routes/UI, preserves encrypted data/audit, revokes active
invites, and leaves personal workspaces/saved queries unaffected.

### Implementation progress (2026-07-30)

- Team mode fails closed unless the operator attests individually attributable
  SQL principals; every request resolves the current actor and membership.
- Owner, Maintainer, Editor, Reviewer, and Viewer are distinct contracts.
  Maintainers administer folders and publish/archive exact approved revisions;
  Editors cannot administer folders; only Owners manage membership/team
  lifecycle.
- Viewer list/detail/revision/bundle access is constrained to the last
  immutable published revision. That published revision remains available when
  an Editor creates a newer private draft; draft SQL and team comments return
  authorization-safe errors to Viewers.
- Soft-deleted teams require exact-name UI confirmation, are hidden from normal
  lists and routes, and can be restored by an Owner until the configured
  retention window expires.
- Unpublished deleted artifacts, once-published deleted artifacts, teams, and
  audit events have separate operator-configured retention windows. Hourly
  cleanup hard-deletes at most 100 items per category and relies on foreign-key
  cascades only after the soft-delete window.
- Tests cover identity denial, encrypted/allowlisted artifact storage, IDOR,
  last-owner and independent-review rules, the Maintainer/Editor/Reviewer/
  Viewer matrix, preservation and isolation of published revisions, exact-name
  deletion confirmation, soft-delete restore, bounded cleanup, deterministic
  bundles, invite replay, and archive traversal refusal.
- Forking a published team revision now performs a fresh SQL Server
  `sp_describe_first_result_set` validation through the recipient's current
  session. A permission, object, database-context, or parser failure creates no
  personal workspace and returns a stable fail-closed error.
- Search uses a keyed, non-plaintext trigram index scoped by team. The service
  authorizes membership before index access and confirms every candidate
  against decrypted metadata before returning it. A 10,000-artifact test
  exercises the real encrypted store and centralized authorization path at the
  proposed 300 ms p95 ceiling; search output remains bounded to 100 items.
- Deployment disable is regression-tested alongside personal saved-query
  create/open/update behavior. A real prior-binary rollback drill remains a
  release-environment gate.

## 18. Acceptance criteria

- [x] Team mode is impossible without individually attributable identity.
- [x] Complete role/IDOR matrix passes for every endpoint.
- [x] Personal values/results/credentials cannot enter a team artifact.
- [x] Recipient permissions are always revalidated.
- [x] Review/approval is immutable-revision bound and accurately labelled.
- [x] Membership/share revocation takes effect within approved bound.
- [x] Bundle output is deterministic, secret-free, and safely importable.
- [x] Import never publishes/runs automatically.
- [x] Search/authorization performance passes at target size.
- [ ] Feature disable and prior-version rollback preserve personal features.
