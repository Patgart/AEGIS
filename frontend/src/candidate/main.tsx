// SPDX-License-Identifier: AGPL-3.0-only
// DEC-083 (WP-004 isolated full-build candidate): entry of the candidate build. Same shell, styles
// and resources as src/main.tsx, plus the identity routes (CandidateShell) and the restricted
// same-origin transport. Built only by scripts/build-identity-candidate.mjs into a directory
// outside dist/; the normal build (npm run build) does not include it.
import "../styles.css";
import "./candidate.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { I18nextProvider } from "react-i18next";

import { createI18n, DEFAULT_LANGUAGE, NAMESPACE, syncDocumentLanguage } from "../i18n";
import { IdentityApi } from "../identity/api";
import { Router } from "../navigation/router";
import { CandidateShell } from "./CandidateShell";
import candidateEn from "./locales/en.json";
import { sameOriginTransport } from "./transport";

const i18n = createI18n();
i18n.addResourceBundle(DEFAULT_LANGUAGE, NAMESPACE, candidateEn, true, false);
syncDocumentLanguage(i18n);
i18n.on("languageChanged", () => {
  syncDocumentLanguage(i18n);
});

const container = document.getElementById("root");
if (!container) throw new Error("Missing #root element");

createRoot(container).render(
  <StrictMode>
    <I18nextProvider i18n={i18n}>
      <Router>
        <CandidateShell api={new IdentityApi(sameOriginTransport())} />
      </Router>
    </I18nextProvider>
  </StrictMode>,
);
