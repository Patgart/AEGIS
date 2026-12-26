# SPDX-License-Identifier: AGPL-3.0-only
# shellcheck shell=bash
# Section 88 of run-deployment-tests.sh (sourced; uses its helpers: step, note, expect_in_log, DC,
# edge_env, net_rm, SCR, REL, HERE, REPO, APP_TAG, PRODUCT, NGINX_IMAGE, PROJECT, WORK).
# WP-004 isolated identity integration (COORD-20261225-PO-004, DEC-073). TEST FIXTURE ONLY: two
# disposable installations by the real installer, each first on the normal product release and then
# updated to the test-only release "fidentity" (deploy/tests/fixtures/identity: the product image plus
# the existing identity and apidev packages and their test-only URL configuration). Real Caddy, real
# PostgreSQL with the product's principals, aegisctl's edge plan and peers, a throwaway key ring, a
# throwaway setup token, synthetic accounts. Clients: deploy/tests/identity-client.py (HTTPS with
# verification) in hardened containers; observations go to a private state directory and are checked
# against the revision 6 draft by identity-parity.py. Revision 5 stays authoritative; nothing here
# registers a route in the product.
#   I  integrated mode: home-identi, port 8460, edge 10.174.120.0/24, clients on the ingress network
#   R  relay mode: home-identr, Caddy 8461, operator nginx 9461 (host network), edge 10.174.121.0/24
#   V  integrated mode: home-identv, port 8462, edge 10.174.122.0/24 (PO-008 item 2: session store
#      transition, live sign-out while unavailable, restore with the isolated recovery harness)
IDH="$WORK/home-identi"; IDP="${PROJECT}identi"; IDPORT=8460
IRH="$WORK/home-identr"; IRP="${PROJECT}identr"; IRPORT=8461; IROPORT=9461
IVH="$WORK/home-identv"; IVP="${PROJECT}identv"; IVPORT=8462
IDS="$SCR/identity-state"; IRS="$SCR/identity-state-relay"   # private: secrets, jars, observations (0700, uid 10001)
IVS="$SCR/identity-state-restore"
IDC="$HERE/identity-client.py"
ci(){ python3 "$WORK/bootstrap/aegisctl" --home "$IDH" "$@"; }
cr(){ python3 "$WORK/bootstrap/aegisctl" --home "$IRH" "$@"; }
cur_of(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1/state/current.json" "$2"; }
DI(){ DC "$IDH" "$IDP" "$(cur_of "$IDH" release)" "$(cur_of "$IDH" db)" "$@"; }
DR(){ DC "$IRH" "$IRP" "$(cur_of "$IRH" release)" "$(cur_of "$IRH" db)" "$@"; }
cv(){ python3 "$WORK/bootstrap/aegisctl" --home "$IVH" "$@"; }
DV(){ DC "$IVH" "$IVP" "$(cur_of "$IVH" release)" "$(cur_of "$IVH" db)" "$@"; }
# ipsql <home> <project> <sql>: the installation's database as the bootstrap superuser (host side)
ipsql(){ docker exec -i "$2-db-1" psql -X -q -v ON_ERROR_STOP=1 -U aegis_bootstrap -d "$(cur_of "$1" db)" -Atc "$3"; }
# id_ring <home>: the installation's key ring, created explicitly by the installer (DEC-082 item 3:
# `aegisctl identity init`, kernel CSPRNG, runtime user 0700/0600 under the root-only identity dir);
# a throwaway key of a disposable test installation. Prints the key id only.
id_ring(){ python3 "$WORK/bootstrap/aegisctl" --home "$1" identity init; }
# id_issue <compose-fn> <state-dir>: host-generated setup token; only its digest reaches the container
id_issue(){ local fn=$1 st=$2 tf="$2/${3:-setup-token}"
  python3 -c 'import secrets;print(secrets.token_urlsafe(32))' > "$tf"; chown 10001:10001 "$tf"; chmod 0600 "$tf"
  python3 -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1]).read().strip().encode()).hexdigest())' "$tf" \
    | "$fn" run --rm -T --no-deps app python -m identity.enrol issue --ttl-hours 2; }
id_state(){ "$1" run --rm -T --no-deps app python -m identity.enrol state; }
# Client containers: the app image's Python, read-only, no capabilities, uid 10001, one per address.
idc_start(){ local p=$1 name=$2 net=$3 st=$4
  docker rm -f "$p-idc-$name" >/dev/null 2>&1
  docker run -d --name "$p-idc-$name" --network "$net" --read-only --cap-drop ALL --security-opt no-new-privileges:true \
    --user 10001:10001 -v "$st:/state" -v "$IDC:/c/client.py:ro" -v "$SCR/server-ca.pem:/c/ca.pem:ro" \
    --entrypoint sleep "$APP_TAG" infinity >/dev/null && docker inspect "$p-idc-$name" --format "client $name: {{range \$k, \$v := .NetworkSettings.Networks}}{{\$k}} {{\$v.IPAddress}} {{end}}"; }
idc_ip(){ docker inspect "$IDP-idc-$1" --format "{{(index .NetworkSettings.Networks \"${IDP}_ingress\").IPAddress}}"; }
idc(){ local name=$1; shift; docker exec "$IDP-idc-$name" python -I /c/client.py aegis.test 443 /c/ca.pem "$@" --state /state; }
ivc(){ docker exec "$IVP-idc-v" python -I /c/client.py aegis.test 443 /c/ca.pem "$@" --state /state; }
# relay clients: host network, through the operator proxy on 127.0.0.1:$IROPORT from their own loopback source
irc(){ local src=$1; shift; docker exec "$IRP-idc-host" python -I /c/client.py 127.0.0.1 "$IROPORT" /c/ca.pem "$@" --state /state --source "$src" --origin "https://aegis.test:$IROPORT"; }
pub_get(){ curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$1:127.0.0.1" -o - -w '\nhttp=%{http_code}\n' "https://aegis.test:$1$2"; }
status_at(){ local got; got=$(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$1:127.0.0.1" -X "$3" -o /dev/null -w '%{http_code}' "https://aegis.test:$1$2"); echo "$3 $2: HTTP $got (want $4)"; [ "$got" = "$4" ]; }
# session_sha <state-dir> <jar>: the registry key of a stored session (SHA-256 of the session key)
session_sha(){ python3 -c 'import hashlib,json,sys;print(hashlib.sha256(json.load(open(sys.argv[1]))["__Host-aegis_session"].encode()).hexdigest())' "$1/jar-$2.json"; }
# expire <home> <project> <state-dir> <jar> <idle|absolute>: a controlled registry clock for one stored session
expire(){ local k n; k=$(session_sha "$3" "$4") || return 1
  case "$5" in idle) n=$(ipsql "$1" "$2" "with u as (update aegis.identity_sessionrecord set last_seen_at = now() - interval '31 minutes' where session_key_sha256 = '$k' returning 1) select count(*) from u") ;;
    absolute) n=$(ipsql "$1" "$2" "with u as (update aegis.identity_sessionrecord set absolute_expiry = now() - interval '1 second' where session_key_sha256 = '$k' returning 1) select count(*) from u") ;; esac
  echo "$5 expiry set on $n session row(s) of jar $4"; [ "$n" = 1 ]; }
# admission_fp <home> <project>: value-level fingerprint of the admission state (rows, attempts, budgets)
# identity_fp <home> <project>: admission counters and budgets, accounts, devices, recovery codes,
# pending contexts and enrolment state (not session rows: a valid sign-out deletes its own row)
identity_fp(){ ipsql "$1" "$2" "select concat_ws('|',
  (select coalesce(string_agg(kind || ':' || key_digest || ':' || window_start || ':' || attempts, ',' order by kind, key_digest, window_start), '-') from aegis.identity_admissioncounter),
  (select coalesce(string_agg(kind || ':' || window_start || ':' || used, ',' order by kind, window_start), '-') from aegis.identity_admissionbudget),
  (select coalesce(string_agg(username || ':' || credential_version || ':' || failed_streak || ':' || needs_reenrolment, ',' order by username), '-') from aegis.identity_account),
  (select coalesce(string_agg(state || ':' || key_id || ':' || coalesce(last_step::text, '-') || ':' || md5(sealed_secret), ',' order by created_at, state), '-') from aegis.identity_totpdevice),
  (select coalesce(string_agg(digest || ':' || coalesce(used_at::text, '-'), ',' order by digest), '-') from aegis.identity_recoverycode),
  (select coalesce(string_agg(id::text || ':' || attempts, ',' order by id), '-') from aegis.identity_pendingsecondfactor),
  (select state || ':' || token_version || ':' || coalesce(completed_at::text, '-') from aegis.identity_enrolmentstate))" | sha256sum | cut -c1-16; }
admission_fp(){ ipsql "$1" "$2" "select coalesce(string_agg(kind || ':' || key_digest || ':' || window_start || ':' || attempts, ',' order by kind, key_digest, window_start), '-') from aegis.identity_admissioncounter" | sha256sum | cut -c1-16; }
event_address(){ ipsql "$1" "$2" "select host(client_address) from aegis.identity_securityevent where action = '$3' order by id desc limit 1"; }
# readiness from inside the app container (loopback: the internal view with peers and the counter)
inner_readyz(){ docker exec "$1-app-1" python -c "import json,os,urllib.request as u;print(json.dumps(json.load(u.urlopen(u.Request('http://127.0.0.1:8000/readyz',headers={'Host':os.environ['AEGIS_ALLOWED_HOSTS'].split(',')[0]}),timeout=5))['identity'],sort_keys=True))"; }
public_identity_keys(){ curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$1:127.0.0.1" "https://aegis.test:$1/readyz" | python3 -c '
import json, sys
body = json.load(sys.stdin)
ident = body.get("identity", {})
print("public readiness identity member:", json.dumps(ident, sort_keys=True))
assert set(ident) == {"state", "reason", "proxy_mode", "admin_source_policy", "proxy_peer"}, sorted(ident)
assert ident["state"] == sys.argv[1], ident["state"]
print("PASS: no peer addresses and no unexpected-peer counter through the proxy")' "$2"; }
# net_settle: Chromium aborts requests in flight with ERR_NETWORK_CHANGED when a host address changes;
# a container (re)created just before adds a veth whose IPv6 link-local address becomes valid a few
# seconds later (duplicate address detection). Seen in CI run 51915834793 (U throttle right after an
# update). The browser starts only once no host interface address is tentative and none changed for
# 3 s (at most 30 s; the wait is logged, never a pass or fail of its own).
net_settle(){ local i last="" now quiet=0
  for i in $(seq 60); do
    now=$(ip -o addr show 2>/dev/null | sort | sha256sum)
    if [ "$now" = "$last" ] && ! ip -o addr show 2>/dev/null | grep -q tentative; then quiet=$((quiet + 1)); else quiet=0; fi
    [ "$quiet" -ge 6 ] && { echo "host addresses settled after ${i} check(s)" >&2; return 0; }
    last=$now; sleep 0.5
  done; echo "host addresses still changing after 30 s" >&2; return 0; }
# id_overlay <file> KEY=VALUE...: a test-only Compose overlay for the app (recreated alone)
id_overlay(){ local f=$1; shift; { echo "services:"; echo "  app:"; echo "    environment:"; for kv in "$@"; do echo "      ${kv%%=*}: \"${kv#*=}\""; done; } > "$f"; cat "$f"; }
# direct_peer <project>: requests straight to the app on the edge network (not from Caddy's address)
direct_peer(){ docker run --rm --network "$1_edge" --read-only --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 \
  --entrypoint python "$APP_TAG" -I -c '
import json, urllib.error, urllib.request as u
out = []
for i in range(8):
    req = u.Request("http://app:8000/api/v1/session", method="POST", data=b"{}", headers={"Host": "aegis.test", "X-Forwarded-Proto": "https", "X-Aegis-Client-Ip": "203.0.113.50", "Content-Type": "application/json"})
    try:
        r = u.urlopen(req, timeout=5); out.append((r.status, None))
    except urllib.error.HTTPError as e:
        out.append((e.code, json.load(e).get("code")))
print("direct requests from a non-Caddy edge address:", out)
assert all(o == (503, "identity-unavailable") for o in out)
print("PASS: identity refused from another peer (header not trusted)")'; }
# canary_scan <home> <project> <state-dir>: none of this run's secrets in container logs, inspect output,
# the database, the home directory or this suite's own logs (the stored evidence). No hit is tolerated
# (PO-006/PO-008, F-095: the fixture runs identity's digest-keyed session store). A synthetic control value
# written into the scanned set must be found, so a scanner that sees nothing fails instead of passing.
canary_scan(){ local h=$1 p=$2 st=$3 dump; dump="$SCR/$2-canary"; mkdir -p "$dump"; chmod 0700 "$dump"
  for c in app db proxy; do docker logs "$p-$c-1" > "$dump/log-$c.txt" 2>&1; docker inspect "$p-$c-1" > "$dump/inspect-$c.json"; done
  docker exec "$p-db-1" pg_dump -U aegis_bootstrap -d "$(cur_of "$h" db)" > "$dump/db.sql"
  docker exec "$p-app-1" sh -c 'cat /proc/[0-9]*/cmdline /proc/[0-9]*/environ 2>/dev/null' > "$dump/app-proc.bin" 2>/dev/null
  python3 - "$st/secrets.json" "$st/setup-token" "$dump" "$h" "$LOGS" <<'PY'
import hashlib, json, os, secrets as rnd, sys
from collections import Counter
secrets = json.load(open(sys.argv[1]))
canaries = {c["value"]: c["kind"] for c in secrets.get("canaries", [])}
canaries[open(sys.argv[2]).read().strip()] = "setup-token"
admin = secrets.get("admin", {})
canaries.setdefault(admin.get("password", ""), "password")
canaries.setdefault(admin.get("secret", ""), "totp-secret")
canaries.pop("", None)
digests = {hashlib.sha256(v.encode()).hexdigest() for v, k in canaries.items() if k == "session-key"}
control = "aegis-canary-control-" + rnd.token_hex(16)
with open(os.path.join(sys.argv[3], "control.txt"), "w") as fh:
    fh.write(f"synthetic control line {control}\n")
canaries[control] = "control"
files = [os.path.join(sys.argv[3], f) for f in sorted(os.listdir(sys.argv[3]))]
for root, _, names in [*os.walk(sys.argv[4]), *os.walk(sys.argv[5])]:
    if (root + os.sep).startswith(os.path.join(sys.argv[4], "identity") + os.sep) or root.endswith(os.sep + "keyring") or "/releases" in root:
        continue
    files += [os.path.join(root, n) for n in names]
hits = Counter()
digest_rows = 0
for path in files:
    try:
        data = open(path, "rb").read()
    except OSError:
        continue
    for value, kind in canaries.items():
        if value.encode() in data:
            hits[(os.path.basename(path), kind)] += 1
    if os.path.basename(path) == "db.sql":
        digest_rows = sum(d.encode() in data for d in digests)
print(f"{len(canaries) - 1} canaries {dict(Counter(v for v in canaries.values() if v != 'control'))} in {len(files)} files")
control_hit = hits.pop(("control.txt", "control"), 0)
print("negative control (synthetic value in control.txt) detected:", bool(control_hit))
print("hits (file, kind): count:", dict(hits) or "none")
print(f"session keys of this run whose SHA-256 is in the database dump (registry or digest store): {digest_rows}")
sys.exit(1 if hits or not control_hit else 0)
PY
  local rc=$?; rm -rf "$dump"; return $rc; }

# --- PO-008 item 2 (DEC-075 P-2/P-3): session store transition and restore (installation V) ---
# store_rows <expected>: registry rows, digest-store rows and legacy raw-key rows (counts only)
store_rows(){ local r; r=$(ipsql "$IVH" "$IVP" "select 'registry=' || (select count(*) from aegis.identity_sessionrecord) || ' pending=' || (select count(*) from aegis.identity_pendingsecondfactor) || ' digest=' || (select count(*) from aegis.identity_digestsession) || ' legacy=' || (select count(*) from aegis.django_session)"); echo "session rows: $r (want $1)"; [ "$r" = "$1" ]; }
# legacy_raw_row <jar>: the legacy control stores the cookie's key itself as the row key (matched
# by digest here, so the key never appears in this suite's commands or logs)
legacy_raw_row(){ local k n; k=$(session_sha "$IVS" "$1") || return 1; n=$(ipsql "$IVH" "$IVP" "select count(*) from aegis.django_session where encode(sha256(convert_to(session_key, 'UTF8')), 'hex') = '$k'"); echo "legacy rows whose key is the cookie value of jar $1: $n"; [ "$n" = 1 ]; }
# other_sessions <jar>: registry and digest rows of every session except this jar's (unrelated state)
other_sessions(){ local k; k=$(session_sha "$IVS" "$1") || return 1; ipsql "$IVH" "$IVP" "select coalesce(string_agg(session_key_sha256, ',' order by session_key_sha256), '-') || '|' || (select count(*) from aegis.identity_digestsession where key_sha256 <> '$k') from aegis.identity_sessionrecord where session_key_sha256 <> '$k'" | sha256sum | cut -c1-16; }
# not_serving: the app is stopped and the proxy answers no identity request (no 2xx, 401 or 403)
not_serving(){ local run got; run=$(docker inspect "$IVP-app-1" --format '{{.State.Running}}'); got=$(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$IVPORT:127.0.0.1" -o /dev/null -w '%{http_code}' "https://aegis.test:$IVPORT/api/v1/session"); echo "app running: $run; GET /api/v1/session through Caddy: HTTP $got"; [ "$run" = false ] && [ "${got#5}" != "$got" ]; }
# restore_invalidate: the isolated recovery harness (DEC-075 P-3; production wiring is a separate
# review). Serving stops first; the invalidation runs as a one-off container of the current release
# (identity.sessions invalidate: one transaction, exclusive locks, bounded lock wait); only its exit
# 0 starts the app again. Any failure leaves the app stopped (fail closed); a re-run is safe.
restore_invalidate(){ local rc
  DV stop app || return 1
  [ "$(docker inspect "$IVP-app-1" --format '{{.State.Running}}')" = false ] || { echo "the app is still running: not invalidating"; return 1; }
  DV run --rm -T --no-deps app python -m identity.sessions invalidate; rc=$?
  if [ "$rc" != 0 ]; then echo "invalidation failed (exit $rc): the app stays stopped; retry the harness"; return "$rc"; fi
  cv start; }
# hold_lock / release_lock: a competing transaction on the digest store (the failure case). The
# harness starts only after the lock is observed as granted (bounded wait, no fixed sleep).
hold_lock(){ local n
  docker exec -d "$IVP-db-1" psql -X -q -U aegis_bootstrap -d "$(cur_of "$IVH" db)" -c "select count(*) from aegis.identity_digestsession; select pg_sleep(300)"
  for _ in $(seq 1 200); do
    n=$(ipsql "$IVH" "$IVP" "select count(*) from pg_locks l join pg_class c on c.oid = l.relation where c.relname = 'identity_digestsession' and l.granted and l.pid <> pg_backend_pid()")
    [ "$n" -ge 1 ] && { echo "a competing transaction holds a lock on identity_digestsession"; return 0; }; sleep 0.1
  done; echo "the competing lock was not observed"; return 1; }
release_lock(){ ipsql "$IVH" "$IVP" "select 'competing transactions ended: ' || count(pg_terminate_backend(pid)) from pg_stat_activity where query like '%pg_sleep(300)%' and pid <> pg_backend_pid()"; }
# v_dump / v_restore: a disposable restore point of the identity schema (digests only; private
# scratch file, never kept) and its restore into the same database while the app is stopped
v_dump(){ docker exec "$IVP-db-1" pg_dump -U aegis_bootstrap -Fc -n aegis -d "$(cur_of "$IVH" db)" > "$SCR/identv-restore-point.dump" && chmod 0600 "$SCR/identv-restore-point.dump" && echo "restore point: $(stat -c %s "$SCR/identv-restore-point.dump") bytes"; }
v_restore(){ docker exec -i "$IVP-db-1" pg_restore -U aegis_bootstrap -d "$(cur_of "$IVH" db)" --clean --if-exists --single-transaction < "$SCR/identv-restore-point.dump" && echo "restored the restore point"; }

ident_set(){ python3 - "$1/config/aegis.env" "$2" "$3" <<'PY'
import sys
path, key, value = sys.argv[1:]
lines = [l for l in open(path).read().splitlines() if not l.startswith(key + "=")]
if value != "-":
    lines.append(f"{key}={value}")
open(path, "w").write("\n".join(lines) + "\n")
print(f"{key}={value}")
PY
}
# --- checks run as suite steps (functions: the step helper runs them in this shell) ---
# recovery_rows: after redemption and re-enrolment the account holds exactly ten new, unused codes
# (the redeemed code and the old set are gone) and one recovery-code-used event exists
recovery_rows(){ local r; r=$(ipsql "$1" "$2" "select count(*) filter (where used_at is null) || ' unused, ' || count(*) filter (where used_at is not null) || ' used; recovery-code-used events ' || (select count(*) from aegis.identity_securityevent where action = 'recovery-code-used') from aegis.identity_recoverycode"); echo "recovery codes: $r"; [ "$r" = "10 unused, 0 used; recovery-code-used events 1" ]; }
meta_rev5(){ pub_get "$1" /api/v1/meta | head -1 | python3 -c 'import json,sys; b=json.load(sys.stdin); print(b); assert b == {"api_version": "1", "supported_versions": ["1"], "deprecated_versions": []}; print("revision 5 metadata body")'; }
no_identity_readyz(){ pub_get "$1" /readyz | head -1 | python3 -c 'import json,sys; b=json.load(sys.stdin); print(b); assert "identity" not in b'; }
applied_20(){ local n; ipsql "$1" "$2" "select app || '.' || name from aegis.django_migrations order by app, name"; n=$(ipsql "$1" "$2" "select count(*) from aegis.django_migrations"); echo "applied: $n"; [ "$n" = 20 ]; }
app_dml_only(){ local n; n=$(ipsql "$1" "$2" "select count(*) from information_schema.role_table_grants where grantee = 'aegis_app' and table_schema = 'aegis' and privilege_type in ('TRUNCATE','REFERENCES','TRIGGER')"); echo "aegis_app TRUNCATE/REFERENCES/TRIGGER grants: $n"; [ "$n" = 0 ]; }
enrol_open(){ local s; s=$(id_state "$1"); echo "enrolment state: $s"; [ "$s" = open ]; }
app_edge_env(){ docker inspect "$1-app-1" --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -E '^AEGIS_(PROXY_PEERS|PROXY_EDGE_SUBNETS|CLIENT_TRUST|PROXY_MODE|RELAY_TRUSTED_CIDRS)='; }
peer_is_caddy(){ local a b; a=$(inner_readyz "$1" | python3 -c 'import json,sys;print(json.load(sys.stdin)["proxy_peers"][0])'); b=$(docker inspect "$1-proxy-1" --format "{{(index .NetworkSettings.Networks \"$1_edge\").IPAddress}}"); echo "configured peer $a, live Caddy edge address $b"; [ "$a" = "$b" ]; }
one_account(){ local n; n=$(ipsql "$1" "$2" "select count(*) from aegis.identity_account"); echo "accounts: $n"; [ "$n" = 1 ]; }
wait_healthy(){ for _ in $(seq 1 60); do [ "$(docker inspect "$1" --format '{{.State.Health.Status}}')" = healthy ] && { echo "$1 healthy"; return 0; }; sleep 1; done; return 1; }
same_value(){ echo "$1: $2 / $3"; [ -n "$2" ] && [ "$2" = "$3" ]; }
log_has(){ local _i; for _i in $(seq 1 30); do docker logs "$1" 2>&1 | grep -m1 -- "$2" && return 0; sleep 1; done; docker logs "$1" 2>&1 | tail -n 20; return 1; }
peer_counter(){ local _i; for _i in 1 2 3 4 5 6; do inner_readyz "$1"; done | python3 -c 'import json,sys; n=[json.loads(l)["unexpected_peer_requests"] for l in sys.stdin]; print("unexpected-peer counters seen:", n); assert max(n) >= 1'; }
row_gone(){ local n; [ -n "$3" ] || { echo "no session key"; return 1; }; n=$(ipsql "$1" "$2" "select count(*) from aegis.identity_sessionrecord where session_key_sha256 = '$3'"); echo "session rows with that key: $n"; [ "$n" = 0 ]; }
readyz_reason(){ curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$1:127.0.0.1" "https://aegis.test:$1/readyz" | python3 -c 'import json,sys; i=json.load(sys.stdin)["identity"]; print("reason:", i["reason"]); assert i["state"] == "unavailable" and i["reason"]'; }

note "WP-004 isolated identity integration (COORD-20261225-PO-004). Installations I, R and U install the DEC-083 candidate; V to Z the TEST FIXTURE release fidentity = the product image + backend/identity + backend/apidev + fixture settings (test-only URL configuration, identity's digest-keyed session store identity.sessionstore with migration identity.0005 per DEC-075, 20-migration manifest, installer-derived attestation); scratch bundle = the product bundle + installer-rendered client trust and a throwaway key ring mount for the app. The product release, image and bundle stay as they are."
mkdir -p "$IDS" "$IRS"; chown 10001:10001 "$IDS" "$IRS"; chmod 0700 "$IDS" "$IRS"
# DEC-083: installations I and R prove the isolated full-build candidate (deploy/candidate: the actual
# product image build with the candidate shell, the reviewed identity chain, candidate settings and
# the patched bundle; built by build-fixture-releases.sh). It is required: without it this fails.
IDREL=candidate
step test -f "$REL/$IDREL/release.json"

note "(I1) Integrated installation of the normal product release by the real installer"
step ci init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IDPORT" --project "$IDP" --ipv4-edge 10.174.120.0/24
cp "$SCR/server.pem" "$IDH/certs/cert.pem"; cp "$SCR/server.key" "$IDH/certs/key.pem"; chown 10002:10002 "$IDH/certs/key.pem"; chmod 0400 "$IDH/certs/key.pem"
step ci release-add "$REL/$PRODUCT"
step ci release-add "$REL/$IDREL"
step ci install "$PRODUCT"
note "(I1) Normal build: revision 5 metadata is public, every identity and protected route is 404, readiness has no identity member"
step meta_rev5 "$IDPORT"
for r in "GET /api/v1/session" "POST /api/v1/session" "DELETE /api/v1/session" "GET /api/v1/auth/csrf" "GET /api/v1/setup" "POST /api/v1/setup/token" "POST /api/v1/setup/complete" "POST /api/v1/session/second_factor" "POST /api/v1/session/totp" "POST /api/v1/session/totp/confirm" "GET /api/v1/jobs"; do
  step status_at "$IDPORT" "${r#* }" "${r%% *}" 404
done
step no_identity_readyz "$IDPORT"
step docker inspect "$IDP-app-1" --format 'product app: image {{.Config.Image}} cmd {{json .Config.Cmd}} settings {{range .Config.Env}}{{if eq (slice . 0 7) "DJANGO_"}}{{.}}{{end}}{{end}}'

note "(I2) Disposable upgrade to the DEC-083 candidate through aegisctl update (backup, locked migration, release gate). Key ring first (aegisctl identity init, throwaway)"
step id_ring "$IDH"
step ci update "$IDREL"
step ci status
step docker inspect "$IDP-app-1" --format 'candidate app: {{index .Config.Labels "org.aegis.candidate"}} version={{index .Config.Labels "org.opencontainers.image.version"}} cmd {{json .Config.Cmd}} settings {{range .Config.Env}}{{if eq (slice . 0 7) "DJANGO_"}}{{.}}{{end}}{{end}}'
note "(I2) AC-60: the applied plan equals the candidate manifest (20 names: the identity profile with identity.0005, the digest-keyed session store of DEC-075), migration state clean; ownership and privileges as ADR-034"
step DI run --rm -T --no-deps app python /app/manage.py migration_status
step applied_20 "$IDH" "$IDP"
step ipsql "$IDH" "$IDP" "select tableowner || ' ' || count(*) from pg_tables where schemaname = 'aegis' and tablename like 'identity\_%' group by tableowner"
step ipsql "$IDH" "$IDP" "select string_agg(distinct privilege_type, ',' order by privilege_type) from information_schema.role_table_grants where grantee = 'aegis_app' and table_schema = 'aegis' and table_name like 'identity\_%'"
step app_dml_only "$IDH" "$IDP"
note "(I2) AC-61 / AC-01: after the upgrade setup is open with no token and no account; only the pre-auth operations answer"
step enrol_open DI
step ipsql "$IDH" "$IDP" "select state || ' token_version=' || token_version || ' digest=' || coalesce(token_sha256, '-') || ' accounts=' || (select count(*) from aegis.identity_account) from aegis.identity_enrolmentstate"
step status_at "$IDPORT" /api/v1/session GET 401
step status_at "$IDPORT" /api/v1/jobs GET 404
note "(I2) Readiness: public answer without peers or counter; loopback answer names the installer's planned peer"
step public_identity_keys "$IDPORT" available
step inner_readyz "$IDP"
step app_edge_env "$IDP"
step peer_is_caddy "$IDP"

note "(I3) Setup token issued by digest; clients on the ingress network (one container per address)"
for n in life rv rc thr1 thr2 thr3 spoof srca srcb tok; do step idc_start "$IDP" "$n" "${IDP}_ingress" "$IDS"; done
note "(I3) PO-006 item 3: an expired token (registry clock moved past its expiry) and a token superseded by a reissue are refused over HTTPS (409 setup-unavailable, no setup context)"
step id_issue DI "$IDS" setup-token-expired
step ipsql "$IDH" "$IDP" "with u as (update aegis.identity_enrolmentstate set expires_at = now() - interval '1 second' returning 1) select 'expired token rows: ' || count(*) from u"
step idc tok token-check --token-file setup-token-expired --expect expired
step id_issue DI "$IDS" setup-token-superseded
step id_issue DI "$IDS"
step idc tok token-check --token-file setup-token-superseded --expect superseded
step idc life preauth --expect-setup open
step idc life setup-refusals
note "(I3) AC-03: 16 setup contexts from one address, then 16 concurrent completions from another (exactly one administrator)"
step idc rv setup-contexts --n 16
step idc rc setup-race
step ipsql "$IDH" "$IDP" "select 'accounts=' || (select count(*) from aegis.identity_account) || ' enrolment=' || state || ' digest=' || coalesce(token_sha256, '-') || ' completed-events=' || (select count(*) from aegis.identity_securityevent where action = 'enrolment-completed') from aegis.identity_enrolmentstate"
step one_account "$IDH" "$IDP"
note "(I3) AC-05: setup closed, a new issue refused (exit 3), still closed after an app restart"
step '=3' id_issue DI "$IDS" setup-token-reissue
step docker restart "$IDP-app-1"
step wait_healthy "$IDP-app-1"
step idc life after-setup
note "(I4) Session lifecycle over HTTPS: rotation, restricted levels, TOTP re-enrolment with revocation, refusals, replay, sign-out"
step idc life lifecycle
note "(I4) AC-25: the signed-out cookie gets 401 on every request (two gunicorn workers)"
step idc life probe --jar admin-s1-signed-out --expect 401 --n 12
step idc life probe --jar admin-s3 --expect 200 --n 4
note "(I4b) DEC-074 D-1: every unsafe operation with a non-empty non-JSON body (415 after session and CSRF), an empty body and a JSON body"
step idc life media --jar admin-s3
note "(I5) D8 source policy set through the installer (DEC-083: aegisctl identity source-policy validates it with the app's rule and renders it; the wildcard is refused before anything is written): srca reaches admission, srcb gets 403 before admission; admission state unchanged by the refusal"
SRCA=$(idc_ip srca); step echo "srca $SRCA srcb $(idc_ip srcb)"
step ci identity source-policy
step expect_in_log 'source policy: none'
for bad in 0.0.0.0/0 ::/0 "$SRCA/8" "" "10.0.0.0/8 nonsense"; do
  step '=5' ci identity source-policy --set "$bad"
done
step '!0' grep -q AEGIS_ADMIN_SOURCE_CIDRS "$IDH/config/aegis.env"
step ci identity source-policy --set "$SRCA/32"
step ci start
step bash -c "docker inspect '$IDP-app-1' --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^AEGIS_ADMIN_SOURCE_CIDRS='"
step public_identity_keys "$IDPORT" available
step idc srca source --expect allowed --user nobody-source-a
FP1=$(admission_fp "$IDH" "$IDP")
step idc srcb source --expect denied --user nobody-source-b --jar admin-s3
FP2=$(admission_fp "$IDH" "$IDP"); step same_value "admission fingerprint before/after the refusal" "$FP1" "$FP2"
step idc srca source --expect allowed --user nobody-source-a --jar admin-s3
note "(I5) Invalid source policy refuses start-up (wildcard)"
id_overlay "$SCR/identity-badsource.yaml" "AEGIS_ADMIN_SOURCE_CIDRS=0.0.0.0/0" >/dev/null
step '!0' DI -f "$SCR/identity-badsource.yaml" up -d --no-deps --force-recreate --wait --wait-timeout 60 app
step log_has "$IDP-app-1" "AEGIS_ADMIN_SOURCE_CIDRS"
note "(I5) A wrong attestation (relay-trusted in integrated mode) refuses start-up"
id_overlay "$SCR/identity-badattest.yaml" "AEGIS_CLIENT_ADDRESS=relay-trusted" >/dev/null
step '!0' DI -f "$SCR/identity-badattest.yaml" up -d --no-deps --force-recreate --wait --wait-timeout 60 app
step log_has "$IDP-app-1" "AEGIS_CLIENT_ADDRESS"
note "(I5) aegisctl start restores the release's own configuration (the installer's policy cleared first)"
step ci identity source-policy --clear
step ci start
step public_identity_keys "$IDPORT" available
note "(I6) AC-10/11/12/16: admission over HTTPS (unknown accounts, so the administrator's budget is untouched)"
step idc thr1 throttle-account --user nobody-throttle-1 --n 10
step idc thr2 throttle-address --n 30
step idc thr3 throttle-concurrent --user nobody-throttle-3 --n 20 --limit 10
note "(I6b) Real browser, same origin (F-035 isolation as section 38: unprivileged account, Chromium sandbox on, server key pinned by SPKI): Chromium's own Origin and Sec-Fetch-Site pass, a cross-site page is refused"
if [ "${BSTATE:-unconfigured}" = run ]; then
  IBRUN=$(mktemp -d /tmp/aegis-browser-ident.XXXXXX); cp "$HERE/browser-identity.mjs" "$IBRUN/"; chown -R "$BUSER:" "$IBRUN"; chmod 0700 "$IBRUN"
  idbrowser(){ setpriv --reuid="$BUSER" --regid="$(id -g "$BUSER")" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
      --reset-env env HOME="$IBRUN" NODE_PATH="$BROOT/node_modules" "$@"; }
  ISPKI=$(openssl x509 -in "$SCR/server.pem" -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64)
  step idbrowser "$BROOT/node/bin/node" "$IBRUN/browser-identity.mjs" "https://aegis.test:$IDPORT" 127.0.0.1 "$ISPKI" "$EXE"
  step idbrowser find "$IBRUN" -mindepth 1 -delete
  step rmdir "$IBRUN"
  unset -f idbrowser
else
  note "NOT RUN: the browser runtime of section 38 (AEGIS_TEST_BROWSER_ROOT/USER) is not available in this run"
  step '~' false
fi
note "(I7) AC-30: integrated, the client address is the TCP peer; forged forwarding headers have no effect"
step idc spoof spoof --user nobody-spoof
step same_value "sign-in-failed event address / client container address" "$(event_address "$IDH" "$IDP" sign-in-failed)" "$(idc_ip spoof)"
note "(I7) D7 exact peer: requests from another address on the edge network are refused without reading the header"
step direct_peer "$IDP"
step peer_counter "$IDP"
note "(I8) AC-22: idle expiry (last activity 31 minutes back) deletes the session row; the cookie gets 401"
S3=$(session_sha "$IDS" admin-s3)
step expire "$IDH" "$IDP" "$IDS" admin-s3 idle
step idc life probe --jar admin-s3 --expect 401 --n 2
step row_gone "$IDH" "$IDP" "$S3"
note "(I9) AC-51/AC-50: bounded security events of this run; no secret in logs, inspect output, process environment, database dump or home"
step ipsql "$IDH" "$IDP" "select action || ' ' || outcome || ' ' || count(*) from aegis.identity_securityevent group by action, outcome order by 1"
step canary_scan "$IDH" "$IDP" "$IDS"
note "(I10) Recovery limits (AC-60, DEC-070): an update back to the product release stops writers and captures a backup, then the locked migration refuses the 20 applied identity migrations the product does not know; the release gate allows only the previous release (the candidate), which is restarted. No schema change; going back to the product means restoring the pre-update backup (aegisctl recover only serves an open update)"
step '!0' ci update "$PRODUCT"
step ci status
step public_identity_keys "$IDPORT" available
step bash -c "ls -l '$IDH/evidence'"
for n in life rv rc thr1 thr2 thr3 spoof srca srcb tok; do docker rm -f "$IDP-idc-$n" >/dev/null 2>&1; done

note "(R1) Relay installation without validated operator ranges, then the upgrade (AC-61: identity unavailable)"
step cr init --site aegis.test --proxy-mode relay --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IRPORT" --project "$IRP" --ipv4-edge 10.174.121.0/24
cp "$SCR/server.pem" "$IRH/certs/cert.pem"; cp "$SCR/server.key" "$IRH/certs/key.pem"; chown 10002:10002 "$IRH/certs/key.pem"; chmod 0400 "$IRH/certs/key.pem"
step cr relay-credentials "$SCR/operator-credentials-ident" --days 2
step cr release-add "$REL/$PRODUCT"
step cr release-add "$REL/$IDREL"
step cr install "$PRODUCT"
FIXI="$SCR/operator-fixture-ident"; mkdir -p "$FIXI"
cp "$SCR/server.pem" "$FIXI/cert.pem"; cp "$SCR/server.key" "$FIXI/key.pem"; cp "$SCR/server-ca.pem" "$FIXI/ca.pem"
cp "$SCR/operator-credentials-ident/client.pem" "$FIXI/operator-client.pem"; cp "$SCR/operator-credentials-ident/client.key" "$FIXI/operator-client.key"
# DEC-074 D-6: the operator proxy forwards the browser's own Host (authority with its effective port)
# instead of a fixed name; the Origin is never rewritten anywhere on the path.
sed "s/RELAY_PORT/$IRPORT/; s/127.0.0.1:9443/127.0.0.1:$IROPORT/; s/proxy_set_header Host aegis.test;/proxy_set_header Host \$http_host;/" \
    "$HERE/fixtures/operator-proxy/nginx.conf" > "$FIXI/nginx.conf"
step grep -c 'proxy_set_header Host \$http_host;' "$FIXI/nginx.conf"
chown -R 101:101 "$FIXI"; chmod 0400 "$FIXI"/*.key "$FIXI/key.pem"
step docker run -d --name "$IRP-operator-proxy" --network host --user 101:101 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
     --tmpfs /tmp:uid=101,gid=101 -v "$FIXI:/fixture:ro" --entrypoint nginx "$NGINX_IMAGE" -c /fixture/nginx.conf -g 'daemon off;'
sleep 2
step status_at "$IROPORT" /api/v1/session GET 404
step id_ring "$IRH"
step cr update "$IDREL"
step public_identity_keys "$IROPORT" unavailable
step readyz_reason "$IROPORT"
step enrol_open DR
step idc_start "$IRP" host host "$IRS"
FP1=$(identity_fp "$IRH" "$IRP")
step irc 127.0.0.2 unavailable
step same_value "identity state before / after the unavailable matrix (no admission, credential or setup side effect)" "$FP1" "$(identity_fp "$IRH" "$IRP")"
note "(R2) AC-33/34 and C-9: TLS to the relay port needs the operator certificate"
step '!0' curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$IRPORT:127.0.0.1" -o /dev/null "https://aegis.test:$IRPORT/readyz"
note "(R3) Relay with the validated operator range (the ingress subnet Caddy sees the operator proxy from): identity available"
ING_R=$(docker network inspect "${IRP}_ingress" --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}' | tr ' ' '\n' | grep -m1 '\.')
step ident_set "$IRH" AEGIS_RELAY_TRUSTED_CIDRS "$ING_R"
step cr start
step cr proxy-check
step public_identity_keys "$IROPORT" available
step id_issue DR "$IRS"
step irc 127.0.0.2 preauth --expect-setup open
step irc 127.0.0.2 setup-single
step irc 127.0.0.2 login-csrf
note "(R3b) DEC-074 D-6: a real browser through the operator proxy and the relay, same origin, on the default port (https://aegis.test: Host and Origin without a port, as on 443; the browser's resolver maps aegis.test to the operator proxy's test port) and on the non-default port https://aegis.test:$IROPORT"
if [ "${BSTATE:-unconfigured}" = run ]; then
  RBRUN=$(mktemp -d /tmp/aegis-browser-relay.XXXXXX); cp "$HERE/browser-identity.mjs" "$RBRUN/"; chown -R "$BUSER:" "$RBRUN"; chmod 0700 "$RBRUN"
  rbrowser(){ setpriv --reuid="$BUSER" --regid="$(id -g "$BUSER")" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
      --reset-env env HOME="$RBRUN" NODE_PATH="$BROOT/node_modules" "$@"; }
  RSPKI=$(openssl x509 -in "$SCR/server.pem" -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64)
  step rbrowser "$BROOT/node/bin/node" "$RBRUN/browser-identity.mjs" "https://aegis.test" "127.0.0.1:$IROPORT" "$RSPKI" "$EXE"
  step rbrowser "$BROOT/node/bin/node" "$RBRUN/browser-identity.mjs" "https://aegis.test:$IROPORT" "127.0.0.1" "$RSPKI" "$EXE"
  step rbrowser find "$RBRUN" -mindepth 1 -delete
  step rmdir "$RBRUN"
  unset -f rbrowser
else
  note "NOT RUN: the browser runtime of section 38 (AEGIS_TEST_BROWSER_ROOT/USER) is not available in this run"
  step '~' false
fi
note "(R4) AC-31: the client address is the one the operator proxy appended; forged headers have no effect"
step irc 127.0.0.3 spoof --user nobody-relay-spoof
step same_value "sign-in-failed event address / operator-appended client" "$(event_address "$IRH" "$IRP" sign-in-failed)" 127.0.0.3
note "(R5) AC-13: 8 concurrent wrong codes on one password-verified context; at most 5 are checked"
step irc 127.0.0.4 context-race --n 8
step ipsql "$IRH" "$IRP" "select 'pending contexts with attempts: ' || coalesce(string_agg(attempts::text, ','), 'none') from aegis.identity_pendingsecondfactor"
note "(R6) AC-40/23: recovery code, restricted session, re-enrolment"
step irc 127.0.0.4 recovery-code
step recovery_rows "$IRH" "$IRP"
note "(R7) D8 in relay mode: AEGIS_ADMIN_SOURCE_CIDRS=127.0.0.2/32 (the operator-appended addresses)"
id_overlay "$SCR/identity-source-relay.yaml" "AEGIS_ADMIN_SOURCE_CIDRS=127.0.0.2/32" >/dev/null
step DR -f "$SCR/identity-source-relay.yaml" up -d --no-deps --force-recreate --wait app
step irc 127.0.0.2 source --expect allowed --user nobody-relay-a --jar admin-recovered
step irc 127.0.0.5 source --expect denied --user nobody-relay-b --jar admin-recovered
step cr start
note "(R8a) DEC-074 D-4 with a live session: relay ranges removed, the session is not honoured (401), credential and factor operations get 503 without side effects, a sign-out without CSRF is refused; ranges restored, the same session is honoured again (unavailability deletes nothing)"
step ident_set "$IRH" AEGIS_RELAY_TRUSTED_CIDRS -
step cr start
step public_identity_keys "$IROPORT" unavailable
FP8=$(identity_fp "$IRH" "$IRP")
step irc 127.0.0.2 unavailable --jar admin-recovered --keep-session
step same_value "identity state before / after the unavailable matrix with a live session" "$FP8" "$(identity_fp "$IRH" "$IRP")"
step ident_set "$IRH" AEGIS_RELAY_TRUSTED_CIDRS "$ING_R"
step cr start
step public_identity_keys "$IROPORT" available
step irc 127.0.0.2 probe --jar admin-recovered --expect 200 --n 2
note "(R8) AC-22: absolute expiry (12 h) with a controlled registry clock deletes the session"
SR=$(session_sha "$IRS" admin-recovered)
step expire "$IRH" "$IRP" "$IRS" admin-recovered absolute
step irc 127.0.0.2 probe --jar admin-recovered --expect 401 --n 2
step row_gone "$IRH" "$IRP" "$SR"
note "(R9) Relay ranges removed again: identity unavailable; the expired session's cookie gets 401, a sign-out without CSRF is refused and a CSRF-checked sign-out answers 204 and clears the cookie (DEC-074 D-4; sign-out of a live session while unavailable: identity_tests/test_proxy_peer.py)"
step ident_set "$IRH" AEGIS_RELAY_TRUSTED_CIDRS -
step cr start
step public_identity_keys "$IROPORT" unavailable
FP9=$(identity_fp "$IRH" "$IRP")
step irc 127.0.0.2 unavailable --jar admin-recovered
step same_value "identity state before / after the unavailable matrix with an existing session cookie" "$FP9" "$(identity_fp "$IRH" "$IRP")"
step ipsql "$IRH" "$IRP" "select action || ' ' || outcome || ' ' || count(*) from aegis.identity_securityevent group by action, outcome order by 1"
step canary_scan "$IRH" "$IRP" "$IRS"

note "(V1) PO-008 item 2: a third disposable integrated installation (fresh account budget), product release then fidentity, setup by one client"
mkdir -p "$IVS"; chown 10001:10001 "$IVS"; chmod 0700 "$IVS"
step cv init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IVPORT" --project "$IVP" --ipv4-edge 10.174.122.0/24
cp "$SCR/server.pem" "$IVH/certs/cert.pem"; cp "$SCR/server.key" "$IVH/certs/key.pem"; chown 10002:10002 "$IVH/certs/key.pem"; chmod 0400 "$IVH/certs/key.pem"
step cv release-add "$REL/$PRODUCT"
step cv release-add "$REL/fidentity"
step cv install "$PRODUCT"
step id_ring "$IVH"
step cv update fidentity
step public_identity_keys "$IVPORT" available
step idc_start "$IVP" v "${IVP}_ingress" "$IVS"
step id_issue DV "$IVS"
step ivc setup-single
step store_rows "registry=1 pending=0 digest=1 legacy=0"
step ivc sign-out --jar admin-s1
step store_rows "registry=0 pending=0 digest=0 legacy=0"

note "(V2) Transition (DEC-075 P-2): the declared legacy control (test overlay DJANGO_SETTINGS_MODULE=aegis_identity_fixture.legacy_settings) issues a raw-key session; the old cookie is valid before the invalidation (control), the harness stops serving, invalidates everything and starts the digest store; the old cookie is refused and a fresh sign-in works"
id_overlay "$SCR/identity-legacy.yaml" "DJANGO_SETTINGS_MODULE=aegis_identity_fixture.legacy_settings" >/dev/null
step DV -f "$SCR/identity-legacy.yaml" up -d --no-deps --force-recreate --wait app
step ivc sign-in --jar v-legacy
step ivc probe --jar v-legacy --expect 200 --n 4
step legacy_raw_row v-legacy
step store_rows "registry=1 pending=0 digest=0 legacy=1"
step restore_invalidate
step public_identity_keys "$IVPORT" available
step ivc probe --jar v-legacy --expect 401 --n 4
step store_rows "registry=0 pending=0 digest=0 legacy=0"
step ivc sign-in --jar v-s1
step store_rows "registry=1 pending=0 digest=1 legacy=0"

note "(V3) DEC-074 D-4 over HTTPS with a live session (PO-007 F-096 follow-up): identity unavailable (test overlay: no proxy peer); the live session's sign-out without CSRF is refused (403), the CSRF-checked sign-out answers 204 and deletes its rows; every other identity state, the other live session included, is unchanged"
step ivc sign-in --jar v-s2
step ivc probe --jar v-s1 --expect 200 --n 2
id_overlay "$SCR/identity-nopeer.yaml" "AEGIS_PROXY_PEERS=" "AEGIS_PROXY_EDGE_SUBNETS=" >/dev/null
step DV -f "$SCR/identity-nopeer.yaml" up -d --no-deps --force-recreate --wait app
step public_identity_keys "$IVPORT" unavailable
step readyz_reason "$IVPORT"
FPV=$(identity_fp "$IVH" "$IVP"); OSV=$(other_sessions v-s1); SV1=$(session_sha "$IVS" v-s1)
step ivc unavailable --jar v-s1
step same_value "identity state before / after the live sign-out while unavailable" "$FPV" "$(identity_fp "$IVH" "$IVP")"
step same_value "the other sessions before / after the live sign-out while unavailable" "$OSV" "$(other_sessions v-s1)"
step row_gone "$IVH" "$IVP" "$SV1"
step store_rows "registry=1 pending=0 digest=1 legacy=0"
step cv start
step public_identity_keys "$IVPORT" available
step ivc probe --jar v-s1 --expect 401 --n 2
step ivc probe --jar v-s2 --expect 200 --n 2

note "(V4) Restore (DEC-075 P-3): restore point with a live session; sign-out; restore. Control: started without the invalidation the signed-out cookie is accepted again. Harness: a competing lock makes the invalidation fail (exit 1, nothing changed, app stays stopped, nothing served); the retry invalidates and starts; the restored cookie is refused and a fresh sign-in works"
step v_dump
step ivc sign-out --jar v-s2
step ivc probe --jar v-s2 --expect 401 --n 2
step DV stop app
step v_restore
step store_rows "registry=1 pending=0 digest=1 legacy=0"
step cv start
step ivc probe --jar v-s2 --expect 200 --n 2
step hold_lock
step '=1' restore_invalidate
step not_serving
step store_rows "registry=1 pending=0 digest=1 legacy=0"
step release_lock
step restore_invalidate
step public_identity_keys "$IVPORT" available
step ivc probe --jar v-s2 --expect 401 --n 4
step store_rows "registry=0 pending=0 digest=0 legacy=0"
step ivc sign-in --jar v-s3
step store_rows "registry=1 pending=0 digest=1 legacy=0"
step ipsql "$IVH" "$IVP" "select action || ' ' || outcome || ' ' || count(*) from aegis.identity_securityevent group by action, outcome order by 1"
step canary_scan "$IVH" "$IVP" "$IVS"
rm -f "$SCR/identv-restore-point.dump"

# --- PO-010 / PO-011 (DEC-076/077): session invalidation in the installer's own transition and ---
# restore path (aegisctl update / resolve / recover), installations W and X. The isolated harness of
# V is not used here: aegisctl decides from the update record and the selected release's signed
# manifest, invalidates with that release's image while every writer is stopped, and only then
# records `finalizing`, selects and starts.
#   W  integrated: home-identw, port 8463, edge 10.174.123.0/24: product -> fidlegacy (raw-key
#      sessions) -> fidentity (store transition) -> fidnext (ordinary) -> fidbroken (RESTORE_REQUIRED)
#      and recover, five times: unsafe control (DEV-097 aegisctl), lock failure and retry, crash
#      after the invalidation, after selection and after start; then host recovery (lost access)
#   X  integrated: home-identx, port 8464, edge 10.174.124.0/24: fresh install of fidlegacy ->
#      fidbroken -> recover refused (the previous release has no invalidation command)
IWH="$WORK/home-identw"; IWP="${PROJECT}identw"; IWPORT=8463; IWS="$SCR/identity-state-installer"
IXH="$WORK/home-identx"; IXP="${PROJECT}identx"; IXPORT=8464
CTL097=8e47c2dda7246d190905c3b7f5f86be1f185f741617161c7e3b116191a90b63f   # DEV-097 handoff: no invalidation in aegisctl
cw(){ python3 "$WORK/bootstrap/aegisctl" --home "$IWH" "$@"; }
cwf(){ local f=$1; shift; AEGIS_TEST_FAULT="$f" python3 "$WORK/bootstrap/aegisctl" --home "$IWH" "$@"; }
cw097(){ python3 "$SCR/aegisctl-dev097" --home "$IWH" "$@"; }
cx(){ python3 "$WORK/bootstrap/aegisctl" --home "$IXH" "$@"; }
DW(){ DC "$IWH" "$IWP" "$(cur_of "$IWH" release)" "$(cur_of "$IWH" db)" "$@"; }
DX(){ DC "$IXH" "$IXP" "$(cur_of "$IXH" release)" "$(cur_of "$IXH" db)" "$@"; }
iwc(){ docker exec "$IWP-idc-w" python -I /c/client.py aegis.test 443 /c/ca.pem "$@" --state /state; }
# w_journal <home>: the journal step and the number of refused databases ("none" when closed)
w_journal(){ python3 -c 'import json,sys
try: j = json.load(open(sys.argv[1]))
except FileNotFoundError: print("journal: none"); sys.exit()
print("journal:", j["step"], "refused databases:", len(j.get("refused_databases", [])))' "$1/state/journal.json"; }
w_step_is(){ local s; s=$(w_journal "$1"); echo "$s (want $2)"; case "$s" in "journal: $2"*) ;; *) return 1 ;; esac; }
# w_newest <project>: the most recently created installation database (a restore attempt's own)
w_newest(){ docker exec "$1-db-1" psql -X -q -U aegis_bootstrap -d postgres -Atc "select datname from pg_database where datname like 'aegis%' order by oid desc limit 1"; }
# w_rows <db> <expected>: session rows in that database (counts only; "-" where a table does not exist)
w_rows(){ local r; r=$(docker exec "$IWP-db-1" psql -X -q -U aegis_bootstrap -d "$1" -Atc "select concat_ws(' ',
  'registry=' || coalesce((select count(*) from aegis.identity_sessionrecord)::text, '-'),
  'pending=' || (select count(*) from aegis.identity_pendingsecondfactor),
  'digest=' || case when to_regclass('aegis.identity_digestsession') is null then '-' else (xpath('/row/c/text()', query_to_xml('select count(*) as c from aegis.identity_digestsession', false, true, '')))[1]::text end,
  'legacy=' || (select count(*) from aegis.django_session))"); echo "session rows in $1: $r (want $2)"; [ "$r" = "$2" ]; }
w_cur_rows(){ w_rows "$(cur_of "$IWH" db)" "$1"; }
# w_not_serving <project> <port>: no app container runs and the proxy answers no identity request
w_not_serving(){ local run got; run=$(docker inspect "$1-app-1" --format '{{.State.Running}}' 2>/dev/null || echo absent)
  got=$(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$2:127.0.0.1" -o /dev/null -w '%{http_code}' --max-time 10 "https://aegis.test:$2/api/v1/session" 2>/dev/null); got=${got:-000}
  echo "app running: $run; GET /api/v1/session through the proxy: HTTP $got"; [ "$run" != true ] && case "$got" in 2*|401|403) false ;; esac; }
# w_paused <point> <action> <aegisctl args...>: aegisctl (W) paused at a fault point; <action>; resumed
w_paused(){ local point=$1 action=$2 pid rc; shift 2
  AEGIS_TEST_FAULT="stop:$point" python3 "$WORK/bootstrap/aegisctl" --home "$IWH" "$@" > "$SCR/w-paused.log" 2>&1 & pid=$!
  for _ in $(seq 900); do grep -q "TEST FAULT: stop at $point" "$SCR/w-paused.log" && break; sleep 0.2; done
  if ! grep -q "TEST FAULT: stop at $point" "$SCR/w-paused.log"; then kill -9 "$pid"; cat "$SCR/w-paused.log"; return 99; fi
  echo "aegisctl paused at $point"; "$action"; kill -CONT "$pid"; wait "$pid"; rc=$?; cat "$SCR/w-paused.log"; return "$rc"; }
# w_hold_lock: a competing transaction holds a lock on the digest store of the database about to be
# invalidated (the newest one: the update's own, or the restore attempt's); observed as granted
w_hold_lock(){ local db n; db=$(w_newest "$IWP")
  docker exec -d "$IWP-db-1" psql -X -q -U aegis_bootstrap -d "$db" -c "select count(*) from aegis.identity_digestsession; select pg_sleep(300)"
  for _ in $(seq 1 200); do
    n=$(docker exec "$IWP-db-1" psql -X -q -U aegis_bootstrap -d "$db" -Atc "select count(*) from pg_locks l join pg_class c on c.oid = l.relation where c.relname = 'identity_digestsession' and l.granted and l.pid <> pg_backend_pid()")
    [ "$n" -ge 1 ] && { echo "a competing transaction holds a lock on identity_digestsession in $db"; return 0; }; sleep 0.1
  done; echo "the competing lock was not observed"; return 1; }
w_release_lock(){ docker exec "$IWP-db-1" psql -X -q -U aegis_bootstrap -d postgres -Atc "select 'competing transactions ended: ' || count(pg_terminate_backend(pid)) from pg_stat_activity where query like '%pg_sleep(300)%' and pid <> pg_backend_pid()"; }
# w_no_invalidation <aegisctl args...>: the command's own output shows no invalidation (after selection)
w_no_invalidation(){ local rc; cw "$@" > "$SCR/w-once.log" 2>&1; rc=$?; cat "$SCR/w-once.log"
  if grep -qE 'session invalidation required|sessions invalidated' "$SCR/w-once.log"; then echo "UNEXPECTED: an invalidation ran after selection"; return 98; fi
  echo "no invalidation in this command (exit $rc)"; return "$rc"; }
w_fp(){ identity_fp "$IWH" "$IWP"; }
# w_admission_day: a controlled admission clock (as expire does for sessions): every admission window
# of W moves one day back, so the per-account budget (10 attempts per 15 minutes, two per sign-in)
# does not run out across W's many sign-ins. Counts only; nothing else changes.
w_admission_day(){ ipsql "$IWH" "$IWP" "with b as (update aegis.identity_admissionbudget set window_start = window_start - interval '1 day' returning 1),
  c as (update aegis.identity_admissioncounter set window_start = window_start - interval '1 day' returning 1)
  select 'admission windows moved back one day: budgets ' || (select count(*) from b) || ', counters ' || (select count(*) from c)"; }
# w_host_recover: lost access. The approved host recovery command on a terminal (test adapter
# identity-host-recovery.py; the password, secret and codes never appear in arguments or logs)
w_host_recover(){ python3 -I "$HERE/identity-host-recovery.py" "$IWS/secrets.json" admin-synthetic -- \
  docker exec -it "$IWP-app-1" python -m identity.recover admin-synthetic; }

note "(W1) PO-010 item 2: fourth disposable integrated installation; product release, then fidlegacy (identity on Django's raw-key session engine, as reviewed in DEV-095): an identity-free installation needs no invalidation"
mkdir -p "$IWS"; chown 10001:10001 "$IWS"; chmod 0700 "$IWS"
git -C "$REPO" cat-file -e "$CTL097" 2>/dev/null || git -C "$REPO" fetch -q --no-tags --depth 1 origin "$CTL097"
git -C "$REPO" show "$CTL097:deploy/bundle/aegisctl" > "$SCR/aegisctl-dev097"
step cw init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IWPORT" --project "$IWP" --ipv4-edge 10.174.123.0/24
cp "$SCR/server.pem" "$IWH/certs/cert.pem"; cp "$SCR/server.key" "$IWH/certs/key.pem"; chown 10002:10002 "$IWH/certs/key.pem"; chmod 0400 "$IWH/certs/key.pem"
for r in "$PRODUCT" fidlegacy fidentity fidnext fidbroken; do step cw release-add "$REL/$r"; done
step cw install "$PRODUCT"
step id_ring "$IWH"
step cw update fidlegacy
step expect_in_log 'session invalidation: not needed \(identity-free at capture; no session rows now\)'
step public_identity_keys "$IWPORT" available
step idc_start "$IWP" w "${IWP}_ingress" "$IWS"
step id_issue DW "$IWS"
step iwc setup-single
step iwc sign-in --jar w-a
step iwc sign-in --jar w-b
step iwc sign-out --jar w-b
step iwc probe --jar w-a --expect 200 --n 2
step iwc probe --jar w-b --expect 401 --n 2
step w_cur_rows "registry=2 pending=0 digest=- legacy=2"
FPW=$(w_fp)

note "(W2) Store transition fidlegacy -> fidentity by aegisctl update (DEC-075 P-2, DEC-076). Attempt 1: a competing transaction holds the digest store when the invalidation runs: the invalidation fails without change, aegisctl stops (exit 4) before selecting, journal still migrating, nothing serves. Attempt 2 (resolve): crash right after the invalidation, before finalizing: nothing serves. Attempt 3 (resolve): the invalidation repeats on the never-served database and the update completes. Old, revoked and setup cookies are refused, unrelated identity state is unchanged, a fresh sign-in works"
step '=4' w_paused sessions-before-invalidate w_hold_lock update fidentity
step expect_in_log 'session invalidation required \(transition\)'
step expect_in_log 'sessions not invalidated: [A-Za-z]+; nothing was changed, retry'
step expect_in_log 'STOP_UNVERIFIED: session invalidation in .* failed \(exit 1\); nothing was selected or started'
step w_step_is "$IWH" migrating
step w_not_serving "$IWP" "$IWPORT"
step w_rows "$(w_newest "$IWP")" "registry=2 pending=0 digest=0 legacy=2"
step w_release_lock
step '=137' cwf kill:sessions-invalidated resolve
step expect_in_log 'sessions invalidated: registry=2, pending=0, digest=0, legacy=2'
step w_step_is "$IWH" migrating
step w_not_serving "$IWP" "$IWPORT"
step cw resolve
step expect_in_log 'sessions invalidated: registry=0, pending=0, digest=0, legacy=0'
step w_step_is "$IWH" none
step same_value "current release" fidentity "$(cur_of "$IWH" release)"
step public_identity_keys "$IWPORT" available
step iwc probe --jar w-a --expect 401 --n 4
step iwc probe --jar w-b --expect 401 --n 2
step iwc probe --jar admin-s1 --expect 401 --n 2
step w_cur_rows "registry=0 pending=0 digest=0 legacy=0"
step same_value "identity state (accounts, factors, codes, admission, enrolment) before / after the transition" "$FPW" "$(w_fp)"
step iwc sign-in --jar w-c
step w_cur_rows "registry=1 pending=0 digest=1 legacy=0"

note "(W3) Ordinary update fidentity -> fidnext (one expand-safe migration, same session store): no invalidation, the live session is kept"
step cw update fidnext
step expect_in_log 'session invalidation: not needed \(ordinary update; the session store is unchanged and sessions are kept\)'
step iwc probe --jar w-c --expect 200 --n 2
step w_cur_rows "registry=1 pending=0 digest=1 legacy=0"

note "(W4) UNSAFE CONTROL (isolated test only): the DEV-097 aegisctl ($CTL097, no invalidation) recovers an identity-bearing RESTORE_REQUIRED update (fidbroken: non-atomic migration commits and fails); the session restored with the backup is honoured again"
step '=3' cw update fidbroken
step expect_in_log '"decision": "RESTORE_REQUIRED"'
step cw097 recover
step iwc probe --jar w-c --expect 200 --n 2
step w_cur_rows "registry=1 pending=0 digest=1 legacy=0"

note "(W5) Restore by this aegisctl (DEC-076, ADR-034 D5): fidbroken fails again (RESTORE_REQUIRED). Recover attempt 1: a competing transaction holds the digest store of the restored database: recovery refused (exit 4, journal recovery-refused, the attempt's database kept for analysis), nothing serves. Attempt 2: a fresh restore is invalidated before cutover; the session from before the update is refused, unrelated identity state equals the backup's, a fresh sign-in works"
FPW=$(w_fp)
step '=3' cw update fidbroken
step '=4' w_paused sessions-before-invalidate w_hold_lock recover
step expect_in_log 'session invalidation required \(restore\)'
step w_step_is "$IWH" "recovery-refused refused databases: 1"
step w_not_serving "$IWP" "$IWPORT"
step w_release_lock
step cw recover
step expect_in_log 'sessions invalidated: registry=1, pending=0, digest=1, legacy=0'
step w_step_is "$IWH" none
step iwc probe --jar w-c --expect 401 --n 4
step w_cur_rows "registry=0 pending=0 digest=0 legacy=0"
step same_value "identity state before the update / after the restore" "$FPW" "$(w_fp)"
step iwc sign-in --jar w-d

note "(W6) Crash right after the invalidation of a restore, before finalizing: resolve abandons that attempt (RESTORE_REQUIRED again, exit 3) and a new recover restores and invalidates a fresh database"
step '=3' cw update fidbroken
step '=137' cwf kill:sessions-invalidated recover
step w_step_is "$IWH" recovery-gate
step w_not_serving "$IWP" "$IWPORT"
step '=3' cw resolve
step w_step_is "$IWH" restore-required
step cw recover
step expect_in_log 'session invalidation complete in .* \(restore\); every user signs in again'
step iwc probe --jar w-d --expect 401 --n 2
step iwc sign-in --jar w-e

note "(W7) Crash after selection (finalizing recorded, current release switched, not started): resolve finishes without invalidating again; nothing served before it"
step w_admission_day
step '=3' cw update fidbroken
step '=137' cwf kill:finalize-after-select recover
step w_step_is "$IWH" finalizing
step w_not_serving "$IWP" "$IWPORT"
step w_no_invalidation resolve
step iwc probe --jar w-e --expect 401 --n 2
step iwc sign-in --jar w-f

note "(W8) Crash after start: the restored release serves; a session created after the start survives resolve (no repeated invalidation, no lost post-start session)"
step '=3' cw update fidbroken
step '=137' cwf kill:finalize-after-start recover
step w_step_is "$IWH" finalizing
step iwc probe --jar w-f --expect 401 --n 2
step iwc sign-in --jar w-g
step w_no_invalidation resolve
step iwc probe --jar w-g --expect 200 --n 2
step w_cur_rows "registry=1 pending=0 digest=1 legacy=0"

note "(W9) PO-011: lost access after the restores. The approved host recovery command on a terminal (test adapter; no secret in arguments or logs) replaces password, TOTP and recovery codes and revokes every session; the old session is refused and the administrator signs in with the new credentials"
step w_host_recover
step expect_in_log 'outcome: recovered; sessions revoked at commit: 1'
step iwc probe --jar w-g --expect 401 --n 2
step iwc sign-in --jar w-h
step iwc probe --jar w-h --expect 200 --n 2
step ipsql "$IWH" "$IWP" "select action || ' ' || outcome || ' ' || count(*) from aegis.identity_securityevent group by action, outcome order by 1"
step canary_scan "$IWH" "$IWP" "$IWS"

note "(X) Unsupported rollback: fresh install of fidlegacy (no session invalidation command), update to fidbroken (RESTORE_REQUIRED); recover restores the identity-bearing backup but refuses to select it: the previous release cannot invalidate its sessions (exit 4, recovery-refused, nothing serves, refused again on retry)"
step cx init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IXPORT" --project "$IXP" --ipv4-edge 10.174.124.0/24
cp "$SCR/server.pem" "$IXH/certs/cert.pem"; cp "$SCR/server.key" "$IXH/certs/key.pem"; chown 10002:10002 "$IXH/certs/key.pem"; chmod 0400 "$IXH/certs/key.pem"
step cx release-add "$REL/fidlegacy"
step cx release-add "$REL/fidbroken"
step id_ring "$IXH"
step cx install fidlegacy
step public_identity_keys "$IXPORT" available
step '=3' cx update fidbroken
step '=4' cx recover
step expect_in_log 'REFUSED: release fidlegacy has no session invalidation command \(identity.sessions\)'
step w_step_is "$IXH" "recovery-refused refused databases: 1"
step w_not_serving "$IXP" "$IXPORT"
step '=4' cx recover
step w_step_is "$IXH" "recovery-refused refused databases: 2"
step w_not_serving "$IXP" "$IXPORT"

# --- PO-013 item 3 (F-099): refusals in aegisctl's session step on real PostgreSQL (installation Y) ---
#   Y  integrated: home-identy, port 8465, edge 10.174.125.0/24: product -> fidentity (identity-free
#      capture) -> fidnext (ordinary update) -> fidbroken (RESTORE_REQUIRED) and recover. aegisctl is
#      paused at the fault point sessions-before-check (writers stopped, database reachable, nothing
#      checked yet); the test then makes the evidence wrong in the database about to be selected:
#      contradictory session rows, an unbound update or recovery record, a missing session table.
#      Each attempt must stop before anything is selected or started, keep the journal and the
#      evidence, and a retry after the cause is removed must finish. A real browser holds a session
#      from before the restore: refused after it, while a fresh browser sign-in works.
IYH="$WORK/home-identy"; IYP="${PROJECT}identy"; IYPORT=8465; IYS="$SCR/identity-state-refusal"
cy(){ python3 "$WORK/bootstrap/aegisctl" --home "$IYH" "$@"; }
DY(){ DC "$IYH" "$IYP" "$(cur_of "$IYH" release)" "$(cur_of "$IYH" db)" "$@"; }
iyc(){ docker exec "$IYP-idc-y" python -I /c/client.py aegis.test 443 /c/ca.pem "$@" --state /state; }
# y_sql <sql>: the newest installation database of Y (the one aegisctl is about to select)
y_sql(){ docker exec "$IYP-db-1" psql -X -q -v ON_ERROR_STOP=1 -U aegis_bootstrap -d "$(w_newest "$IYP")" -Atc "$1"; }
# y_paused <point> <action> <aegisctl args...>: aegisctl (Y) paused at a fault point; <action>; resumed
y_paused(){ local point=$1 action=$2 pid rc; shift 2
  AEGIS_TEST_FAULT="stop:$point" python3 "$WORK/bootstrap/aegisctl" --home "$IYH" "$@" > "$SCR/y-paused.log" 2>&1 & pid=$!
  for _ in $(seq 900); do grep -q "TEST FAULT: stop at $point" "$SCR/y-paused.log" && break; sleep 0.2; done
  if ! grep -q "TEST FAULT: stop at $point" "$SCR/y-paused.log"; then kill -9 "$pid"; cat "$SCR/y-paused.log"; return 99; fi
  echo "aegisctl paused at $point"; "$action"; kill -CONT "$pid"; wait "$pid"; rc=$?; cat "$SCR/y-paused.log"; return "$rc"; }
# Wrong evidence, made while aegisctl is paused (each prints what it changed; counts and names only)
y_plant_row(){ y_sql "insert into aegis.django_session (session_key, session_data, expire_date) values ('y' || md5(random()::text), 'synthetic', now() + interval '1 hour') returning 'planted one django_session row in ' || current_database()"; }
y_clear_row(){ y_sql "with d as (delete from aegis.django_session returning 1) select 'removed ' || count(*) || ' django_session rows from ' || current_database() from d"; }
y_unbind_marker(){ y_sql "select record_sha256 from aegis_ops.update_marker where outcome is null" > "$SCR/y-marker.sha256"
  y_sql "update aegis_ops.update_marker set record_sha256 = repeat('0', 64) where outcome is null returning 'update marker of ' || current_database() || ' names another record'"; }
y_rebind_marker(){ y_sql "update aegis_ops.update_marker set record_sha256 = '$(cat "$SCR/y-marker.sha256")' where outcome is null returning 'update marker restored in ' || current_database()"; }
y_unbind_recovery(){ y_sql "update aegis_ops.recovery set record_sha256 = repeat('0', 64) returning 'recovery row of ' || current_database() || ' names another record'"; }
y_hide(){ y_sql "alter table aegis.$1 rename to $1_hidden; select 'renamed aegis.$1 in ' || current_database()"; }
y_show(){ y_sql "alter table aegis.$1_hidden rename to $1; select 'restored aegis.$1 in ' || current_database()"; }
y_hide_pending(){ y_hide identity_pendingsecondfactor; }
y_hide_digest(){ y_hide identity_digestsession; }
# y_evidence_keep / y_evidence_same: every evidence file aegisctl kept before (record, digest, backup,
# earlier gate results) is unchanged by a refusal; a refused attempt may only add its own gate result
y_evidence_keep(){ find "$IYH/evidence" -type f -print0 | sort -z | xargs -0 sha256sum > "$SCR/y-evidence.sha256"
  echo "evidence files kept: $(wc -l < "$SCR/y-evidence.sha256")"; }
y_evidence_same(){ sha256sum --quiet -c "$SCR/y-evidence.sha256" && echo "all $(wc -l < "$SCR/y-evidence.sha256") earlier evidence files unchanged"; }
# y_browser <state-name> sign-in | check <status>: browser-session.mjs under the browser account (F-035)
y_browser(){ local name=$1; shift
  if [ "$1" = sign-in ]; then
    python3 - "$IYS/secrets.json" "$YBRUN/creds.json" <<'PY'
import json, os, sys
a = json.load(open(sys.argv[1]))["admin"]
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
os.write(fd, json.dumps({"username": "admin-synthetic", "password": a["password"], "secret": a["secret"], "last_step": a.get("last_step")}).encode()); os.close(fd)
PY
    chown "$BUSER:" "$YBRUN/creds.json"
    ybrowser "$BROOT/node/bin/node" "$YBRUN/browser-session.mjs" "https://aegis.test:$IYPORT" 127.0.0.1 "$YSPKI" "$EXE" "$YBRUN/$name.json" sign-in "$YBRUN/creds.json"; local rc=$?
    rm -f "$YBRUN/creds.json"
    # the TOTP step the browser used: the suite's own client never uses it again (no replay)
    [ -s "$YBRUN/$name.json.step" ] && python3 - "$IYS/secrets.json" "$(cat "$YBRUN/$name.json.step")" <<'PY'
import json, sys
s = json.load(open(sys.argv[1])); a = s["admin"]; a["last_step"] = max(int(sys.argv[2]), a.get("last_step") or 0)
json.dump(s, open(sys.argv[1], "w"))
PY
    return $rc
  fi
  ybrowser "$BROOT/node/bin/node" "$YBRUN/browser-session.mjs" "https://aegis.test:$IYPORT" 127.0.0.1 "$YSPKI" "$EXE" "$YBRUN/$name.json" "$@"; }

note "(Y1) PO-013 item 3 (F-099): fifth disposable integrated installation; product release, then fidentity. Paused before the session checks, a django_session row is planted in the update's database although the record shows no identity at capture: aegisctl stops (exit 4) before selecting, journal migrating, nothing serves. Row removed, resolve completes without invalidation"
mkdir -p "$IYS"; chown 10001:10001 "$IYS"; chmod 0700 "$IYS"
step cy init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IYPORT" --project "$IYP" --ipv4-edge 10.174.125.0/24
cp "$SCR/server.pem" "$IYH/certs/cert.pem"; cp "$SCR/server.key" "$IYH/certs/key.pem"; chown 10002:10002 "$IYH/certs/key.pem"; chmod 0400 "$IYH/certs/key.pem"
for r in "$PRODUCT" fidentity fidnext fidbroken; do step cy release-add "$REL/$r"; done
step cy install "$PRODUCT"
step id_ring "$IYH"
step '=4' y_paused sessions-before-check y_plant_row update fidentity
step expect_in_log 'STOP_UNVERIFIED: the record shows no identity at capture, but .* holds session rows; nothing was selected'
step w_step_is "$IYH" migrating
step same_value "current release" "$PRODUCT" "$(cur_of "$IYH" release)"
step w_not_serving "$IYP" "$IYPORT"
step y_clear_row
step cy resolve
step expect_in_log 'session invalidation: not needed \(identity-free at capture; no session rows now\)'
step w_step_is "$IYH" none
step same_value "current release" fidentity "$(cur_of "$IYH" release)"
step public_identity_keys "$IYPORT" available
step idc_start "$IYP" y "${IYP}_ingress" "$IYS"
step id_issue DY "$IYS"
step iyc setup-single
step iyc sign-in --jar y-a
step iyc probe --jar y-a --expect 200 --n 2
if [ "${BSTATE:-unconfigured}" = run ]; then
  YBRUN=$(mktemp -d /tmp/aegis-browser-session.XXXXXX); cp "$HERE/browser-session.mjs" "$YBRUN/"; chown -R "$BUSER:" "$YBRUN"; chmod 0700 "$YBRUN"
  ybrowser(){ net_settle; setpriv --reuid="$BUSER" --regid="$(id -g "$BUSER")" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
      --reset-env env HOME="$YBRUN" NODE_PATH="$BROOT/node_modules" "$@"; }
  YSPKI=$(openssl x509 -in "$SCR/server.pem" -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64)
  note "(Y1b) Real browser (F-035 isolation): the administrator signs in in Chromium; its session works"
  step y_browser y-old sign-in
  step y_browser y-old check 200
else
  note "NOT RUN: real browser session checks of Y (no staged browser; see section 38)"
fi

note "(Y2) Ordinary update fidentity -> fidnext (same session store). Attempt 1: the update marker of the update's database names another record (wrong database or record): stop (exit 4) before anything is checked further or invalidated, journal migrating, nothing serves. Attempt 2 (resolve): the marker is right again, but identity_pendingsecondfactor, required by the record's identity.0002, is missing: stop (exit 4) although no invalidation is planned (F-099: the table check precedes the no-invalidation return). Evidence unchanged by both refusals. Attempt 3 (resolve) completes; the live session is kept"
step '=4' y_paused sessions-before-check y_unbind_marker update fidnext
step expect_in_log 'STOP_UNVERIFIED: database .* is not bound to update .*; nothing was invalidated'
step w_step_is "$IYH" migrating
step w_not_serving "$IYP" "$IYPORT"
step y_evidence_keep
step y_rebind_marker
step '=4' y_paused sessions-before-check y_hide_pending resolve
step expect_in_log "STOP_UNVERIFIED: .* lacks the session tables \['identity_pendingsecondfactor'\] its evidence requires; nothing was selected"
step w_step_is "$IYH" migrating
step w_not_serving "$IYP" "$IYPORT"
step y_evidence_same
step y_show identity_pendingsecondfactor
step cy resolve
step expect_in_log 'session invalidation: not needed \(ordinary update; the session store is unchanged and sessions are kept\)'
step w_step_is "$IYH" none
step same_value "current release" fidnext "$(cur_of "$IYH" release)"
step iyc probe --jar y-a --expect 200 --n 2

note "(Y3) Restore: fidbroken fails (RESTORE_REQUIRED). Recover attempt 1: the restored database's recovery row names another record: refused (exit 4, recovery-refused, the attempt's database kept), nothing serves. Attempt 2: the restored database lacks identity_digestsession, required by the record's identity.0005: refused the same way. Evidence unchanged by both. Attempt 3 restores a fresh database and invalidates every session before cutover: the session from before the update is refused, in the client and in the real browser; fresh sign-ins work"
step '=3' cy update fidbroken
step y_evidence_keep
step '=4' y_paused sessions-before-check y_unbind_recovery recover
step expect_in_log 'STOP_UNVERIFIED: database .* is not bound to update .*; nothing was invalidated'
step w_step_is "$IYH" "recovery-refused refused databases: 1"
step w_not_serving "$IYP" "$IYPORT"
step '=4' y_paused sessions-before-check y_hide_digest recover
step expect_in_log "STOP_UNVERIFIED: .* lacks the session tables \['identity_digestsession'\] its evidence requires; nothing was selected"
step w_step_is "$IYH" "recovery-refused refused databases: 2"
step w_not_serving "$IYP" "$IYPORT"
step y_evidence_same
step cy recover
step expect_in_log 'session invalidation complete in .* \(restore\); every user signs in again'
step w_step_is "$IYH" none
step iyc probe --jar y-a --expect 401 --n 2
if [ "${BSTATE:-unconfigured}" = run ]; then
  step y_browser y-old check 401
  step y_browser y-new sign-in
  step y_browser y-new check 200
  step ybrowser find "$YBRUN" -mindepth 1 -delete
  step rmdir "$YBRUN"
  unset -f ybrowser
fi
step iyc sign-in --jar y-b
step iyc probe --jar y-b --expect 200 --n 2
step canary_scan "$IYH" "$IYP" "$IYS"

# --- COORD-20261226-PO-001 item 4 (DEC-082): installer key ring custody on real containers (Z) ---
#   Z  integrated: home-identz, port 8466, edge 10.174.126.0/24: product -> fidentity -> fidnext ->
#      fidbroken (RESTORE_REQUIRED) and recover. Explicit creation and its interruption; layout and
#      actual UIDs (host and containers); denied services and links; pairing with the capture and its
#      interruption; evidence missing, extra, substituted under the same id, replaced or linked; a live
#      ring that is not the paired one; the verified restore interrupted at every durable boundary;
#      a legacy record (DEV-097 aegisctl) refused; the offline reset (terminal only, wrong
#      confirmation, interrupted maintenance, sessions revoked, re-enrolment) and the terminal-only
#      host recovery wrapper. Every key is a throwaway key of this disposable installation.
IZH="$WORK/home-identz"; IZP="${PROJECT}identz"; IZPORT=8466; IZS="$SCR/identity-state-custody"
ZRING="$IZH/identity/store/keyring"
cz(){ python3 "$WORK/bootstrap/aegisctl" --home "$IZH" "$@"; }
czf(){ local f=$1; shift; AEGIS_TEST_FAULT="$f" python3 "$WORK/bootstrap/aegisctl" --home "$IZH" "$@"; }
cz097(){ python3 "$SCR/aegisctl-dev097" --home "$IZH" "$@"; }
DZ(){ DC "$IZH" "$IZP" "$(cur_of "$IZH" release)" "$(cur_of "$IZH" db)" "$@"; }
izc(){ docker exec "$IZP-idc-z" python -I /c/client.py aegis.test 443 /c/ca.pem "$@" --state /state; }
# z_tree <dir>: every entry below a directory: name, type, uid, gid, mode, links, content digest prefix
# (of a key file that is its id). Names and digests only, never content.
z_tree(){ python3 - "$1" <<'PY'
import hashlib, os, stat, sys
base = sys.argv[1]
for root, dirs, files in os.walk(base):
    dirs.sort()
    for name in sorted(dirs + files):
        p = os.path.join(root, name); st = os.lstat(p)
        kind = "dir" if stat.S_ISDIR(st.st_mode) else "file" if stat.S_ISREG(st.st_mode) else "other"
        digest = hashlib.sha256(open(p, "rb").read()).hexdigest()[:16] if kind == "file" else "-"
        print(os.path.relpath(p, base), kind, st.st_uid, st.st_gid, oct(stat.S_IMODE(st.st_mode)), st.st_nlink, digest)
PY
}
# z_layout: DEC-082 item 1 on the host: identity and store root 0700, the live ring 10001 0700, keys 10001 0600
z_layout(){ python3 - "$IZH" <<'PY'
import os, stat, sys
h = sys.argv[1]
want = {"identity": (0, 0, 0o700), "identity/store": (0, 0, 0o700), "identity/store/keyring": (10001, 10001, 0o700)}
bad = []
for rel, (uid, gid, mode) in want.items():
    st = os.lstat(os.path.join(h, rel))
    got = (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode))
    print(f"{rel}: {got[0]}:{got[1]} {got[2]:o}")
    bad += [rel] if got != (uid, gid, mode) or not stat.S_ISDIR(st.st_mode) else []
ring = os.path.join(h, "identity/store/keyring")
for name in sorted(os.listdir(ring)):
    st = os.lstat(os.path.join(ring, name))
    print(f"identity/store/keyring/{name}: {st.st_uid}:{st.st_gid} {stat.S_IMODE(st.st_mode):o}")
    bad += [name] if (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) != (10001, 10001, 0o600) else []
print("PASS: custody layout" if not bad else f"FAIL: {bad}"); sys.exit(1 if bad else 0)
PY
}
# z_uids: DEC-082 item 1 with the actual IDs. The app runs as 10001, reads the ring through its read-only
# mount and cannot write it or see the store; no other container has any identity custody mount; on the
# host neither 10001 nor the proxy or database UIDs can traverse the root-only identity directory.
z_uids(){ local rc=0 u
  docker exec "$IZP-app-1" sh -c 'echo "app process: uid $(id -u) gid $(id -g)"; [ "$(id -u):$(id -g)" = 10001:10001 ]' || rc=1
  docker exec "$IZP-app-1" python -I -c 'import os; d = "/run/aegis-identity-keyring"; print("app reads the ring:", len([n for n in os.listdir(d) if n.endswith(".key")]), "key file(s)")' || rc=1
  if docker exec "$IZP-app-1" sh -c 'echo x > /run/aegis-identity-keyring/x' 2>/dev/null; then echo "UNEXPECTED: the app wrote into the ring"; rc=1; else echo "PASS: the app cannot write the ring"; fi
  if docker exec "$IZP-app-1" test -e /run/aegis-identity-store; then echo "UNEXPECTED: the store is visible"; rc=1; else echo "PASS: the store is not visible to the app"; fi
  for c in $(docker ps -aq --filter "label=com.docker.compose.project=$IZP"); do docker inspect "$c" --format '{{.Name}} {{json .Mounts}}'; done | python3 -c '
import json, sys
home = sys.argv[1]; bad = []
for line in sys.stdin:
    name, mounts = line.split(" ", 1)
    for m in json.loads(mounts):
        if m.get("Source", "").startswith(home + "/identity"):
            ok = name.endswith("-app-1") and m["Source"] == home + "/identity/store/keyring" and m["RW"] is False and m["Destination"] == "/run/aegis-identity-keyring"
            print(name, m["Source"][len(home):], "->", m["Destination"], "rw=" + str(m["RW"]), "" if ok else "DENIED")
            bad += [] if ok else [name]
print("PASS: only the app mounts identity custody material, the live ring read-only" if not bad else f"FAIL: {bad}")
sys.exit(1 if bad else 0)' "$IZH" || rc=1
  for u in 10001 10002 999; do
    if setpriv --reuid="$u" --regid="$u" --clear-groups ls "$IZH/identity" >/dev/null 2>&1; then echo "UNEXPECTED: uid $u can list identity"; rc=1
    else echo "PASS: uid $u cannot traverse $IZH/identity"; fi
  done; return $rc; }
# z_snap/z_unsnap <name>: the test's own copy of the live ring (cp -a, owners and modes kept)
z_snap(){ rm -rf "${SCR:?}/z-${1:?}"; cp -a "$ZRING" "$SCR/z-$1"; echo "live ring copied to scratch ($1)"; }
z_unsnap(){ rm -rf "${ZRING:?}"; cp -a "$SCR/z-$1" "$ZRING"; echo "live ring restored from scratch ($1)"; }
z_key(){ local f; for f in "$1"/*.key; do basename "$f"; return 0; done; }
# z_tamper <kind>: one deviation in the live ring (services stopped)
z_tamper(){ local k; k=$(z_key "$ZRING")
  case "$1" in
    symlink) mv "$ZRING/$k" "$SCR/z-moved.key"; ln -s "$SCR/z-moved.key" "$ZRING/$k" ;;
    hardlink) ln "$ZRING/$k" "$IZH/identity/z-hard" ;;
    extra) install -o 10001 -g 10001 -m 0600 /dev/null "$ZRING/extra" ;;
    mode) chmod 0640 "$ZRING/$k" ;;
    owner) chown 0:0 "$ZRING/$k" ;;
  esac; echo "live ring tampered: $1"; }
z_untamper(){ rm -f "${IZH:?}/identity/z-hard" "${SCR:?}/z-moved.key"; z_unsnap base; }
z_uid(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["update_id"])' "$IZH/state/journal.json"; }
# z_new_ring <dir> <uid> <mode>: a different, valid one-key ring (another throwaway key)
z_new_ring(){ mkdir -m 0700 "$1"; python3 - "$1" "$3" <<'PY'
import hashlib, os, sys
key = os.urandom(32); path = os.path.join(sys.argv[1], hashlib.sha256(key).hexdigest()[:16] + ".key")
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, int(sys.argv[2], 8)); os.write(fd, key); os.close(fd)
print("another valid ring with key", os.path.basename(path)[:16])
PY
  chown -R "$2:$2" "$1"; }
# z_same_key_other_content <file>: a file keeps its name (the key id) and gets other 32 bytes
z_same_key_other_content(){ chmod u+w "$1"; head -c 32 /dev/urandom > "$1"; chmod 0400 "$1"; echo "key content replaced under the same id: $(basename "$1")"; }
z_reset(){ python3 -I "$HERE/identity-host-reset.py" -- python3 "$WORK/bootstrap/aegisctl" --home "$IZH" identity keyring-reset; }
z_reset_wrong(){ python3 -I "$HERE/identity-host-reset.py" --wrong -- python3 "$WORK/bootstrap/aegisctl" --home "$IZH" identity keyring-reset; }
z_reset_fault(){ AEGIS_TEST_FAULT="$1" z_reset; }
z_host_recover(){ python3 -I "$HERE/identity-host-recovery.py" "$IZS/secrets.json" admin-synthetic -- \
  python3 "$WORK/bootstrap/aegisctl" --home "$IZH" identity recover admin-synthetic; }
z_store_owner(){ local o; o=$(stat -c '%u:%g %a' "$IZH/identity/store"); echo "store: $o (want $1)"; [ "$o" = "$1" ]; }
z_admin(){ ipsql "$IZH" "$IZP" "select 'needs_reenrolment=' || needs_reenrolment || ' devices=' || (select count(*) from aegis.identity_totpdevice) || ' codes=' || (select count(*) from aegis.identity_recoverycode where used_at is null) from aegis.identity_account where username = 'admin-synthetic'"; }
z_admin_is(){ local got; got=$(z_admin); echo "$got (want $1)"; [ "$got" = "$1" ]; }

note "(Z1) DEC-082 items 1 and 3: sixth disposable integrated installation. An identity release is refused until the ring is created explicitly (no implicit creation); init interrupted after its durable first-use record, after staging and after the rename resumes from its own record (F-104), a second init is refused; host layout and actual UIDs; only the app mounts the live ring, read-only"
mkdir -p "$IZS"; chown 10001:10001 "$IZS"; chmod 0700 "$IZS"
step cz init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IZPORT" --project "$IZP" --ipv4-edge 10.174.126.0/24
cp "$SCR/server.pem" "$IZH/certs/cert.pem"; cp "$SCR/server.key" "$IZH/certs/key.pem"; chown 10002:10002 "$IZH/certs/key.pem"; chmod 0400 "$IZH/certs/key.pem"
for r in "$PRODUCT" fidentity fidnext fidbroken; do step cz release-add "$REL/$r"; done
step cz install "$PRODUCT"
step '=5' cz update fidentity
step expect_in_log 'release fidentity needs the identity key ring, which is not usable \(missing\); nothing was started'
step '!0' test -e "$ZRING"
step same_value "current release" "$PRODUCT" "$(cur_of "$IZH" release)"
step '=137' czf kill:ring-init-recorded identity init
step '!0' test -e "$ZRING"
step '=137' czf kill:ring-init-staged identity init
step '!0' test -e "$ZRING"
step '=137' czf kill:ring-init-renamed identity init
step expect_in_log 'resuming an interrupted initialisation'
step test -d "$ZRING"
step cz identity init
step expect_in_log 'completing an interrupted initialisation \(the ring is in place\)'
step expect_in_log 'identity key ring created at '
step '=5' cz identity init
step expect_in_log 'a key ring exists at .*; nothing changed'
step z_layout
step z_snap base
step cz update fidentity
step z_uids
step idc_start "$IZP" z "${IZP}_ingress" "$IZS"
step id_issue DZ "$IZS"
step izc setup-single
step izc sign-in --jar z-a
step cz identity keyring-check
step expect_in_log 'database check: keyring: usable'
step expect_in_log 'database check: devices: 1 opened 1'
step same_value "live ring unchanged by keyring-check" "$(z_tree "$SCR/z-base")" "$(z_tree "$ZRING")"

note "(Z2) Denied links and deviations: with any of them in the live ring nothing that serves identity starts (exit 5, named condition, no key material); the intact ring starts again"
step cz stop
for kind in symlink hardlink extra mode owner; do
  step z_tamper "$kind"
  step '=5' cz start
  step w_not_serving "$IZP" "$IZPORT"
  step z_untamper
done
step expect_in_log "needs the identity key ring, which is not usable \('[0-9a-f]{16}\.key': not a regular file \(link or other\)\)"
step expect_in_log "needs the identity key ring, which is not usable \('[0-9a-f]{16}\.key': has another hard link\)"
step expect_in_log "needs the identity key ring, which is not usable \(unexpected entry 'extra'\)"
step expect_in_log "needs the identity key ring, which is not usable \('[0-9a-f]{16}\.key': not 10001:10001 0600 or 0400\)"
step cz start
step izc probe --jar z-a --expect 200 --n 2

note "(Z3) DEC-082 item 2: pairing with the update capture. A crash right after the ring copy aborts the update (resolve restarts the previous release); the next update pairs the complete key set, digests and selector, root-only 0700/0400 in the update's evidence"
step '=137' czf kill:ring-captured update fidnext
step w_step_is "$IZH" capturing
step '=2' cz resolve
step same_value "current release" fidentity "$(cur_of "$IZH" release)"
step cz update fidnext
step expect_in_log 'key ring paired with the capture: keys [0-9a-f]{16}, active [0-9a-f]{16}'
step izc probe --jar z-a --expect 200 --n 2

note "(Z4) Recovery refuses an evidence ring that is not exactly the paired one, before anything is selected or changed: an extra entry, a missing key, another key under the same id, a different valid ring, a link instead of the directory. The journal stays restore-required, nothing serves, the evidence is never consumed"
step '=3' cz update fidbroken
ZU=$(z_uid); ZE="$IZH/evidence/$ZU/keyring"; ZK=$(z_key "$ZE")
step z_tree "$ZE"
ZEV=$(z_tree "$ZE")
install -o 0 -g 0 -m 0400 /dev/null "$ZE/extra"
step '=4' cz recover
step expect_in_log "REFUSED: the key ring paired with this backup is not intact \(unexpected entry 'extra'\); nothing changed"
rm -f "${ZE:?}/extra"
mv "$ZE/$ZK" "$SCR/z-evidence.key"
step '=4' cz recover
step expect_in_log 'REFUSED: the key ring paired with this backup is not intact \(no key\); nothing changed'
cp -a "$SCR/z-evidence.key" "$ZE/$ZK"
step z_same_key_other_content "$ZE/$ZK"
step '=4' cz recover
step expect_in_log "REFUSED: the key ring paired with this backup is not intact \('[0-9a-f]{16}\.key': not a valid key for its id\); nothing changed"
rm -f "${ZE:?}/${ZK:?}"; mv "$SCR/z-evidence.key" "$ZE/$ZK"
mv "$ZE" "$SCR/z-evidence-dir"
step z_new_ring "$ZE" 0 0400
step '=4' cz recover
step expect_in_log 'REFUSED: the evidence key ring differs from the ring the record pairs; nothing changed'
rm -rf "${ZE:?}"; ln -s "$ZRING" "$ZE"
step '=4' cz recover
step expect_in_log 'REFUSED: the key ring paired with this backup is not intact \(not a directory \(a link or a file\)\); nothing changed'
rm -f "${ZE:?}"; mv "$SCR/z-evidence-dir" "$ZE"
step same_value "evidence ring as captured" "$ZEV" "$(z_tree "$ZE")"
step w_step_is "$IZH" "restore-required refused databases: 0"
step w_not_serving "$IZP" "$IZPORT"

note "(Z5) The live ring is not the paired ring (lost and replaced by another key): recover stops with no change and names both key sets; no restoration by id. --restore-keyring restores the paired ring through a verified staged copy, interrupted after staging, after the live ring was set aside and after installing (each followed by resolve); the restored database is proven to open every sealed secret with it before cutover. The replaced ring is kept under identity/retained; the evidence copy is unchanged"
mv "$ZRING" "$SCR/z-live-paired"
step z_new_ring "$ZRING" 10001 0600
ZOTHER=$(z_tree "$ZRING")
step '=4' cz recover
step expect_in_log 'STOP_UNVERIFIED: the live key ring \(keys [0-9a-f]{16}, active [0-9a-f]{16}\) is not the ring paired with this backup \(keys [0-9a-f]{16}, active [0-9a-f]{16}\); nothing changed'
step same_value "replacement ring untouched" "$ZOTHER" "$(z_tree "$ZRING")"
step '=137' czf kill:ring-staged recover --restore-keyring
step w_step_is "$IZH" ring-restoring
step w_not_serving "$IZP" "$IZPORT"
step '=3' cz resolve
step '=137' czf kill:ring-superseded recover
step '!0' test -e "$ZRING"
step w_not_serving "$IZP" "$IZPORT"
step '=3' cz resolve
step '=137' czf kill:ring-installed recover
step '=3' cz resolve
step cz recover
step expect_in_log 'ring check: keyring: usable'
step expect_in_log 'ring check: devices: 1 opened 1'
step expect_in_log 'session invalidation complete in .* \(restore\); every user signs in again'
step w_step_is "$IZH" none
step same_value "live ring equals the paired ring" "$(z_tree "$SCR/z-live-paired")" "$(z_tree "$ZRING")"
step same_value "replaced ring kept in identity/retained" "$ZOTHER" "$(z_tree "$IZH/identity/retained/superseded-$ZU")"
step same_value "evidence ring as captured" "$ZEV" "$(z_tree "$ZE")"
step z_layout
step izc probe --jar z-a --expect 401 --n 2
step izc sign-in --jar z-b
rm -rf "${SCR:?}/z-live-paired"

note "(Z6) Legacy record: an identity-bearing update captured by the DEV-097 aegisctl (no pairing) cannot be recovered by this aegisctl, which never infers identity from a missing field and restores no ring by id: exit 4, nothing changed. The old tool finishes it (isolated test control)"
step '=3' cz097 update fidbroken
step '=4' cz recover
step expect_in_log 'STOP_UNVERIFIED: legacy update record without a key ring pairing, but identity was applied at capture'
step w_step_is "$IZH" "restore-required refused databases: 0"
step w_not_serving "$IZP" "$IZPORT"
step cz097 recover
step w_step_is "$IZH" none

note "(Z7) Offline key ring reset (ADR-034 D9 through aegisctl): refused without a terminal; a wrong typed confirmation changes nothing; a usable ring is never reset. The key is then lost (moved away by the test): nothing starts. The reset, interrupted with the store opened, leaves every other command refused until it is run again; then every credential and session is revoked, a new key is active, the old ring is retained, and the administrator re-enrols through the terminal-only host recovery wrapper"
step izc sign-in --jar z-c
step '=5' cz identity keyring-reset < /dev/null
step expect_in_log 'keyring-reset needs a terminal on stdin and stdout'
step '=5' cz identity recover admin-synthetic < /dev/null
step expect_in_log 'identity recover needs a terminal on stdin and stdout'
FPZ=$(identity_fp "$IZH" "$IZP")
step '=5' z_reset_wrong
step expect_in_log 'outcome: not changed'
step same_value "identity state after a wrong confirmation" "$FPZ" "$(identity_fp "$IZH" "$IZP")"
step izc probe --jar z-c --expect 200 --n 2
ZOLD=$(z_key "$ZRING")
step '=5' z_reset
step expect_in_log 'outcome: not changed \(ring-usable\)'
mv "$ZRING/$ZOLD" "$SCR/z-lost.key"
step '=5' cz start
step expect_in_log "needs the identity key ring, which is not usable \(no key\)"
step '=137' z_reset_fault kill:reset-store-opened
step z_store_owner "10001:10001 700"
step '=5' cz start
step expect_in_log 'identity key ring maintenance is open'
step z_reset
step expect_in_log 'outcome: key ring reset; accounts to re-enrol: 1; sessions revoked: [1-9]'
step expect_in_log 'key ring reset complete; every account re-enrols'
step z_store_owner "0:0 700"
step '!0' test -e "$IZH/state/identity-maintenance.json"
step z_layout
step '!0' test -e "$ZRING/$ZOLD"
step izc probe --jar z-c --expect 401 --n 2
step z_admin_is "needs_reenrolment=true devices=0 codes=0"
step cz identity keyring-check
step expect_in_log 'retained: store/\.keyring\.retired-kr1-[0-9a-f]{32} \(dir, uid 10001, mode 700\)'
step expect_in_log "retained: retained/superseded-$ZU \(dir, uid 10001, mode 700\)"
step expect_in_log "evidence $ZU: paired ring intact, keys [0-9a-f]{16}, active [0-9a-f]{16}, equals live ring: no"
step z_host_recover
step expect_in_log 'outcome: recovered'
step z_admin_is "needs_reenrolment=false devices=1 codes=10"
step izc sign-in --jar z-d
step izc probe --jar z-d --expect 200 --n 2
step canary_scan "$IZH" "$IZP" "$IZS"

# --- COORD-20261226-PO-002 F-103/F-104: custody parents, maintenance binding, first use (Z8, Z9) ---
# z_writer: the app container's identity and start time (a restart changes it)
z_writer(){ docker inspect -f '{{.Id}} {{.State.StartedAt}} {{.State.Status}}' "$IZP-app-1"; }
# z_outside: the custody tree, the evidence tree and the state directory listing (names, owners,
# modes, digest prefixes; never content)
z_outside(){ z_tree "$IZH/identity"; z_tree "$IZH/evidence"; find "$IZH/state" -mindepth 1 -maxdepth 1 -printf '%P %U:%G %m %s\n' | sort; }
# z_parent / z_unparent <kind>: one invalid custody parent, and its exact reversal
z_parent(){ case "$1" in
    store-mode) chmod 0755 "$IZH/identity/store" ;;
    store-owner) chown 10001:10001 "$IZH/identity/store" ;;
    identity-mode) chmod 0750 "$IZH/identity" ;;
    identity-owner) chown 10002:10002 "$IZH/identity" ;;
    identity-link) mv "$IZH/identity" "$IZH/identity-real"; ln -s identity-real "$IZH/identity" ;;
    store-link) mv "$IZH/identity/store" "$IZH/identity/store-real"; ln -s store-real "$IZH/identity/store" ;;
    store-file) mv "$IZH/identity/store" "$IZH/identity/store-real"; install -o 0 -g 0 -m 0700 /dev/null "$IZH/identity/store" ;;
  esac; echo "custody parent made invalid: $1"; }
z_unparent(){ case "$1" in
    store-mode) chmod 0700 "$IZH/identity/store" ;;
    store-owner) chown 0:0 "$IZH/identity/store" ;;
    identity-mode) chmod 0700 "$IZH/identity" ;;
    identity-owner) chown 0:0 "$IZH/identity" ;;
    identity-link) rm "${IZH:?}/identity"; mv "$IZH/identity-real" "$IZH/identity" ;;
    store-link|store-file) rm "${IZH:?}/identity/store"; mv "$IZH/identity/store-real" "$IZH/identity/store" ;;
  esac; echo "custody parent restored: $1"; }
# z_json_set <file> <key> <value>: change one field of a root-owned JSON record in place (test control)
z_json_set(){ python3 - "$@" <<'PY'
import json, os, sys
path, key, value = sys.argv[1:4]
data = json.load(open(path)); data[key] = value
fd = os.open(path, os.O_WRONLY | os.O_TRUNC); os.write(fd, json.dumps(data).encode()); os.close(fd)
print(f"{os.path.basename(path)}: {key} set")
PY
}
z_maint_bad(){ install -m 0600 /dev/null "$IZH/state/identity-maintenance.json"
  printf '{"format": "aegis-identity-maintenance/1", "operation": "keyring-reset", "installation": "%s", "release": "fidentity", "image": "sha256:%064d", "db": "aegis_rforeign"}' \
    "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["id"])' "$IZH/state/installation.json")" 0 > "$IZH/state/identity-maintenance.json"
  echo "a stale maintenance record (another release's database)"; }

note "(Z8) F-103 (PO-002): every invalid custody parent (mode, owner, a link, a file instead of the directory) refuses reset, check, start and init before any write, owner change or mount: exit 5 naming the parent, the custody and evidence trees and the state directory unchanged, the running writer neither stopped nor restarted; after the exact reversal the same commands work (safe retry). A stale or foreign maintenance record is never resumed. An interrupted reset is resumed only with its own record (installation, release, image, database) and its pinned store; a changed record or parent refuses with the store still owned by the runtime user and nothing run"
ZW=$(z_writer); ZT=$(z_outside)
for kind in store-mode store-owner identity-mode identity-owner identity-link store-link store-file; do
  step z_parent "$kind"
  step '=5' z_reset
  step expect_in_log 'identity custody directory refused: '
  step '!0' cz identity keyring-check
  step expect_in_log 'identity custody: '
  step '=5' cz start
  step expect_in_log 'identity custody refused: '
  step z_unparent "$kind"
  step same_value "custody, evidence and state unchanged ($kind)" "$ZT" "$(z_outside)"
  step same_value "writer neither stopped nor restarted ($kind)" "$ZW" "$(z_writer)"
done
step cz identity keyring-check
step izc probe --jar z-d --expect 200 --n 2
step z_maint_bad
ZT=$(z_outside)
step '=5' z_reset
step expect_in_log 'is not this installation.s key ring reset .* \(stale or foreign\); nothing changed'
step z_store_owner "0:0 700"
step same_value "a stale maintenance record changes nothing" "$ZT" "$(z_outside)"
step same_value "writer untouched by a stale record" "$ZW" "$(z_writer)"
rm -f "${IZH:?}/state/identity-maintenance.json"; echo "stale record removed after inspection (test control)"
ZNEW=$(z_key "$ZRING")
mv "$ZRING/$ZNEW" "$SCR/z-lost2.key"
step '=137' z_reset_fault kill:reset-store-opened
step z_store_owner "10001:10001 700"
cp -p "$IZH/state/identity-maintenance.json" "$SCR/z-maint.json"
for field in db release installation image; do
  step z_json_set "$IZH/state/identity-maintenance.json" "$field" "foreign"
  ZT=$(z_outside)
  step '=5' z_reset
  step expect_in_log 'stale or foreign'
  step z_store_owner "10001:10001 700"
  step same_value "a changed record ($field) changes nothing" "$ZT" "$(z_outside)"
  cp -p "$SCR/z-maint.json" "$IZH/state/identity-maintenance.json"
done
step z_parent identity-mode
step '=5' z_reset
step expect_in_log 'identity custody directory refused: identity is not 0:0 0700'
step z_store_owner "10001:10001 700"
step z_unparent identity-mode
step z_reset
step expect_in_log 'outcome: key ring reset; accounts to re-enrol: 1; sessions revoked: [0-9]+'
step z_store_owner "0:0 700"
step '!0' test -e "$IZH/state/identity-maintenance.json"
step z_layout
step cz identity keyring-check
step expect_in_log 'custody record: established, key [0-9a-f]{16}, by keyring-reset'
step z_admin_is "needs_reenrolment=true devices=0 codes=0"

note "(Z9) F-104 (PO-002): an installation whose ring was established cannot initialise a new one after a loss (restore or confirmed reset only); without its custody record the installation's own history (identity captured by updates, the selected release serves identity) refuses the same way, and a record of another installation is ambiguous; nothing is created in any case. Legitimate first use and its interruptions are Z1 and U"
step cz stop
mv "$ZRING" "$SCR/z-ring-away"
step '=5' cz identity init
step expect_in_log 'was established .* and is missing now; init never re-creates keys after a loss'
step '!0' test -e "$ZRING"
mv "$IZH/state/identity-custody.json" "$SCR/z-custody.json"
step '=5' cz identity init
step expect_in_log 'has used identity \(.*captured identity.*serves identity\) but has no key ring custody record'
step '!0' test -e "$ZRING"
step '!0' test -e "$IZH/state/identity-custody.json"
cp -p "$SCR/z-custody.json" "$IZH/state/identity-custody.json"
step z_json_set "$IZH/state/identity-custody.json" installation "0000000000000000000000000000000a"
step '=5' cz identity init
step expect_in_log 'not this installation.s key ring custody record \(ambiguous history\)'
step '!0' test -e "$ZRING"
mv "$SCR/z-custody.json" "$IZH/state/identity-custody.json"; mv "$SCR/z-ring-away" "$ZRING"; echo "record and ring put back (test control)"
step cz start
step cz identity keyring-check
step izc probe --jar z-d --expect 401 --n 2
rm -f "${SCR:?}/aegisctl-dev097" "${SCR:?}/z-lost.key" "${SCR:?}/z-lost2.key" "${SCR:?}/z-maint.json"; rm -rf "${SCR:?}/z-base"

# --- DEC-083: the candidate in a real browser (installation U) -------------------------------------
IUH="$WORK/home-identu"; IUP="${PROJECT}identu"; IUPORT=8467; IUS="$SCR/identity-state-ui"
cu(){ python3 "$WORK/bootstrap/aegisctl" --home "$IUH" "$@"; }
cuf(){ local f=$1; shift; AEGIS_TEST_FAULT="$f" python3 "$WORK/bootstrap/aegisctl" --home "$IUH" "$@"; }
DU(){ DC "$IUH" "$IUP" "$(cur_of "$IUH" release)" "$(cur_of "$IUH" db)" "$@"; }
# u_token <file>: `aegisctl identity setup-token` on a terminal (test adapter, token redacted in the log)
u_token(){ python3 -I "$HERE/identity-setup-token.py" "$1" -- python3 "$WORK/bootstrap/aegisctl" --home "$IUH" identity setup-token --ttl-hours 2; }
# u_admission_day: as w_admission_day, for U (its sign-ins across the source policy, recovery and
# post-recovery phases exceed one 15-minute budget of the administrator's account). Counts only.
u_admission_day(){ ipsql "$IUH" "$IUP" "with b as (update aegis.identity_admissionbudget set window_start = window_start - interval '1 day' returning 1),
  c as (update aegis.identity_admissioncounter set window_start = window_start - interval '1 day' returning 1)
  select 'admission windows moved back one day: budgets ' || (select count(*) from b) || ', counters ' || (select count(*) from c)"; }
# u_subnet <family 4|6>: the ingress subnet of U (where the published port's connections come from)
u_subnet(){ docker network inspect "${IUP}_ingress" --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}' | tr ' ' '\n' | grep -E "$([ "$1" = 6 ] && echo : || echo '^[0-9.]+/')" | head -1; }
note "(U) DEC-083: seventh disposable integrated installation, dual stack (127.0.0.1 and [::1]), its own account budget. The actual product build with the candidate shell (deploy/candidate/build-candidate.sh), installed by the real installer: the product release, then aegisctl identity init and aegisctl update candidate; setup token from aegisctl identity setup-token on a terminal; the candidate's routed /setup, /sign-in and shell in a real browser with nothing intercepted; source policy through aegisctl over IPv4 and IPv6; recovery-code sign-in; an identity-bearing update that fails and is recovered; throttling last. Every observed response goes to the parity check (P)"
UCAND=${AEGIS_TEST_IDENTITY_CANDIDATE_DIST:-}
if [ "${BSTATE:-unconfigured}" = run ] && [ -n "$UCAND" ] && [ -f "$UCAND/index.html" ]; then
  mkdir -p "$IUS"; chown 10001:10001 "$IUS"; chmod 0700 "$IUS"
  # Dual stack unless the run disables IPv6 (AEGIS_TEST_IPV6=0: the IPv6 steps are recorded NOT RUN)
  if [ "${AEGIS_TEST_IPV6:-1}" = 1 ]; then U6=1; U6ADDR=::1; else U6=0; U6ADDR=127.0.0.1; fi
  if [ "$U6" = 1 ]; then
    step cu init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IUPORT" \
      --ipv6 --https-bind6 ::1 --project "$IUP" --ipv4-edge 10.174.127.0/24 --ipv6-edge "fd00:ae97:${RUN_ID:0:4}:2::/64"
    sed -i "s/^AEGIS_IPV6=1/AEGIS_IPV6=1\nAEGIS_IPV6_BACKEND=fd00:ae97:${RUN_ID:0:4}:1::\/64\nAEGIS_IPV6_INGRESS=fd00:ae97:${RUN_ID:0:4}:3::\/64/" "$IUH/config/aegis.env"
  else
    note "NOT RUN (AEGIS_TEST_IPV6=0): installation U is IPv4 only; its IPv6 steps are recorded as not run"
    step '~' false
    step cu init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IUPORT" \
      --project "$IUP" --ipv4-edge 10.174.127.0/24
  fi
  cp "$SCR/server.pem" "$IUH/certs/cert.pem"; cp "$SCR/server.key" "$IUH/certs/key.pem"; chown 10002:10002 "$IUH/certs/key.pem"; chmod 0400 "$IUH/certs/key.pem"
  for r in "$PRODUCT" candidate fidbroken; do step cu release-add "$REL/$r"; done
  step cu install "$PRODUCT"
  step cu identity init
  note "(U1) Interruption: aegisctl update candidate killed at the locked migration; nothing serves and start is refused while the update is open; recover is refused (rollback limit: a restore serves only an update whose gate decided RESTORE_REQUIRED); resolve finds no migration applied (gate PREVIOUS_EXACT) and restarts the product release (exit 2); the update is then run again and completes"
  step '=137' cuf kill:migrating update candidate
  step '=5' cu start
  step '=5' cu recover
  step '=2' cu resolve
  step same_value "current release" "$PRODUCT" "$(cur_of "$IUH" release)"
  step meta_rev5 "$IUPORT"
  step cu update candidate
  step docker inspect "$IUP-app-1" --format 'candidate app: {{index .Config.Labels "org.aegis.candidate"}} version={{index .Config.Labels "org.opencontainers.image.version"}}'
  step public_identity_keys "$IUPORT" available
  note "(U2) Setup token from the installer on a terminal only: refused without one (nothing issued); issued, then replaced by a second run (the first is kept only for the browser's refusal check)"
  step '=5' cu identity setup-token
  UBRUN=$(mktemp -d /tmp/aegis-browser-ui.XXXXXX); cp "$HERE/browser-identity-ui.mjs" "$UBRUN/"
  step u_token "$UBRUN/setup-token-replaced"
  step u_token "$UBRUN/setup-token"
  install -m 0600 "$UBRUN/setup-token" "$IUS/setup-token"   # the canary scan's copy (private state)
  python3 -I - "$REPO/frontend/src/i18n/locales/en.json" "$UBRUN/en.json" "$REPO/frontend/src/candidate/locales/en.json" "$UBRUN/candidate-en.json" <<'PY'
import json, sys
for src, dst in zip(sys.argv[1::2], sys.argv[2::2]):
    json.dump(json.load(open(src, encoding="utf-8")), open(dst, "w", encoding="utf-8"))
PY
  chown -R "$BUSER:" "$UBRUN"; chmod 0700 "$UBRUN"; chmod 0600 "$UBRUN"/setup-token*
  USPKI=$(openssl x509 -in "$SCR/server.pem" -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64)
  ubrowser(){ net_settle; setpriv --reuid="$BUSER" --regid="$(id -g "$BUSER")" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
      --reset-env env HOME="$UBRUN" NODE_PATH="$BROOT/node_modules" "$BROOT/node/bin/node" "$UBRUN/browser-identity-ui.mjs" "$1" \
      "https://aegis.test:$IUPORT" "${2:-127.0.0.1}" "$USPKI" "$EXE" "$UBRUN" candidate; }
  note "(U3) Setup in the browser over IPv4: the shell's route guard leads to /setup; the replaced token is refused; wrong token, common password, wrong code (each a translated, announced error), then the first administrator; recovery codes shown once; continue to the shell; nothing stored by the client; CSRF rotation; sign-out revokes the cookie"
  step ubrowser setup
  rm -f "${UBRUN:?}/setup-token" "${UBRUN:?}/setup-token-replaced"
  note "(U4) Sign-in in the browser: route guards (/setup leads to /sign-in, signed in /sign-in leads to the shell); a stale CSRF token gives csrf-failed; keyboard-only password and code; token rotation; sign-out revokes the cookie"
  step ubrowser sign-in
  note "(U4) Setup complete: aegisctl identity setup-token is refused (exit 3, nothing issued)"
  step '=3' u_token "$SCR/u-token-after"
  step test ! -e "$SCR/u-token-after"
  if [ "$VARIANT" = system ]; then
    note "(U4) F-105 (DEC-084): SQLite FTS5 and Kerberos KDB applicability in the running candidate app after the browser phases (the exact image of this installation; positive controls)"
    step f105_running "$IUP-app-1"
  else
    note "NOT RUN (binary variant): the F-105 probes need the Debian libpq5 closure of the system variant"; step '~' false
  fi
  U4NET=$(u_subnet 4); U6NET=$(u_subnet 6)
  note "(U5) Source policy through aegisctl: 192.0.2.1/32 (TEST-NET-1) excludes the browser over IPv4 and IPv6; then the IPv6 ingress subnet ($U6NET) admits [::1] and still refuses 127.0.0.1; then the IPv4 ingress subnet ($U4NET) the reverse; cleared"
  step cu identity source-policy --set 192.0.2.1/32
  step cu start
  step public_identity_keys "$IUPORT" available
  step ubrowser denied 127.0.0.1
  if [ "$U6" = 1 ]; then
    step ubrowser denied ::1
    step cu identity source-policy --set "$U6NET"
    step cu start
    step ubrowser allowed ::1
    step ubrowser denied 127.0.0.1
  fi
  step cu identity source-policy --set "$U4NET"
  step cu start
  step u_admission_day
  step ubrowser allowed 127.0.0.1
  [ "$U6" = 0 ] || step ubrowser denied ::1
  step cu identity source-policy --clear
  step cu start
  step cu identity source-policy
  step public_identity_keys "$IUPORT" available
  note "(U6) Recovery in the browser: a recovery code signs in to TOTP re-enrolment only, a new secret (manual entry, no QR code) and new codes, the replaced authenticator is refused, the new one signs in; sign-out revokes the cookie"
  step u_admission_day
  step ubrowser recovery
  note "(U7) Upgrade and recovery limits: an identity-bearing update to fidbroken fails (RESTORE_REQUIRED, exit 3); aegisctl recover restores the candidate's pre-update backup and key ring pairing and invalidates sessions before serving; sign-in (over IPv6 when dual stack) works afterwards; an update back to the product release is refused by the migration gate and the candidate keeps serving"
  step '=3' cu update fidbroken
  step cu recover
  step cu identity keyring-check
  step cu status
  step public_identity_keys "$IUPORT" available
  step u_admission_day
  step ubrowser allowed "$U6ADDR"
  step '!0' cu update "$PRODUCT"
  step cu status
  step public_identity_keys "$IUPORT" available
  note "(U8) Throttling last (an unknown account): 429 with Retry-After, the wait shown as a translated, announced message"
  step ubrowser throttle
  install -m 0600 "$UBRUN/ui-observations.jsonl" "$IUS/observations.jsonl"
  install -m 0600 "$UBRUN/ui-secrets.json" "$IUS/secrets.json"
  step bash -c "for i in \$(seq 30); do pgrep -u '$BUSER' >/dev/null || { echo \"no process of $BUSER after \$i check(s)\"; exit 0; }; sleep 0.5; done; pgrep -u '$BUSER' -l; exit 1"
  step canary_scan "$IUH" "$IUP" "$IUS"
  if [ "$VARIANT" = system ]; then
    note "(U9) F-105 (DEC-084): SBOM, raw scan and gate of the EXACT candidate image this installation ran (section 90's app-candidate is the product app plus the frontend inventory, not this image). Expected: the gate fails only on the three F-076 OpenSSL rows (WP-010); the SQLite FTS5 and Kerberos KDB rows are covered by their dispositions"
    UCID=$(docker inspect "$IUP-app-1" --format '{{.Image}}')
    UBASE=$(sed -n 's/^ARG BASE=//p' "$REPO/deploy/image/Dockerfile")
    UART="aegis-app/base=$UBASE;libpq5=$(cat "$REPO/deploy/image/libpq5.version");image=$UCID"
    step docker image inspect "$UCID" --format 'id={{.Id}} platform={{.Os}}/{{.Architecture}} candidate={{index .Config.Labels "org.aegis.candidate"}} version={{index .Config.Labels "org.opencontainers.image.version"}}'
    step docker pull -q "$UBASE"
    step docker save -o "$SCR/u-base.tar" "$UBASE"
    step docker save -o "$SCR/u-candidate.tar" "$UCID"
    step docker run --rm --network none -v "$SCR:/work" "$SYFT_IMAGE" "docker-archive:/work/u-base.tar" -o "cyclonedx-json=/work/u-base.cdx.json"
    step docker run --rm --network none -v "$SCR:/work" "$SYFT_IMAGE" "docker-archive:/work/u-candidate.tar" -o "cyclonedx-json=/work/u-candidate.cdx.json" -o "syft-table=/work/u-candidate.syft.txt"
    step timeout 900 docker run --rm -v "$SCR:/work" "$GRYPE_IMAGE" "sbom:/work/u-candidate.cdx.json" -o json --file "/work/u-candidate.grype.json"
    cp "$SCR/u-candidate.cdx.json" "$SCR/u-candidate.syft.txt" "$SCR/u-candidate.grype.json" "$LOGS/" 2>/dev/null
    step sha256sum "$LOGS/u-candidate.cdx.json" "$LOGS/u-candidate.grype.json"
    step python3 -c "import json,sys;d=json.load(open(sys.argv[1]));db=d['descriptor']['db'];print(len(d['matches']),'matches in the raw report; scanner',d['descriptor'].get('version'),'database built',db.get('built') or db.get('status',{}).get('built'))" "$SCR/u-candidate.grype.json"
    step '=1' bash -c "python3 '$REPO/deploy/security/check-scan.py' '$SCR/u-candidate.grype.json' '$REPO/deploy/security/vulnerability-dispositions.json' '$UART' '$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')' system '$SCR/u-base.cdx.json' > '$SCR/u-candidate.gate.txt'; rc=\$?; cat '$SCR/u-candidate.gate.txt'; exit \$rc"
    step python3 - "$SCR/u-candidate.gate.txt" <<'PY'
import sys
rows = [" ".join(l.split()) for l in open(sys.argv[1]) if l.startswith(("High ", "Critical "))]
missing = sorted(r for r in rows if r.endswith("disposition=MISSING"))
f076 = sorted(f"High CVE-2026-120664 {p} 3.5.10-1~deb13u1 type=deb fix=wont-fix disposition=MISSING"
              for p in ("libssl3t64", "openssl", "openssl-provider-legacy"))
f105 = [r for r in rows if r.split()[1] in ("CVE-2026-159452", "CVE-2026-144715")]
print(len(rows), "Critical/High rows;", len(missing), "without disposition:", missing)
print("F-105 rows:", f105)
assert missing == f076, "only the three F-076 OpenSSL rows may lack a disposition"
assert len(f105) == 5 and all(r.endswith("disposition=not-applicable") for r in f105), "the five F-105 rows, each covered"
print("PASS: the exact candidate image fails only on the F-076 rows; the five F-105 rows are covered")
PY
    rm -f "${SCR:?}/u-base.tar" "${SCR:?}/u-candidate.tar"
  else
    note "NOT RUN (binary variant): the candidate image scan is gated for the system variant only"; step '~' false
  fi
  step find "$UBRUN" -mindepth 1 -delete
  step rmdir "$UBRUN"
  unset -f ubrowser
  step DU --profile jobs down -v --remove-orphans
  step net_rm "$IUH"
else
  note "NOT RUN: the browser runtime of section 38 (AEGIS_TEST_BROWSER_ROOT/USER) or the candidate shell (AEGIS_TEST_IDENTITY_CANDIDATE_DIST) is not available in this run"
  step '~' false
  mkdir -p "$IUS"; : > "$IUS/observations.jsonl"
fi

# --- F-106 (DEC-084): fresh identity-enabled installations without a prior product install (F and G) -
# no_project_containers <project>: nothing of the installation was created (refusals before anything starts)
no_project_containers(){ local n; n=$(docker ps -aq --filter "label=com.docker.compose.project=$1" | wc -l); echo "containers of $1: $n"; [ "$n" = 0 ]; }
IFH="$WORK/home-identf"; IFP="${PROJECT}identf"; IFPORT=8468; IFS_="$SCR/identity-state-fresh"
cf(){ python3 "$WORK/bootstrap/aegisctl" --home "$IFH" "$@"; }
cff(){ local f=$1; shift; AEGIS_TEST_FAULT="$f" python3 "$WORK/bootstrap/aegisctl" --home "$IFH" "$@"; }
DF(){ DC "$IFH" "$IFP" "$(cur_of "$IFH" release)" "$(cur_of "$IFH" db)" "$@"; }
fdc(){ local name=$1; shift; docker exec "$IFP-idc-$name" python -I /c/client.py aegis.test 443 /c/ca.pem "$@" --state /state; }
f_token(){ python3 -I "$HERE/identity-setup-token.py" "$1" -- python3 "$WORK/bootstrap/aegisctl" --home "$IFH" identity setup-token --ttl-hours 2; }
note "(F) F-106 (DEC-084): eighth disposable integrated installation, created EMPTY with the DEC-083 candidate as its first and only release (no product install before it): custody bootstrap, interruptions with retry, installer setup token with replacement, setup race, MFA, revocation and unauthorised refusals over HTTPS from client containers; every observed response goes to the parity check (P)"
mkdir -p "$IFS_"; chown 10001:10001 "$IFS_"; chmod 0700 "$IFS_"
step cf init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IFPORT" --project "$IFP" --ipv4-edge 10.174.128.0/24
cp "$SCR/server.pem" "$IFH/certs/cert.pem"; cp "$SCR/server.key" "$IFH/certs/key.pem"; chown 10002:10002 "$IFH/certs/key.pem"; chmod 0400 "$IFH/certs/key.pem"
step cf release-add "$REL/candidate"
step bash -c "ls '$IFH/releases'"
note "(F1) Custody bootstrap is required first: install of the identity release without a key ring is refused before the database, a migration or a selection (exit 5); nothing of the installation exists afterwards"
step '=5' cf install candidate
step test ! -e "$IFH/state/current.json"
step no_project_containers "$IFP"
note "(F1) aegisctl identity init interrupted after staging the new ring (crash): install is still refused, then init resumes its own record and completes; keyring-check verifies the ring"
step '=137' cff kill:ring-init-staged identity init
step '=5' cf install candidate
step no_project_containers "$IFP"
step cf identity init
step cf identity keyring-check
step '=5' cf identity init
note "(F2) The first install interrupted after the locked migration, before the release is selected (crash): nothing is selected, start is refused (not installed), the install is run again and completes (the migrations are idempotent)"
step '=137' cff kill:install-migrated install candidate
step test ! -e "$IFH/state/current.json"
step '=5' cf start
step cf install candidate
step same_value "current release" candidate "$(cur_of "$IFH" release)"
step applied_20 "$IFH" "$IFP"
step app_dml_only "$IFH" "$IFP"
step docker inspect "$IFP-app-1" --format 'candidate app: {{index .Config.Labels "org.aegis.candidate"}} version={{index .Config.Labels "org.opencontainers.image.version"}}'
step cf status
note "(F3) Open setup, no account; unauthorised access refused: no session (401 with the challenge), jobs and every protected route absent (404)"
step enrol_open DF
step ipsql "$IFH" "$IFP" "select 'accounts=' || count(*) from aegis.identity_account"
step public_identity_keys "$IFPORT" available
step status_at "$IFPORT" /api/v1/session GET 401
step status_at "$IFPORT" /api/v1/jobs GET 404
for n in life rv rc tok; do step idc_start "$IFP" "$n" "${IFP}_ingress" "$IFS_"; done
note "(F4) Setup token from aegisctl identity setup-token on a terminal only (refused without one); issued, then replaced: the replaced token is refused (409 setup-unavailable)"
step '=5' cf identity setup-token
step f_token "$IFS_/setup-token-replaced"
step f_token "$IFS_/setup-token"
chown 10001:10001 "$IFS_"/setup-token*
step fdc tok token-check --token-file setup-token-replaced --expect superseded
step fdc life preauth --expect-setup open
step fdc life setup-refusals
note "(F5) AC-03 on the fresh installation: 16 setup contexts, then 16 concurrent completions (exactly one administrator, the others 409)"
step fdc rv setup-contexts --n 16
step fdc rc setup-race
step one_account "$IFH" "$IFP"
step ipsql "$IFH" "$IFP" "select 'enrolment=' || state || ' completed-events=' || (select count(*) from aegis.identity_securityevent where action = 'enrolment-completed') from aegis.identity_enrolmentstate"
note "(F5) Setup complete: aegisctl identity setup-token refused (exit 3, nothing issued); the old token refused"
step '=3' f_token "$SCR/f-token-after"
step test ! -e "$SCR/f-token-after"
step fdc life after-setup
note "(F6) Sessions on the fresh installation: rotation, MFA (TOTP) and re-enrolment, revocation, replay refused, sign-out; the signed-out cookie gets 401 on every request"
step fdc life lifecycle
step fdc life probe --jar admin-s1-signed-out --expect 401 --n 6
step canary_scan "$IFH" "$IFP" "$IFS_"
step docker rm -f "$IFP-idc-life" "$IFP-idc-rv" "$IFP-idc-rc" "$IFP-idc-tok"
step DF --profile jobs down -v --remove-orphans
step net_rm "$IFH"

IGH="$WORK/home-identg"; IGP="${PROJECT}identg"; IGPORT=8469; IGS="$SCR/identity-state-fresh-ui"
cg(){ python3 "$WORK/bootstrap/aegisctl" --home "$IGH" "$@"; }
cgf(){ local f=$1; shift; AEGIS_TEST_FAULT="$f" python3 "$WORK/bootstrap/aegisctl" --home "$IGH" "$@"; }
DG(){ DC "$IGH" "$IGP" "$(cur_of "$IGH" release)" "$(cur_of "$IGH" db)" "$@"; }
g_token(){ python3 -I "$HERE/identity-setup-token.py" "$1" -- python3 "$WORK/bootstrap/aegisctl" --home "$IGH" identity setup-token --ttl-hours 2; }
note "(G) F-106 (DEC-084): ninth disposable integrated installation, created EMPTY with the candidate as its first release: browser enrolment of the first administrator on a fresh install (the race needs open setup, so F and G are separate installations)"
if [ "${BSTATE:-unconfigured}" = run ] && [ -n "${UCAND:-}" ] && [ -f "$UCAND/index.html" ]; then
  mkdir -p "$IGS"; chown 10001:10001 "$IGS"; chmod 0700 "$IGS"
  step cg init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IGPORT" --project "$IGP" --ipv4-edge 10.174.129.0/24
  cp "$SCR/server.pem" "$IGH/certs/cert.pem"; cp "$SCR/server.key" "$IGH/certs/key.pem"; chown 10002:10002 "$IGH/certs/key.pem"; chmod 0400 "$IGH/certs/key.pem"
  step cg release-add "$REL/candidate"
  step cg identity init
  note "(G1) The first install interrupted after the release is selected, before anything is started (crash): install again is refused (already installed), aegisctl start completes it"
  step '=137' cgf kill:install-selected install candidate
  step same_value "current release" candidate "$(cur_of "$IGH" release)"
  step '=5' cg install candidate
  step cg start
  step applied_20 "$IGH" "$IGP"
  step public_identity_keys "$IGPORT" available
  GBRUN=$(mktemp -d /tmp/aegis-browser-ui.XXXXXX); cp "$HERE/browser-identity-ui.mjs" "$GBRUN/"
  USPKI=$(openssl x509 -in "$SCR/server.pem" -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64)
  step g_token "$GBRUN/setup-token-replaced"
  step g_token "$GBRUN/setup-token"
  install -m 0600 "$GBRUN/setup-token" "$IGS/setup-token"
  python3 -I - "$REPO/frontend/src/i18n/locales/en.json" "$GBRUN/en.json" "$REPO/frontend/src/candidate/locales/en.json" "$GBRUN/candidate-en.json" <<'PY'
import json, sys
for src, dst in zip(sys.argv[1::2], sys.argv[2::2]):
    json.dump(json.load(open(src, encoding="utf-8")), open(dst, "w", encoding="utf-8"))
PY
  chown -R "$BUSER:" "$GBRUN"; chmod 0700 "$GBRUN"; chmod 0600 "$GBRUN"/setup-token*
  gbrowser(){ net_settle; setpriv --reuid="$BUSER" --regid="$(id -g "$BUSER")" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
      --reset-env env HOME="$GBRUN" NODE_PATH="$BROOT/node_modules" "$BROOT/node/bin/node" "$GBRUN/browser-identity-ui.mjs" "$1" \
      "https://aegis.test:$IGPORT" 127.0.0.1 "$USPKI" "$EXE" "$GBRUN" candidate; }
  note "(G2) Browser enrolment on the fresh installation: route guard to /setup, the replaced token refused, errors, the first administrator with MFA, recovery codes once, continue to the shell, nothing stored, CSRF rotation, sign-out revokes"
  step gbrowser setup
  rm -f "${GBRUN:?}/setup-token" "${GBRUN:?}/setup-token-replaced"
  note "(G3) Browser sign-in on the fresh installation: route guards, stale CSRF, keyboard-only, rotation, revocation"
  step gbrowser sign-in
  install -m 0600 "$GBRUN/ui-observations.jsonl" "$IGS/observations.jsonl"
  install -m 0600 "$GBRUN/ui-secrets.json" "$IGS/secrets.json"
  step bash -c "for i in \$(seq 30); do pgrep -u '$BUSER' >/dev/null || { echo \"no process of $BUSER after \$i check(s)\"; exit 0; }; sleep 0.5; done; pgrep -u '$BUSER' -l; exit 1"
  step canary_scan "$IGH" "$IGP" "$IGS"
  step find "$GBRUN" -mindepth 1 -delete
  step rmdir "$GBRUN"
  unset -f gbrowser
  step DG --profile jobs down -v --remove-orphans
  step net_rm "$IGH"
else
  note "NOT RUN: the browser runtime of section 38 or the candidate shell is not available in this run"
  step '~' false
  mkdir -p "$IGS"; : > "$IGS/observations.jsonl"
fi

note "(P) Parity of every observed response with the revision 6 draft, operation and AC matrix (identity-parity.py)"
cat "$IDS/observations.jsonl" "$IRS/observations.jsonl" "$IVS/observations.jsonl" "$IWS/observations.jsonl" "$IYS/observations.jsonl" "$IZS/observations.jsonl" "$IUS/observations.jsonl" "$IFS_/observations.jsonl" "$IGS/observations.jsonl" > "$SCR/identity-observations.jsonl"
step uv run --project "$REPO/backend" --locked python -I "$HERE/identity-parity.py" \
  "$SCR/identity-observations.jsonl" "$REPO/docs/architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml" "$LOGS/88-identity-matrix.md"
step docker rm -f "$IRP-idc-host" "$IRP-operator-proxy" "$IVP-idc-v" "$IWP-idc-w" "$IYP-idc-y" "$IZP-idc-z"
note "Teardown of both identity installations (their own networks by recorded ID)"
step DI --profile jobs down -v --remove-orphans
step DR --profile jobs down -v --remove-orphans
step DV --profile jobs down -v --remove-orphans
step DW --profile jobs down -v --remove-orphans
step DX --profile jobs down -v --remove-orphans
step DY --profile jobs down -v --remove-orphans
step DZ --profile jobs down -v --remove-orphans
step net_rm "$IDH"; step net_rm "$IRH"; step net_rm "$IVH"; step net_rm "$IWH"; step net_rm "$IXH"; step net_rm "$IYH"; step net_rm "$IZH"
rm -rf "$IDS" "$IRS" "$IVS" "$IWS" "$IYS" "$IZS" "$IUS" "$IFS_" "$IGS" "$SCR/identity-observations.jsonl"
