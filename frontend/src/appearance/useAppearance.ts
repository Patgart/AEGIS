// SPDX-License-Identifier: AGPL-3.0-only
import { useCallback, useEffect, useState } from "react";

import {
  APPEARANCE_STORAGE_KEY,
  type Appearance,
  applyAppearance,
  isAppearance,
  readStoredAppearance,
  resolveTheme,
  storeAppearance,
  systemPrefersDark,
  type Theme,
  watchSystemTheme,
} from "./appearance";

export interface AppearanceState {
  appearance: Appearance;
  theme: Theme;
  /** False when the browser refused to store the preference; it then lasts for this page only. */
  persisted: boolean;
  setAppearance: (appearance: Appearance) => void;
}

export function useAppearance(): AppearanceState {
  const [appearance, setAppearanceState] = useState<Appearance>(() => readStoredAppearance());
  const [prefersDark, setPrefersDark] = useState<boolean>(() => systemPrefersDark());
  const [persisted, setPersisted] = useState(true);
  const theme = resolveTheme(appearance, prefersDark);

  useEffect(() => {
    applyAppearance(appearance, theme);
  }, [appearance, theme]);

  useEffect(() => watchSystemTheme(setPrefersDark), []);

  // Keep other open tabs in step with a change made in this one.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== APPEARANCE_STORAGE_KEY && event.key !== null) return;
      setAppearanceState(isAppearance(event.newValue) ? event.newValue : "system");
    };
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const setAppearance = useCallback((next: Appearance) => {
    setAppearanceState(next);
    setPersisted(storeAppearance(next));
  }, []);

  return { appearance, theme, persisted, setAppearance };
}
