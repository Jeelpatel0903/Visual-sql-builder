const { chromium } = require('../../frontend/node_modules/playwright');
const { default: AxeBuilder } = require('../../frontend/node_modules/@axe-core/playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
(async () => {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, reducedMotion: 'reduce', permissions: ['clipboard-read', 'clipboard-write'] });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(process.env.WEBSITE_TEST_URL || 'http://127.0.0.1:4173');
    await page.locator('#query-copy').click();
    assert.match(await page.evaluate(() => navigator.clipboard.readText()), /c.CustomerName/);
    await page.getByLabel('City', { exact: true }).check();
    assert.match(await page.locator('.demo-code code').innerText(), /c.City/);
    assert.equal(await page.locator('.results-pane th').count(), 4);
    assert.match(await page.locator('.results-pane tbody').innerText(), /London/);
    await page.locator('#demo-filter').selectOption('200');
    assert.equal(await page.locator('.results-pane tbody tr').count(), 2);
    assert.match(await page.locator('.demo-code code').innerText(), /WHERE o.Total >= 200/);
    await page.locator('#demo-filter').selectOption('500');
    assert.match(await page.locator('.results-pane tbody').innerText(), /No sample orders/);
    for (const label of ['CustomerName', 'City', 'Total']) await page.getByLabel(label, { exact: true }).uncheck();
    assert.equal(await page.locator('#query-copy').isDisabled(), true);
    assert.match(await page.locator('.demo-code code').innerText(), /Select at least one/);
    await page.locator('#query-reset').click();
    assert.equal(await page.locator('.results-pane tbody tr').count(), 3);
    assert.equal(await page.locator('.results-pane th').count(), 3);
    await page.getByLabel('City', { exact: true }).check();
    const output = path.resolve(__dirname, '../test-results');
    await fs.mkdir(output, { recursive: true });
    await page.locator('.preview-tabs').scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, 'interactive-query.png') });
    await page.getByRole('tab', { name: /Schema Explorer/ }).click();
    await page.getByRole('button', { name: /Orders.*3 columns/ }).click();
    assert.equal(await page.locator('#schema-name').innerText(), 'dbo.Orders');
    assert.match(await page.locator('#schema-columns').innerText(), /Foreign → Customers/);
    await page.locator('#tab-schema').focus();
    await page.keyboard.press('ArrowRight');
    assert.equal(await page.locator('#tab-procedure').getAttribute('aria-selected'), 'true');
    assert.equal(await page.locator('#panel-procedure').isVisible(), true);
    await page.keyboard.press('Home');
    assert.equal(await page.locator('#panel-query').isVisible(), true);
    assert.equal(await page.getByLabel('City', { exact: true }).isChecked(), true);
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: 1000 });
      for (const tab of ['query', 'schema', 'procedure']) {
        await page.locator(`#tab-${tab}`).click();
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${tab} overflow at ${width}`);
        const scan = await new AxeBuilder({ page }).include(`#panel-${tab}`).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
        assert.deepEqual(scan.violations.map(v => ({ id: v.id, targets: v.nodes.map(n => n.target) })), [], `${tab} accessibility at ${width}`);
      }
    }
    await page.setViewportSize({ width: 390, height: 1000 });
    await page.locator('#tab-schema').click();
    await page.locator('.preview-tabs').scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, 'mobile-schema-preview.png') });
    await page.locator('#tab-query').click();
    await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: { writeText: async () => { throw new Error('denied'); } }, configurable: true }));
    await page.locator('#query-copy').click();
    assert.match(await page.locator('#query-status').innerText(), /Clipboard unavailable/);
    assert.deepEqual(errors, []);
    console.log('Passed: columns, filters, empty selection/results, reset, copy and denied-clipboard fallback, tab keyboard navigation, state preservation, schema selection, all three panels accessible at 1440/390/320px.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
