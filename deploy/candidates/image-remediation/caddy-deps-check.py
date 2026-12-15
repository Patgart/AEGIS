#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Compare the Go build information of the official and the candidate Caddy binary (F-020).

Usage: caddy-deps-check.py <official go-version-m.txt> <candidate go-version-m.txt>

Passes only if the candidate is the same program built the same way: same main package path and
module, same Caddy module version, same build settings (tags, trimpath, cgo, target), and the
same linked modules at the same versions except the reviewed upgrades below, each of which must
be an upgrade. VCS stamps and the Go patch version are reported, not compared.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Reviewed upgrades (COORD-20261215-PO-001/PO-002, DEC-056): modules with fixable findings at their
# latest stable release, and the golang.org/x modules x/net requires or that are released with it.
ALLOWED = {
    "golang.org/x/net",
    "github.com/klauspost/compress",
    "golang.org/x/crypto",
    "golang.org/x/sync",
    "golang.org/x/sys",
    "golang.org/x/term",
    "golang.org/x/text",
}
COMPARED_SETTINGS = (
    "-buildmode",
    "-compiler",
    "-tags",
    "-trimpath",
    "DefaultGODEBUG",
    "CGO_ENABLED",
    "GOARCH",
    "GOOS",
    "GOAMD64",
    "GOARM64",
)


def parse(path: str) -> tuple[str, dict[str, str], dict[str, str], dict[str, str]]:
    go, head, deps, settings = "", {}, {}, {}
    for n, line in enumerate(Path(path).read_text().splitlines()):
        f = line.strip().split("\t") if n else line.split()
        if n == 0:
            go = f[-1]
        elif f[0] in ("path", "mod"):
            head[f[0]] = " ".join(f[1:3])
        elif f[0] == "dep":
            deps[f[1]] = f[2]
        elif f[0] == "=>":
            deps[f"replaced {f[1]}"] = f[2]
        elif f[0] == "build":
            k, _, v = f[1].partition("=")
            settings[k] = v
    return go, head, deps, settings


def semver(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.lstrip("v").split("-")[0].split(".")[:3])


def main(official: str, candidate: str) -> int:
    go_o, head_o, deps_o, set_o = parse(official)
    go_c, head_c, deps_c, set_c = parse(candidate)
    bad = []
    print(f"go: official {go_o}, candidate {go_c}")
    print(f"vcs: official {set_o.get('vcs.revision', '-')}, candidate {set_c.get('vcs.revision', '-')}")
    if head_o != head_c:
        bad.append(f"main package/module differ: {head_o} vs {head_c}")
    for k in COMPARED_SETTINGS:
        if set_o.get(k) != set_c.get(k):
            bad.append(f"build setting {k}: official {set_o.get(k)!r}, candidate {set_c.get(k)!r}")
    for mod in sorted(set(deps_o) | set(deps_c)):
        vo, vc = deps_o.get(mod), deps_c.get(mod)
        if vo == vc:
            continue
        if mod in ALLOWED and vo and vc and semver(vc) > semver(vo):
            print(f"upgraded (reviewed): {mod} {vo} -> {vc}")
        else:
            bad.append(f"module {mod}: official {vo}, candidate {vc}")
    print(f"linked modules: official {len(deps_o)}, candidate {len(deps_c)}")
    for b in bad:
        print(f"DIFFERENCE: {b}")
    print("PASS: same program and build settings; only reviewed module upgrades" if not bad else "FAIL")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
