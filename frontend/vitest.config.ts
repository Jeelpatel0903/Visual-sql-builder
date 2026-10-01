import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./vitest.setup.ts"],
    include: ["**/*.test.{ts,tsx}"],
    restoreMocks: true,
    coverage: {
      provider: "v8",
      reporter: ["text", "json-summary", "lcov"],
      reportsDirectory: "coverage",
      include: [
        "components/**/*.{ts,tsx}",
        "lib/**/*.ts",
        "stores/**/*.ts",
      ],
      exclude: [
        "**/*.test.{ts,tsx}",
        "lib/types.ts",
      ],
      thresholds: {
        statements: 28,
        branches: 23,
        functions: 26,
        lines: 30,
        "components/global-command-palette.tsx": {
          statements: 71,
          branches: 61,
          functions: 62,
          lines: 74,
        },
      },
    },
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "."),
    },
  },
});
