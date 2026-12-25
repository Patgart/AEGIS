// SPDX-License-Identifier: AGPL-3.0-only
// Build-time inventory of third-party modules that end up in the JavaScript bundle, with
// their declared licence and licence text (WP-001 open item "frontend bundle inventory and
// third-party notices"). It reads only files already installed under node_modules.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import type { Plugin } from "vite";

interface PackageInfo {
  name: string;
  version: string;
  license: string;
  licenseText: string | null;
}

const LICENCE_FILE = /^(licen[cs]e|copying|notice)(\.(md|txt))?$/i;

function packageRoot(moduleId: string): string | null {
  const normalised = moduleId.split(path.sep).join("/");
  const marker = "/node_modules/";
  const index = normalised.lastIndexOf(marker);
  if (index < 0) return null;
  const rest = normalised.slice(index + marker.length).split("/");
  const depth = rest[0]?.startsWith("@") ? 2 : 1;
  return normalised.slice(0, index + marker.length) + rest.slice(0, depth).join("/");
}

function readPackage(root: string): PackageInfo {
  const manifest = JSON.parse(readFileSync(path.join(root, "package.json"), "utf8")) as {
    name: string;
    version: string;
    license?: string;
  };
  const texts = readdirSync(root)
    .filter((file) => LICENCE_FILE.test(file))
    .sort()
    .map((file) => readFileSync(path.join(root, file), "utf8").trim());
  return {
    name: manifest.name,
    version: manifest.version,
    license: manifest.license ?? "UNDECLARED",
    licenseText: texts.length > 0 ? texts.join("\n\n") : null,
  };
}

export function thirdPartyNotices(): Plugin {
  return {
    name: "aegis-third-party-notices",
    apply: "build",
    generateBundle(_options, bundle) {
      const roots = new Set<string>();
      for (const output of Object.values(bundle)) {
        if (output.type !== "chunk") continue;
        for (const id of output.moduleIds) {
          const root = packageRoot(id.replace(/^\0/, "").split("?")[0] ?? id);
          if (root && existsSync(path.join(root, "package.json"))) roots.add(root);
        }
      }
      const packages = [...roots].map(readPackage).sort((a, b) => a.name.localeCompare(b.name));
      const missing = packages.filter((p) => p.licenseText === null || p.license === "UNDECLARED");
      if (missing.length > 0) {
        this.error(`Bundled packages without licence text: ${missing.map((p) => p.name).join(", ")}`);
      }
      const inventory = packages.map(({ name, version, license }) => ({ name, version, license }));
      this.emitFile({
        type: "asset",
        fileName: "third-party-inventory.json",
        source: JSON.stringify(inventory, null, 2) + "\n",
      });
      const notices = packages
        .map((p) => `${p.name} ${p.version} (${p.license})\n\n${p.licenseText ?? ""}`)
        .join("\n\n" + "-".repeat(72) + "\n\n");
      this.emitFile({
        type: "asset",
        fileName: "THIRD-PARTY-NOTICES.txt",
        source:
          "Third-party software bundled in the AEGIS web interface.\n" +
          "AEGIS itself is licensed under AGPL-3.0-only.\n\n" +
          notices +
          "\n",
      });
    },
  };
}
