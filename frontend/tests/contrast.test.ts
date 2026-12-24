import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const css = readFileSync(new URL("../src/styles/tokens.css", import.meta.url), "utf8");

function readSourceTree(directory: string): string {
  return readdirSync(directory, { withFileTypes: true })
    .map((entry) => {
      const path = join(directory, entry.name);
      if (entry.isDirectory()) return readSourceTree(path);
      return /\.(?:tsx|ts|css)$/.test(entry.name) ? readFileSync(path, "utf8") : "";
    })
    .join("\n");
}

const frontendSources = readSourceTree(fileURLToPath(new URL("../src", import.meta.url)));

function declarations(block: string): Map<string, string> {
  const values = new Map<string, string>();
  for (const match of block.matchAll(/--([\w-]+):\s*(#[\da-fA-F]{6})\s*;/g)) {
    values.set(match[1], match[2]);
  }
  return values;
}

const lightBlock = css.match(/:root,\s*\[data-theme="light"\]\s*\{([^}]+)\}/)?.[1];
const darkBlock = css.match(/\[data-theme="dark"\]\s*\{([^}]+)\}/)?.[1];
if (!lightBlock || !darkBlock) throw new Error("Theme token blocks were not found.");

const themes = {
  light: declarations(lightBlock),
  dark: declarations(darkBlock),
};

function color(theme: Map<string, string>, key: string): string {
  const found = theme.get(key);
  if (!found) throw new Error(`Missing color token --${key}.`);
  return found;
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((index) => Number.parseInt(hex.slice(index, index + 2), 16) / 255);
  const [red, green, blue] = channels.map((channel) =>
    channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
  );
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrast(foreground: string, background: string): number {
  const first = luminance(foreground);
  const second = luminance(background);
  return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
}

describe("design-token contrast", () => {
  it("does not use forest directly as a foreground or border token in components", () => {
    expect(frontendSources).not.toMatch(/\b(?:text|border|fill|stroke)-forest\b/);
    expect(frontendSources).not.toMatch(/(?:color|border-color)\s*:\s*var\(--forest\)/);
  });

  it.each(Object.entries(themes))(
    "keeps text and status pairs at AA in %s theme",
    (_name, theme) => {
      const textPairs: Array<[string, string]> = [
        ["text", "canvas"],
        ["text", "surface"],
        ["text", "surface-raised"],
        ["text-muted", "canvas"],
        ["text-muted", "surface"],
        ["text-muted", "surface-raised"],
        ["brass", "canvas"],
        ["brass", "surface"],
        ["brass", "surface-raised"],
        // Header wordmark and the home/agent icons use this foreground on the page canvas.
        ["brand-foreground", "canvas"],
        // The same brand glyph can appear on a card surface.
        ["brand-foreground", "surface"],
        ["brand-foreground", "surface-raised"],
        ["on-forest", "forest"],
        // Primary buttons, input text, theme navigation, and neutral controls.
        ["primary-text", "primary-bg"],
        ["text", "surface"],
        ["text", "canvas"],
        ["text", "surface-raised"],
        // Demo badges and muted labels can sit on either card or page surfaces.
        ["text-muted", "surface"],
        ["text-muted", "canvas"],
        ["text-muted", "surface-raised"],
        // User-facing live, warning, and error banners.
        ["success-text", "success-tint"],
        ["warning-text", "warning-tint"],
        ["error-text", "error-tint"],
        ["info-text", "info-tint"],
      ];
      for (const [foreground, background] of textPairs) {
        expect(
          contrast(color(theme, foreground), color(theme, background)),
          `${foreground} on ${background}`,
        ).toBeGreaterThanOrEqual(4.5);
      }

      expect(
        contrast(color(theme, "brass-on-forest"), color(theme, "forest")),
      ).toBeGreaterThanOrEqual(4.5);
    },
  );

  it.each(Object.entries(themes))(
    "keeps interactive boundaries at 3:1 in %s theme",
    (_name, theme) => {
      for (const boundary of ["border-strong", "focus", "primary-bg"]) {
        for (const background of ["canvas", "surface"]) {
          expect(
            contrast(color(theme, boundary), color(theme, background)),
            `${boundary} against ${background}`,
          ).toBeGreaterThanOrEqual(3);
        }
      }
      // The header logo is text; the same theme-aware brand color is also used by icons,
      // which need at least 3:1 as non-text graphics. 4.5:1 covers both cases.
      expect(
        contrast(color(theme, "brand-foreground"), color(theme, "canvas")),
      ).toBeGreaterThanOrEqual(4.5);
    },
  );
});
