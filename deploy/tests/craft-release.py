#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE: derive a defective, validly re-signed copy of a signed release (DEC-057 negative tests).

Usage: craft-release.py <source-release> <new-dir> <signing-key> <mutation> [args...]

The copy hard-links every unchanged file of the source and replaces each file it changes, so the
source release is never modified. Every mutation re-signs the manifest with the given (test) key,
so a refusal comes from aegisctl's content checks, not from the signature.

  service-ref <role> <reference>   the bundle's <role> service image line becomes <reference>
  extra-image <reference>          the bundle's compose.yaml gains a service using <reference>
  pull-policy <role>               the <role> service's `pull_policy: never` line is removed
  format <format>                  the manifest's format field becomes <format>
  services                         the manifest gains a "services" map (a multi-image release)
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Callable
from pathlib import Path


def edit_compose(bundle: Path, change: Callable[[str], str]) -> None:
    members = []
    with tarfile.open(bundle) as tar:
        for m in tar.getmembers():
            data = tar.extractfile(m).read() if m.isfile() else None
            if m.name == "compose.yaml":
                data = change(data.decode()).encode()
                m.size = len(data)
            members.append((m, data))
    bundle.unlink()  # a hard link to the source: replace, never modify
    with tarfile.open(bundle, "w") as tar:
        for m, data in members:
            tar.addfile(m, io.BytesIO(data) if data is not None else None)


def service_block(text: str, role: str) -> re.Match[str]:
    block = re.search(rf"(?ms)^  {re.escape(role)}:\n(.*?)(?=^  \S|^\S|\Z)", text)
    if block is None:
        raise SystemExit(f"bundle has no service {role}")
    return block


def main() -> int:
    src, dst, key, mutation, *args = sys.argv[1:]
    out = Path(dst)
    if out.exists():
        raise SystemExit(f"{out} must not exist")
    shutil.copytree(Path(src), out, copy_function=os.link)
    manifest_path = out / "release.json"
    manifest = json.loads(manifest_path.read_text())
    bundle = out / "bundle.tar"
    if mutation == "service-ref":
        role, ref = args[:2]

        def change(text: str) -> str:
            b = service_block(text, role)
            body, n = re.subn(r"(?m)^    image: *\S.*$", f"    image: {ref}", b.group(1))
            if n != 1:
                raise SystemExit(f"bundle service {role} has {n} image lines")
            return text[: b.start(1)] + body + text[b.end(1) :]

        edit_compose(bundle, change)
    elif mutation == "extra-image":
        ref = args[0]

        def change(text: str) -> str:
            b = service_block(text, "proxy-init")
            extra = f"  sidecar:\n    image: {ref}\n    pull_policy: never\n    network_mode: none\n\n"
            return text[: b.start()] + extra + text[b.start() :]

        edit_compose(bundle, change)
    elif mutation == "pull-policy":
        role = args[0]

        def change(text: str) -> str:
            b = service_block(text, role)
            body, n = re.subn(r"(?m)^    pull_policy: never *\n", "", b.group(1))
            if n != 1:
                raise SystemExit(f"bundle service {role} has {n} pull_policy lines")
            return text[: b.start(1)] + body + text[b.end(1) :]

        edit_compose(bundle, change)
    elif mutation == "format":
        manifest["format"] = args[0]
    elif mutation == "services":
        manifest["services"] = {"db": {"archive": "images/db.tar"}}
    else:
        raise SystemExit(f"unknown mutation {mutation}")
    manifest["bundle"]["sha256"] = hashlib.sha256(bundle.read_bytes()).hexdigest()
    manifest_path.unlink()
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    (out / "release.json.sig").unlink()
    subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", key, "-n", "aegis-release", str(manifest_path)], check=True)
    print(f"crafted {out} from {src}: {mutation} {' '.join(args)} (re-signed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
