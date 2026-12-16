// SPDX-License-Identifier: AGPL-3.0-only
import { useTranslation } from "react-i18next";

import { Link } from "../navigation/router";

export function NotFoundView() {
  const { t } = useTranslation();
  return (
    <>
      <p>{t("notFound.body")}</p>
      <p>
        <Link to="/">{t("notFound.back")}</Link>
      </p>
    </>
  );
}
