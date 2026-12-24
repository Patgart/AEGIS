#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Package and sign an AEGIS release for one platform (ADR-033, DEC-057), format aegis-release/1:
#   release.json      signed manifest: release, image id, every content digest of the archived
#                     image, archive digest, bundle digest, the image's migration artifact
#   release.json.sig  SSH signature (ssh-keygen -Y sign, namespace "aegis-release")
#   image.tar         docker save of the AEGIS application image (the only image in a release)
#   bundle.tar        the deployment bundle (compose files, database init, Caddy, aegisctl)
# Third-party runtime images are not packaged: the bundle pins each one as an official Docker Hub
# reference by digest, and aegisctl pulls exactly that reference on the host.
# Usage: build-release.sh <image> <new-out-dir> <signing-key> [--development] [--bundle <dir>] [--no-edge]
# Images built with the development psycopg-binary implementation are refused unless
# --development is given; such releases are marked "development" and are test artifacts only.
# --bundle (test fixtures only) packages another bundle directory than deploy/bundle.
# The bundle always carries backend/identity/edge.py as aegis_edge.py (ADR-034 D7, PO-006): the
# one edge plan, peer check, relay validation and Caddy guard for aegisctl and the app.
# --no-edge (test fixtures only) leaves it out: a bundle from before the proxy integration.
set -euo pipefail
[ "$#" -ge 3 ] || { echo "usage: $0 <image> <new-out-dir> <signing-key> [--development] [--bundle <dir>] [--no-edge]" >&2; exit 64; }
IMAGE=$1 OUT=$2 KEY=$3; shift 3
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
DEV=; BUNDLE="$HERE/../bundle"; EDGE=("-C" "$HERE/../../backend/identity" "--transform" 's,^edge\.py$,aegis_edge.py,' "edge.py")
while [ "$#" -gt 0 ]; do
  case "$1" in
    --development) DEV=--development; shift ;;
    --bundle) BUNDLE=${2:?--bundle needs a directory}; shift 2 ;;
    --no-edge) EDGE=(); shift ;;
    *) echo "unknown argument: $1" >&2; exit 64 ;;
  esac
done
[ ! -e "$OUT" ] || { echo "output dir must not exist: $OUT" >&2; exit 64; }
ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
IMPL=$(docker image inspect "$IMAGE" --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^AEGIS_PSYCOPG_IMPL=//p')
DEVELOPMENT=false
if [ "$IMPL" != system ]; then
  [ "$DEV" = --development ] || { echo "refusing: image uses psycopg implementation '$IMPL', not system libpq" >&2; exit 1; }
  DEVELOPMENT=true
fi
PLATFORM=$(docker image inspect "$IMAGE" --format '{{.Os}}/{{.Architecture}}')
mkdir -p "$OUT"
docker save -o "$OUT/image.tar" "$ID"
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$BUNDLE" -cf "$OUT/bundle.tar" \
  compose.yaml compose.ipv6.yaml aegisctl db-init caddy "${EDGE[@]}"
ARTIFACT=$(docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  -e "AEGIS_SECRET_KEY=$(head -c 48 /dev/urandom | base64 | tr -d '\n/+=')" "$ID" \
  python /app/manage.py schema_state --artifact)
python3 - "$OUT" "$ID" "$PLATFORM" "$DEVELOPMENT" "$ARTIFACT" <<'PY'
import hashlib, json, re, sys, tarfile
out, image_id, platform, development, artifact = sys.argv[1:]
art = json.loads(artifact)
sha = lambda p: hashlib.sha256(open(f"{out}/{p}", "rb").read()).hexdigest()
# Every content digest under which an engine can know the archived image (classic store: config
# digest; containerd store: OCI index/manifest digest). aegisctl accepts only these.
ids = set()
with tarfile.open(f"{out}/image.tar") as tar:
    names = set(tar.getnames())
    if "index.json" in names:
        ids |= {m["digest"] for m in json.load(tar.extractfile("index.json")).get("manifests", [])}
    if "manifest.json" in names:
        ids |= {"sha256:" + m["Config"].rsplit("/", 1)[-1].removesuffix(".json") for m in json.load(tar.extractfile("manifest.json"))}
ids = sorted(i for i in ids if re.fullmatch(r"sha256:[0-9a-f]{64}", i))
assert image_id in ids, (image_id, ids)
manifest = {"format": "aegis-release/1", "release": art["release"], "development": development == "true",
            "image": {"archive": "image.tar", "sha256": sha("image.tar"), "id": image_id, "ids": ids, "platform": platform},
            "bundle": {"archive": "bundle.tar", "sha256": sha("bundle.tar")}, "artifact": art}
open(f"{out}/release.json", "w").write(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
print(f"release {art['release']} ({manifest['format']}) image {image_id} platform {platform}")
PY
ssh-keygen -q -Y sign -f "$KEY" -n aegis-release "$OUT/release.json"
ls -lR "$OUT"
