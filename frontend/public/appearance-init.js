// SPDX-License-Identifier: AGPL-3.0-only
// Applies the stored appearance before the first paint so the page does not flash in the
// wrong theme. It is a separate file (not an inline script) so a strict CSP can apply.
// Keep the key and values in sync with src/appearance/appearance.ts; a unit test checks this.
(function () {
  "use strict";
  var KEY = "aegis.appearance.v1";
  var preference = "system";
  try {
    var stored = window.localStorage.getItem(KEY);
    if (stored === "light" || stored === "dark" || stored === "system") preference = stored;
  } catch {
    // Storage can be unavailable (disabled or restricted). Fall back to the system setting.
  }
  var dark =
    preference === "dark" ||
    (preference === "system" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches);
  var root = document.documentElement;
  root.dataset.appearance = preference;
  root.dataset.theme = dark ? "dark" : "light";
  root.style.colorScheme = dark ? "dark" : "light";
})();
