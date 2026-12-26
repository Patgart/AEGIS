// SPDX-License-Identifier: AGPL-3.0-only
// TEST ONLY (DEC-082 item 4): builds the non-shipped identity UI harness
// (src/identity/harness/index.html) into <out-dir>, served by the browser test under /harness/.
// The product build (npm run build, vite.config.ts) never includes it. Uses the installed Vite and
// React plugin only; no dependency is added. Usage: node scripts/build-identity-harness.mjs <out-dir>
import { copyFileSync, existsSync } from "node:fs";
import path from "node:path";

import react from "@vitejs/plugin-react";
import { build } from "vite";

const out = process.argv[2];
if (!out) throw new Error("usage: build-identity-harness.mjs <out-dir>");
const outDir = path.resolve(out);
const product = path.resolve("dist");
if (outDir === product || outDir.startsWith(product + path.sep)) throw new Error("the harness never goes into dist/");

await build({
  configFile: false,
  root: path.resolve("src/identity/harness"),
  base: "/harness/",
  plugins: [react()],
  logLevel: "warn",
  build: { outDir, emptyOutDir: true, sourcemap: false, assetsInlineLimit: 0 },
});
if (!existsSync(path.join(outDir, "index.html"))) throw new Error("harness build wrote no index.html");
// The browser test finds controls by their English text from the same resource the UI renders.
copyFileSync(path.resolve("src/i18n/locales/en.json"), path.join(outDir, "en.json"));
console.log(`identity UI harness built in ${outDir} (test only, not shipped)`);
