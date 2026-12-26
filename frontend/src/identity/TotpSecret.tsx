// SPDX-License-Identifier: AGPL-3.0-only
import { useTranslation } from "react-i18next";

import type { TotpEnrolment } from "./api";

/** The TOTP secret to add to an authenticator app: shown once, never stored by the interface. */
export function TotpSecret({ totp }: { totp: TotpEnrolment }) {
  const { t } = useTranslation();
  // Groups of four for reading aloud or typing; the value itself is data, not UI text.
  const grouped = totp.secret.replace(/(.{4})(?=.)/g, "$1 ");
  return (
    <div>
      <p>{t("identity.totp.instructions")}</p>
      <p>
        <span>{t("identity.totp.secretLabel")} </span>
        <code translate="no" aria-label={t("identity.totp.secretAria")}>
          {grouped}
        </code>
      </p>
      <p>
        <a href={totp.uri}>{t("identity.totp.openApp")}</a>
      </p>
    </div>
  );
}
