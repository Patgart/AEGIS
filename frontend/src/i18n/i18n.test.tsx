// SPDX-License-Identifier: AGPL-3.0-only
// ADM-018 "translatable UI": every visible string comes from the translation resources.
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SECTIONS } from "../navigation/routes";
import { renderApp } from "../test/renderApp";
import { createI18n, syncDocumentLanguage } from ".";
import candidateEn from "../candidate/locales/en.json";
import en from "./locales/en.json";

type Tree = { [key: string]: string | Tree };

function flatten(tree: Tree, prefix = ""): Map<string, string> {
  const out = new Map<string, string>();
  for (const [key, value] of Object.entries(tree)) {
    const full = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string") out.set(full, value);
    else for (const [k, v] of flatten(value, full)) out.set(k, v);
  }
  return out;
}

function mapStrings(tree: Tree, fn: (value: string) => string): Tree {
  return Object.fromEntries(
    Object.entries(tree).map(([k, v]) => [k, typeof v === "string" ? fn(v) : mapStrings(v, fn)]),
  );
}

/** Pseudo-translation: brackets every string and alters letters, keeping {{placeholders}}. */
function pseudo(value: string): string {
  const parts = value.split(/(\{\{[^}]+\}\})/);
  const body = parts
    .map((part) => (part.startsWith("{{") ? part : part.replace(/[aeiou]/g, (c) => c.toUpperCase())))
    .join("");
  return `⟦${body}⟧`;
}

const english = flatten(en);
// Vitest runs from the frontend directory (its root).
const srcDir = path.resolve("src");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [full] : [];
  });
}

describe("translation resources", () => {
  it("has no empty strings", () => {
    for (const [key, value] of english) expect(value.trim(), key).not.toBe("");
  });

  it("defines every key the code uses", () => {
    const used = new Set<string>();
    for (const file of sourceFiles(srcDir)) {
      const text = readFileSync(file, "utf8");
      for (const match of text.matchAll(/\bt\(\s*"([^"]+)"/g)) used.add(match[1] ?? "");
      for (const match of text.matchAll(/\bt\(\s*`([^`]+)`/g)) {
        // Template keys such as `settings.appearance.${option}` must exist for each value.
        const pattern = new RegExp(`^${(match[1] ?? "").replace(/\$\{[^}]+\}/g, "[^.]+")}$`);
        expect([...english.keys()].some((k) => pattern.test(k)), match[1]).toBe(true);
      }
    }
    for (const section of SECTIONS) used.add(section.labelKey);
    // The DEC-083 candidate build adds its own resource (src/candidate/locales/en.json).
    const candidate = flatten(candidateEn);
    for (const key of used) {
      const plural = english.has(`${key}_one`) && english.has(`${key}_other`);
      expect(english.has(key) || candidate.has(key) || plural, key).toBe(true);
    }
  });

  it("covers every appearance option", () => {
    for (const option of ["system", "light", "dark"]) {
      expect(english.has(`settings.appearance.${option}`)).toBe(true);
    }
  });
});

describe("pseudo-locale rendering", () => {
  const pseudoResources = { "en-XA": { translation: mapStrings(en, pseudo) } };

  it.each(SECTIONS.map((s) => s.path).concat("/missing-page"))(
    "renders %s with no untranslated text",
    (route) => {
      const i18n = createI18n("en-XA", pseudoResources);
      renderApp(route, i18n);
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      const leaks: string[] = [];
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const text = node.textContent?.trim() ?? "";
        if (!text) continue;
        // Data values (names, domains, dates) are marked translate="no" and are not UI text.
        if (node.parentElement?.closest('[translate="no"]')) continue;
        if (!/^⟦[\s\S]*⟧$/.test(text)) leaks.push(text);
      }
      expect(leaks).toEqual([]);
      expect(screen.getByRole("heading", { level: 1 }).textContent).toMatch(/^⟦/);
    },
  );

  it("sets the document language and direction", () => {
    const i18n = createI18n();
    syncDocumentLanguage(i18n);
    expect(document.documentElement.lang).toBe("en");
    expect(document.documentElement.dir).toBe("ltr");
  });
});
