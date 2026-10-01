const { chromium } = require('../../frontend/node_modules/playwright');
const { default: AxeBuilder } = require('../../frontend/node_modules/@axe-core/playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const base = process.env.WEBSITE_TEST_URL || 'http://127.0.0.1:4173';
const output = path.resolve(__dirname, '../test-results');

async function scrollStory(page, fraction) {
  await page.evaluate(value => {
    const story = document.querySelector('.story');
    const top = story.getBoundingClientRect().top + scrollY;
    scrollTo({ top: top + (story.offsetHeight - innerHeight) * value, behavior: 'instant' });
  }, fraction);
  await page.waitForTimeout(250);
}
const storyState = page => page.evaluate(() => ({
  progress: Number(getComputedStyle(document.querySelector('.story')).getPropertyValue('--progress')),
  current: document.querySelector('.story-steps [aria-current="step"] h3')?.textContent,
  on: document.querySelectorAll('.story [data-at].on').length,
  total: document.querySelectorAll('.story [data-at]').length,
  pinned: getComputedStyle(document.querySelector('.story-sticky')).position === 'sticky'
}));

(async () => {
  await fs.mkdir(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
      const context = await browser.newContext({ viewport, isMobile: viewport.width < 500, reducedMotion: 'no-preference' });
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
      await page.goto(base);
      await page.waitForFunction(() => document.querySelector('.hero-art').dataset.intro === 'done');
      // Particles travel the measured join path.
      const particle = () => page.locator('.particles circle').first().evaluate(el => { const box = el.getBBox(); const m = el.getCTM(); return `${Math.round(m.e + box.x)},${Math.round(m.f + box.y)}`; });
      const first = await particle(); await page.waitForTimeout(400);
      assert.notEqual(await particle(), first, 'Hero particles move along the join');
      assert.equal(await page.locator('.hero-connections path').first().getAttribute('d'), await page.locator('.hero-connections animateMotion').first().getAttribute('path'));

      await scrollStory(page, 0);
      let state = await storyState(page);
      assert.ok(state.pinned, `Story is pinned at ${viewport.width}px`);
      assert.equal(state.current, 'Connect');
      assert.ok(state.on < state.total);
      const seen = [];
      for (const [fraction, step] of [[0.33, 'Relate'], [0.6, 'Shape'], [1, 'See the answer']]) {
        await scrollStory(page, fraction);
        state = await storyState(page);
        assert.equal(state.current, step, `Step at ${fraction}`);
        seen.push(state.progress);
        if (fraction === 0.6) {
          const result = await new AxeBuilder({ page }).include('.story').withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
          assert.deepEqual(result.violations.map(v => ({ id: v.id, nodes: v.nodes.map(n => n.target) })), [], `Story accessibility at ${viewport.width}px`);
        }
      }
      assert.ok(seen[0] < seen[1] && seen[1] < seen[2] && seen[2] > .99, 'Progress increases with scroll');
      assert.equal(state.on, state.total, 'Every story element is revealed at the end');
      await page.waitForTimeout(900);
      await page.locator('.story-sticky').screenshot({ path: path.join(output, `story-${viewport.width}.png`) });
      // Scrolling back reverses the story.
      await scrollStory(page, 0.05);
      assert.equal((await storyState(page)).current, 'Connect');
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `No overflow at ${viewport.width}px`);

      // Global motion toggle, including the mobile menu placement and persistence.
      await page.evaluate(() => scrollTo({ top: 0, behavior: 'instant' }));
      if (viewport.width < 761) await page.getByRole('button', { name: 'Open navigation' }).click();
      const toggle = page.locator('.motion-toggle');
      assert.equal(await toggle.evaluate(el => el.parentElement.id === 'main-nav'), viewport.width < 761);
      await toggle.click();
      assert.equal(await toggle.getAttribute('aria-pressed'), 'true');
      assert.equal(await toggle.getAttribute('aria-label'), 'Play motion');
      assert.equal(await page.evaluate(() => document.documentElement.classList.contains('motion-paused')), true);
      assert.equal(await page.locator('.hero-connections').evaluate(svg => svg.animationsPaused()), true);
      assert.equal(await page.locator('.blob-one').evaluate(el => getComputedStyle(el).animationPlayState), 'paused');
      await page.reload();
      assert.equal(await page.locator('.motion-toggle').getAttribute('aria-pressed'), 'true', 'Preference persists');
      if (viewport.width < 761) await page.getByRole('button', { name: 'Open navigation' }).click();
      await page.locator('.motion-toggle').click();
      assert.equal(await page.locator('.hero-connections').evaluate(svg => svg.animationsPaused()), false);
      assert.equal(await page.locator('.blob-one').evaluate(el => getComputedStyle(el).animationPlayState), 'running');
      assert.deepEqual(errors, []);
      await context.close();
    }

    // Reduced motion: static, fully built story; no toggle, particles or pinned scroll.
    const reduced = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
    await reduced.goto(base);
    assert.equal(await reduced.locator('.motion-toggle').isVisible(), false);
    assert.equal(await reduced.locator('.particles').isVisible(), false);
    assert.equal(await reduced.locator('.blob-one').evaluate(el => getComputedStyle(el).animationName), 'none');
    await reduced.locator('.story').scrollIntoViewIfNeeded();
    const still = await storyState(reduced);
    assert.equal(still.pinned, false);
    assert.equal(still.on, still.total);
    assert.ok(await reduced.locator('.story').evaluate(el => el.offsetHeight < innerHeight * 1.5), 'Reduced motion keeps the story compact');
    await reduced.close();

    // Without JavaScript the story is a complete static diagram.
    const noJs = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    const staticPage = await noJs.newPage();
    await staticPage.goto(base);
    await staticPage.locator('.story').scrollIntoViewIfNeeded();
    assert.equal(await staticPage.locator('.story-results > div').last().evaluate(el => getComputedStyle(el).opacity), '1');
    assert.equal(await staticPage.locator('.story-steps li').nth(3).isVisible(), true);
    await noJs.close();
    console.log('Passed: hero particles follow the join, pinned story steps/progress/reversal at 1440 and 390px, story accessibility, motion pause toggle with persistence and mobile menu placement, reduced-motion and no-JavaScript static story.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
