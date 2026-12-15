#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Licence and corresponding-source inventory of the images a multi-image release carries
(COORD-20261215-PO-001): every GPL/LGPL-licensed package and every bundled language runtime,
with where its exact source is available and how long that source is retained.

Usage: source-inventory.py <out.json> <role>=<kind>:<image>...
  kind: debian (dpkg database), alpine (apk database), busybox (official busybox image, no
        package database), go:<image>:<binary> (statically linked Go runtime), python:<image>:<binary>

Debian packages: copyright files are searched for GPL/LGPL licence names (over-inclusive on
purpose: a package is listed when any file or its Debian packaging names such a licence); source package and
version come from dpkg; the source URL is the snapshot.debian.org package page, which keeps every
uploaded source version. Alpine packages: the licence field and origin come from apk, the aports
commit ("c:") from /lib/apk/db/installed; the source is that aports commit plus the upstream
tarball it names. Retention of Debian and Alpine archives is the upstream archive's own
(snapshot.debian.org: indefinitely; Alpine: aports git history, distfiles mirror); AEGIS keeps
its own copy of the Caddy corresponding source with every candidate build (CI artifact).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

COPYLEFT = re.compile(r"\b(L?GPL|GNU (Lesser |Library )?General Public License|AGPL)", re.I)


def run(image: str, script: str) -> str:
    cmd = ["docker", "run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "sh", image, "-c", script]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


def debian(image: str) -> dict[str, Any]:
    script = (
        "dpkg-query -W -f '${Package}\\t${Version}\\t${source:Package}\\t${source:Version}\\t${Architecture}\\n'; "
        "echo ---; for d in /usr/share/doc/*/copyright; do p=${d#/usr/share/doc/}; p=${p%/copyright}; "
        "printf '%s\\t%s\\n' \"$p\" \"$(grep -oiE '(L?GPL|GNU (Lesser |Library )?General Public License|AGPL)"
        "[^,;)]{0,12}' \"$d\" | sort -u | tr '\\n' '|')\"; done"
    )
    pkgs_raw, _, lic_raw = run(image, script).partition("---\n")
    licences = dict(line.split("\t", 1) for line in lic_raw.splitlines() if "\t" in line)
    copyleft, total = [], 0
    for line in pkgs_raw.splitlines():
        pkg, ver, src, srcver, arch = line.split("\t")
        total += 1
        names = licences.get(pkg, "").strip("|")
        if names:
            copyleft.append(
                {
                    "package": pkg,
                    "version": ver,
                    "architecture": arch,
                    "licences_named": sorted(set(names.split("|"))),
                    "source_package": src,
                    "source_version": srcver,
                    "source": f"https://snapshot.debian.org/package/{src}/{srcver}/",
                }
            )
    return {"package_manager": "dpkg", "packages": total, "copyleft": copyleft}


def alpine(image: str) -> dict[str, Any]:
    db = run(image, "cat /lib/apk/db/installed")
    copyleft, total = [], 0
    for block in db.strip().split("\n\n"):
        f = dict((line[0], line[2:]) for line in block.splitlines() if len(line) > 2 and line[1] == ":")
        total += 1
        if COPYLEFT.search(f.get("L", "")):
            copyleft.append(
                {
                    "package": f.get("P"),
                    "version": f.get("V"),
                    "architecture": f.get("A"),
                    "licence": f.get("L"),
                    "origin": f.get("o"),
                    "aports_commit": f.get("c"),
                    "source": f"https://gitlab.alpinelinux.org/alpine/aports/-/tree/{f.get('c')}"
                    if f.get("c")
                    else None,
                }
            )
    return {"package_manager": "apk", "packages": total, "copyleft": copyleft}


def busybox(image: str) -> dict[str, Any]:
    version = run(image, "busybox 2>&1 | head -1").strip()
    return {
        "package_manager": None,
        "copyleft": [
            {
                "package": "busybox",
                "version": version,
                "licence": "GPL-2.0-only",
                "source": "https://busybox.net/downloads/ (release tarball of this version) and "
                "https://github.com/docker-library/busybox (build recipe of the official image)",
            }
        ],
    }


def go_runtime(image: str, path: str) -> dict[str, Any]:
    first = run(image, f"{path} version 2>/dev/null; true").strip()
    return {
        "runtime": "Go standard library and runtime (statically linked)",
        "binary": path,
        "version": first or "unknown",
        "licence": "BSD-3-Clause",
        "source": "the Go toolchain image pinned in the candidate Dockerfile (GOROOT/src)",
    }


def python_runtime(image: str, path: str) -> dict[str, Any]:
    version = run(image, f"{path} -c 'import sys;print(sys.version.split()[0])'").strip()
    return {
        "runtime": "CPython (built from source by the official python image, not a dpkg package)",
        "binary": path,
        "version": version,
        "licence": "PSF-2.0",
        "source": f"https://www.python.org/ftp/python/{version}/ (release tarball)",
    }


def main(argv: list[str]) -> int:
    out, specs = Path(argv[0]), argv[1:]
    inventory: dict[str, Any] = {"format": "aegis-source-inventory/1", "images": {}}
    for spec in specs:
        role, _, rest = spec.partition("=")
        kind, _, image = rest.partition(":")
        entry: dict[str, Any] = {"image": image, "kind": kind}
        if kind in ("go", "python"):
            image, _, path = image.rpartition(":")
            entry = {"image": image, "kind": kind, **(go_runtime if kind == "go" else python_runtime)(image, path)}
            inventory["images"].setdefault(role, {}).setdefault("runtimes", []).append(entry)
            continue
        entry |= {"debian": debian, "alpine": alpine, "busybox": busybox}[kind](image)
        inventory["images"].setdefault(role, {}).update(entry)
    out.write_text(json.dumps(inventory, indent=1, sort_keys=True) + "\n")
    for role, e in inventory["images"].items():
        print(f"{role}: {e.get('kind')} {e.get('packages', '-')} packages, {len(e.get('copyleft', []))} GPL/LGPL")
        for c in e.get("copyleft", []):
            print(f"  {c['package']} {c['version']} -> {c['source']}")
        for r in e.get("runtimes", []):
            print(f"  runtime: {r['runtime']} {r['version']} ({r['licence']})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
