import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import pngToIco from "png-to-ico";
import sharp from "sharp";

const scriptsDir = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(scriptsDir, "..");
const buildDir = path.join(desktopDir, "build");
const generatedDir = path.join(buildDir, "generated-icons");
await mkdir(generatedDir, { recursive: true });
const svg = await readFile(path.join(buildDir, "icon.svg"));
const sizes = [16, 24, 32, 48, 64, 128, 256];
const pngs = [];
for (const size of sizes) {
  const output = path.join(generatedDir, `icon-${size}.png`);
  await sharp(svg).resize(size, size).png().toFile(output);
  pngs.push(output);
}
await sharp(svg).resize(256, 256).png().toFile(path.join(buildDir, "icon.png"));
await writeFile(path.join(buildDir, "icon.ico"), await pngToIco(pngs));
