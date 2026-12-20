#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# TEST ONLY (F-041, COORD-20261220-PO-004): reconstruct an image's root filesystem from its saved
# archive alone, in an isolated, empty containerd namespace, and write it as a tar archive.
#
# Usage: clean-store-export.sh IMAGE.tar EXPECTED_IMAGE_ID OUT_FLAT.tar WORKDIR
#
# The archive is imported with `ctr` into a new, uniquely named containerd namespace: its image
# metadata and unpacked snapshots start empty, so the filesystem is built by containerd's unpacker
# from the archive's layer blobs only, never from the build host's Docker layer store or BuildKit
# snapshots. The image is mounted read-only and archived with tar (numeric owners, hard links kept).
# Nothing is pulled and no container is started. The namespace (images, snapshots, leases) is
# removed on exit.
#
# Identity: the imported image's config digest (Docker's image ID with the overlay2 store) or its
# target digest (the image ID with the containerd image store) must equal EXPECTED_IMAGE_ID.
#
# A second dockerd was tried first and rejected: started with `--bridge none` it deleted the host
# engine's docker0 interface, which every later suite section needs.
#
# Disposable CI or DEV hosts only; run as root.
set -euo pipefail

archive=$1 expected=$2 out=$3 work=$4
[ "${AEGIS_TEST_DISPOSABLE:-}" = 1 ] || { echo "refusing: AEGIS_TEST_DISPOSABLE=1 is required" >&2; exit 64; }
if [ -z "${CONTAINERD_ADDRESS:-}" ]; then
  for s in /run/containerd/containerd.sock /var/run/docker/containerd/containerd.sock; do
    [ -S "$s" ] && { export CONTAINERD_ADDRESS=$s; break; }
  done
fi
[ -n "${CONTAINERD_ADDRESS:-}" ] || { echo "no containerd socket" >&2; exit 1; }
ns="aegis-clean-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
mnt="$work/clean-store-mnt"
c() { ctr -n "$ns" "$@" 2> >(grep -v 'DEPRECATION' >&2); }
grep -qx "$ns" <<< "$(ctr namespaces ls -q 2>/dev/null)" && { echo "namespace $ns exists" >&2; exit 1; }
mounted=0
cleanup() {
  [ "$mounted" = 0 ] || c images unmount --rm "$mnt" >/dev/null || true
  rmdir "$mnt" 2>/dev/null || true
  for ref in $(c images ls -q 2>/dev/null); do c images rm --sync "$ref" >/dev/null || true; done
  ctr namespaces remove "$ns" >/dev/null 2>&1 || echo "clean store: namespace $ns not removed" >&2
}
trap cleanup EXIT

echo "clean store: containerd $(ctr version 2>/dev/null | sed -n 's/^ *Version: *//p' | tail -1) at $CONTAINERD_ADDRESS namespace $ns"
[ -z "$(c images ls -q)" ] && [ -z "$(c snapshots ls | tail -n +2)" ] || { echo "namespace not empty" >&2; exit 1; }
platform="linux/$(docker version --format '{{.Server.Arch}}')"
c images import --platform "$platform" "$archive" >/dev/null
ref=$(c images ls -q | head -1)
target=$(c images ls | awk -v r="$ref" '$1 == r {print $3}')
config=$(python3 -I - "$ns" "$target" "${platform#linux/}" <<'EOF'
import json, os, subprocess, sys
ns, digest, arch = sys.argv[1:]
def get(d):
    raw = subprocess.run(["ctr", "-n", ns, "content", "get", d], capture_output=True, check=True).stdout
    return json.loads(raw)
doc = get(digest)
while "manifests" in doc:
    doc = get(next(m["digest"] for m in doc["manifests"]
                   if m.get("platform", {}).get("architecture") == arch and m.get("platform", {}).get("os") == "linux"))
print(doc["config"]["digest"])
EOF
)
echo "clean store: imported $ref target=$target config=$config"
[ "$expected" = "$config" ] || [ "$expected" = "$target" ] \
  || { echo "clean store: image differs from the build host's ($expected)" >&2; exit 1; }
mkdir -p "$mnt"
c images mount --rw=false --platform "$platform" "$ref" "$mnt" >/dev/null
mounted=1
tar --numeric-owner --one-file-system -C "$mnt" -cf "$out" .
echo "clean store: rootfs archive sha256=$(sha256sum "$out" | cut -d' ' -f1) bytes=$(stat -c %s "$out")"
