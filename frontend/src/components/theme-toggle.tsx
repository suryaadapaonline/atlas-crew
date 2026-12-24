"use client";

import { Moon, Sun } from "lucide-react";

export function ThemeToggle() {
  function toggleTheme() {
    const current = document.documentElement.dataset.theme;
    const nextTheme = current === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = nextTheme;
    window.localStorage.setItem("atlas-theme", nextTheme);
  }

  return (
    <>
      <button
        type="button"
        onClick={toggleTheme}
        aria-label="Dark theme"
        className="theme-toggle theme-toggle--light inline-flex items-center gap-2 rounded-md border border-line-strong bg-surface px-3 py-2 text-sm font-medium text-ink transition-colors duration-[var(--duration-fast)] hover:bg-surface-raised"
      >
        <Moon aria-hidden="true" size={16} />
        <span>Dark theme</span>
      </button>
      <button
        type="button"
        onClick={toggleTheme}
        aria-label="Light theme"
        className="theme-toggle theme-toggle--dark inline-flex items-center gap-2 rounded-md border border-line-strong bg-surface px-3 py-2 text-sm font-medium text-ink transition-colors duration-[var(--duration-fast)] hover:bg-surface-raised"
      >
        <Sun aria-hidden="true" size={16} />
        <span>Light theme</span>
      </button>
    </>
  );
}
