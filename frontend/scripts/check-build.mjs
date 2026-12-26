// SPDX-License-Identifier: AGPL-3.0-only
// Post-build checks on dist/ (or the directory given, e.g. the DEC-083 candidate build): no inline
// script or style (strict CSP), no source maps, no absolute origins, and every bundled third-party
// licence on the allow list.
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

const dist = path.resolve(process.argv[2] ?? "dist");
const ALLOWED_LICENCES = new Set(["MIT", "ISC", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "0BSD"]);
const failures = [];

const html = readFileSync(path.join(dist, "index.html"), "utf8");
for (const match of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)) {
  if (!/\bsrc=/.test(match[1] ?? "") || (match[2] ?? "").trim() !== "") {
    failures.push("index.html contains an inline script");
  }
}
if (/<style\b|\sstyle=/.test(html)) failures.push("index.html contains inline style");

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    return statSync(full).isDirectory() ? files(full) : [full];
  });
}

for (const file of files(dist)) {
  const rel = path.relative(dist, file);
  if (rel.endsWith(".map")) failures.push(`source map shipped: ${rel}`);
  if (/\.(js|css|html)$/.test(rel)) {
    const text = readFileSync(file, "utf8");
    if (/sourceMappingURL=/.test(text)) failures.push(`source map reference: ${rel}`);
    // The shell is same-origin: it must not reference an API or asset on another origin.
    // XML namespace names (www.w3.org) are identifiers, and React's production error
    // messages cite react.dev/errors as text. Neither is a request.
    for (const m of text.matchAll(/["'`](https?:\/\/[^"'`\s]+)/g)) {
      if (/^http:\/\/www\.w3\.org\/(\d{4}|XML\/\d{4})\//.test(m[1] ?? "")) continue;
      if (m[1] === "https://react.dev/errors/") continue;
      failures.push(`absolute URL in ${rel}: ${m[1] ?? ""}`);
    }
  }
}

const inventory = JSON.parse(readFileSync(path.join(dist, "third-party-inventory.json"), "utf8"));
for (const entry of inventory) {
  if (!ALLOWED_LICENCES.has(entry.license)) {
    failures.push(`licence not on allow list: ${entry.name} ${entry.version} (${entry.license})`);
  }
}

if (failures.length > 0) {
  for (const failure of failures) console.error(`FAIL ${failure}`);
  process.exit(1);
}
console.log(
  `build checks passed: ${inventory.length} bundled packages (${inventory
    .map((p) => `${p.name}@${p.version} ${p.license}`)
    .join(", ")})`,
);
