#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Machine-readable provenance of the image remediation candidates (COORD-20261215-PO-001, F-019).

Usage: provenance.py <out.json> --platform <os/arch>
           --base <name>=<ref@sha256:index>...   pinned base and build images
           --candidate <name>=<local-id>=<artifact>...
           [--extra <key>=<json-file>]...        further sections (e.g. inputs, source archive)

For every pinned base image the per-platform entry of its OCI index is selected by the platform
(os, architecture, variant) of that entry itself, never by position, and joined with:
  index digest (the pin), platform manifest digest, config digest (from the registry), and the
  image this engine actually holds (local id and the config digest of a docker save of it).
The registry config digest and the local config digest must be equal. For each candidate the local
id and the config, layer and manifest digests of a docker save of it are recorded. Any required
identity that cannot be determined is an error: the file is not written and the exit status is 1.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any


class Missing(Exception):
    pass


def sh(*cmd: str) -> str:
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise Missing(f"{' '.join(cmd)}: exit {result.returncode}: {result.stderr.strip()[:300]}")
    return result.stdout


def registry_raw(ref: str) -> dict[str, Any]:
    return json.loads(sh("docker", "buildx", "imagetools", "inspect", "--raw", ref))


def saved_identity(image: str) -> dict[str, Any]:
    """Config digest, layer digests and archive manifest digests of `docker save <image>`."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "image.tar"
        sh("docker", "save", "-o", str(path), image)
        with tarfile.open(path) as tar:
            names = set(tar.getnames())
            manifest = json.load(tar.extractfile("manifest.json"))
            if len(manifest) != 1:
                raise Missing(f"{image}: docker save holds {len(manifest)} images")
            config = "sha256:" + manifest[0]["Config"].rsplit("/", 1)[-1].removesuffix(".json")
            layers = ["sha256:" + p.rsplit("/", 1)[-1].removesuffix(".tar") for p in manifest[0]["Layers"]]
            index = json.load(tar.extractfile("index.json")) if "index.json" in names else {}
    return {
        "config_digest": config,
        "layers": layers,
        "archive_index_manifests": [m["digest"] for m in index.get("manifests", [])],
    }


def local_inspect(image: str) -> dict[str, Any]:
    data = json.loads(sh("docker", "image", "inspect", image))[0]
    platform = f"{data['Os']}/{data['Architecture']}" + (f"/{data['Variant']}" if data.get("Variant") else "")
    return {"local_id": data["Id"], "platform": platform, "repo_digests": sorted(data.get("RepoDigests") or [])}


def base_entry(ref: str, platform: str) -> dict[str, Any]:
    if "@sha256:" not in ref:
        raise Missing(f"{ref}: not pinned by digest")
    repo, index_digest = ref.split("@", 1)
    os_, arch = platform.split("/", 1)
    index = registry_raw(ref)
    entries = [
        m
        for m in index.get("manifests", [])
        if m.get("platform", {}).get("os") == os_ and m.get("platform", {}).get("architecture") == arch
    ]
    if len(entries) != 1:
        raise Missing(f"{ref}: {len(entries)} index entries for {platform}")
    entry = entries[0]
    manifest = registry_raw(f"{repo}@{entry['digest']}")
    registry_config = manifest["config"]["digest"]
    local = local_inspect(ref)
    saved = saved_identity(ref)
    if saved["config_digest"] != registry_config:
        raise Missing(f"{ref}: local config {saved['config_digest']} differs from the registry's {registry_config}")
    if local["platform"].split("/")[:2] != [os_, arch]:
        raise Missing(f"{ref}: local image is for {local['platform']}, not {platform}")
    tag = repo
    tag_now, tag_error = None, None
    try:  # informational: whether the upstream tag has moved since the pin (DEC-056 review trigger)
        tag_now = json.loads(sh("docker", "buildx", "imagetools", "inspect", "--format", "{{json .Manifest}}", tag))[
            "digest"
        ]
    except (Missing, ValueError, KeyError) as exc:
        tag_error = str(exc)[:300]
    return {
        "ref": ref,
        "index_digest": index_digest,
        "platform": platform,
        "platform_entry": {
            "manifest_digest": entry["digest"],
            "platform": entry["platform"],
            "size": entry.get("size"),
        },
        "registry_config_digest": registry_config,
        "registry_layers": [layer["digest"] for layer in manifest.get("layers", [])],
        **local,
        **{f"saved_{k}": v for k, v in saved.items()},
        "upstream_tag": tag,
        "upstream_tag_digest_now": tag_now,
        "upstream_tag_moved": None if tag_now is None else tag_now != index_digest,
        "upstream_tag_check_error": tag_error,
    }


def candidate_entry(image: str, artifact: str, platform: str) -> dict[str, Any]:
    local = local_inspect(image)
    if local["local_id"] != image:
        raise Missing(f"candidate {image}: engine reports id {local['local_id']}")
    if local["platform"].split("/")[:2] != platform.split("/"):
        raise Missing(f"candidate {image}: built for {local['platform']}, not {platform}")
    return {"artifact": artifact, **local, **{f"saved_{k}": v for k, v in saved_identity(image).items()}}


def main(argv: list[str]) -> int:
    out = Path(argv[0])
    args = argv[1:]
    platform, bases, candidates, extras = None, {}, {}, {}
    while args:
        flag, value, *args = args
        if flag == "--platform":
            platform = value
        elif flag == "--base":
            name, ref = value.split("=", 1)
            bases[name] = ref
        elif flag == "--candidate":
            name, image, artifact = value.split("=", 2)
            candidates[name] = (image, artifact)
        elif flag == "--extra":
            key, path = value.split("=", 1)
            extras[key] = json.loads(Path(path).read_text())
        else:
            raise SystemExit(f"unknown argument {flag}")
    if not platform or not bases or not candidates:
        raise SystemExit("--platform, --base and --candidate are required")
    try:
        doc = {
            "format": "aegis-candidate-provenance/1",
            "platform": platform,
            "bases": {name: base_entry(ref, platform) for name, ref in sorted(bases.items())},
            "candidates": {name: candidate_entry(i, a, platform) for name, (i, a) in sorted(candidates.items())},
            **extras,
        }
    except Missing as exc:
        print(f"provenance: required identity unavailable: {exc}", file=sys.stderr)
        return 1
    out.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    for name, b in doc["bases"].items():
        print(
            f"base {name}: {b['ref']} [{platform}] manifest {b['platform_entry']['manifest_digest']} "
            f"config {b['registry_config_digest']} local {b['local_id']}"
            f" tag-now {b['upstream_tag_digest_now'] or 'unknown'}"
        )
    for name, c in doc["candidates"].items():
        print(f"candidate {name}: {c['artifact']} local {c['local_id']} config {c['saved_config_digest']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
