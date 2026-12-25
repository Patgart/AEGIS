// SPDX-License-Identifier: AGPL-3.0-only
import { render } from "@testing-library/react";
import type { i18n as I18n } from "i18next";
import { I18nextProvider } from "react-i18next";

import { App } from "../App";
import { createI18n } from "../i18n";
import { Router } from "../navigation/router";

export function renderApp(path = "/", i18n: I18n = createI18n()) {
  window.history.replaceState(null, "", path);
  return render(
    <I18nextProvider i18n={i18n}>
      <Router>
        <App />
      </Router>
    </I18nextProvider>,
  );
}
