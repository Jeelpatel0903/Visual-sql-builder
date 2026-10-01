import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFile, mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const scriptsDir = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(scriptsDir, "..");
const rootDir = path.resolve(desktopDir, "..");
const frontendDir = path.join(rootDir, "frontend");
const backendDir = path.join(rootDir, "backend");
const runtimeDir = path.join(desktopDir, ".runtime");
const cacheDir = path.join(desktopDir, ".cache");
const prereqCache = path.join(cacheDir, "prerequisites");
const prereqRuntime = path.join(runtimeDir, "prerequisites");

if (process.platform !== "win32" || process.arch !== "x64") {
  throw new Error("Desktop runtime builds are supported only on Windows x64.");
}

function run(command, args, cwd, env = process.env) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { cwd, env, stdio: "inherit", windowsHide: true });
    child.once("error", reject);
    child.once("exit", (code) => code === 0 ? resolve() : reject(new Error(`${command} exited with ${code}`)));
  });
}

async function download(url, destination) {
  const temporary = `${destination}.${process.pid}.download`;
  let lastError;
  await rm(temporary, { force: true });
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      const response = await fetch(url, { redirect: "follow" });
      if (!response.ok) throw new Error(`Download failed (${response.status}): ${url}`);
      await writeFile(temporary, Buffer.from(await response.arrayBuffer()));
      await rename(temporary, destination);
      return;
    } catch (error) {
      lastError = error;
      await rm(temporary, { force: true });
      if (attempt < 3) {
        await new Promise((resolve) => setTimeout(resolve, attempt * 1000));
      }
    }
  }
  throw lastError;
}

async function sha256(file) {
  return createHash("sha256").update(await readFile(file)).digest("hex");
}

async function verifyMicrosoft(file) {
  await run(
    "powershell.exe",
    ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path.join(scriptsDir, "verify-microsoft-signature.ps1"), "-Path", file],
    desktopDir,
  );
}

await rm(runtimeDir, {
  recursive: true,
  force: true,
  maxRetries: 20,
  retryDelay: 250,
});
await mkdir(runtimeDir, { recursive: true });
await mkdir(prereqCache, { recursive: true });
await mkdir(prereqRuntime, { recursive: true });

await run(process.execPath, [path.join(frontendDir, "scripts", "build-desktop.mjs")], frontendDir);

const python = path.join(backendDir, ".venv", "Scripts", "python.exe");
await run(python, ["-m", "pip", "install", "-r", "build-requirements.txt"], backendDir);
await run(
  python,
  [
    "-m", "PyInstaller", "--noconfirm", "--clean",
    "--distpath", runtimeDir,
    "--workpath", path.join(cacheDir, "pyinstaller"),
    "desktop_backend.spec",
  ],
  backendDir,
);

await run(
  "dotnet",
  [
    "publish", path.join(rootDir, "tsql-parser", "TsqlParserService.csproj"),
    `-p:RestoreConfigFile=${path.join(rootDir, "NuGet.Config")}`,
    "-c", "Release", "-r", "win-x64", "--self-contained", "true",
    "-p:PublishSingleFile=true", "-p:IncludeNativeLibrariesForSelfExtract=true",
    "-p:PublishTrimmed=false", "-p:DebugType=None", "-p:DebugSymbols=false",
    "-o", path.join(runtimeDir, "parser"),
  ],
  rootDir,
);
await run(
  "dotnet",
  [
    "publish", path.join(desktopDir, "prerequisite-helper", "VsbPrerequisiteHelper.csproj"),
    `-p:RestoreConfigFile=${path.join(rootDir, "NuGet.Config")}`,
    "-c", "Release", "-r", "win-x64", "--self-contained", "true",
    "-p:PublishSingleFile=true", "-p:IncludeNativeLibrariesForSelfExtract=true",
    "-p:PublishTrimmed=false", "-p:DebugType=None", "-p:DebugSymbols=false",
    "-o", prereqRuntime,
  ],
  rootDir,
);

const prerequisites = [
  {
    name: "vc_redist.x64.exe",
    url: "https://aka.ms/vc14/vc_redist.x64.exe",
    version: "14.51.36247.0",
    expectedSha256: "843068991daaa1f73ad9f6239bce4d0f6a07a51f18c37ea2a867e9beca71295c",
  },
  {
    name: "msodbcsql18-x64.msi",
    url: "https://go.microsoft.com/fwlink/?linkid=2358430",
    version: "18.6.2.1",
    expectedSha256: "20314529110da3365a252164a657bdc837a18be5839105aa5f5acf0a8d2f4b82",
  },
];
const manifest = { generated_at: new Date().toISOString(), files: [] };
for (const item of prerequisites) {
  const cached = path.join(prereqCache, item.name);
  let hash = "";
  try {
    hash = await sha256(cached);
  } catch {
    // A missing cache entry is downloaded below.
  }
  if (hash !== item.expectedSha256) {
    await download(item.url, cached);
    hash = await sha256(cached);
  }
  if (hash !== item.expectedSha256) {
    throw new Error(`${item.name} SHA-256 mismatch; refusing an unreviewed prerequisite update.`);
  }
  await verifyMicrosoft(cached);
  await copyFile(cached, path.join(prereqRuntime, item.name));
  manifest.files.push({ ...item, sha256: hash });
}
await writeFile(
  path.join(prereqRuntime, "prerequisites-manifest.json"),
  JSON.stringify(manifest, null, 2),
);

await run(python, [path.join(backendDir, "scripts", "check_product_references.py"), "--runtime", runtimeDir], rootDir);
