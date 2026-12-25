// SPDX-License-Identifier: AGPL-3.0-only
// Appearance preference (ADM-018): light, dark or follow the operating system. The
// preference is stored only in this browser (localStorage). It is not sent to the server.

export const APPEARANCE_STORAGE_KEY = "aegis.appearance.v1";
export const APPEARANCES = ["system", "light", "dark"] as const;

export type Appearance = (typeof APPEARANCES)[number];
export type Theme = "light" | "dark";

const DARK_QUERY = "(prefers-color-scheme: dark)";

export function isAppearance(value: unknown): value is Appearance {
  return typeof value === "string" && (APPEARANCES as readonly string[]).includes(value);
}

export function readStoredAppearance(storage: Storage | null = safeStorage()): Appearance {
  if (!storage) return "system";
  try {
    const value = storage.getItem(APPEARANCE_STORAGE_KEY);
    return isAppearance(value) ? value : "system";
  } catch {
    return "system";
  }
}

/** Stores the preference. Returns false when the browser refuses storage. */
export function storeAppearance(
  appearance: Appearance,
  storage: Storage | null = safeStorage(),
): boolean {
  if (!storage) return false;
  try {
    if (appearance === "system") storage.removeItem(APPEARANCE_STORAGE_KEY);
    else storage.setItem(APPEARANCE_STORAGE_KEY, appearance);
    return true;
  } catch {
    return false;
  }
}

export function systemPrefersDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(DARK_QUERY).matches;
}

export function resolveTheme(appearance: Appearance, prefersDark: boolean): Theme {
  if (appearance === "system") return prefersDark ? "dark" : "light";
  return appearance;
}

export function applyAppearance(appearance: Appearance, theme: Theme, root = document.documentElement) {
  root.dataset.appearance = appearance;
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
}

/** Calls `onChange` when the operating system switches between light and dark. */
export function watchSystemTheme(onChange: (prefersDark: boolean) => void): () => void {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const query = window.matchMedia(DARK_QUERY);
  const listener = (event: MediaQueryListEvent) => {
    onChange(event.matches);
  };
  query.addEventListener("change", listener);
  return () => {
    query.removeEventListener("change", listener);
  };
}

function safeStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}
