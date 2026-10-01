import { cpSync, existsSync, mkdirSync } from "node:fs";
import { isAbsolute, join, relative, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const projectDir = process.cwd();
const configuredOutput = process.env.NEXT_DIST_DIR || ".next";
const outputDir = resolve(projectDir, configuredOutput);
const standaloneDir = join(outputDir, "standalone");
const serverPath = join(standaloneDir, "server.js");
const standaloneOutputDir = resolve(standaloneDir, configuredOutput);

const outputRelative = relative(projectDir, outputDir);
const standaloneRelative = relative(standaloneDir, standaloneOutputDir);
if (!outputRelative || outputRelative.startsWith("..") || isAbsolute(outputRelative)
    || !standaloneRelative || standaloneRelative.startsWith("..") || isAbsolute(standaloneRelative)) {
  throw new Error("NEXT_DIST_DIR must resolve inside the frontend workspace.");
}

if (!existsSync(serverPath)) {
  throw new Error("Production output is missing. Run `npm run build` before `npm run start`.");
}

mkdirSync(standaloneOutputDir, { recursive: true });
cpSync(join(outputDir, "static"), join(standaloneOutputDir, "static"), { recursive: true });
if (existsSync(join(projectDir, "public"))) {
  cpSync(join(projectDir, "public"), join(standaloneDir, "public"), { recursive: true });
}

process.env.HOSTNAME ||= "0.0.0.0";
process.env.PORT ||= "3000";
process.chdir(standaloneDir);
await import(pathToFileURL(resolve(serverPath)).href);
