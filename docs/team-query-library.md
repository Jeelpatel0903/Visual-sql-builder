# Team Query Library

Team Query Library is a default-off, identity-first sharing surface. Enable
`TEAM_QUERY_LIBRARY_ENABLED=true` only when
`TEAM_IDENTITY_MODE=unique_sql_principal` truthfully means each SQL principal
is attributable to one human. Shared SQL logins are not safe team identities.

## Roles

| Role | Server-enforced actions |
|---|---|
| Owner | Team settings, membership, invites, ownership, archive/delete/restore, audit, and every artifact action |
| Maintainer | Folder administration and publish/archive of exact approved revisions |
| Editor | Create/revise/import drafts and submit them for review |
| Reviewer | Read drafts, comment, and approve/request changes |
| Viewer | List/export/fork only the last active published revision |

Possessing an opaque link or invite never grants artifact access by itself.
Membership and role are resolved on every request. Removing membership or
revoking an invite therefore affects the next request without an authorization
cache delay.

## Published and draft isolation

Publishing records an immutable revision. A later Editor revision becomes a
private team draft without removing the previous published revision. Viewer
list responses project the artifact at that published revision; direct access
to another revision and team comments returns `404`/`403` without revealing
draft content. A personal copy always uses the published revision, creates a
new personal workspace, and still requires the recipient to bind, Apply,
validate, and Run under their own SQL permissions.

Team artifacts use an explicit allowlist: SQL, consistency mode, parameter
definitions, source identity, and bounded metadata. Parameter values, result
rows, history, credentials, personal profiles, private editor state, and local
UI state are excluded. Stored SQL, names, descriptions, comments, member
display names, and revision payloads are authenticated-encrypted.

## Delete and retention

Artifact and team deletion is soft first. The UI requires the exact team name
before deleting a team. Deleted teams are absent from ordinary lists and all
normal team routes; Owners can opt into the deleted list and restore a team
until its retention window expires.

| Setting | Default |
|---|---:|
| `TEAM_LIBRARY_DRAFT_DELETE_RETENTION_DAYS` | 30 days |
| `TEAM_LIBRARY_PUBLISHED_DELETE_RETENTION_DAYS` | 365 days |
| `TEAM_LIBRARY_TEAM_DELETE_RETENTION_DAYS` | 365 days |
| `TEAM_LIBRARY_AUDIT_RETENTION_DAYS` | 365 days |

Startup and hourly maintenance process at most 100 expired artifacts, audit
events, and teams per category. A hard-deleted team cascades to its encrypted
dependent records only after the team retention window. Protected backups can
retain recently deleted encrypted records until the separately configured
backup retention expires.

## Core API

- `GET/POST /api/team-library/teams`
- `POST /api/team-library/teams/{id}/delete`
- `POST /api/team-library/teams/{id}/restore-deleted`
- membership, folders, artifacts, immutable revisions, diff, review,
  publish/archive, comments, invites, audit, bundle import/export, and personal
  fork routes below `/api/team-library/teams/{id}`

All routes except capability and invite acceptance require the current
`X-Database-Session`. Feature disable leaves encrypted personal workspaces and
saved queries independent and unchanged.
