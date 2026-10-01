const { chromium } = require('../../frontend/node_modules/playwright');
const { default: AxeBuilder } = require('../../frontend/node_modules/@axe-core/playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const output = path.resolve(__dirname, '../test-results');
const base = process.env.WEBSITE_TEST_URL || 'http://127.0.0.1:4173';

(async () => {
  await fs.mkdir(output, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const report = { checks: [], accessibility: [], metrics: {} };
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('response', response => { if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`); });
    await page.goto(base);
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await page.locator('h1').innerText(), 'See your data.\nBuild your SQL.');
    assert.equal(await page.locator('.coming-soon').innerText(), 'Download coming soon');
    await page.screenshot({ path: path.join(output, 'desktop.png'), fullPage: true });
    report.checks.push('Desktop screenshot, self-hosted fonts, unconfigured download');
    for (const width of [1440, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `Horizontal overflow at ${width}px`);
      assert.ok(await page.locator('.hero-copy').evaluate(el => el.getBoundingClientRect().right <= innerWidth), `Clipped hero copy at ${width}px`);
      const a11y = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
      report.accessibility.push({ width, violations: a11y.violations.map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.map(n => ({ target: n.target, summary: n.failureSummary })) })) });
    }
    report.checks.push('No horizontal page overflow at 1440, 1024, 768, 390, 320');
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(output, 'mobile.png'), fullPage: true });
    await page.getByRole('button', { name: 'Open navigation' }).click();
    await page.locator('#main-nav a[href="#features"]').click();
    await page.waitForFunction(() => location.hash === '#features');
    assert.equal(await page.locator('.menu-toggle').getAttribute('aria-expanded'), 'false');
    assert.ok(await page.locator('#features').evaluate(el => el.getBoundingClientRect().top >= 75));
    await page.getByRole('button', { name: 'Open navigation' }).click();
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.menu-toggle').getAttribute('aria-expanded'), 'false');
    report.checks.push('Mobile menu, Escape, anchor target header clearance');
    await page.goto(`${base}/#faq`);
    await page.locator('#faq details').first().locator('summary').click();
    assert.equal(await page.locator('#faq details').first().getAttribute('open'), '');
    await page.locator('footer a[href="#privacy"]').click();
    await page.waitForFunction(() => location.hash === '#privacy');
    await page.goBack();
    await page.waitForFunction(() => location.hash === '#faq');
    await page.goForward();
    await page.waitForFunction(() => location.hash === '#privacy');
    report.checks.push('Direct hash, FAQ disclosure, browser back/forward');
    await page.goto(base);
    await page.waitForFunction(() => document.fonts.status === 'loaded');
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement.className), 'skip-link');
    await page.keyboard.press('Enter');
    assert.equal(new URL(page.url()).hash, '#main');
    report.checks.push('Keyboard skip navigation');
    assert.equal(await page.locator('.demo-controls').isVisible(), false);
    assert.equal(await page.locator('.flow-line').evaluate(el => getComputedStyle(el).animationName), 'none');
    report.checks.push('Reduced motion disables animation and hides playback controls');
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.locator('#sql-demo').scrollIntoViewIfNeeded();
    await page.getByRole('button', { name: 'Pause demonstration' }).click();
    assert.match(await page.locator('#sql-demo').getAttribute('class'), /animation-paused/);
    await page.getByRole('button', { name: 'Replay demonstration' }).click();
    await page.waitForFunction(() => !document.querySelector('#sql-demo').classList.contains('animation-paused'));
    await page.locator('footer').scrollIntoViewIfNeeded();
    await page.waitForFunction(() => document.querySelector('#sql-demo').classList.contains('animation-paused'));
    report.checks.push('Pause, replay, and offscreen animation suspension');
    const noJs = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    const staticPage = await noJs.newPage();
    await staticPage.goto(base);
    assert.equal(await staticPage.locator('#main-nav').isVisible(), true);
    assert.equal(await staticPage.locator('#features h2').isVisible(), true);
    await staticPage.locator('#faq summary').first().click();
    assert.equal(await staticPage.locator('#faq details').first().getAttribute('open'), '');
    report.checks.push('No-JavaScript navigation, content and FAQ work');
    await noJs.close();

    const { renderSite } = await import('../scripts/build.mjs');
    const template = await fs.readFile(path.resolve(__dirname, '../src/index.html'), 'utf8');
    const downloadUrl = 'https://release.example.test/setup.exe';
    const { html } = renderSite(template, { siteUrl: 'https://website.example.test', installerUrl: downloadUrl, release: { version: 'test', signed: false } });
    await page.route(`${base}/configured-test`, route => route.fulfill({ contentType: 'text/html', body: html }));
    await page.route(downloadUrl, route => route.fulfill({ contentType: 'application/octet-stream', headers: { 'Content-Disposition': 'attachment; filename="setup-test.exe"' }, body: 'Controlled test fixture. Not an executable.' }));
    await page.goto(`${base}/configured-test`);
    const downloadPromise = page.waitForEvent('download');
    await page.locator('.header-download').click();
    const download = await downloadPromise;
    assert.equal(download.suggestedFilename(), 'setup-test.exe');
    assert.equal(await download.failure(), null);
    report.checks.push('Configured cross-origin release link triggers attachment download');
    await page.goto(base);
    report.metrics = await page.evaluate(() => ({
      navigationMs: Math.round(performance.getEntriesByType('navigation')[0].duration),
      resources: performance.getEntriesByType('resource').map(r => ({ name: r.name.split('/').pop(), bytes: r.transferSize })),
      externalRequests: performance.getEntriesByType('resource').filter(r => new URL(r.name).origin !== location.origin).length,
      domNodes: document.querySelectorAll('*').length
    }));
    assert.equal(report.metrics.externalRequests, 0);
    assert.deepEqual(errors, []);
    await fs.writeFile(path.join(output, 'browser-report.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify({checks: report.checks, accessibility: report.accessibility.map(a => ({width: a.width, violations: a.violations.map(v => ({id: v.id, targets: v.nodes.map(n => n.target)}))})), metrics: report.metrics}, null, 2));
    assert.equal(report.accessibility.flatMap(a => a.violations).length, 0, 'Accessibility issues found; see browser-report.json');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
