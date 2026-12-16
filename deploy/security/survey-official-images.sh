#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Survey of official runtime image candidates (DEC-056, DEC-057, COORD-20261216-PO-001).
# For each "<role> <repository:tag>" line of the candidate list: resolve the tag to its current
# Docker Hub index digest, pull it, record the platform image, build a CycloneDX SBOM (Syft),
# scan it (Grype) and apply the SEC-009 gate (check-scan.py) with the repository's dispositions.
# Writes per-image SBOM, raw scan and gate output, plus summary.json and summary.md, to <out-dir>.
# Read-only towards registries (pull only). Run on a disposable Docker host.
# Usage: survey-official-images.sh <candidate-list> <new-out-dir>
set -euo pipefail
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=deploy/security/scanners.env
. "$HERE/scanners.env"
[ "$#" -eq 2 ] || { echo "usage: $0 <candidate-list> <new-out-dir>" >&2; exit 64; }
LIST=$(realpath "$1"); [ ! -e "$2" ] || { echo "$2 must not exist" >&2; exit 64; }
mkdir -p "$2"; OUT=$(cd "$2" && pwd -P); DBDIR=$(mktemp -d)   # Grype database cache, outside the evidence
PLATFORM=$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')
DISP="$HERE/vulnerability-dispositions.json"
docker pull -q "$SYFT_IMAGE" >/dev/null; docker pull -q "$GRYPE_IMAGE" >/dev/null
: > "$OUT/rows.jsonl"
survey_one(){ local role=$1 tag=$2 label full digest ref gate
  label="${tag//[:\/]/_}"
  full="docker.io/library/$tag"
  docker pull -q "$full" || return 1
  digest=$(docker image inspect "$full" --format '{{json .RepoDigests}}' | python3 -c 'import json,sys;print([d for d in json.load(sys.stdin) if d.startswith("docker.io/library/") or "/" not in d.split("@")[0]][0].split("@")[1])')
  ref="docker.io/library/$tag@$digest"
  docker image inspect "$full" --format "id={{.Id}} platform={{.Os}}/{{.Architecture}} created={{.Created}} env={{json .Config.Env}}" | tee "$OUT/$label.image.txt"
  docker run --rm --network none --entrypoint "" "$full" sh -c 'postgres --version 2>/dev/null || caddy version 2>/dev/null || busybox 2>/dev/null | head -n 1' > "$OUT/$label.version.txt" 2>&1 || true
  docker save -o "$OUT/$label.tar" "$full" || return 1
  docker run --rm --network none -v "$OUT:/work" "$SYFT_IMAGE" "docker-archive:/work/$label.tar" \
    -o "cyclonedx-json=/work/$label.cdx.json" -o "syft-table=/work/$label.syft.txt" >/dev/null || return 1
  rm -f "$OUT/$label.tar"
  docker run --rm -e GRYPE_DB_CACHE_DIR=/db -v "$DBDIR:/db" -v "$OUT:/work" "$GRYPE_IMAGE" "sbom:/work/$label.cdx.json" -o json --file "/work/$label.grype.json" || return 1
  gate=0
  python3 "$HERE/check-scan.py" "$OUT/$label.grype.json" "$DISP" "$ref" "$PLATFORM" system > "$OUT/$label.gate.txt" 2>&1 || gate=$?
  tail -n 1 "$OUT/$label.gate.txt"
  python3 - "$OUT/$label.grype.json" "$OUT/$label.cdx.json" "$OUT/$label.image.txt" "$role" "$tag" "$ref" "$PLATFORM" "$gate" >> "$OUT/rows.jsonl" <<'PY'
import collections, json, sys
scan, sbom, info, role, tag, ref, platform, gate = sys.argv[1:]
m = json.load(open(scan))["matches"]
sev = collections.Counter(x["vulnerability"]["severity"] for x in m)
gated = [x for x in m if x["vulnerability"]["severity"] in ("Critical", "High")]
fixable = [x for x in gated if x["vulnerability"].get("fix", {}).get("state") == "fixed"]
version = (open(info.replace(".image.txt", ".version.txt")).read().strip().splitlines() or ["?"])[0]
print(json.dumps({"role": role, "tag": tag, "ref": ref, "platform": platform, "image": open(info).read().split()[0][3:],
                  "component_version": version, "matches": len(m), "by_severity": dict(sev), "critical_high": len(gated),
                  "fixable_critical_high": len(fixable),
                  "fixable": sorted({f'{x["vulnerability"]["id"]} {x["artifact"]["name"]} {x["artifact"]["version"]} -> {",".join(x["vulnerability"]["fix"].get("versions", []))}' for x in fixable}),
                  "gate_exit": int(gate)}))
PY
}
while read -r role tag; do
  case "$role" in ''|'#'*) continue ;; esac
  echo "::group::$role $tag ($PLATFORM)"
  if ! survey_one "$role" "$tag"; then
    printf '{"role":"%s","tag":"%s","platform":"%s","error":"survey failed"}\n' "$role" "$tag" "$PLATFORM" >> "$OUT/rows.jsonl"
  fi
  echo "::endgroup::"
done < "$LIST"
python3 - "$OUT/rows.jsonl" "$OUT/summary.json" "$OUT/summary.md" <<'PY'
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1])]
json.dump(rows, open(sys.argv[2], "w"), indent=1)
with open(sys.argv[3], "w") as f:
    f.write("| role | reference | platform | version | matches | Critical/High | fixable Critical/High | gate |\n|---|---|---|---|---|---|---|---|\n")
    for r in rows:
        if "error" in r:
            f.write(f"| {r['role']} | {r['tag']} | {r['platform']} | - | - | - | - | {r['error']} |\n"); continue
        f.write(f"| {r['role']} | `{r['ref']}` | {r['platform']} | {r['component_version']} | {r['matches']} | {r['critical_high']} | {r['fixable_critical_high']} | {'pass' if r['gate_exit'] == 0 else 'fail'} |\n")
print(open(sys.argv[3]).read())
PY
