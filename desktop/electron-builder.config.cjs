const path = require("node:path");

const signed = process.env.VSB_SIGNED_BUILD === "true";
const suffix = signed ? "" : "-UNSIGNED";
const outputDir = process.env.VSB_RELEASE_DIR || "release";
const resolvedOutputDir = path.resolve(__dirname, outputDir);
const outputRelative = path.relative(__dirname, resolvedOutputDir);
if (!outputRelative || outputRelative.startsWith("..") || path.isAbsolute(outputRelative)) {
  throw new Error("VSB_RELEASE_DIR must resolve inside the desktop workspace.");
}

if (signed) {
  const required = [
    "VSB_AZURE_SIGN_ENDPOINT",
    "VSB_AZURE_SIGN_ACCOUNT",
    "VSB_AZURE_SIGN_PROFILE",
    "VSB_AZURE_SIGN_PUBLISHER",
    "VSB_UPDATE_FEED_URL",
    "VSB_UPDATE_ALLOWED_HOSTS",
    "AZURE_TENANT_ID",
    "AZURE_CLIENT_ID",
    "AZURE_CLIENT_SECRET",
    "VSB_WIN10_VM_EVIDENCE",
    "VSB_WIN11_VM_EVIDENCE",
    "VSB_SOAK_8H_EVIDENCE",
    "VSB_SOAK_24H_EVIDENCE",
    "VSB_ROLLBACK_EVIDENCE",
    "VSB_ACCESSIBILITY_EVIDENCE",
    "VSB_SECURITY_GATE_EVIDENCE",
    "VSB_DEFECT_GATE_EVIDENCE",
    "VSB_CANARY_OWNER",
    "VSB_MONITORING_OWNER",
    "VSB_ROLLBACK_OWNER",
  ];
  const missing = required.filter((name) => !process.env[name]);
  if (missing.length) {
    throw new Error(`Signed production build is blocked; missing: ${missing.join(", ")}`);
  }
  const updateUrl = new URL(process.env.VSB_UPDATE_FEED_URL);
  const allowedHosts = new Set(process.env.VSB_UPDATE_ALLOWED_HOSTS.split(",").map((item) => item.trim().toLowerCase()));
  if (updateUrl.protocol !== "https:" || !allowedHosts.has(updateUrl.hostname.toLowerCase())) {
    throw new Error("Signed production build is blocked; the HTTPS update feed host must be explicitly allow-listed.");
  }
}

module.exports = {
  appId: "com.visualsqlbuilder.desktop",
  productName: "Visual SQL Builder",
  electronDist: path.join(__dirname, "node_modules", "electron", "dist"),
  copyright: "Copyright (c) 2026 Visual SQL Builder Team",
  asar: true,
  forceCodeSigning: signed,
  extraMetadata: {
    vsbUpdateFeedUrl: signed ? process.env.VSB_UPDATE_FEED_URL : "",
    vsbUpdateAllowedHosts: signed ? process.env.VSB_UPDATE_ALLOWED_HOSTS : "",
    vsbUpdatePublisher: signed ? process.env.VSB_AZURE_SIGN_PUBLISHER : "",
  },
  ...(signed ? {
    publish: [{
      provider: "generic",
      url: process.env.VSB_UPDATE_FEED_URL,
      channel: "latest",
    }],
  } : {}),
  directories: {
    output: outputDir,
    buildResources: "build",
  },
  files: [
    "src/**/*",
    "build/icon.png",
    "package.json",
  ],
  extraResources: [
    { from: ".runtime/VisualSqlBuilderBackend", to: "runtime/backend" },
    { from: ".runtime/parser", to: "runtime/parser" },
    { from: ".runtime/prerequisites", to: "runtime/prerequisites" },
    { from: "../frontend/out", to: "runtime/frontend" },
  ],
  win: {
    icon: "build/icon.ico",
    target: [
      { target: "nsis", arch: ["x64"] },
      { target: "portable", arch: ["x64"] },
    ],
    signExts: [".exe", ".dll"],
    ...(signed ? { publisherName: [process.env.VSB_AZURE_SIGN_PUBLISHER] } : {}),
    ...(signed ? {
      azureSignOptions: {
        endpoint: process.env.VSB_AZURE_SIGN_ENDPOINT,
        codeSigningAccountName: process.env.VSB_AZURE_SIGN_ACCOUNT,
        certificateProfileName: process.env.VSB_AZURE_SIGN_PROFILE,
        publisherName: process.env.VSB_AZURE_SIGN_PUBLISHER,
        fileDigest: "SHA256",
        timestampDigest: "SHA256",
        timestampRfc3161: "http://timestamp.acs.microsoft.com",
      },
    } : {}),
  },
  nsis: {
    artifactName: `Visual-SQL-Builder-Setup-\${version}-win-\${arch}${suffix}.\${ext}`,
    oneClick: false,
    perMachine: true,
    allowElevation: true,
    allowToChangeInstallationDirectory: true,
    createDesktopShortcut: true,
    createStartMenuShortcut: true,
    deleteAppDataOnUninstall: false,
    differentialPackage: false,
    include: "build/installer.nsh",
  },
  portable: {
    artifactName: `Visual-SQL-Builder-Portable-\${version}-win-\${arch}${suffix}.\${ext}`,
    requestExecutionLevel: "user",
  },
};
