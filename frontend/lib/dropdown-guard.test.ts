import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

function filesUnder(root: string): string[] {
  return fs.readdirSync(root, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(root, entry.name);
    return entry.isDirectory() ? filesUnder(full) : [full];
  });
}

describe("dropdown component guard", () => {
  it("does not allow raw select or datalist controls outside the shared component", () => {
    const components = path.join(process.cwd(), "components");
    const offenders = filesUnder(components)
      .filter((file) => /\.tsx?$/.test(file))
      .filter((file) => !file.endsWith(path.join("ui", "select.tsx")))
      .filter((file) => /<(?:select|datalist)\b/.test(fs.readFileSync(file, "utf8")))
      .map((file) => path.relative(process.cwd(), file));

    expect(offenders).toEqual([]);
  });
});
