#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# TEST ONLY (COORD-20261220-PO-004): engine probe for the arm64 section 55 refusal.
#
# aegisctl quiesce() stops a leftover proxy with `docker stop -t 30 <id>` and then lists the
# project's running proxy containers again; in one arm64 run the proxy was still listed. This probe
# repeats exactly that pair of calls against a container shaped like the Compose proxy (official
# Caddy pin, restart unless-stopped, published loopback port, read-only, no capabilities, UID 10002,
# Compose labels) and records, per iteration, the stop exit status and duration and whether the
# container was still listed or not exited right after `docker stop` returned.
#
# Usage: AEGIS_TEST_DISPOSABLE=1 stop-probe.sh ITERATIONS OUTDIR
# Disposable hosts only. It creates and removes its own uniquely labelled containers only.
set -uo pipefail

n=$1 out=$2
[ "${AEGIS_TEST_DISPOSABLE:-}" = 1 ] || { echo "refusing: AEGIS_TEST_DISPOSABLE=1 is required" >&2; exit 64; }
here=$(cd "$(dirname "$0")" && pwd -P)
img=$(sed -n 's/^ *image: \(docker.io\/library\/caddy:.*\)$/\1/p' "$here/../bundle/compose.yaml")
[ -n "$img" ] || { echo "no Caddy pin found" >&2; exit 1; }
mkdir -p "$out"
proj="aegisstopprobe$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
docker image inspect "$img" >/dev/null 2>&1 || docker pull -q "$img" || exit 1
echo "probe: image $img project $proj iterations $n engine $(docker version --format '{{.Server.Version}}') $(uname -m)"
listed() { docker ps -q --filter "label=com.docker.compose.project=$proj" --filter "label=com.docker.compose.service=proxy"; }
csv="$out/stop-probe.csv"
echo "iteration,stop_rc,stop_ms,listed_after,status_after,stop_stderr" > "$csv"
bad=0
for i in $(seq 1 "$n"); do
  cid=$(docker run -d --restart unless-stopped --read-only --cap-drop ALL --security-opt no-new-privileges:true \
    --user 10002:10002 --sysctl net.ipv4.ip_unprivileged_port_start=443 -p 127.0.0.1::443 \
    --tmpfs /data --tmpfs /config \
    --label "com.docker.compose.project=$proj" --label com.docker.compose.service=proxy \
    --label com.docker.compose.oneoff=False "$img" caddy file-server --listen :443 --root /usr/share/caddy) || exit 1
  for _ in $(seq 1 40); do [ "$(docker inspect -f '{{.State.Running}}' "$cid")" = true ] && break; sleep 0.25; done
  sleep 1
  t0=$(date +%s%N)
  err=$(docker stop -t 30 "$cid" 2>&1 >/dev/null); rc=$?
  t1=$(date +%s%N)
  after=$(listed | wc -l)
  status=$(docker inspect -f '{{.State.Status}}' "$cid" 2>/dev/null || echo gone)
  [ "$rc" = 0 ] && [ "$after" = 0 ] && [ "$status" = exited ] || bad=$((bad + 1))
  printf '%s,%s,%s,%s,%s,"%s"\n' "$i" "$rc" "$(((t1 - t0) / 1000000))" "$after" "$status" "${err//\"/\'}" >> "$csv"
  docker rm -f "$cid" >/dev/null
done
left=$(docker ps -aq --filter "label=com.docker.compose.project=$proj" | wc -l)
python3 -I - "$csv" <<'EOF'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1])))
ms = sorted(int(r["stop_ms"]) for r in rows)
odd = [r for r in rows if r["stop_rc"] != "0" or r["listed_after"] != "0" or r["status_after"] != "exited"]
print(f"probe: iterations={len(rows)} stop_ms min={ms[0]} median={ms[len(ms) // 2]} max={ms[-1]} "
      f"still_listed_or_not_exited_or_error={len(odd)}")
for r in odd:
    print("probe: odd", dict(r))
EOF
echo "probe: containers left=$left"
echo "probe: $([ "$bad" = 0 ] && echo NOT REPRODUCED || echo REPRODUCED) ($bad of $n iterations)"
