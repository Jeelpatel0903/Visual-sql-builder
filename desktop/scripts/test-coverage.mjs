import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const desktopDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const result = spawnSync(
  process.execPath,
  ["--test", "--experimental-test-coverage", "test/runtime-utils.test.mjs"],
  { cwd: desktopDir, encoding: "utf8", windowsHide: true },
);
process.stdout.write(result.stdout || "");
process.stderr.write(result.stderr || "");
if (result.error) throw result.error;
if (result.status !== 0) process.exit(result.status ?? 1);

const output = `${result.stdout || ""}\n${result.stderr || ""}`;
const source = output.match(
  /src[\\/]runtime-utils\.mjs\s+\|\s+([\d.]+)\s+\|\s+([\d.]+)\s+\|\s+([\d.]+)/,
);
if (!source) throw new Error("Could not read runtime-utils coverage from Node test output.");
const [line, branch, functions] = source.slice(1).map(Number);
const minimum = { line: 97, branch: 83, functions: 100 };
console.log(`Coverage policy: line=${line}% branch=${branch}% functions=${functions}%`);
if (line < minimum.line || branch < minimum.branch || functions < minimum.functions) {
  throw new Error(
    `Desktop coverage regressed below line=${minimum.line}%, branch=${minimum.branch}%, functions=${minimum.functions}%.`,
  );
}
