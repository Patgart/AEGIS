#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Package and sign an AEGIS release for one platform (ADR-033, DEC-055):
#   release.json      signed manifest: release, image id, every content digest of the archived
#                     image, archive digest, bundle digest, the image's migration artifact
#   release.json.sig  SSH signature (ssh-keygen -Y sign, namespace "aegis-release")
#   image.tar         docker save of the application image
#   bundle.tar        the deployment bundle (compose files, database init, Caddy, aegisctl)
# Format aegis-release/1 (default): the bundle pins the db, proxy and proxy-init images by
# registry digest. Format aegis-release/2 (--service for all three roles): those images are
# carried as images/<role>.tar, each signed with its archive digest, image digests, platform and
# source reference, and the bundle takes each one only from aegisctl's verified local image id
# (${AEGIS_DB_IMAGE}, ${AEGIS_PROXY_IMAGE}, ${AEGIS_PROXY_INIT_IMAGE}); no registry is needed.
# Usage: build-release.sh <image> <new-out-dir> <signing-key> [--development]
#                         [--service db=<image> --service proxy=<image> --service proxy-init=<image>]
# Images built with the development psycopg-binary implementation are refused unless
# --development is given; such releases are marked "development" and are test artifacts only.
set -euo pipefail
[ "$#" -ge 3 ] || { echo "usage: $0 <image> <new-out-dir> <signing-key> [--development] [--service <role>=<image>]..." >&2; exit 64; }
IMAGE=$1 OUT=$2 KEY=$3; shift 3
DEV=; declare -A SERVICES=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --development) DEV=--development; shift ;;
    --service) case "${2:-}" in db=?*|proxy=?*|proxy-init=?*) SERVICES[${2%%=*}]=${2#*=}; shift 2 ;;
                 *) echo "--service needs db=, proxy= or proxy-init=<image>" >&2; exit 64 ;; esac ;;
    *) echo "unknown argument: $1" >&2; exit 64 ;;
  esac
done
case "${#SERVICES[@]}" in 0|3) ;; *) echo "--service must be given for all of db, proxy and proxy-init" >&2; exit 64 ;; esac
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
BUNDLE="$HERE/../bundle"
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
SRC_BUNDLE=$BUNDLE; SERVICES_JSON='{}'
if [ "${#SERVICES[@]}" = 3 ]; then
  SRC_BUNDLE=$(mktemp -d); trap 'rm -rf "$SRC_BUNDLE"' EXIT
  cp -a "$BUNDLE/." "$SRC_BUNDLE/"
  mkdir -p "$OUT/images"
  for role in db proxy proxy-init; do
    ref=${SERVICES[$role]}
    sid=$(docker image inspect "$ref" --format '{{.Id}}')
    splat=$(docker image inspect "$sid" --format '{{.Os}}/{{.Architecture}}')
    [ "$splat" = "$PLATFORM" ] || { echo "refusing: $role image $ref is for $splat, the app image for $PLATFORM" >&2; exit 1; }
    docker save -o "$OUT/images/$role.tar" "$sid"
    var=AEGIS_$(echo "$role" | tr 'a-z-' 'A-Z_')_IMAGE
    # The service's image line becomes the role variable aegisctl fills with the verified id.
    python3 - "$SRC_BUNDLE/compose.yaml" "$role" "$var" <<'PY'
import re, sys
path, role, var = sys.argv[1:]
text = open(path).read()
m = re.search(rf"(?ms)^  {re.escape(role)}:\n(.*?)(?=^  \S|^\S|\Z)", text)
block = m.group(1)
new, n = re.subn(r"(?m)^    image: *\S+ *$", f"    image: ${{{var}:?set by aegisctl from the signed release}}", block)
assert n == 1, (role, n)
open(path, "w").write(text[: m.start(1)] + new + text[m.end(1):])
PY
    SERVICES_JSON=$(python3 -c 'import json,sys;d=json.loads(sys.argv[1]);d[sys.argv[2]]={"ref":sys.argv[3],"id":sys.argv[4],"platform":sys.argv[5]};print(json.dumps(d))' \
      "$SERVICES_JSON" "$role" "$ref" "$sid" "$splat")
  done
fi
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$SRC_BUNDLE" -cf "$OUT/bundle.tar" \
  compose.yaml compose.ipv6.yaml aegisctl db-init caddy
ARTIFACT=$(docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  -e "AEGIS_SECRET_KEY=$(head -c 48 /dev/urandom | base64 | tr -d '\n/+=')" "$ID" \
  python /app/manage.py schema_state --artifact)
python3 - "$OUT" "$ID" "$PLATFORM" "$DEVELOPMENT" "$ARTIFACT" "$SERVICES_JSON" <<'PY'
import hashlib, json, re, sys, tarfile
out, image_id, platform, development, artifact, services = sys.argv[1:]
art, services = json.loads(artifact), json.loads(services)
sha = lambda p: hashlib.sha256(open(f"{out}/{p}", "rb").read()).hexdigest()

def archive_ids(path):
    # Every content digest under which an engine can know the archived image (classic store:
    # config digest; containerd store: OCI index/manifest digest). aegisctl accepts only these.
    ids = set()
    with tarfile.open(path) as tar:
        names = set(tar.getnames())
        if "index.json" in names:
            ids |= {m["digest"] for m in json.load(tar.extractfile("index.json")).get("manifests", [])}
        if "manifest.json" in names:
            ids |= {"sha256:" + m["Config"].rsplit("/", 1)[-1].removesuffix(".json") for m in json.load(tar.extractfile("manifest.json"))}
    return sorted(i for i in ids if re.fullmatch(r"sha256:[0-9a-f]{64}", i))

ids = archive_ids(f"{out}/image.tar")
assert image_id in ids, (image_id, ids)
manifest = {"format": "aegis-release/2" if services else "aegis-release/1", "release": art["release"],
            "development": development == "true",
            "image": {"archive": "image.tar", "sha256": sha("image.tar"), "id": image_id, "ids": ids, "platform": platform},
            "bundle": {"archive": "bundle.tar", "sha256": sha("bundle.tar")}, "artifact": art}
if services:
    manifest["services"] = {}
    for role, s in sorted(services.items()):
        archive = f"images/{role}.tar"
        sids = archive_ids(f"{out}/{archive}")
        assert s["id"] in sids, (role, s["id"], sids)
        manifest["services"][role] = {"archive": archive, "sha256": sha(archive), "id": s["id"], "ids": sids,
                                      "platform": s["platform"], "ref": s["ref"]}
open(f"{out}/release.json", "w").write(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
print(f"release {art['release']} ({manifest['format']}) image {image_id} platform {platform}"
      + "".join(f"; {r} {e['id'][:19]}" for r, e in manifest.get("services", {}).items()))
PY
ssh-keygen -q -Y sign -f "$KEY" -n aegis-release "$OUT/release.json"
ls -lR "$OUT"
