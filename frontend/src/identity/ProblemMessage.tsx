// SPDX-License-Identifier: AGPL-3.0-only
// Safe error text for identity refusals: one translated message per stable problem code. The
// server's title and detail are never shown (they are not translated and could change); unknown
// codes get a generic message. Rendered as an alert so assistive technology announces it.
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

import { problemText } from "./problems";

/** The error of the last attempt, focused and announced when it appears. */
export function ProblemMessage({ error }: { error: unknown }) {
  const { t } = useTranslation();
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, [error]);
  if (error === null || error === undefined) return null;
  return (
    <p role="alert" className="warning" tabIndex={-1} ref={ref}>
      {problemText(t, error)}
    </p>
  );
}
