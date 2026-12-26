// SPDX-License-Identifier: AGPL-3.0-only
import { useTranslation } from "react-i18next";

/** Translated text for the field codes of a 400 validation-error (DEC-029; Django password codes). */
export function FieldError({ id, codes }: { id: string; codes: string[] }) {
  const { t } = useTranslation();
  if (codes.length === 0) return null;
  const text = (code: string) => {
    switch (code) {
      case "password_too_short":
        return t("identity.field.passwordTooShort");
      case "password_too_common":
        return t("identity.field.passwordTooCommon");
      case "password_entirely_numeric":
        return t("identity.field.passwordNumeric");
      case "password_too_similar":
        return t("identity.field.passwordSimilar");
      case "password_too_long":
        return t("identity.field.passwordTooLong");
      case "totp-code-invalid":
        return t("identity.field.totpInvalid");
      default:
        return t("identity.field.invalid");
    }
  };
  return (
    <span id={id} className="warning">
      {codes.map(text).join(" ")}
    </span>
  );
}
