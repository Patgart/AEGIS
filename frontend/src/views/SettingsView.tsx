// SPDX-License-Identifier: AGPL-3.0-only
import { useTranslation } from "react-i18next";

import { APPEARANCES } from "../appearance/appearance";
import type { AppearanceState } from "../appearance/useAppearance";

export function SettingsView({ appearance }: { appearance: AppearanceState }) {
  const { t } = useTranslation();
  return (
    <>
      <section className="card" aria-labelledby="appearance-heading">
        <h2 id="appearance-heading">{t("settings.appearanceHeading")}</h2>
        <fieldset>
          <legend>{t("settings.appearanceHelp")}</legend>
          {APPEARANCES.map((option) => (
            <label key={option} className="choice">
              <input
                type="radio"
                name="appearance"
                value={option}
                checked={appearance.appearance === option}
                onChange={() => {
                  appearance.setAppearance(option);
                }}
              />
              {t(`settings.appearance.${option}`)}
            </label>
          ))}
        </fieldset>
        <p className="muted" aria-live="polite">
          {t("settings.currentTheme", { theme: t(`settings.theme.${appearance.theme}`) })}
        </p>
        {appearance.persisted ? null : (
          <p role="status" className="warning">
            {t("settings.notPersisted")}
          </p>
        )}
      </section>
      <section className="card" aria-labelledby="language-heading">
        <h2 id="language-heading">{t("settings.languageHeading")}</h2>
        <p>{t("settings.languageValue")}</p>
        <p className="muted">{t("settings.languageHelp")}</p>
      </section>
    </>
  );
}
