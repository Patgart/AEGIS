// SPDX-License-Identifier: AGPL-3.0-only
/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

import { thirdPartyNotices } from "./scripts/third-party-notices.ts";

// The shell is served same-origin by the application (ADR-004, ADR-014). No dev proxy or
// cross-origin API base exists: the isolated shell makes no network requests (DEC-058).
export default defineConfig({
  base: "/",
  plugins: [react(), thirdPartyNotices()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
    manifest: true,
    // No inline scripts or styles in the output, so a strict CSP (script-src 'self') applies.
    assetsInlineLimit: 0,
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
    restoreMocks: true,
  },
});
