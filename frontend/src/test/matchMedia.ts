// SPDX-License-Identifier: AGPL-3.0-only
// jsdom has no matchMedia. This stand-in models the operating system colour preference.

type Listener = (event: MediaQueryListEvent) => void;

let prefersDark = false;
const listeners = new Set<Listener>();

export function installMatchMedia(dark: boolean): void {
  prefersDark = dark;
  listeners.clear();
  window.matchMedia = (query: string): MediaQueryList => {
    const isDarkQuery = query === "(prefers-color-scheme: dark)";
    return {
      media: query,
      get matches() {
        return isDarkQuery && prefersDark;
      },
      onchange: null,
      addEventListener: (_type: string, listener: Listener) => {
        if (isDarkQuery) listeners.add(listener);
      },
      removeEventListener: (_type: string, listener: Listener) => {
        listeners.delete(listener);
      },
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    } as unknown as MediaQueryList;
  };
}

/** Simulates the operating system switching between light and dark. */
export function setSystemDark(dark: boolean): void {
  prefersDark = dark;
  const event = { matches: dark, media: "(prefers-color-scheme: dark)" } as MediaQueryListEvent;
  for (const listener of [...listeners]) listener(event);
}
