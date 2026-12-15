#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE: derive a defective copy of a signed aegis-release/2 release (DEC-055 negative tests).

Usage: craft-release.py <source-release> <new-dir> <signing-key> <mutation> [args...]

The copy hard-links every unchanged file of the source and replaces each file it changes, so the
source release is never modified. Mutations marked (re-signed) produce a manifest that is validly
signed by the test key, so the refusal comes from the multi-image checks, not the signature.

  missing-archive <role>              images/<role>.tar removed
  corrupt-archive <role>              one byte appended to images/<role>.tar
  swap-archives <role> <role>         the two archive files exchanged (manifest unchanged)
  archive-role <role> <other>         (re-signed) <role>'s entry names images/<other>.tar
  drop-role <role>                    (re-signed) <role>'s entry removed
  extra-role <name>                   (re-signed) an additional role <name> (copy of db's entry)
  signed-platform <role> <os/arch>    (re-signed) <role>'s signed platform changed
  foreign-platform <role> <os/arch>   (re-signed) images/<role>.tar rewritten so that its image
                                      configuration names another platform (new config digest,
                                      same layers), with its own digest and image ids; the signed
                                      platform stays the host's
  bundle-var <role> <VAR>             (re-signed) the bundle's <role> service takes ${VAR}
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
from pathlib import Path


def own(path: Path) -> None:
    """Replace a hard link by a private copy before it is changed."""
    tmp = path.with_name(path.name + ".own")
    shutil.copyfile(path, tmp)
    os.replace(tmp, path)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archive_ids(path: Path) -> list[str]:
    ids: set[str] = set()
    with tarfile.open(path) as tar:
        names = set(tar.getnames())
        if "index.json" in names:
            ids |= {m["digest"] for m in json.load(tar.extractfile("index.json")).get("manifests", [])}
        if "manifest.json" in names:
            ids |= {"sha256:" + m["Config"].rsplit("/", 1)[-1] for m in json.load(tar.extractfile("manifest.json"))}
    return sorted(i for i in ids if re.fullmatch(r"sha256:[0-9a-f]{64}", i))


def main() -> int:
    src, dst, key, mutation, *args = sys.argv[1:]
    src_dir, out = Path(src), Path(dst)
    if out.exists():
        raise SystemExit(f"{out} must not exist")
    shutil.copytree(src_dir, out, copy_function=os.link)
    manifest_path = out / "release.json"
    manifest = json.loads(manifest_path.read_text())
    services = manifest["services"]
    resign = True
    if mutation == "missing-archive":
        (out / f"images/{args[0]}.tar").unlink()
        resign = False
    elif mutation == "corrupt-archive":
        target = out / f"images/{args[0]}.tar"
        own(target)
        with target.open("ab") as f:
            f.write(b"x")
        resign = False
    elif mutation == "swap-archives":
        a, b = (out / f"images/{r}.tar" for r in args[:2])
        tmp = a.with_name("swap.tmp")
        os.replace(a, tmp)
        os.replace(b, a)
        os.replace(tmp, b)
        resign = False
    elif mutation == "archive-role":
        services[args[0]]["archive"] = f"images/{args[1]}.tar"
    elif mutation == "drop-role":
        del services[args[0]]
    elif mutation == "extra-role":
        services[args[0]] = dict(services["db"])
    elif mutation == "signed-platform":
        services[args[0]]["platform"] = args[1]
    elif mutation == "foreign-platform":
        target = out / f"images/{args[0]}.tar"
        os_, arch = args[1].split("/", 1)
        with tarfile.open(src_dir / f"images/{args[0]}.tar") as tar:
            members = {m.name: (m, tar.extractfile(m).read() if m.isfile() else None) for m in tar.getmembers()}
        manifest_json = json.loads(members["manifest.json"][1])
        config_name = manifest_json[0]["Config"]
        config = json.loads(members[config_name][1])
        config.update(os=os_, architecture=arch)
        config.pop("variant", None)
        new_config = json.dumps(config).encode()
        digest = hashlib.sha256(new_config).hexdigest()
        new_name = f"blobs/sha256/{digest}"
        manifest_json[0]["Config"] = new_name
        manifest_json[0]["RepoTags"] = None
        target.unlink()
        with tarfile.open(target, "w") as tar:
            for name, (m, data) in members.items():
                if name in ("index.json", config_name, "manifest.json"):
                    continue  # the OCI index would still name the original image
                tar.addfile(m, io.BytesIO(data) if data is not None else None)
            for name, data in ((new_name, new_config), ("manifest.json", json.dumps(manifest_json).encode())):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        ids = archive_ids(target)
        services[args[0]].update(sha256=sha(target), ids=ids, id=ids[0])
    elif mutation == "bundle-var":
        role, var = args[:2]
        bundle = out / "bundle.tar"
        members = []
        with tarfile.open(bundle) as tar:
            for m in tar.getmembers():
                data = tar.extractfile(m).read() if m.isfile() else None
                if m.name == "compose.yaml":
                    text = data.decode()
                    block = re.search(rf"(?ms)^  {re.escape(role)}:\n(.*?)(?=^  \S|^\S|\Z)", text)
                    line = r"(?m)^    image: *(?:\$\{[^}\n]*\}|\S+) *$"
                    body, n = re.subn(line, f"    image: ${{{var}:?crafted}}", block.group(1))
                    if n != 1:
                        raise SystemExit(f"bundle service {role} has {n} image lines")
                    data = (text[: block.start(1)] + body + text[block.end(1) :]).encode()
                    m.size = len(data)
                members.append((m, data))
        bundle.unlink()
        with tarfile.open(bundle, "w") as tar:
            for m, data in members:
                tar.addfile(m, io.BytesIO(data) if data is not None else None)
        manifest["bundle"]["sha256"] = sha(bundle)
    else:
        raise SystemExit(f"unknown mutation {mutation}")
    if resign:
        manifest_path.unlink()
        manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
        (out / "release.json.sig").unlink()
        sign = ["ssh-keygen", "-q", "-Y", "sign", "-f", key, "-n", "aegis-release", str(manifest_path)]
        subprocess.run(sign, check=True)
    print(f"crafted {out} from {src_dir}: {mutation} {' '.join(args)}" + (" (re-signed)" if resign else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
