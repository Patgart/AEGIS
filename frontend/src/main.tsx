// SPDX-License-Identifier: AGPL-3.0-only
import "./styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { I18nextProvider } from "react-i18next";

import { App } from "./App";
import { createI18n, syncDocumentLanguage } from "./i18n";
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
        <App />
      </Router>
    </I18nextProvider>
  </StrictMode>,
);
