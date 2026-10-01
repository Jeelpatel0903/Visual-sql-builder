# Visual SQL Builder website

A standalone, light-themed product website. No app backend, account system, analytics, cookies, or external browser requests are required. All fonts, diagrams, styles, and scripts are local. Existing application folders are independent.

## Preview locally

Requires Node.js 20 or later. There are no npm dependencies to install.

```powershell
cd website
npm run build
npm run preview
```

Open **http://127.0.0.1:4173**. `npm test` runs the build/configuration tests. Build output is `dist/`; edit files in `src/`, not `dist/`.

## Free deployment: Cloudflare Pages

The page is prepared for deployment; no account or public release has been created for you.

### Direct upload (no Git required)

1. Run `npm run build`.
2. In Cloudflare, open **Workers & Pages**, create a **Pages** project, and choose **Direct Upload** / **Upload assets**. Upload the contents of `website/dist/` (the top level must contain `index.html`).
3. Choose a project name. Your site receives a free `https://your-project.pages.dev` address.
4. Set `siteUrl` in `site.config.json` to that real address, rebuild, and upload the updated `dist/` so canonical URLs, the sitemap, and social cards use the right host.
5. Check the public page, `/robots.txt`, `/sitemap.xml`, and `/assets/social-preview.png`.

### Git integration (optional)

Use `website` as the root directory, `npm run build` as the build command, and `dist` as the output directory. Use Node 20 or later. Set `SITE_URL` to the production origin. It overrides `site.config.json`; otherwise the build can use Cloudflare's `CF_PAGES_URL`. Set a fixed production URL to avoid preview deployment URLs becoming canonical.

Cloudflare's [static HTML guide](https://developers.cloudflare.com/pages/framework-guides/deploy-anything/) and [direct upload guide](https://developers.cloudflare.com/pages/get-started/direct-upload/) document deployment. A `pages.dev` subdomain is included; a separately purchased custom domain is optional. Hosting terms and limits can change.

## Add the EXE when it is ready

Update `site.config.json`, then rebuild and redeploy:

```json
{
  "siteUrl": "https://your-project.pages.dev",
  "installerUrl": "https://YOUR-RELEASE-HOST/Visual-SQL-Builder-Setup.exe",
  "portableUrl": "",
  "release": {
    "version": "YOUR-PUBLISHED-VERSION",
    "date": "2026-09-30",
    "signed": false,
    "sha256": ""
  }
}
```

Replace the example host/version/date with the real release. Leave URLs blank until available. `signed` must reflect the actual artifact, not the intended release status. With `false`, the site labels the download an **unsigned preview**. Do not set it to true without verifying the binary's signature. The local 1.2.3 build is an unsigned internal RC and is not automatically published or linked.

- Use a publicly accessible direct HTTPS file URL, not a release landing page, temporary signed link, login page, or local filesystem path.
- The primary installer URL activates all three download buttons and updates the FAQ, structured data, and release panel together. The portable URL adds a secondary option.
- Set `release.sha256` to the actual installer checksum (64 hexadecimal characters) if provided; do not use the portable artifact's checksum there.
- Host the EXE separately from Pages; Pages has a [25 MiB per-asset limit](https://developers.cloudflare.com/pages/platform/limits/). The website build never copies release binaries.
- Configure the release host to return `Content-Disposition: attachment; filename="Visual-SQL-Builder-Setup.exe"` and an appropriate binary content type. A cross-origin HTML `download` attribute cannot force a download; browser/security preferences may still prompt the user.
- Run `npm run build -- --check-links` to check configured release URLs over the network. It rejects HTTP errors, insecure final destinations, and HTML landing pages. Default builds validate configuration without requiring network access.
- Test the final button in a browser and verify the downloaded file and checksum.

## SEO setup

The HTML includes a title, description, semantic headings, actual product text, and SoftwareApplication JSON-LD. No fictional reviews, prices, or ratings are added. A configured `siteUrl` adds canonical and Open Graph URLs and a one-page sitemap. Section anchors are navigation aids, not separate indexable pages.

1. Set the real HTTPS production origin (without a path) in `siteUrl` or `SITE_URL` and redeploy.
2. Add the production URL to Google Search Console using a URL-prefix property; use a domain property only if you control that domain's DNS.
3. If using HTML-tag verification, place Google's supplied verification meta tag in the `<head>` of `src/index.html` and rebuild. No verification token is invented or bundled.
4. Submit `https://YOUR-SITE/sitemap.xml`, request indexing of the homepage, and inspect the live URL.
5. Check the social image and monitor indexing/search performance. Search Console is free; no ranking or indexing timetable is guaranteed.

When the site URL is blank, the build warns and omits canonical/social absolute URLs and the sitemap entry. This allows honest local previews without placeholder production links. Configure the production URL before the final public deployment.

## Content and accessibility

### Interactive product preview

The preview now starts a 57-step automatic walkthrough when it enters view. A virtual cursor moves to controls, shows click ripples, selects a column, applies a filter, points to SQL/results, explores both schema tables, and opens the procedure lineage preview. It then visits each of the 20 additional tools, runs its sample action, and returns to Query Builder before looping. A **Jump to** menu starts the tour at any chapter (Query Builder, Schema Explorer, SP Viewer, AI Assistant, SP Tools, Query Tools, Workspace). Captions explain each task. It never copies to the clipboard or executes database work automatically.

Pause tour stops playback; Play tour or Restart tour starts a fresh walkthrough. Real pointer, keyboard, or focus interaction gives the visitor control immediately. Offscreen and background tabs suspend playback. Reduced-motion users receive the manual preview with autoplay disabled. The cursor does not intercept clicks or move keyboard focus; automatic updates mute live announcements. The stage reserves space across tabs to avoid content jumping. `node tests/tour-check.cjs` verifies the automatic sequence and playback controls.

The feature switcher includes Query Builder, Schema Explorer, and SP Viewer previews. Query Builder lets visitors select CustomerName, City, and Total, filter a fixed set of sample orders, copy the generated SQL, and reset the example. Empty selections and filters with no matches display explanatory states. Selecting a field or filter stops the looping text reveal so results remain readable; Replay restores the initial animated example.

Schema Explorer lets visitors inspect the two sample table definitions and the CustomerID foreign key. SP Viewer presents a fixed procedure/output-lineage example explicitly marked as not database verified. These are illustrative browser-only interactions, not a database connection, SQL execution engine, or real procedure analyzer. No data is sent or persisted. Tabs support arrow keys, Home, and End, and preserve query selections while switching.

The switcher also has four tool-catalog tabs: AI Assistant (1 tool), SP Tools (4), Query Tools (5), and Workspace (10). Each tool shows its description, its usage conditions (opt-in, permissions, provider, or execution controls), and a simulated workspace with one sample action and Reset. Tool copy lives in `scripts/catalog.mjs` and is grounded in the application READMEs, not roadmap promises. The build renders the tabs, panels, a no-JavaScript "All additional tools & availability" directory, and a JSON data block from that one list, so update tools there. Nothing in the catalog connects to a database, calls an AI provider, stores credentials, or executes procedures.

Run `node tests/catalog-check.cjs` to check every tool's action, reset and conditions, panel accessibility and overflow at 1440/390/320px, and automatic playback for every catalog chapter (using a virtual clock).

Run `node tests/playground-check.cjs` against the preview server to check columns, filters, empty states, copying and clipboard fallback, reset, tab keyboard controls, schema selection, and panel accessibility on desktop/mobile.

- `src/index.html`: product copy, sections, illustrative tables, SVG symbols, FAQ. Native anchors and FAQ disclosures work without JavaScript.
- `src/styles.css`: ivory/blue design tokens, responsive layout, self-hosted fonts, SVG/CSS motion, reduced-motion support.
- `src/app.js`: navigation, active section, one-time reveal animation, pause/replay and offscreen motion suspension.
- `src/playground.js`: sample query generation/results, feature tabs, clipboard fallback, and schema selection.
- `src/feature-previews.js`: tool selection, sample actions, and reset for the catalog panels.
- `src/tour.js`: automatic virtual-cursor walkthrough, chapter jump menu, and playback controls.
- `src/story.js`: scroll progress for the pinned "One query. Four clear moves." story.
- `scripts/catalog.mjs`: the 20 additional tools and their conditions; renders catalog tabs and panels at build time.
- `site.config.json`: site and release information; nothing secret belongs here.
- `scripts/build.mjs`: dependency-free static build, validation, metadata and hosting headers.

The motion example uses synthetic customer names and totals. It never connects to a database or represents a measured performance claim. Reduced motion shows the complete static sequence and hides unnecessary playback controls. Content remains visible with JavaScript disabled. The headline animates only on page load. Native scrolling is preserved.

On a mouse or trackpad, the hero diagram responds to the cursor with perspective tilt, layered labels/orbits, lighting, and deeper table shadows. The table cards and join share one plane, so they stay connected. Feature cards use a smaller tilt. Motion eases back on pointer leave and resets on scroll, resize, focus loss, and the existing Pause control. It is disabled for touch pointers and reduced-motion preferences. Rendering stops when movement settles; no 3D library or video asset is required. Run `node tests/motion-check.cjs` against the preview server to verify these interactions.

### Motion graphics

All motion is CSS, SVG, and small dependency-free scripts; no animation library or video is loaded.

- **Background:** a fixed, decorative layer (`.ambient`) with a drifting dot grid, slow color fields, and thin data streams in the outer margins on screens 1320px and wider.
- **Hero:** orbits scale in, the Customers and Orders tables fly together, rows appear in turn, the join draws itself, and data particles travel the join (SVG `animateMotion`). `app.js` copies the measured join path into each particle's motion path and re-measures after the tables land (`data-intro="done"`).
- **Scroll story:** a section after the compatibility strip pins while you scroll. It connects a database, adds the tables, draws the CustomerID join, writes the SQL line by line, and fills the results with bars. Each element has a `data-at` progress threshold that `story.js` switches on; scrolling back reverses it. On phones, only the active step's text is shown on screen (the others remain available to screen readers).
- **Section micro-animations:** triggered by the existing reveal observer: icon line drawing, the mini query assembling, SQL typing with a brief caret, step progress lines, staggered limitations, FAQ answers dropping in, and download-panel pulses.
- **Controls:** the header's **Pause motion** button (inside the menu on phones) pauses the background, orbits, particles, and other loops. The choice is saved in `localStorage` when available. One-time entrances still finish so no content stays hidden.
- **Reduced motion and no JavaScript:** everything is static. The story is a short, fully built diagram, with no pinning. The toggle is hidden when there is nothing to pause.

Run `node tests/motion-graphics-check.cjs` against the preview server to check particles, story progress/steps/reversal and accessibility at 1440/390px, the toggle and its persistence, and reduced-motion/no-JavaScript fallbacks.

Fonts are Latin variable WOFF2 subsets from Google Fonts, under the included SIL Open Font Licenses in `src/assets/fonts/`. `scripts/fetch-fonts.mjs` refreshes font assets and licenses for maintenance; it is not part of a normal build. `social-preview.svg` is the editable source for the committed PNG social image.

## Verification

Run `npm test` and `npm run build`. The development-only browser verification script `tests/browser-check.cjs` uses Playwright and axe from the existing repository's `frontend/node_modules`; it is not needed for hosting. Run `node tests/browser-check.cjs` with the preview server running. It captures desktop/mobile screenshots and checks navigation, download states, reduced motion, no-JavaScript content, accessibility, and layout. Results are written under `test-results/` and are not deployed.

Run `node tests/performance-check.cjs` against the same preview server for a mobile lab check with 4x CPU slowdown, 1.6 Mbps download, and 150 ms latency. It checks transfer size, JavaScript size, layout shift, largest contentful paint, and browser errors. Both browser scripts accept `WEBSITE_TEST_URL` for another local preview address. These are lab checks, not promises about public hosting or every device. See `VERIFICATION.md` for the completed checks.
