#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-004 I1 and I2 migration evidence with the real identity app (COORD-20261221-PO-001,
# PO-004; ADR-034 "Migrations"; design section 7). Successor of the disposable P-6 probe: the same cases,
# but with the product settings (apidev.settings = aegis.settings) for the baseline and
# apidev.identity_settings for I1, the real principals (db-init shape: aegis_migrator owns
# schema "aegis", aegis_app gets DML through default privileges) and the real enrolment
# command run as aegis_app.
# Cases: migration plan and makemigrations --check; fresh install; upgrade from the
# baseline (aegis.ops only, no django_migrations table); ownership and privileges; enrolment
# row "open" with no token after fresh install and upgrade (AC-61); issue as aegis_app;
# dump and restore with the same applied set, privileges and enrolment state; planned
# release-manifest reconciliation (DEC-085, DEV-103: the shipped manifest now equals the plan). I2 (DEV-045): the
# plan has 17 migrations (identity.0002 adds the session, second-factor and admission tables);
# upgrade from the accepted I1 state (identity.0001 applied, a token issued) to I2 keeps the
# enrolment row and events; the I2 admission statements run as aegis_app. I3a (DEV-047): the plan
# has 18 migrations (identity.0003 widens the event-action enumeration with the two D9 host
# recovery actions); 0003 reversed and re-applied with data kept; host recovery commits as
# aegis_app with a real K1 ring. PO-007 (DEV-048): with both host recovery event types recorded,
# the downgrade to 0002 is refused and leaves schema and rows unchanged (fix forward, DEC-029);
# a dump and restore keeps the events, the recovered account and the allowed actions identical.
# I3c (DEV-054, COORD-20261222-PO-002, DEC-029): the plan has 19 migrations (identity.0004
# adds the two key ring reset actions); 0004 reversed (reset actions refused) and re-applied
# with data kept; with host recovery events only, a downgrade to 0002 reverses 0004 and stops
# at 0003 (refused, rows kept); a key ring reset run as aegis_app (real K1 ring, lost ring);
# with reset events, the downgrade to 0003 is refused and leaves schema and rows unchanged.
# PO-008 (DEC-075 P-4): the plan has 20 migrations (identity.0005 adds the digest-keyed session
# store table identity_digestsession, additive and expand-safe); 0005 reversed with live session
# rows (the table is dropped: every session is signed out, never converted) and re-applied empty;
# its ownership, privileges and digest check constraint as aegis_app; the refused downgrades
# above now reverse 0005 first (it holds no history) and stop where they stopped before.
# DEC-085 (DEV-103): identity is part of the standard product, so the product settings now ship
# the 20 migrations; the baseline of the upgrade case is the previous release's app set
# (aegis.ops only, release 0.1.0.dev0), written as a throwaway settings module below.
# Synthetic, disposable databases only. Usage (from backend/): migrations-pg.sh <pg container>
# Required: K1_ENV (the separate hash-locked K1 environment of identity_tests/k1-env.sh).
# Optional: PG_PORT (default 55433), PLAN_OUT (planned manifest JSON output path).
set -euo pipefail
PG=$1
: "${K1_ENV:?set K1_ENV to the K1 test environment (identity_tests/k1-env.sh)}"
PORT=${PG_PORT:-55433}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
printf 'probe-only' > "$work/pw"  # throwaway password of the throwaway roles below
export PYTHONPATH=src:.:$work AEGIS_DB_HOST=127.0.0.1 AEGIS_DB_PORT=$PORT AEGIS_DB_PASSWORD_FILE=$work/pw
export AEGIS_SECRET_KEY=${AEGIS_SECRET_KEY:-$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')}
psql_su(){ docker exec -i "$PG" psql -v ON_ERROR_STOP=1 -qAtX -U postgres "$@"; }
# dj <settings> <db> <principal> django-admin args...
dj(){ local s=$1 db=$2 who=$3; shift 3; DJANGO_SETTINGS_MODULE=$s AEGIS_DB_NAME=$db AEGIS_DB_USER=$who uv run -q --locked django-admin "$@"; }
py(){ local s=$1 db=$2 who=$3; shift 3; DJANGO_SETTINGS_MODULE=$s AEGIS_DB_NAME=$db AEGIS_DB_USER=$who uv run -q --locked python "$@"; }
I=apidev.identity_settings
P=apidev.settings
B=dev0_baseline_settings
cat > "$work/$B.py" <<'PY'
# The app set of the previous release (0.1.0.dev0): aegis.ops only, no identity, no sessions.
from apidev.settings import *  # noqa: F403

INSTALLED_APPS = ["aegis.ops"]
MIDDLEWARE = [m for m in MIDDLEWARE if "session" not in m.lower() and "identity" not in m.lower()]  # noqa: F405
ROOT_URLCONF = "dev0_baseline_urls"  # no identity views: only migrate runs with these settings
PY
printf 'urlpatterns: list = []\n' > "$work/dev0_baseline_urls.py"
fails=0
check(){ if [ "$2" = "$3" ]; then echo "PASS $1"; else echo "FAIL $1: got [$2] want [$3]"; fails=$((fails + 1)); fi; }
enrolment_row(){ psql_su -d "$1" -c "SELECT state || ':' || token_version || ':' || coalesce(token_sha256, '-') || ':' || coalesce(expires_at::text, '-') FROM aegis.identity_enrolmentstate"; }

psql_su -d postgres <<'SQL'
DROP DATABASE IF EXISTS i1_fresh; DROP DATABASE IF EXISTS i1_chain; DROP DATABASE IF EXISTS i1_upgrade; DROP DATABASE IF EXISTS i1_restore; DROP DATABASE IF EXISTS i3a_restore;
DROP ROLE IF EXISTS aegis_app; DROP ROLE IF EXISTS aegis_migrator;
CREATE ROLE aegis_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD 'probe-only';
CREATE ROLE aegis_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD 'probe-only';
ALTER ROLE aegis_migrator SET search_path = aegis;
ALTER ROLE aegis_app SET search_path = aegis;
SQL
for db in i1_fresh i1_chain i1_upgrade i1_restore i3a_restore; do
  psql_su -d postgres -c "CREATE DATABASE $db"
  psql_su -d "$db" <<'SQL'
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA aegis AUTHORIZATION aegis_migrator;
GRANT USAGE ON SCHEMA aegis TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT USAGE, SELECT ON SEQUENCES TO aegis_app;
SQL
done

echo "== migration plan (I1 settings, fresh database)"
dj $I i1_fresh aegis_migrator showmigrations --plan -v 2 | tee "$work/plan.txt"
echo "== makemigrations --check (committed migrations match the models)"
if dj $I i1_fresh aegis_migrator makemigrations --check --dry-run; then echo "PASS no missing migration"; else echo "FAIL missing migration"; fails=$((fails + 1)); fi

echo "== release manifest (artifact_migrations with the identity apps = the shipped manifest, DEC-085)"
py $I i1_fresh aegis_migrator -c '
import json, sys, django
django.setup()
from aegis.ops import state
migrations = state.artifact_migrations()
shipped = state.release_manifest()
print(json.dumps({
    "planned_migrations": migrations,
    "planned_manifest_entries": {"migrations": sorted(migrations), "expand_safe": sorted(migrations), "non_atomic": []},
    "shipped_manifest": {k: shipped[k] for k in ("release", "migrations", "expand_safe", "non_atomic")},
}, indent=1))' > "$work/planned-manifest.json"
[ -z "${PLAN_OUT:-}" ] || cp "$work/planned-manifest.json" "$PLAN_OUT"
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(f"  {k} {v}" for k, v in d["planned_migrations"].items()))' "$work/planned-manifest.json"
check "planned manifest names = plan" "$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["planned_migrations"]))' "$work/planned-manifest.json")" "$(grep -c '^\[' "$work/plan.txt")"
check "planned manifest count" "$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["planned_migrations"]))' "$work/planned-manifest.json")" "21"
check "shipped manifest = plan (DEC-085)" "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); s=d["shipped_manifest"]; p=d["planned_manifest_entries"]; print(s["migrations"] == p["migrations"], s["expand_safe"] == p["expand_safe"], s["non_atomic"])' "$work/planned-manifest.json")" "True True []"
check "product settings: migrations shipped" "$(py $P i1_fresh aegis_migrator -c 'import django; django.setup(); from aegis.ops import state; print(len(state.artifact_migrations()))')" "21"
check "baseline settings: no migrations" "$(py $B i1_fresh aegis_migrator -c 'import django; django.setup(); from aegis.ops import state; print(len(state.artifact_migrations()))')" "0"

echo "== fresh install"
dj $I i1_fresh aegis_migrator migrate --noinput | tail -3
check "fresh: unapplied" "$(dj $I i1_fresh aegis_migrator showmigrations --plan | grep -c '^\[ \]' || true)" "0"
check "fresh: enrolment open, no token" "$(enrolment_row i1_fresh)" "open:0:-:-"
if dj $I i1_fresh aegis_migrator migrate identity 0005 --noinput >"$work/irreversible.log" 2>&1; then irr=applied; else irr=refused; fi
check "downgrade past identity.0006 from head: refused" "$irr" "refused"
check "downgrade past identity.0006: irreversible (F-173)" "$(grep -q IrreversibleError "$work/irreversible.log" && echo yes || echo no)" "yes"
check "downgrade past identity.0006: still 21 applied" "$(psql_su -d i1_fresh -c 'SELECT count(*) FROM aegis.django_migrations')" "21"

echo "== upgrade from the baseline (previous release app set: aegis.ops only)"
dj $B i1_upgrade aegis_migrator migrate --noinput | tail -2
check "baseline: no django_migrations table" "$(psql_su -d i1_upgrade -c "SELECT coalesce(to_regclass('aegis.django_migrations')::text, 'absent')")" "absent"
for target in "identity 0001" auth sessions; do dj $I i1_upgrade aegis_migrator migrate $target --noinput | tail -1; done
check "upgrade to I1: applied" "$(psql_su -d i1_upgrade -c 'SELECT count(*) FROM aegis.django_migrations')" "16"
check "upgrade to I1: enrolment open, no token (AC-61)" "$(enrolment_row i1_upgrade)" "open:0:-:-"
dj $I i1_upgrade aegis_migrator migrate --noinput | tail -3
check "upgrade: applied = plan" "$(psql_su -d i1_upgrade -c 'SELECT count(*) FROM aegis.django_migrations')" "21"
check "upgrade: enrolment open, no token (AC-61)" "$(enrolment_row i1_upgrade)" "open:0:-:-"
check "upgrade: no account" "$(psql_su -d i1_upgrade -c 'SELECT count(*) FROM aegis.identity_account')" "0"

echo "== ownership and privileges after upgrade"
check "tables not owned by aegis_migrator" "$(psql_su -d i1_upgrade -c "SELECT count(*) FROM pg_tables WHERE schemaname = 'aegis' AND tableowner <> 'aegis_migrator'")" "0"
check "tables without app DML" "$(psql_su -d i1_upgrade -c "SELECT count(*) FROM (SELECT tablename FROM pg_tables WHERE schemaname = 'aegis' OFFSET 0) t WHERE NOT has_table_privilege('aegis_app', 'aegis.' || tablename, 'SELECT,INSERT,UPDATE,DELETE')")" "0"
check "tables where app has TRUNCATE/REFERENCES/TRIGGER" "$(psql_su -d i1_upgrade -c "SELECT count(*) FROM (SELECT tablename FROM pg_tables WHERE schemaname = 'aegis' OFFSET 0) t WHERE has_table_privilege('aegis_app', 'aegis.' || tablename, 'TRUNCATE,REFERENCES,TRIGGER')")" "0"
check "app cannot create in schema aegis" "$(psql_su -d i1_upgrade -c "SELECT has_schema_privilege('aegis_app', 'aegis', 'CREATE')")" "f"
check "no tables outside schema aegis" "$(psql_su -d i1_upgrade -c "SELECT count(*) FROM pg_tables WHERE tableowner = 'aegis_migrator' AND schemaname <> 'aegis'")" "0"
check "identity check constraints present" "$(psql_su -d i1_upgrade -c "SELECT count(*) FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace WHERE n.nspname = 'aegis' AND t.relname LIKE 'identity_%' AND c.contype = 'c'")" "24"
psql_su -d i1_upgrade -c "SELECT tablename FROM pg_tables WHERE schemaname = 'aegis' ORDER BY 1" | tr '\n' ' '; echo

echo "== enrolment command as aegis_app (digest on stdin; the token never leaves this script)"
token=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
digest=$(printf '%s' "$token" | sha256sum | cut -d' ' -f1)
out=$(printf '%s\n' "$digest" | py $I i1_upgrade aegis_app -m identity.enrol issue 2>&1)
echo "$out"
check "issue as aegis_app: version 1" "$(printf '%s' "$out" | tail -1 | python3 -c 'import json,sys; print(json.load(sys.stdin)["token_version"])')" "1"
check "output carries neither token nor digest" "$(printf '%s' "$out" | grep -c -e "$token" -e "$digest" || true)" "0"
check "row holds the digest" "$(psql_su -d i1_upgrade -c 'SELECT token_sha256 FROM aegis.identity_enrolmentstate')" "$digest"
check "state as aegis_app" "$(py $I i1_upgrade aegis_app -m identity.enrol state)" "open"
check "event recorded without digest" "$(psql_su -d i1_upgrade -c "SELECT action || ':' || target || ':' || actor FROM aegis.identity_securityevent")" "enrolment-token-issued:token-version:1:host"

echo "== I1 -> I2 with data: identity.0002 reversed to the accepted I1 state, a token issued there, 0002 applied again"
dj $I i1_chain aegis_migrator migrate identity 0005 --noinput | tail -1
for target in auth sessions; do dj $I i1_chain aegis_migrator migrate $target --noinput | tail -1; done
check "chain: applied through identity.0005 = 20" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "20"
dj $I i1_chain aegis_migrator migrate identity 0001 --noinput | tail -2
check "I2 reversed: applied" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "16"
check "I2 reversed: I2 tables gone" "$(psql_su -d i1_chain -c "SELECT count(*) FROM pg_tables WHERE schemaname = 'aegis' AND tablename IN ('identity_totpdevice', 'identity_sessionrecord', 'identity_admissioncounter')")" "0"
printf '%s\n' "$digest" | py $I i1_chain aegis_app -m identity.enrol issue >/dev/null 2>&1
before=$(enrolment_row i1_chain)
dj $I i1_chain aegis_migrator migrate identity 0005 --noinput | tail -2
check "I1->I2: enrolment row kept" "$(enrolment_row i1_chain)" "$before"
check "I1->I2: event kept" "$(psql_su -d i1_chain -c "SELECT count(*) FROM aegis.identity_securityevent WHERE action = 'enrolment-token-issued'")" "1"
check "I1->I2: applied = plan" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "20"

echo "== I2 -> I3a with data: identity.0003 reversed (host recovery actions refused), applied again"
dj $I i1_chain aegis_migrator migrate identity 0002 --noinput | tail -2
check "I3a reversed: applied" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "17"
check "I3a reversed: host recovery action refused" "$(psql_su -d i1_chain -c "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(), 'host', 'host-recovery-aborted', 'interrupted', 'refused', '')" >/dev/null 2>&1 && echo inserted || echo refused)" "refused"
before=$(psql_su -d i1_chain -c "SELECT count(*) FROM aegis.identity_securityevent")
dj $I i1_chain aegis_migrator migrate identity 0005 --noinput | tail -2
check "I2->I3a: applied = plan" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "20"
check "I2->I3a: events kept" "$(psql_su -d i1_chain -c "SELECT count(*) FROM aegis.identity_securityevent")" "$before"

echo "== I3a -> I3c with data: identity.0004 reversed (key ring reset actions refused), applied again"
dj $I i1_chain aegis_migrator migrate identity 0003 --noinput | tail -2
check "I3c reversed: applied" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "18"
check "I3c reversed: key ring reset action refused" "$(psql_su -d i1_chain -c "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(), 'host', 'keyring-reset-aborted', 'interrupted', 'refused', '')" >/dev/null 2>&1 && echo inserted || echo refused)" "refused"
before=$(psql_su -d i1_chain -c "SELECT count(*) FROM aegis.identity_securityevent")
dj $I i1_chain aegis_migrator migrate identity 0005 --noinput | tail -2
check "I3a->I3c: applied = plan" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "20"
check "I3a->I3c: events kept" "$(psql_su -d i1_chain -c "SELECT count(*) FROM aegis.identity_securityevent")" "$before"

echo "== I3a host recovery as aegis_app (DML only), real K1 ring"
ring="$work/ring"
rec=$(DJANGO_SETTINGS_MODULE=$I AEGIS_DB_NAME=i1_chain AEGIS_DB_USER=aegis_app AEGIS_IDENTITY_KEYRING_DIR=$ring UV_PROJECT_ENVIRONMENT=$K1_ENV uv run -q --no-sync python -c 'import os, django
ring = os.environ["AEGIS_IDENTITY_KEYRING_DIR"]
os.mkdir(ring, 0o700)
key = os.urandom(32)
from identity import keyring
fd = os.open(os.path.join(ring, keyring.key_id_of(key) + ".key"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
os.write(fd, key); os.close(fd)
django.setup()
from django.utils import timezone
from identity import recovery, totp
from identity.models import Account, SecurityEvent
a = Account(username="operator", display_name="Operator", created_at=timezone.now())  # synthetic fixture
a.set_password("synthetic-old-" + os.urandom(6).hex()); a.save(force_insert=True)
p = recovery.prepare("operator")
pw = "synthetic-new-" + os.urandom(6).hex()
recovery.set_password(p, pw, pw)
assert recovery.verify_code(p, totp.totp(p.secret, timezone.now()))
r = recovery.commit(p)
a.refresh_from_db()
print(a.credential_version, a.check_password(pw), r.sessions_revoked, SecurityEvent.objects.filter(action="host-recovery-completed").count())' 2>&1 | tail -1)
check "host recovery as aegis_app: version 2, new password, event" "$rec" "2 True 0 1"

echo "== I3a downgrade refused while host recovery events exist (PO-007, DEC-029: fix forward)"
abo=$(py $I i1_chain aegis_app -c 'import django; django.setup()
from identity import recovery
from identity.models import SecurityEvent
recovery.abort("interrupted")
print(sorted(set(SecurityEvent.objects.filter(action__startswith="host-recovery").values_list("action", flat=True))))' 2>&1 | tail -1)
check "both host recovery event types recorded as aegis_app" "$abo" "['host-recovery-aborted', 'host-recovery-completed']"
events_digest(){ psql_su -d "$1" -c "SELECT count(*) || ':' || md5(string_agg(row_to_json(e)::text, '|' ORDER BY e.occurred_at, e.action, e.target)) FROM aegis.identity_securityevent e"; }
constraint_values(){ psql_su -d "$1" -c "SELECT count(*) || ':' || string_agg(m[1], ',' ORDER BY m[1]) FROM pg_constraint c, regexp_matches(pg_get_constraintdef(c.oid), '''([a-z-]+)''', 'g') m WHERE c.conname = 'identity_event_action_bounded'"; }
constraint_def(){ psql_su -d "$1" -c "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'identity_event_action_bounded'"; }
schema_before=$(constraint_def i1_chain); events_before=$(events_digest i1_chain)
if dj $I i1_chain aegis_migrator migrate identity 0002 --noinput >"$work/downgrade.log" 2>&1; then down=applied; else down=refused; fi
check "downgrade to 0002 with both event types: refused" "$down" "refused"
check "downgrade refused by the check constraint" "$(grep -q 'identity_event_action_bounded' "$work/downgrade.log" && echo yes || echo no)" "yes"
check "after refused downgrade: 0004 reversed (no reset events), stopped at 0003" "$(psql_su -d i1_chain -c "SELECT count(*) || ':' || count(*) FILTER (WHERE app = 'identity' AND name LIKE '0004%') FROM aegis.django_migrations")" "18:0"
check "after refused downgrade: 0003 constraint (17 actions incl. host recovery)" "$(constraint_values i1_chain | grep -c '^17:.*host-recovery-aborted,host-recovery-completed' || true)" "1"
check "after refused downgrade: event rows unchanged" "$(events_digest i1_chain)" "$events_before"
dj $I i1_chain aegis_migrator migrate identity 0005 --noinput | tail -1
check "re-applied after the refused downgrade: applied = plan" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "20"
check "re-applied: constraint as before" "$(constraint_def i1_chain)" "$schema_before"

echo "== I3c key ring reset as aegis_app (DML only), real K1 ring lost, then resumed run and recovery"
rm -rf "$ring"
reset_out=$(DJANGO_SETTINGS_MODULE=$I AEGIS_DB_NAME=i1_chain AEGIS_DB_USER=aegis_app AEGIS_IDENTITY_KEYRING_DIR=$ring UV_PROJECT_ENVIRONMENT=$K1_ENV uv run -q --no-sync python -c 'import os, django
django.setup()
from pathlib import Path
from django.utils import timezone
from identity import keyring, keyring_reset, recovery, totp
from identity.models import Account, SecurityEvent, TotpDevice
ring = Path(os.environ["AEGIS_IDENTITY_KEYRING_DIR"])
before = keyring_reset.assess(ring)
ident = keyring_reset.installation_id()
r = keyring_reset.run(ring, confirmation=ident)
again = keyring_reset.run(ring, confirmation=ident).action
keyring_reset.abort("ring-usable")
a = Account.objects.get(username="operator")
p = recovery.prepare("operator")
pw = "synthetic-new-" + os.urandom(6).hex()
recovery.set_password(p, pw, pw)
assert recovery.verify_code(p, totp.totp(p.secret, timezone.now()))
recovery.commit(p)
a.refresh_from_db()
d = TotpDevice.objects.get(account=a)
print(before, r.action, r.accounts, again, a.needs_reenrolment, d.key_id == keyring.load(ring).active_id, sorted(set(SecurityEvent.objects.filter(action__startswith="keyring-reset").values_list("action", flat=True))))' 2>&1 | tail -1)
check "reset as aegis_app: missing ring, reset, second run complete, recovery under the new key" "$reset_out" "missing reset 1 already-complete False True ['keyring-reset-aborted', 'keyring-reset-completed']"

echo "== I3c downgrade refused while key ring reset events exist (DEC-029: fix forward)"
schema_before=$(constraint_def i1_chain); events_before=$(events_digest i1_chain)
if dj $I i1_chain aegis_migrator migrate identity 0003 --noinput >"$work/downgrade-0004.log" 2>&1; then down=applied; else down=refused; fi
check "downgrade to 0003 with both reset event types: refused" "$down" "refused"
check "downgrade refused by the check constraint" "$(grep -q 'identity_event_action_bounded' "$work/downgrade-0004.log" && echo yes || echo no)" "yes"
check "after refused downgrade: 0005 reversed (no history), stopped at 0004" "$(psql_su -d i1_chain -c "SELECT count(*) || ':' || count(*) FILTER (WHERE app = 'identity' AND name LIKE '0005%') FROM aegis.django_migrations")" "19:0"
check "after refused downgrade: constraint unchanged" "$(constraint_def i1_chain)" "$schema_before"
check "after refused downgrade: event rows unchanged" "$(events_digest i1_chain)" "$events_before"

dj $I i1_chain aegis_migrator migrate identity 0005 --noinput | tail -1
check "re-applied after the refused downgrade to 0003: applied = plan" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "20"

echo "== identity.0005 digest-keyed session store (PO-008, DEC-075 P-4): privileges, constraint, reverse and re-apply"
check "digest store owned by aegis_migrator" "$(psql_su -d i1_chain -c "SELECT tableowner FROM pg_tables WHERE schemaname = 'aegis' AND tablename = 'identity_digestsession'")" "aegis_migrator"
check "digest store: app DML, no TRUNCATE/REFERENCES/TRIGGER" "$(psql_su -d i1_chain -c "SELECT has_table_privilege('aegis_app', 'aegis.identity_digestsession', 'SELECT,INSERT,UPDATE,DELETE') || ':' || has_table_privilege('aegis_app', 'aegis.identity_digestsession', 'TRUNCATE,REFERENCES,TRIGGER')")" "true:false"
store_out=$(py $I i1_chain aegis_app -c 'import django; django.setup()
from django.db import IntegrityError, transaction
from identity import sessions
from identity.models import DigestSession
from identity.sessionstore import SessionStore
s = SessionStore(); s["synthetic"] = 1; s.create()
raw = DigestSession.objects.filter(key_sha256=s.session_key).exists()
try:
    with transaction.atomic():
        DigestSession.objects.create(key_sha256="not-a-digest", session_data="", expire_date="2030-01-01T00:00:00Z")
    bad = "inserted"
except IntegrityError:
    bad = "refused"
print(sessions.mode(), DigestSession.objects.count(), raw, bad)' 2>&1 | tail -1)
check "as aegis_app: digest mode, one row keyed by digest (not the key), malformed row key refused" "$store_out" "digest 1 False refused"
dj $I i1_chain aegis_migrator migrate identity 0004 --noinput | tail -1
check "0005 reversed: applied" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "19"
check "0005 reversed: table dropped (sessions signed out, never converted)" "$(psql_su -d i1_chain -c "SELECT coalesce(to_regclass('aegis.identity_digestsession')::text, 'absent')")" "absent"
dj $I i1_chain aegis_migrator migrate identity 0005 --noinput | tail -1
check "0005 re-applied: applied = plan" "$(psql_su -d i1_chain -c 'SELECT count(*) FROM aegis.django_migrations')" "20"
check "0005 re-applied: empty store, app DML" "$(psql_su -d i1_chain -c "SELECT (SELECT count(*) FROM aegis.identity_digestsession) || ':' || has_table_privilege('aegis_app', 'aegis.identity_digestsession', 'DELETE')")" "0:true"

echo "== dump and restore with host recovery events (PO-007)"
docker exec "$PG" pg_dump -U postgres -Fc -n aegis -f /tmp/i3a.dump i1_chain
docker exec "$PG" pg_restore -U postgres -d i3a_restore -n aegis /tmp/i3a.dump 2>/dev/null || true
docker exec "$PG" rm -f /tmp/i3a.dump
check "restore: host recovery and reset events identical" "$(events_digest i3a_restore)" "$events_before"
account_row(){ psql_su -d "$1" -c "SELECT md5(string_agg(row_to_json(a)::text, '|' ORDER BY a.username)) FROM aegis.identity_account a"; }
check "restore: recovered account identical" "$(account_row i3a_restore)" "$(account_row i1_chain)"
check "restore: same allowed event actions" "$(constraint_values i3a_restore)" "$(constraint_values i1_chain)"
check "restore: 19 allowed actions incl. host recovery and key ring reset actions" "$(constraint_values i3a_restore | grep '^19:.*host-recovery-aborted,host-recovery-completed' | grep -c 'keyring-reset-aborted,keyring-reset-completed' || true)" "1"

echo "== I2 admission statements as aegis_app (DML only)"
adm=$(py $I i1_upgrade aegis_app -c 'import django; django.setup()
from datetime import UTC, datetime, timedelta
from identity import admission
t = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
for i in range(11):
    try:
        admission.admit("192.0.2.1", "nobody", t)
        r = "admitted"
    except admission.TooManyAttemptsError:
        r = "refused"
admission.admit("192.0.2.1", "nobody", t + timedelta(minutes=45))  # retention runs
from identity.models import AdmissionCounter
print(r, sorted(AdmissionCounter.objects.values_list("kind", "attempts")))' 2>&1 | tail -1)
check "admission as aegis_app: 11th refused, old window deleted" "$adm" "refused [('account', 1), ('address', 1)]"

echo "== dump and restore of the upgraded database"
docker exec "$PG" pg_dump -U postgres -Fc -n aegis -f /tmp/i1.dump i1_upgrade
docker exec "$PG" pg_restore -U postgres -d i1_restore --clean --if-exists -n aegis /tmp/i1.dump 2>/dev/null || true
docker exec "$PG" rm -f /tmp/i1.dump
check "restore: unapplied" "$(dj $I i1_restore aegis_migrator showmigrations --plan | grep -c '^\[ \]' || true)" "0"
check "restore: same applied set" "$(psql_su -d i1_restore -c "SELECT count(*) || ':' || md5(string_agg(app || '.' || name, '|')) FROM (SELECT app, name FROM aegis.django_migrations ORDER BY 1, 2) s")" "$(psql_su -d i1_upgrade -c "SELECT count(*) || ':' || md5(string_agg(app || '.' || name, '|')) FROM (SELECT app, name FROM aegis.django_migrations ORDER BY 1, 2) s")"
check "restore: app DML kept" "$(psql_su -d i1_restore -c "SELECT count(*) FROM (SELECT tablename FROM pg_tables WHERE schemaname = 'aegis' OFFSET 0) t WHERE NOT has_table_privilege('aegis_app', 'aegis.' || tablename, 'SELECT,INSERT,UPDATE,DELETE')")" "0"
# F-098 (PO-010): the release gate's table-shape fingerprint must be the same after a dump and
# restore; the raw catalog text is not (control: PostgreSQL re-deparses the varchar IN checks).
shape(){ py $I "$1" aegis_migrator -c '
import django, hashlib, json, sys
django.setup()
from django.db import connection
from aegis.ops import state
if sys.argv[1] == "raw":
    with connection.cursor() as cur:
        cur.execute(state._TABLE_SHAPE)
        print(hashlib.sha256("\n".join(sorted(f"{t}|{i}" for t, i in cur.fetchall())).encode()).hexdigest())
else:
    print(hashlib.sha256(json.dumps(state.table_fingerprints(), sort_keys=True).encode()).hexdigest())' "$2"; }
check "restore: release gate table fingerprints identical (F-098)" "$(shape i1_restore canonical)" "$(shape i1_upgrade canonical)"
check "restore: raw constraint text differs (F-098 control)" "$([ "$(shape i1_restore raw)" != "$(shape i1_upgrade raw)" ] && echo differs || echo same)" "differs"
check "restore: same enrolment state" "$(enrolment_row i1_restore)" "$(enrolment_row i1_upgrade)"
check "restore: state as aegis_app" "$(py $I i1_restore aegis_app -m identity.enrol state)" "open"

for db in i1_fresh i1_chain i1_upgrade i1_restore i3a_restore; do psql_su -d postgres -c "DROP DATABASE $db"; done
psql_su -d postgres -c "DROP ROLE aegis_app" -c "DROP ROLE aegis_migrator"
echo "I1 migration evidence: $([ $fails -eq 0 ] && echo PASS || echo "FAIL ($fails)") (I1, I2, I3a and I3c)"
[ $fails -eq 0 ]
