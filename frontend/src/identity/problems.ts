// SPDX-License-Identifier: AGPL-3.0-only
// Safe error text for identity refusals: one translated message per stable problem code. The
// server's title and detail are never shown (they are not translated and could change); unknown
// codes get a generic message.
import type { TFunction } from "i18next";

import { ApiError } from "./api";

export function problemText(t: TFunction, error: unknown): string {
  if (!(error instanceof ApiError)) return t("identity.error.network");
  switch (error.code) {
    case "invalid-credentials":
      return t("identity.error.invalidCredentials");
    case "too-many-attempts":
      return error.retryAfter !== null
        ? t("identity.error.tooManyAttemptsRetry", { count: Math.max(1, Math.ceil(error.retryAfter / 60)) })
        : t("identity.error.tooManyAttempts");
    case "identity-unavailable":
      return t("identity.error.unavailable");
    case "source-not-allowed":
      return t("identity.error.sourceNotAllowed");
    case "csrf-failed":
      return t("identity.error.csrfFailed");
    case "setup-unavailable":
      return t("identity.error.setupUnavailable");
    case "validation-error":
      return t("identity.error.validation");
    default:
      return t("identity.error.generic");
  }
}

/** Field codes of a 400 validation-error for one body member (e.g. "password"). */
export function fieldCodes(error: unknown, field: string): string[] {
  return error instanceof ApiError && error.code === "validation-error" ? (error.fields[field] ?? []) : [];
}
