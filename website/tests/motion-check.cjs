const { chromium } = require('../../frontend/node_modules/playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'no-preference' });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
    await page.goto(process.env.WEBSITE_TEST_URL || 'http://127.0.0.1:4173');
    await page.evaluate(() => document.fonts.ready);
    // The hero tables fly in first; the join is re-measured once they land.
    await page.waitForFunction(() => document.querySelector('.hero-art').dataset.intro === 'done');
    const scene = page.locator('.hero-scene');
    const bounds = await page.locator('.hero-art').boundingBox();
    const join = await page.locator('.hero-connections path').first().getAttribute('d');
    await page.mouse.move(bounds.x + bounds.width * .85, bounds.y + bounds.height * .2);
    await page.waitForFunction(() => parseFloat(document.querySelector('.hero-scene').style.getPropertyValue('--tilt-y')) > 6);
    assert.notEqual(await scene.evaluate(el => getComputedStyle(el).transform), 'none');
    assert.equal(await page.locator('.hero-connections path').first().getAttribute('d'), join, 'Join geometry must not drift during projection');
    const output = path.resolve(__dirname, '../test-results');
    await fs.mkdir(output, { recursive: true });
    await page.waitForFunction(() => [...document.querySelectorAll('h1 > span')].every(el => el.getAnimations().every(animation => animation.playState === 'finished')));
    await page.screenshot({ path: path.join(output, 'hero-3d-hover.png') });
    await page.mouse.move(bounds.x + bounds.width * .15, bounds.y + bounds.height * .8);
    await page.waitForFunction(() => parseFloat(document.querySelector('.hero-scene').style.getPropertyValue('--tilt-y')) < -6);
    await page.mouse.move(10, 95);
    await page.waitForFunction(() => parseFloat(document.querySelector('.hero-scene').style.getPropertyValue('--tilt-y')) === 0);
    await page.mouse.move(bounds.x + bounds.width * .85, bounds.y + bounds.height * .2);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    assert.equal(await scene.evaluate(el => getComputedStyle(el).transform), 'none');
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    const card = page.locator('.feature-card').first();
    // The page uses smooth scrolling; scroll instantly so hover() does not start an animated scroll that resets tilt.
    await card.evaluate(el => el.scrollIntoView({ behavior: 'instant', block: 'center' }));
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await card.hover();
    const cardBounds = await card.boundingBox();
    await page.mouse.move(cardBounds.x + cardBounds.width * .75, cardBounds.y + cardBounds.height * .3);
    await page.waitForFunction(() => parseFloat(document.querySelector('.feature-card').style.getPropertyValue('--tilt-y')) > 1);
    await page.mouse.move(10, 95);
    await page.waitForFunction(() => parseFloat(document.querySelector('.feature-card').style.getPropertyValue('--tilt-y')) === 0);
    const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    await mobile.goto(process.env.WEBSITE_TEST_URL || 'http://127.0.0.1:4173');
    await mobile.locator('.hero-art').tap();
    assert.equal(await mobile.locator('.hero-scene').evaluate(el => getComputedStyle(el).transform), 'none');
    assert.ok(await mobile.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(errors, []);
    console.log('Passed: bidirectional 3D tilt, stable joins, smooth return, reduced motion, feature-card tilt, touch fallback, no console errors.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
