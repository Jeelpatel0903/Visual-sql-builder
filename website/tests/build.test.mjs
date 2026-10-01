import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { renderSite, validateConfig, checkReleaseLinks } from '../scripts/build.mjs';
const template = await readFile(new URL('../src/index.html', import.meta.url), 'utf8');
const published = { siteUrl: 'https://example.com', installerUrl: 'https://releases.example.com/setup.exe', portableUrl: 'https://releases.example.com/portable.exe', release: { version: '2.0.0', date: '2026-09-30', signed: true, sha256: 'a'.repeat(64) } };

test('unconfigured download has an honest static fallback and no invented URL', () => {
  const { html } = renderSite(template, {});
  assert.match(html, /Download coming soon/);
  assert.match(html, /href="#download" data-download/);
  assert.doesNotMatch(html, /rel="canonical"|BUILD:|downloadUrl/);
});
test('published metadata, download CTAs, FAQ and portable link agree', () => {
  const { html } = renderSite(template, published);
  assert.match(html, /rel="canonical" href="https:\/\/example.com\/"/);
  assert.equal((html.match(/href="https:\/\/releases.example.com\/setup.exe" data-download/g) || []).length, 3);
  assert.match(html, /Download portable EXE/);
  assert.match(html, /Signed Windows release/);
  assert.doesNotMatch(html, /Download coming soon|public download link is coming soon/);
  const schema = JSON.parse(html.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)[1]);
  assert.equal(schema.softwareVersion, '2.0.0');
  assert.equal(schema.downloadUrl, published.installerUrl);
  assert.equal(schema.offers, undefined);
});
test('unsigned downloads stay labelled as previews and config cannot inject markup', () => {
  const { html } = renderSite(template, { ...published, release: { version: '<script>alert(1)</script>', signed: false } });
  assert.match(html, /Unsigned preview release/);
  assert.doesNotMatch(html, /<script>alert/);
  assert.match(html, /&lt;script&gt;/);
});
test('invalid URLs, release dates, checksum and missing metadata fail the build', () => {
  for (const config of [
    { siteUrl: 'https://example.com/subpath' }, { siteUrl: 'javascript:alert(1)' },
    { installerUrl: 'http://example.com/app.exe' }, { installerUrl: 'https://user:pass@example.com/app.exe' },
    { installerUrl: 'https://example.com/app.exe' }, { portableUrl: 'https://example.com/app.exe' },
    { release: { date: '2026-02-30' } }, { release: { sha256: 'invalid' } }, { release: { signed: 'false' } }
  ]) assert.throws(() => validateConfig(config));
});
test('release link check rejects HTML landing pages and HTTP failures', async () => {
  const original = globalThis.fetch;
  try {
    globalThis.fetch = async () => ({ status: 200, ok: true, url: published.installerUrl, headers: new Headers({ 'content-type': 'text/html' }) });
    await assert.rejects(checkReleaseLinks({ installerUrl: published.installerUrl }), /serves HTML/);
    globalThis.fetch = async () => ({ status: 404, ok: false });
    await assert.rejects(checkReleaseLinks({ installerUrl: published.installerUrl }), /HTTP 404/);
  } finally { globalThis.fetch = original; }
});

test('production build emits matching canonical, social, sitemap and robots URLs', async () => {
  const cwd = fileURLToPath(new URL('../', import.meta.url));
  try {
    const built = spawnSync(process.execPath, ['scripts/build.mjs'], { cwd, env: { ...process.env, SITE_URL: 'https://verification.example.test' }, encoding: 'utf8' });
    assert.equal(built.status, 0, built.stderr);
    const [html, sitemap, robots] = await Promise.all(['index.html', 'sitemap.xml', 'robots.txt'].map(file => readFile(new URL(`../dist/${file}`, import.meta.url), 'utf8')));
    assert.match(html, /rel="canonical" href="https:\/\/verification.example.test\/"/);
    assert.match(html, /https:\/\/verification.example.test\/assets\/social-preview.png/);
    assert.match(sitemap, /<loc>https:\/\/verification.example.test\/<\/loc>/);
    assert.match(robots, /Sitemap: https:\/\/verification.example.test\/sitemap.xml/);
  } finally {
    const restored = spawnSync(process.execPath, ['scripts/build.mjs'], { cwd, encoding: 'utf8' });
    assert.equal(restored.status, 0, restored.stderr);
  }
});
