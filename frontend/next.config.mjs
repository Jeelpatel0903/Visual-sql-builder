/** @type {import('next').NextConfig} */
const desktopBuild = process.env.VSB_DESKTOP_BUILD === "true";

const nextConfig = {
  output: desktopBuild ? "export" : "standalone",
  // Allows CI/local verification to build alongside a running dev server.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  ...(desktopBuild ? { images: { unoptimized: true } } : {}),
};

export default nextConfig;
