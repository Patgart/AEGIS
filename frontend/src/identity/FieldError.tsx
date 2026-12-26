// SPDX-License-Identifier: AGPL-3.0-only
import { useTranslation } from "react-i18next";

/** Translated text for the field codes of a 400 validation-error (DEC-029). The server sends Django's
 * password validator codes in the draft's code form (lower case and hyphens, `^[a-z][a-z0-9-]*$`):
 * password_too_common arrives as password-too-common (found by the real-browser harness, DEC-082). */
export function FieldError({ id, codes }: { id: string; codes: string[] }) {
  const { t } = useTranslation();
  if (codes.length === 0) return null;
  const text = (code: string) => {
    switch (code) {
      case "password-too-short":
        return t("identity.field.passwordTooShort");
      case "password-too-common":
        return t("identity.field.passwordTooCommon");
      case "password-entirely-numeric":
        return t("identity.field.passwordNumeric");
      case "password-too-similar":
        return t("identity.field.passwordSimilar");
      case "password-too-long":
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
