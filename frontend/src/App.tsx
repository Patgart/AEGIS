// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useAppearance } from "./appearance/useAppearance";
import { findSection, SECTIONS } from "./navigation/routes";
import { Link } from "./navigation/router";
import { useRouter } from "./navigation/routerContext";
import { NotFoundView } from "./views/NotFoundView";
import { OverviewView } from "./views/OverviewView";
import { PlannedView } from "./views/PlannedView";
import { SettingsView } from "./views/SettingsView";

/**
 * The shell. `sessionArea` (DEC-085: the identity shell's signed-in session bar) is placed in the
 * header after the skip link, so the skip link stays the first focus stop.
 */
export function App({ sessionArea }: { sessionArea?: ReactNode } = {}) {
  const { t } = useTranslation();
  const { path } = useRouter();
  const appearance = useAppearance();
  const [menuOpen, setMenuOpen] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const firstRender = useRef(true);

  const section = findSection(path);
  const title = section ? t(section.labelKey) : t("notFound.heading");

  useEffect(() => {
    document.title = t("app.documentTitle", { page: title });
  }, [t, title]);

  // After in-app navigation, move focus to the new page heading for screen reader users.
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    headingRef.current?.focus();
    setMenuOpen(false);
  }, [path]);

  let content;
  if (!section) content = <NotFoundView />;
  else if (section.availability === "planned") content = <PlannedView />;
  else if (section.id === "settings") content = <SettingsView appearance={appearance} />;
  else content = <OverviewView />;

  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        {t("app.skipToContent")}
      </a>
      <header className="topbar">
        <div className="brand">
          <span className="brand-name">{t("app.name")}</span>
          <span className="brand-tagline">{t("app.tagline")}</span>
        </div>
        {sessionArea}
        <button
          type="button"
          className="menu-button"
          aria-expanded={menuOpen}
          aria-controls="main-nav"
          onClick={() => {
            setMenuOpen((open) => !open);
          }}
        >
          {t("nav.menu")}
        </button>
      </header>
      <nav id="main-nav" aria-label={t("nav.label")} className="sidenav" data-open={menuOpen}>
        <ul>
          {SECTIONS.map((item) => (
            <li key={item.id}>
              <Link to={item.path}>
                {t(item.labelKey)}
                {item.availability === "planned" ? (
                  <span className="badge">{t("nav.planned")}</span>
                ) : null}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <main id="main" className="content" tabIndex={-1}>
        <p className="dev-banner" role="note">
          {t("app.devBuild")}
        </p>
        <h1 ref={headingRef} tabIndex={-1}>
          {title}
        </h1>
        {content}
      </main>
    </div>
  );
}
