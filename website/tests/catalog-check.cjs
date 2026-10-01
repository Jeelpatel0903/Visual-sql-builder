const { chromium } = require('../../frontend/node_modules/playwright');
const { default: AxeBuilder } = require('../../frontend/node_modules/@axe-core/playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
(async () => {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, reducedMotion: 'reduce' });
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    const errors = []; page.on('pageerror', error => errors.push(error.message));
    await page.goto(process.env.WEBSITE_TEST_URL || 'http://127.0.0.1:4173');
    const groups = await page.locator('#feature-catalog').evaluate(el => JSON.parse(el.textContent));
    assert.equal(groups.flatMap(g => g.tools).length, 20);
    for (const group of groups) {
      await page.locator(`#tab-${group.id}`).click();
      const panel = page.locator(`#panel-${group.id}`);
      for (const tool of group.tools) {
        await panel.locator(`[data-tool="${tool.id}"]`).click();
        assert.equal(await panel.locator('[data-tool-name]').innerText(), tool.name);
        assert.equal(await panel.locator('[data-tool-condition]').innerText(), tool.condition);
        await panel.locator('[data-tool-action]').click();
        for (const line of tool.after) assert.ok((await panel.locator('[data-tool-output]').innerText()).includes(line));
        assert.equal(await panel.getAttribute('data-tool-result'), 'true');
        await panel.locator('[data-tool-reset]').click();
        assert.equal(await panel.getAttribute('data-tool-result'), 'false');
      }
    }
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: 1100 });
      for (const group of groups) {
        await page.locator(`#tab-${group.id}`).click();
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${group.id}: overflow ${width}`);
        const result = await new AxeBuilder({ page }).include(`#panel-${group.id}`).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
        assert.deepEqual(result.violations.map(v => ({ id: v.id, nodes: v.nodes.map(n => n.target) })), [], `${group.id}: accessibility ${width}`);
      }
    }
    const output = path.resolve(__dirname, '../test-results'); await fs.mkdir(output, { recursive: true });
    await page.setViewportSize({ width: 1440, height: 1100 });
    await page.locator('#tab-sp-tools').click();
    await page.locator('[data-tool="profiler"]').click();
    await page.locator('#panel-sp-tools [data-tool-action]').click();
    await page.locator('#panel-sp-tools').screenshot({ path: path.join(output, 'sp-tools-preview.png') });
    // Virtual time exercises every automatic action without a three-minute wall-clock wait.
    await page.clock.install();
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    for (const group of groups) {
      await page.locator('.tour-toolbar').evaluate(el => el.scrollIntoView({ behavior: 'instant', block: 'start' }));
      await page.clock.runFor(100);
      const option = await page.locator('#tour-chapter option').filter({ hasText: group.name }).getAttribute('value');
      await page.locator('#tour-chapter').selectOption(option);
      await page.clock.runFor(3500);
      for (const tool of group.tools) {
        await page.clock.runFor(6800);
        assert.equal(await page.locator(`#panel-${group.id}`).getAttribute('data-active-tool'), tool.id);
        assert.equal(await page.locator(`#panel-${group.id}`).getAttribute('data-tool-result'), 'true');
      }
      console.log(`Autoplay verified: ${group.name}`);
    }
    await page.clock.runFor(2000);
    assert.equal(await page.locator('#panel-query').isVisible(), true, 'The tour returns to the visible query panel before looping');
    assert.deepEqual(errors, []);
    console.log('Passed: all 20 tool actions/resets/conditions, 4 groups accessible at 1440/390/320px, chapter jumps and automatic actions for every additional tool.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
