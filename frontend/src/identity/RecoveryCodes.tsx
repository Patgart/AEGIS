// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import { useTranslation } from "react-i18next";

/** Recovery codes, shown once (ADR-034 D4): the user confirms they stored them before continuing. */
export function RecoveryCodes({ codes, onAcknowledged }: { codes: string[]; onAcknowledged: () => void }) {
  const { t } = useTranslation();
  const [stored, setStored] = useState(false);
  return (
    <section aria-labelledby="recovery-heading">
      <h2 id="recovery-heading">{t("identity.recovery.heading")}</h2>
      <p>{t("identity.recovery.intro", { count: codes.length })}</p>
      <ol className="plain-list" translate="no">
        {codes.map((code) => (
          <li key={code}>
            <code>{code}</code>
          </li>
        ))}
      </ol>
      <label className="choice">
        <input type="checkbox" checked={stored} onChange={(e) => { setStored(e.target.checked); }} />
        {t("identity.recovery.stored")}
      </label>
      <button type="button" disabled={!stored} onClick={onAcknowledged}>
        {t("identity.recovery.continue")}
      </button>
    </section>
  );
}
