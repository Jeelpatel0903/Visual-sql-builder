# Website verification

Verified locally on 2026-09-30. All changes are contained in `website/`.

## Build and configuration

- `npm test`: **6 tests passed**. Covers missing/configured release states, installer and portable links, unsigned labels, HTML escaping, URL/date/checksum validation, release endpoint errors, and generated canonical/social/sitemap/robots URLs.
- `npm run build`: passed. Final output remains in the requested **download coming soon** state, with no invented public URL.
- Production URL generation was tested with a reserved example domain and then restored to the real blank configuration. No example domain is left in the deployable output.

## Browser checks

- Chromium: navigation, direct hash URLs, browser back/forward, mobile menu/Escape, header offsets, native FAQ disclosures, keyboard skip link, pause/replay, and offscreen animation suspension passed.
- Responsive checks at **1440, 1024, 768, 390, and 320 pixels**: no horizontal page overflow or clipped hero container.
- axe WCAG 2 A/AA and WCAG 2.1 AA scans at all five widths: **zero detected violations**. Automated scans are not an exhaustive accessibility certification.
- Reduced-motion mode: static demonstration, animations disabled, unnecessary playback controls hidden.
- JavaScript disabled: product content, navigation, FAQ, and download availability remain usable.
- Controlled cross-origin binary response: configured button triggered an attachment download with the expected filename. This was a text test fixture, not a real executable; a real release URL is not yet supplied.
- Reviewed desktop, mobile, demonstration, and social-card screenshots. Fixed tablet orbit overflow, mobile grid clipping, and low-contrast secondary text. Join paths now follow the CustomerID rows as the page resizes.

## Performance and headers

Local Chromium lab test at 390px, 4x CPU slowdown, 1.6 Mbps download, and 150ms latency:

| Measurement | Result |
| --- | --- |
| Largest contentful paint | 1.184 seconds |
| First contentful paint | 1.184 seconds |
| Cumulative layout shift | 0 |
| Initial page transfer | 165,704 bytes |
| JavaScript transfer | 6,430 bytes |
| External page requests | 0 |
| Browser console/runtime errors | 0 |

The local preview applied the generated Cloudflare security headers, including Content Security Policy. Build/font assets are self-hosted. These lab results do not predict every network, device, or production hosting environment.

## Still supplied at publication

The hosting account and real public origin, the released EXE URL and release metadata, and Search Console verification belong to the publication step. No site was publicly deployed and no desktop release was published. The README documents each step.

## 3D hover update

Added cursor-driven perspective tilt to the hero, layered labels/orbits, responsive lighting and shadows, and gentle feature-card tilt. `node tests/motion-check.cjs` passed: tilt in both directions, stable join geometry, smooth return, feature-card interaction, touch fallback, reduced-motion reset, and no browser errors. The browser/accessibility suite also passed at all five widths after the update.

The updated mobile performance run measured LCP/FCP at 1.272 seconds, zero layout shift, approximately 171 KB initial transfer and 9.7 KB JavaScript under the same lab conditions above. No external page requests or browser console errors were detected. The earlier table records the initial implementation baseline.

## Interactive preview update

`tests/playground-check.cjs` passed for column selection, SQL/results synchronization, both filters, zero columns, no matching rows, reset, copying and denied-clipboard fallback, keyboard tab navigation, state preservation, and sample schema selection. Each of the three preview panels passed axe scans at 1440/390/320px with no page overflow. Desktop and mobile screenshots were reviewed.

The existing browser suite passed at all five widths and all six build tests passed. The latest throttled mobile run measured 1.348-second LCP/FCP, zero layout shift, 187,428-byte page transfer and 16,855-byte combined JavaScript transfer, with no console errors. The JavaScript budget is now 20 KB to include the dependency-free interactive playground; the page transfer budget remains 250 KB.

## Automatic virtual-cursor walkthrough

Added the 12-step automatic tour with virtual cursor, click ripple, task captions, column/filter changes, results inspection, schema selection, procedure preview, return/reset, and looping. `tests/tour-check.cjs` passed the automatic query/schema/procedure sequence, Pause/Restart, real-user takeover, reduced-motion opt-out, mobile autoplay, and offscreen suspension. The screenshot was visually reviewed. Clipboard actions are never automated.

The interactive playground tests, five-width browser/accessibility checks and six build tests still pass. Current mobile lab results: 1.420-second LCP/FCP, zero layout shift, 197,197-byte initial transfer and 23,707-byte JavaScript transfer, with no console errors. The guided-demo JavaScript budget is 28 KB; the page remains below its 250 KB transfer budget.

## Additional tool catalog

Added AI Assistant, SP Tools, Query Tools, and Workspace tabs covering 20 additional tools, a no-JavaScript tool directory, and tour chapters with a **Jump to** menu. The walkthrough is now 57 steps. `tests/catalog-check.cjs` passed: every tool's action, result text, reset, and conditions; axe WCAG 2 A/AA and 2.1 AA scans with no overflow for each group at 1440/390/320px; and automatic playback of every catalog tool followed by the return to Query Builder. Desktop SP Tools and mobile Workspace screenshots were reviewed.

Fixed while verifying: the feature-card tilt now remeasures its surface after a scroll or resize reset, so it no longer uses stale bounds. `tests/motion-check.cjs` was intermittently failing because the page's smooth scrolling made Playwright's hover scroll still move after the pointer arrived; the check now scrolls the card instantly before hovering and passed 6 of 6 repeated runs.

The six build tests, browser/accessibility checks at five widths, playground, tour, motion, and catalog checks all pass. Current mobile lab results: 1.480-second LCP/FCP, zero layout shift, 230,417-byte initial transfer and 28,764-byte JavaScript transfer, with no console errors. The full-catalog JavaScript budget is 32 KB; the page remains below its 250 KB transfer budget.

## Motion graphics

Added an animated background, a hero entrance with join-path data particles, the pinned "One query. Four clear moves." scroll story, section micro-animations, and a site-wide **Pause motion** control. `tests/motion-graphics-check.cjs` passed: particles move along the measured join path; at 1440px and 390px the story pins, advances Connect → Relate → Shape → See the answer, reveals every element, reverses on scroll-up, has no axe WCAG 2 A/AA or 2.1 AA violations mid-story, and causes no page overflow; the toggle pauses CSS loops and SVG animations, persists across reload, and sits in the mobile menu; reduced motion and disabled JavaScript show a static, fully built story. Desktop and mobile hero, story, features, and download screenshots were reviewed. The story's join label was moved clear of the Orders table, and background streams were moved into the page margins.

`tests/motion-check.cjs` now waits for the hero entrance before recording the join geometry. All other existing checks still pass: six build tests, browser/accessibility at five widths, catalog, tour, playground, and motion.

Current mobile lab results: 1.552-second LCP/FCP, zero layout shift, 256,937-byte initial transfer and 33,612-byte JavaScript transfer, with no console errors. The motion styles add about 17 KB of uncompressed CSS, so the uncompressed budgets are now 265 KB for the page and 36 KB for JavaScript. The local preview server does not compress responses; production hosting normally does.

