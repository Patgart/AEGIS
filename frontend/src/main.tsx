// SPDX-License-Identifier: AGPL-3.0-only
// WP-004 (DEC-085): the shell behind the identity routes (setup, sign-in, session) with the
// restricted same-origin transport of the reviewed identity operations.
import "./styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { I18nextProvider } from "react-i18next";

import { createI18n, syncDocumentLanguage } from "./i18n";
import { IdentityApi } from "./identity/api";
import { IdentityShell } from "./identity/IdentityShell";
import { sameOriginTransport } from "./identity/transport";
import { Router } from "./navigation/router";

const i18n = createI18n();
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
        <IdentityShell api={new IdentityApi(sameOriginTransport())} />
      </Router>
    </I18nextProvider>
  </StrictMode>,
);
