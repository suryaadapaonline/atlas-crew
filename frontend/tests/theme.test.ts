import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const layout = readFileSync(new URL("../src/app/layout.tsx", import.meta.url), "utf8");
const toggle = readFileSync(new URL("../src/components/theme-toggle.tsx", import.meta.url), "utf8");
const styles = readFileSync(new URL("../src/app/globals.css", import.meta.url), "utf8");

describe("theme initialization", () => {
  it("applies a saved choice or system preference in the head before body paint", () => {
    expect(layout).toContain('localStorage.getItem("atlas-theme")');
    expect(layout).toContain('window.matchMedia("(prefers-color-scheme: dark)")');
    expect(layout.indexOf("<head>")).toBeLessThan(layout.indexOf("dangerouslySetInnerHTML"));
    expect(layout.indexOf("dangerouslySetInnerHTML")).toBeLessThan(layout.indexOf("<body>"));
  });

  it("persists an explicit theme choice for the next load", () => {
    expect(toggle).toContain('window.localStorage.setItem("atlas-theme", nextTheme)');
  });

  it("renders mode-specific accessible labels and icons without client theme state", () => {
    expect(toggle).toContain('aria-label="Dark theme"');
    expect(toggle).toContain('aria-label="Light theme"');
    expect(toggle).toContain('import { Moon, Sun } from "lucide-react"');
    expect(toggle).toContain("theme-toggle--light");
    expect(toggle).toContain("theme-toggle--dark");
    expect(styles).toContain('[data-theme="light"] .theme-toggle--dark');
    expect(styles).toContain('[data-theme="dark"] .theme-toggle--light');
  });
});
