const { chromium } = require('../../frontend/node_modules/playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, deviceScaleFactor: 1 });
    const page = await context.newPage();
    const errors = [];
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
    page.on('pageerror', error => errors.push(error.message));
    const client = await context.newCDPSession(page);
    await client.send('Network.enable');
    await client.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 1.6 * 1024 * 1024 / 8, uploadThroughput: 750 * 1024 / 8 });
    await client.send('Emulation.setCPUThrottlingRate', { rate: 4 });
    await page.addInitScript(() => {
      window.siteMetrics = { lcp: 0, cls: 0, longTasks: [] };
      new PerformanceObserver(list => { for (const entry of list.getEntries()) window.siteMetrics.lcp = entry.startTime; }).observe({ type: 'largest-contentful-paint', buffered: true });
      new PerformanceObserver(list => { for (const entry of list.getEntries()) if (!entry.hadRecentInput) window.siteMetrics.cls += entry.value; }).observe({ type: 'layout-shift', buffered: true });
      new PerformanceObserver(list => { for (const entry of list.getEntries()) window.siteMetrics.longTasks.push(entry.duration); }).observe({ type: 'longtask', buffered: true });
    });
    const response = await page.goto(process.env.WEBSITE_TEST_URL || 'http://127.0.0.1:4173');
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(1500);
    const metrics = await page.evaluate(() => ({
      ...window.siteMetrics,
      fcp: performance.getEntriesByName('first-contentful-paint')[0]?.startTime,
      bytes: performance.getEntriesByType('resource').reduce((sum, r) => sum + r.transferSize, 0) + performance.getEntriesByType('navigation')[0].transferSize,
      jsBytes: performance.getEntriesByType('resource').filter(r => r.name.endsWith('.js')).reduce((sum, r) => sum + r.transferSize, 0)
    }));
    const report = { environment: 'Local Chromium, 390px mobile viewport, 4x CPU slowdown, 1.6 Mbps download, 150ms latency. Lab measurements, not live-user results.', metrics, hostingCspPresent: Boolean(response.headers()['content-security-policy']), consoleErrors: errors };
    const output = path.resolve(__dirname, '../test-results');
    await fs.mkdir(output, { recursive: true });
    await fs.writeFile(path.join(output, 'performance-report.json'), JSON.stringify(report, null, 2));
    await page.screenshot({ path: path.join(output, 'mobile-hero.png') });
    console.log(JSON.stringify(report, null, 2));
    assert.ok(metrics.bytes < 265000, 'Initial page transfer exceeds the 265 KB uncompressed budget');
    assert.ok(metrics.jsBytes < 36000, 'JavaScript transfer exceeds the 36 KB catalog and motion budget');
    assert.ok(metrics.cls < 0.1, 'Layout shift exceeds 0.1');
    assert.ok(metrics.lcp > 0 && metrics.lcp < 2500, 'LCP exceeds 2.5 seconds');
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
