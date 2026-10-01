import { readFile, writeFile, mkdir, cp } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import { catalog, renderCatalog } from './catalog.mjs';

export const root = fileURLToPath(new URL('../', import.meta.url));
const escapeHtml = value => String(value).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);

function httpsUrl(value, name, { site = false } = {}) {
  if (!value) return '';
  let url;
  try { url = new URL(value); } catch { throw new Error(`${name} must be a valid absolute HTTPS URL.`); }
  if (url.protocol !== 'https:' || url.username || url.password || url.hash) throw new Error(`${name} must use HTTPS without credentials or fragments.`);
  if (site && (url.search || (url.pathname !== '/' && url.pathname !== ''))) throw new Error('siteUrl must be a site origin, without a path or query string.');
  return site ? url.origin : url.href;
}

export function validateConfig(raw) {
  const release = raw.release ?? {};
  const config = {
    siteUrl: httpsUrl(raw.siteUrl ?? '', 'siteUrl', { site: true }),
    installerUrl: httpsUrl(raw.installerUrl ?? '', 'installerUrl'),
    portableUrl: httpsUrl(raw.portableUrl ?? '', 'portableUrl'),
    release: { version: release.version ?? '', date: release.date ?? '', signed: release.signed ?? false, sha256: release.sha256 ?? '' }
  };
  for (const [key, value] of Object.entries(config.release)) {
    if (key === 'signed' ? typeof value !== 'boolean' : typeof value !== 'string') throw new Error(`release.${key} has an invalid type.`);
  }
  if (config.portableUrl && !config.installerUrl) throw new Error('Configure installerUrl before portableUrl.');
  if (config.installerUrl && !config.release.version.trim()) throw new Error('A configured installer requires release.version.');
  if (config.release.sha256 && !/^[a-f\d]{64}$/i.test(config.release.sha256)) throw new Error('release.sha256 must contain 64 hexadecimal characters.');
  if (config.release.date && (!/^\d{4}-\d{2}-\d{2}$/.test(config.release.date) || Number.isNaN(Date.parse(config.release.date)) || new Date(config.release.date).toISOString().slice(0, 10) !== config.release.date)) throw new Error('release.date must be a real YYYY-MM-DD date.');
  return config;
}

export function renderSite(template, rawConfig) {
  const featureCatalog = renderCatalog();
  template = template.replace('<!-- BUILD:TOOL_TABS -->', () => featureCatalog.tabs).replace('<!-- BUILD:TOOL_PANELS -->', () => featureCatalog.panels);
  template = template.replace('<!-- BUILD:TOOL_DIRECTORY -->', () => `<details class="tool-directory"><summary>All additional tools & availability <span>+</span></summary>${catalog.map(group => `<section><h3>${escapeHtml(group.name)}</h3>${group.tools.map(item => `<article><h4>${escapeHtml(item.name)}</h4><p>${escapeHtml(item.description)}</p><p>${escapeHtml(item.condition)}</p></article>`).join('')}</section>`).join('')}</details>`);
  const config = validateConfig(rawConfig);
  const { siteUrl, installerUrl, portableUrl, release } = config;
  const schema = {
    '@context': 'https://schema.org', '@type': 'SoftwareApplication',
    name: 'Visual SQL Builder', applicationCategory: 'DeveloperApplication',
    operatingSystem: 'Windows 10, Windows 11 (x64)',
    description: 'A visual Microsoft SQL Server workspace for building queries, exploring schemas, and inspecting stored procedures.',
    ...(siteUrl ? { url: `${siteUrl}/` } : {}),
    ...(installerUrl ? { downloadUrl: installerUrl, softwareVersion: release.version } : {})
  };
  const seo = [
    ...(siteUrl ? [
      `<link rel="canonical" href="${escapeHtml(siteUrl)}/">`,
      `<meta property="og:url" content="${escapeHtml(siteUrl)}/">`,
      `<meta property="og:image" content="${escapeHtml(siteUrl)}/assets/social-preview.png">`,
      '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
      '<meta property="og:image:alt" content="Visual SQL Builder: See your data. Build your SQL. Connected Customers and Orders tables.">',
      `<meta name="twitter:image" content="${escapeHtml(siteUrl)}/assets/social-preview.png">`
    ] : []),
    `<script type="application/ld+json">${JSON.stringify(schema).replace(/</g, '\\u003c')}</script>`
  ].join('\n  ');
  const download = installerUrl
    ? `<a class="button" href="${escapeHtml(installerUrl)}" data-download><svg aria-hidden="true"><use href="#i-download"/></svg>Download for Windows</a>${portableUrl ? `<a class="text-link" href="${escapeHtml(portableUrl)}">Download portable EXE ↗</a>` : ''}`
    : '<span class="coming-soon"><svg aria-hidden="true"><use href="#i-download"/></svg>Download coming soon</span>';
  const releaseHtml = installerUrl
    ? `<p>Version ${escapeHtml(release.version)}${release.date ? ` · Released ${escapeHtml(release.date)}` : ''} · ${release.signed ? 'Signed Windows release' : 'Unsigned preview release'}</p>${release.sha256 ? `<p>Installer SHA-256<code>${escapeHtml(release.sha256)}</code></p>` : ''}`
    : '';
  let html = template.replace('<!-- BUILD:SEO -->', () => seo).replace('<!-- BUILD:DOWNLOAD -->', () => download).replace('<!-- BUILD:RELEASE -->', () => releaseHtml);
  if (installerUrl) {
    html = html.replaceAll('href="#download" data-download', `href="${escapeHtml(installerUrl)}" data-download`);
    html = html.replace(/(<p data-release-answer>)[\s\S]*?(<\/p>)/, (_, open, close) => `${open}Yes. Use Download for Windows to download the ${escapeHtml(release.version)} installer directly. ${release.signed ? 'This is a signed Windows release.' : 'This release is an unsigned preview.'} The download section includes the available release details.${close}`);
  }
  return { html, config };
}

export async function checkReleaseLinks(config) {
  for (const url of [config.installerUrl, config.portableUrl].filter(Boolean)) {
    let response = await fetch(url, { method: 'HEAD', redirect: 'follow', signal: AbortSignal.timeout(20000) });
    if (response.status === 405 || response.status === 501) {
      response = await fetch(url, { headers: { Range: 'bytes=0-0' }, redirect: 'follow', signal: AbortSignal.timeout(20000) });
      await response.body?.cancel();
    }
    if (!response.ok) throw new Error(`Release URL returned HTTP ${response.status}: ${url}`);
    if (new URL(response.url).protocol !== 'https:') throw new Error(`Release redirects to an insecure URL: ${url}`);
    if (/text\/html/i.test(response.headers.get('content-type') ?? '')) throw new Error(`Release URL serves HTML, not a download: ${url}`);
    if (!/attachment/i.test(response.headers.get('content-disposition') ?? '')) console.warn(`Confirm download behavior: ${url} does not advertise Content-Disposition: attachment.`);
  }
}

export async function build() {
  const raw = JSON.parse(await readFile(path.join(root, 'site.config.json'), 'utf8'));
  raw.siteUrl = process.env.SITE_URL || raw.siteUrl || process.env.CF_PAGES_URL || '';
  const template = await readFile(path.join(root, 'src/index.html'), 'utf8');
  const { html, config } = renderSite(template, raw);
  if (process.argv.includes('--check-links')) await checkReleaseLinks(config);
  const out = path.join(root, 'dist');
  await mkdir(out, { recursive: true });
  await cp(path.join(root, 'src/assets'), path.join(out, 'assets'), { recursive: true });
  for (const file of ['styles.css', 'app.js', 'playground.js', 'feature-previews.js', 'tour.js', 'story.js']) await cp(path.join(root, 'src', file), path.join(out, file));
  await writeFile(path.join(out, 'index.html'), html);
  await writeFile(path.join(out, 'robots.txt'), `User-agent: *\nAllow: /\n${config.siteUrl ? `Sitemap: ${config.siteUrl}/sitemap.xml\n` : ''}`);
  await writeFile(path.join(out, 'sitemap.xml'), `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${config.siteUrl ? `<url><loc>${escapeHtml(config.siteUrl)}/</loc></url>` : ''}</urlset>\n`);
  await writeFile(path.join(out, '_headers'), '/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n  X-Frame-Options: DENY\n  Permissions-Policy: camera=(), microphone=(), geolocation=()\n  Content-Security-Policy: default-src \'self\'; script-src \'self\'; style-src \'self\'; img-src \'self\'; font-src \'self\'; connect-src \'none\'; object-src \'none\'; base-uri \'self\'; frame-ancestors \'none\'\n');
  // JSON-LD is a non-executable data block; the page uses no inline executable scripts.
  if (!config.siteUrl) console.warn('No public site URL yet: canonical/social URLs and sitemap entry are omitted. Set siteUrl or SITE_URL before publishing.');
  console.log(`Built website/dist (${config.installerUrl ? `release ${config.release.version}` : 'download coming soon'}).`);
}
if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) await build();
