# Visual SQL Builder Desktop 1.2.3 internal RC

Date: 2026-09-30
Delivery: unsigned Windows x64 installer and portable build; no public publication.

## Fixed behavior

- Reproduced the reported SP Diagram crash using the real Run panel: selecting another procedure while Run is open previously caused a maximum-update-depth error. The regression now passes.
- Stable parameter identity, narrow store subscriptions, no-op state writes, and a metadata-ready Run panel remove the render loop. Loading and explicit retry states prevent execution against incomplete parameters.
- Source, parsing, reparsing, and execution are scoped to their procedure and connection/database. Superseded requests are aborted and late completions cannot overwrite the current workspace.
- Run prevents duplicate submission, freezes parameter editing while waiting, and offers Stop waiting. Aborting the UI request does not confirm database cancellation or rollback; execution is never automatically replayed.
- SP results use virtualized rows, ordinal column keys, sticky headers, accessible status contrast, scrollable output, NULL handling, and a first-result-set label. The backend probes 2,001 rows, displays at most 2,000, and reports truncation explicitly.
- Additional stale-response fixes cover SP Viewer conflict retries, SP Builder import, App Center dashboard/AI usage, AI conversation/profile loading, and Schema Explorer object/graph loading. App Center action failures are handled inline. SP metadata cursors close on failure.
- Repository-local NuGet configuration isolates restores from machine-level private feeds. Generated restore metadata is regenerated and source/runtime reference scans gate packaging.
- Patched runtime dependencies: Next.js 15.5.26, sharp 0.35.5, DOMPurify 3.4.16, nanoid 3.3.19, js-yaml 4.3.2, and AnyIO 4.14.2. Existing audit and coverage thresholds remain enforced.

## Validation

- Frontend: type-check and zero-warning lint passed; 132 tests passed. Coverage: 33.43% lines, 25.46% branches, 32.05% statements, 29.34% functions.
- Backend non-live suite with performance checks and ResourceWarning failures enabled: 311 passed, 92 subtests passed, no skips. Coverage: 59.60% lines, 38.28% branches.
- Frontend and desktop runtime npm audits: zero vulnerabilities. Pinned Python runtime audit: no known vulnerabilities. Dependency consistency, source-reference scan, secret scan, and API contract check passed.
- Production static frontend compilation passed on Node 22.12.0.
- Parser: 70 passed; coverage 72.71% lines, 63.44% branches, 75.94% methods.
- Desktop runtime: 13 passed; coverage 97.73% lines, 83.33% branches, 100% functions.
- Production-export browser E2E: 26 passed, no skips, zero retries. Includes WCAG A/AA scans of the connection, navigation, opt-in roadmap, and SP result panel, plus unchanged navigation/catalogue performance budgets.
- Final packaged Electron E2E: 10 passed, including startup, runtime prerequisites, process isolation, second-instance handling, clean shutdown, and the SP Run/switch regression.
- Final release validation passed for both unsigned artifacts. Packaged runtime reference scan passed. All 60 frontend runtime files match the tested production export byte-for-byte (the source-only `.gitkeep` placeholder is excluded).

Browser/desktop SP regression uses delayed mock APIs and verifies actual renderer behavior. It does not execute SQL Server procedures. The earlier simultaneous development-server/build run was discarded after a build-directory/file-access conflict; isolated browser validation is authoritative.

## Production limitations

- This is an unsigned internal release candidate, not a signed production promotion.
- Live SQL integration was not run: no staging connection variables or Docker executable were available.
- Clean Windows 10/11 VM install/upgrade/UAC/offline/rollback drills, manual accessibility acceptance, and 8-hour/24-hour soaks have not been performed for this release.
- The workspace root has no usable Git history, so reviewed full-repository provenance and an immutable release tag cannot be established here.
- Signing/update credentials, hosted security results and production promotion evidence/owners remain external release gates. Those gates have not been weakened.

## Artifacts

Output folder: `desktop/release-1.2.3/`. Existing release folders were preserved.

| File | SHA-256 |
| --- | --- |
| `Visual-SQL-Builder-Setup-1.2.3-win-x64-UNSIGNED.exe` | `9732306629ade67f827ed89baa15b9ae04e03fa9378c42867a98e90f26b3306d` |
| `Visual-SQL-Builder-Portable-1.2.3-win-x64-UNSIGNED.exe` | `35e1a2d98cd44c1eb796fec2847655111a144c5dce5cfd426eab32282ed1bc9f` |
| `visual-sql-builder.cdx.json` | `6b4c9abf4e90d916631cfe13c974e573e878f0068ba09a4092696b5a7bc47e7f` |

The folder also includes `SHA256SUMS.txt`, `release-manifest.json`, installation instructions, and these release notes. The manifest explicitly records `signed: false` and `internal_unsigned_rc`.

## Security patch references

- [Next.js Windows server security advisory](https://github.com/vercel/next.js/security/advisories/GHSA-p293-qw3h-jr36)
- [sharp/libheif security advisory](https://github.com/lovell/sharp/security/advisories/GHSA-rgj7-g3m4-5g8c)
- [js-yaml merge-budget advisory](https://github.com/nodeca/js-yaml/security/advisories/GHSA-2883-xcg3-v3hh)
- [AnyIO 4.14.2 release](https://github.com/agronholm/anyio/releases/tag/4.14.2)
