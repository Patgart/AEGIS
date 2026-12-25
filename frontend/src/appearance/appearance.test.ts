// SPDX-License-Identifier: AGPL-3.0-only
import { readFileSync } from "node:fs";
import path from "node:path";
import { runInNewContext } from "node:vm";

import { describe, expect, it } from "vitest";

import { installMatchMedia } from "../test/matchMedia";
import {
  APPEARANCE_STORAGE_KEY,
  APPEARANCES,
  readStoredAppearance,
  resolveTheme,
  storeAppearance,
} from "./appearance";

// Vitest runs from the frontend directory (its root).
const initScript = readFileSync(path.resolve("public/appearance-init.js"), "utf8");

function runInitScript(): void {
  // The pre-paint script is plain browser JavaScript that uses only window and document.
  runInNewContext(initScript, { window, document });
}

function refusingStorage(): Storage {
  return {
    length: 0,
    clear: () => undefined,
    key: () => null,
    getItem: () => {
      throw new DOMException("denied", "SecurityError");
    },
    setItem: () => {
      throw new DOMException("full", "QuotaExceededError");
    },
    removeItem: () => {
      throw new DOMException("denied", "SecurityError");
    },
  };
}

describe("appearance preference", () => {
  it("defaults to the system setting", () => {
    expect(readStoredAppearance()).toBe("system");
  });

  it("ignores unknown stored values", () => {
    window.localStorage.setItem(APPEARANCE_STORAGE_KEY, "sepia");
    expect(readStoredAppearance()).toBe("system");
  });

  it("stores light and dark and clears the key for system", () => {
    expect(storeAppearance("dark")).toBe(true);
    expect(window.localStorage.getItem(APPEARANCE_STORAGE_KEY)).toBe("dark");
    expect(storeAppearance("system")).toBe(true);
    expect(window.localStorage.getItem(APPEARANCE_STORAGE_KEY)).toBeNull();
  });

  it("reports when the browser refuses storage", () => {
    expect(readStoredAppearance(refusingStorage())).toBe("system");
    expect(storeAppearance("dark", refusingStorage())).toBe(false);
    expect(storeAppearance("dark", null)).toBe(false);
  });

  it("resolves the theme", () => {
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });
});

describe("pre-paint script (public/appearance-init.js)", () => {
  it("uses the same storage key and values as the application", () => {
    expect(initScript).toContain(`"${APPEARANCE_STORAGE_KEY}"`);
    for (const value of APPEARANCES) expect(initScript).toContain(`"${value}"`);
  });

  it.each([
    { stored: null, systemDark: false, appearance: "system", theme: "light" },
    { stored: null, systemDark: true, appearance: "system", theme: "dark" },
    { stored: "light", systemDark: true, appearance: "light", theme: "light" },
    { stored: "dark", systemDark: false, appearance: "dark", theme: "dark" },
    { stored: "bogus", systemDark: true, appearance: "system", theme: "dark" },
  ])("stored $stored with system dark $systemDark gives $theme", (row) => {
    installMatchMedia(row.systemDark);
    if (row.stored !== null) window.localStorage.setItem(APPEARANCE_STORAGE_KEY, row.stored);
    runInitScript();
    const root = document.documentElement;
    expect(root.dataset.appearance).toBe(row.appearance);
    expect(root.dataset.theme).toBe(row.theme);
    expect(root.style.colorScheme).toBe(row.theme);
  });
});
