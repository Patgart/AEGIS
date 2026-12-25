// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach } from "vitest";

import { installMatchMedia } from "./matchMedia";

beforeEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
  const root = document.documentElement;
  delete root.dataset.theme;
  delete root.dataset.appearance;
  root.removeAttribute("style");
  installMatchMedia(false);
});

afterEach(() => {
  cleanup();
});
