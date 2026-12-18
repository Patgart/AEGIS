// SPDX-License-Identifier: AGPL-3.0-only
import { useTranslation } from "react-i18next";

export function PlannedView() {
  const { t } = useTranslation();
  return <p>{t("planned.body")}</p>;
}
