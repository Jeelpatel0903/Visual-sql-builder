// Maintenance only. Fonts are committed locally; normal builds never fetch assets.
import { mkdir, writeFile } from 'node:fs/promises';
const directory = new URL('../src/assets/fonts/', import.meta.url);
await mkdir(directory, { recursive: true });
const families = [
  { family: 'Inter', range: '400..700', file: 'inter', upstream: 'inter' },
  { family: 'JetBrains+Mono', range: '400..500', file: 'jetbrains-mono', upstream: 'jetbrainsmono' },
  { family: 'Manrope', range: '400..800', file: 'manrope', upstream: 'manrope' }
];
for (const font of families) {
  const cssResponse = await fetch(`https://fonts.googleapis.com/css2?family=${font.family}:wght@${font.range}&display=swap`, {
    headers: { 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' }
  });
  if (!cssResponse.ok) throw new Error(`Font stylesheet failed: ${font.family}`);
  const css = await cssResponse.text();
  const latin = css.split('/* latin */').at(-1);
  const url = latin.match(/url\((https:\/\/fonts.gstatic.com\/[^)]+\.woff2)\)/)?.[1];
  if (!url) throw new Error(`No Latin WOFF2 asset for ${font.family}`);
  const fontResponse = await fetch(url);
  if (!fontResponse.ok) throw new Error(`Font asset failed: ${font.family}`);
  await writeFile(new URL(`${font.file}.woff2`, directory), Buffer.from(await fontResponse.arrayBuffer()));
  const licenseResponse = await fetch(`https://raw.githubusercontent.com/google/fonts/main/ofl/${font.upstream}/OFL.txt`);
  if (!licenseResponse.ok) throw new Error(`Font license failed: ${font.family}`);
  await writeFile(new URL(`${font.file}-OFL.txt`, directory), await licenseResponse.text());
  console.log(`Saved ${font.file}.woff2 and OFL license.`);
}
