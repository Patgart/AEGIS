// SPDX-License-Identifier: AGPL-3.0-only
// English-first internationalisation (ADR-025, ADM-018). All interface text comes from the
// translation resources. Adding a language means adding a resource file and listing it in
// SUPPORTED_LANGUAGES; components do not change.
import i18next, { type i18n as I18n, type Resource } from "i18next";
import { initReactI18next } from "react-i18next";

import en from "./locales/en.json";

export const DEFAULT_LANGUAGE = "en";
export const SUPPORTED_LANGUAGES = [DEFAULT_LANGUAGE] as const;
export const NAMESPACE = "translation";

export const resources = { en: { [NAMESPACE]: en } } satisfies Resource;

/** Creates an isolated i18next instance. Tests pass their own resources (e.g. a pseudo-locale). */
export function createI18n(
  language: string = DEFAULT_LANGUAGE,
  extraResources: Resource = {},
): I18n {
  const instance = i18next.createInstance();
  void instance.use(initReactI18next).init({
    resources: { ...resources, ...extraResources },
    lng: language,
    fallbackLng: DEFAULT_LANGUAGE,
    defaultNS: NAMESPACE,
    initAsync: false,
    returnNull: false,
    // React escapes output already.
    interpolation: { escapeValue: false },
  });
  return instance;
}

/** Keeps <html lang> and dir in step with the active language. */
export function syncDocumentLanguage(instance: I18n, root = document.documentElement): void {
  root.lang = instance.resolvedLanguage ?? instance.language;
  root.dir = instance.dir(instance.language);
}
