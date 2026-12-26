// SPDX-License-Identifier: AGPL-3.0-only
// DEC-083 (WP-004 isolated full-build candidate): builds the shell with the identity routes and the
// restricted same-origin transport (src/candidate) into <out-dir>, with the normal build's
// configuration (vite.config.ts: React, the third-party notices and inventory, no inline assets,
// no source maps), then applies the normal build's post-build checks to it. The normal build
// (npm run build -> dist/) is not changed and never contains the candidate. No dependency added.
// Usage: node scripts/build-identity-candidate.mjs <out-dir>
import { execFileSync } from "node:child_process";
import { existsSync, renameSync, rmSync } from "node:fs";
import path from "node:path";

import { build } from "vite";

const out = process.argv[2];
if (!out) throw new Error("usage: build-identity-candidate.mjs <out-dir>");
const outDir = path.resolve(out);
const product = path.resolve("dist");
if (outDir === product || outDir.startsWith(product + path.sep)) throw new Error("the candidate never goes into dist/");

await build({
  configFile: path.resolve("vite.config.ts"),
  mode: "production",
  logLevel: "warn",
  build: {
    outDir,
    emptyOutDir: true,
    rollupOptions: { input: { index: path.resolve("src/candidate/index.html") } },
  },
});
const html = path.join(outDir, "src", "candidate", "index.html");
if (!existsSync(html)) throw new Error("candidate build wrote no index.html");
renameSync(html, path.join(outDir, "index.html"));
rmSync(path.join(outDir, "src"), { recursive: true });
execFileSync(process.execPath, [path.resolve("scripts/check-build.mjs"), outDir], { stdio: "inherit" });
console.log(`identity candidate shell built in ${outDir} (DEC-083 candidate only, not the normal build)`);
