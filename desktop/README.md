# Visual SQL Builder Desktop

Windows 10/11 x64 desktop packaging for the existing Visual SQL Builder UI,
FastAPI backend, and ScriptDOM parser. Web and Docker builds remain unchanged.
The build workstation requires Node.js 22.12 or newer; packaged users do not
need Node.js, Python, or .NET installed.

Feature preferences, guarded navigation, bulk canvas insertion, stable join
anchors, and confirmed Query Builder data changes are provided by that shared
UI/backend. Preferences and sanitized mutation audit records persist in the
per-user SQLite database under `%LOCALAPPDATA%\Visual SQL Builder`; they are not
synchronized with a hosted web installation.

Outside Safe Mode, the packaged runtime enables the AI Assistant, authoritative
database-grounded investigation, and confirmed read-query workflow. Provider
credentials and per-principal feature preferences are still required, and
every generated read query retains its one-time user confirmation gate. Safe
Mode disables all three AI deployment switches.

Release 1.2.2 makes all roadmap workspaces available outside Safe Mode but keeps
them off for principals without a saved choice: Daily Workspace V3, Result
Workbench, Typed Query Parameters, Query Accuracy Gate, Query Performance Lab,
Semantic Query History, Read-only Query Automation, Global Navigation, Team
Query Library, Complex Visual SQL, and SP Regression Testing. Users opt in from
Feature Settings. SP Profiler remains visible. Team Library attribution assumes
one unique SQL principal per human; shared SQL logins must not be used for team
actions.

Operator ceilings that execute additional database work or retain value
assertions remain off: exact accuracy observation, actual-plan capture,
production automation, SP regression value assertions, and committed profiler
execution. Their explicit confirmations and environment checks are not
bypassed.

## Development

```powershell
cd desktop
npm ci
npm run icons
npm run runtime:prepare
npm start
```

`runtime:prepare` builds the static frontend, freezes the Python backend,
publishes the .NET parser/helper as self-contained executables, downloads the
official Microsoft prerequisites, and verifies their Authenticode signatures.
Their reviewed versions and SHA-256 values are pinned in
`scripts/prepare-runtime.mjs`; a Microsoft download change fails the build until
the new installer is explicitly reviewed and the pin is updated.

## Unsigned internal artifacts

```powershell
npm run dist:dev
```

Outputs are written to `desktop/release` and include `-UNSIGNED` in their file
names. They are for internal validation only.

If the default directory is in use by a running validation copy, set
`VSB_RELEASE_DIR` to a workspace-local versioned directory such as
`release-1.1.2`; paths outside the desktop workspace are rejected.

## Signed production artifacts

Provision Azure Trusted Signing, then set these values as protected build/CI
secrets: `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`,
`VSB_AZURE_SIGN_ENDPOINT`, `VSB_AZURE_SIGN_ACCOUNT`,
`VSB_AZURE_SIGN_PROFILE`, and `VSB_AZURE_SIGN_PUBLISHER`.
Also set `VSB_UPDATE_FEED_URL` (HTTPS), `VSB_UPDATE_ALLOWED_HOSTS`, and
`VSB_UPDATE_STAGING_PERCENTAGE` (`5`, `25`, or `100`). Publish generated
`latest.yml` and `portable-latest.json` with their matching artifacts.

```powershell
npm run dist:signed
```

The production build fails closed if a signing value is absent. It produces
the Setup and Portable EXEs, SHA-256 checksums, a release manifest, and the
installation handoff note.

See the shared [production reliability runbook](../docs/production-reliability.md)
for privacy, self-healing, Safe Mode, backup, update, rollout, and chaos-test gates.
