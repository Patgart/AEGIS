// SPDX-License-Identifier: AGPL-3.0-only
// One navigation definition drives the menu, page titles and routing (ADM-018 consistent
// navigation). "planned" sections are visible so the structure stays stable, but they say
// plainly that the area is not available. The work package that delivers each one is noted
// for maintainers only; it is not shown to users.

export type SectionId = "overview" | "domains" | "findings" | "reports" | "settings";

export interface Section {
  id: SectionId;
  path: string;
  /** Translation key of the navigation label and page title. */
  labelKey: `nav.${SectionId}`;
  availability: "available" | "planned";
  /** Backlog package that delivers the section (maintainer reference only). */
  deliveredBy: string;
}

export const SECTIONS: readonly Section[] = [
  { id: "overview", path: "/", labelKey: "nav.overview", availability: "available", deliveredBy: "WP-003" },
  { id: "domains", path: "/domains", labelKey: "nav.domains", availability: "planned", deliveredBy: "WP-011/WP-012" },
  { id: "findings", path: "/findings", labelKey: "nav.findings", availability: "planned", deliveredBy: "WP-017" },
  { id: "reports", path: "/reports", labelKey: "nav.reports", availability: "planned", deliveredBy: "WP-020/WP-022" },
  { id: "settings", path: "/settings", labelKey: "nav.settings", availability: "available", deliveredBy: "WP-003" },
];

/** Normalises a pathname: no trailing slash except the root, no query or fragment. */
export function normalisePath(pathname: string): string {
  const trimmed = pathname.replace(/\/+$/, "");
  return trimmed === "" ? "/" : trimmed;
}

export function findSection(pathname: string): Section | undefined {
  const path = normalisePath(pathname);
  return SECTIONS.find((section) => section.path === path);
}
