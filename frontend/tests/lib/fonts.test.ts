// @vitest-environment node
// BUG-009: the production build must not need the internet for fonts.
// next/font/google downloads font files from Google while building, so one network
// blip fails the whole build (CI and Render deploys). Fonts live in app/fonts/ instead.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const root = join(__dirname, "..", "..");
const sourceDirs = ["app", "components", "lib"];

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sourceFiles(path);
    return /\.(tsx?|jsx?|mjs)$/.test(name) ? [path] : [];
  });
}

describe("fonts are bundled with the app (BUG-009)", () => {
  it("no source file loads fonts from Google at build time", () => {
    const offenders = sourceDirs
      .filter((d) => existsSync(join(root, d)))
      .flatMap((d) => sourceFiles(join(root, d)))
      .filter((f) => readFileSync(f, "utf8").includes("next/font/google"))
      .map((f) => relative(root, f));
    expect(offenders).toEqual([]);
  });

  it("every local font file referenced in app/fonts.ts exists", () => {
    const fontsTs = readFileSync(join(root, "app", "fonts.ts"), "utf8");
    const srcs = [...fontsTs.matchAll(/src:\s*"([^"]+)"/g)].map((m) => m[1]);
    expect(srcs.length).toBeGreaterThan(0);
    for (const src of srcs) {
      expect(existsSync(join(root, "app", src)), src).toBe(true);
    }
  });
});
