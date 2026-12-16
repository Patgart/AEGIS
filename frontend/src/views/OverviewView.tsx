// SPDX-License-Identifier: AGPL-3.0-only
import { useTranslation } from "react-i18next";

import workspace from "../fixtures/workspace.json";

export function OverviewView() {
  const { t, i18n } = useTranslation();
  const generated = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "long",
    timeStyle: "long",
    timeZone: "UTC",
  }).format(new Date(workspace.generatedAt));

  return (
    <>
      <p>{t("overview.intro")}</p>
      <section className="card" aria-labelledby="workspace-heading">
        <h2 id="workspace-heading">{t("overview.workspaceHeading")}</h2>
        <dl className="facts">
          <dt>{t("overview.organisation")}</dt>
          <dd translate="no">{workspace.organisation}</dd>
          <dt>{t("overview.domains")}</dt>
          <dd>
            <span>{t("overview.domainCount", { count: workspace.domains.length })}</span>
            <ul className="plain-list" translate="no">
              {workspace.domains.map((domain) => (
                <li key={domain}>
                  <code>{domain}</code>
                </li>
              ))}
            </ul>
          </dd>
          <dt>{t("overview.generatedAt")}</dt>
          <dd>
            <time translate="no" dateTime={workspace.generatedAt}>{generated}</time>
          </dd>
        </dl>
        <p className="muted">{t("overview.fixtureNotice")}</p>
      </section>
    </>
  );
}
