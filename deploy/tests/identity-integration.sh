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
# id_ring <home>: a throwaway one-key test ring (ADR-034 D4) for the app user; prints the key id only
id_ring(){ local d="$1/identity-test-keyring"; rm -rf "$d"; mkdir -m 0700 "$d"; python3 - "$d" <<'PY'
import hashlib, os, sys
key = os.urandom(32)
path = os.path.join(sys.argv[1], hashlib.sha256(key).hexdigest()[:16] + ".key")
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
os.write(fd, key); os.close(fd)
print("throwaway test key ring with one key, id", os.path.basename(path)[:16])
PY
  chown -R 10001:10001 "$d"; }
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
    if "identity-test-keyring" in root or "/releases" in root:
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

note "WP-004 isolated identity integration (COORD-20261225-PO-004). TEST FIXTURE ONLY: release fidentity = the product image + backend/identity + backend/apidev + fixture settings (test-only URL configuration, identity's digest-keyed session store identity.sessionstore with migration identity.0005 per DEC-075, 20-migration manifest, installer-derived attestation); scratch bundle = the product bundle + installer-rendered client trust and a throwaway key ring mount for the app. The product release, image and bundle stay as they are."
mkdir -p "$IDS" "$IRS"; chown 10001:10001 "$IDS" "$IRS"; chmod 0700 "$IDS" "$IRS"

note "(I1) Integrated installation of the normal product release by the real installer"
step ci init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$IDPORT" --project "$IDP" --ipv4-edge 10.174.120.0/24
cp "$SCR/server.pem" "$IDH/certs/cert.pem"; cp "$SCR/server.key" "$IDH/certs/key.pem"; chown 10002:10002 "$IDH/certs/key.pem"; chmod 0400 "$IDH/certs/key.pem"
step ci release-add "$REL/$PRODUCT"
step ci release-add "$REL/fidentity"
step ci install "$PRODUCT"
note "(I1) Normal build: revision 5 metadata is public, every identity and protected route is 404, readiness has no identity member"
step meta_rev5 "$IDPORT"
for r in "GET /api/v1/session" "POST /api/v1/session" "DELETE /api/v1/session" "GET /api/v1/auth/csrf" "GET /api/v1/setup" "POST /api/v1/setup/token" "POST /api/v1/setup/complete" "POST /api/v1/session/second_factor" "POST /api/v1/session/totp" "POST /api/v1/session/totp/confirm" "GET /api/v1/jobs"; do
  step status_at "$IDPORT" "${r#* }" "${r%% *}" 404
done
step no_identity_readyz "$IDPORT"
step docker inspect "$IDP-app-1" --format 'product app: image {{.Config.Image}} cmd {{json .Config.Cmd}} settings {{range .Config.Env}}{{if eq (slice . 0 7) "DJANGO_"}}{{.}}{{end}}{{end}}'

note "(I2) Disposable upgrade to fidentity through aegisctl update (backup, locked migration, release gate). Key ring first (throwaway)"
step id_ring "$IDH"
step ci update fidentity
step ci status
step docker inspect "$IDP-app-1" --format 'fixture app: fixture={{index .Config.Labels "org.aegis.test-fixture"}} version={{index .Config.Labels "org.opencontainers.image.version"}} cmd {{json .Config.Cmd}}'
note "(I2) AC-60: the applied plan equals the fixture manifest (20 names: the identity profile with identity.0005, the digest-keyed session store of DEC-075), migration state clean; ownership and privileges as ADR-034"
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
note "(I5) D8 source policy (test overlay: AEGIS_ADMIN_SOURCE_CIDRS = client srca/32): srca reaches admission, srcb gets 403 before admission; admission state unchanged by the refusal"
SRCA=$(idc_ip srca); step echo "srca $SRCA srcb $(idc_ip srcb)"
id_overlay "$SCR/identity-source.yaml" "AEGIS_ADMIN_SOURCE_CIDRS=$SRCA/32" >/dev/null
step DI -f "$SCR/identity-source.yaml" up -d --no-deps --force-recreate --wait app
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
note "(I5) aegisctl start restores the release's own configuration"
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
note "(I10) Recovery limits (AC-60, DEC-070): an update back to the product release stops writers and captures a backup, then the locked migration refuses the 20 applied identity migrations the product does not know; the release gate allows only the previous release (fidentity), which is restarted. No schema change; going back to the product means restoring the pre-update backup (aegisctl recover only serves an open update)"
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
step cr release-add "$REL/fidentity"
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
step cr update fidentity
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

note "(P) Parity of every observed response with the revision 6 draft, operation and AC matrix (identity-parity.py)"
cat "$IDS/observations.jsonl" "$IRS/observations.jsonl" "$IVS/observations.jsonl" > "$SCR/identity-observations.jsonl"
step uv run --project "$REPO/backend" --locked python -I "$HERE/identity-parity.py" \
  "$SCR/identity-observations.jsonl" "$REPO/docs/architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml" "$LOGS/88-identity-matrix.md"
step docker rm -f "$IRP-idc-host" "$IRP-operator-proxy" "$IVP-idc-v"
note "Teardown of both identity installations (their own networks by recorded ID)"
step DI --profile jobs down -v --remove-orphans
step DR --profile jobs down -v --remove-orphans
step DV --profile jobs down -v --remove-orphans
step net_rm "$IDH"; step net_rm "$IRH"; step net_rm "$IVH"
rm -rf "$IDS" "$IRS" "$IVS" "$SCR/identity-observations.jsonl"
