// SPDX-License-Identifier: AGPL-3.0-only
// TEST ONLY (DEC-082 item 4): the non-shipped identity UI harness. It mounts the isolated setup and
// sign-in views against the real identity operations of a disposable test installation, so a real
// browser can prove them end to end (deploy/tests/browser-identity-ui.mjs, section 88 U). It is not
// routed by the product, not part of the product build, and has no transport of its own: the
// browser test injects one (globalThis.__aegisTransport, the browser's same-origin fetch) before
// the page loads. Without it the harness renders nothing but a notice. The text of this frame is
// test scaffolding, not product UI, and stays untranslated.
import "../../styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { I18nextProvider } from "react-i18next";

import { createI18n, syncDocumentLanguage } from "../../i18n";
import { IdentityApi, type Transport } from "../api";
import { Harness } from "./Harness";

declare global {
  var __aegisTransport: Transport | undefined;
}

const container = document.getElementById("root");
if (!container) throw new Error("Missing #root element");
const i18n = createI18n();
syncDocumentLanguage(i18n);
const transport = globalThis.__aegisTransport;
createRoot(container).render(
  <StrictMode>
    {transport ? (
      <I18nextProvider i18n={i18n}>
        <Harness api={new IdentityApi(transport)} />
      </I18nextProvider>
    ) : (
      <p>No transport was injected: this harness runs only under the browser test.</p>
    )}
  </StrictMode>,
);
