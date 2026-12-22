#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-004 I3c mutation controls (COORD-20261222-PO-002, F-060/F-061 under PO-006): each
# mutation weakens one rule of identity/keyring_reset.py, the command or the recovery guard in
# identity/recovery.py; the named tests (test_keyring_reset.py, ..._corrections.py,
# ..._pending.py; M17-M20 for COORD-20261222-PO-009; ..._declaration.py, M21-M26 for F-065
# under COORD-20261222-PO-012) must then
# FAIL. Run from backend/ with the K1 test
# environment and AEGIS_TEST_PG_DSN (disposable PostgreSQL). The sources are restored from a
# backup on exit and compared byte for byte. Synthetic data only.
#   bash ../docs/architecture/wp-004-evidence/i3c/reset/mutations.sh
set -u
[ -f identity/keyring_reset.py ] || { echo "run from backend/"; exit 2; }
work="$(mktemp -d)"
cp identity/keyring_reset.py "$work/keyring_reset.py"
cp identity/recovery.py "$work/recovery.py"
cp identity/keyring_reset_cmd.py "$work/keyring_reset_cmd.py"
restore() {
  cp "$work/keyring_reset.py" identity/keyring_reset.py
  cp "$work/recovery.py" identity/recovery.py
  cp "$work/keyring_reset_cmd.py" identity/keyring_reset_cmd.py
}
trap 'restore; rm -rf "$work"' EXIT
T=identity_tests/test_keyring_reset.py
C=identity_tests/test_keyring_reset_corrections.py
P=identity_tests/test_keyring_reset_pending.py
D=identity_tests/test_keyring_reset_declaration.py
failed=0

mutate() { # name file old new tests...
  local name="$1" file="$2" old="$3" new="$4"; shift 4
  python3 -I - "$file" "$old" "$new" <<'PY' || { echo "FAIL $name: text not found"; failed=1; return; }
import sys
path, old, new = sys.argv[1:]
text = open(path, encoding="utf-8").read()
if text.count(old) != 1:
    sys.exit(1)
open(path, "w", encoding="utf-8").write(text.replace(old, new))
PY
  out=$(AEGIS_TEST_PG_REQUIRED=1 uv run --no-sync pytest -p no:cacheprovider \
    --ds=apidev.identity_settings -q "$@" 2>&1 | tail -1)
  restore
  case "$out" in
    *failed*) echo "PASS mutation caught: $name ($out)";;
    *) echo "FAIL mutation NOT caught: $name ($out)"; failed=1;;
  esac
}

mutate M1-no-guard-inside-recovery-commit identity/recovery.py \
'            _require_active_reset_key(prepared.ring)
            account.set_password' \
'            account.set_password' \
  "$T::test_k8_guard_is_rechecked_inside_the_recovery_transaction"
mutate M2-no-guard-at-recovery-prepare identity/recovery.py \
'    _require_active_reset_key(ring)
    return Prepared(' \
'    return Prepared(' \
  "$T::test_k8_recovery_between_commit_and_activation_is_refused_with_no_writes" \
  "$T::test_wrong_active_key_is_refused_by_reset_and_recovery"
mutate M3-no-staging-validation identity/keyring_reset.py \
'    staging = staging_of(ring, attempt)
    try:
        info' \
'    return
    staging = staging_of(ring, attempt)
    try:
        info' \
  "$T" -k invalid_staging
mutate M4-marker-by-wall-clock identity/keyring_reset.py \
'KEYRING_RESET_COMPLETED)
        .order_by("-id")' 'KEYRING_RESET_COMPLETED)
        .order_by("-occurred_at")' \
  "$T::test_marker_order_is_insertion_order_not_wall_clock"
mutate M5-usable-ring-not-refused identity/keyring_reset.py \
'    if state == "usable":' '    if state == "never":' \
  "$T::test_k1_usable_ring_is_refused_and_nothing_changes"
mutate M6-no-account-lock identity/keyring_reset.py \
'Account.objects.select_for_update().order_by("id")' 'Account.objects.order_by("id")' \
  "$T" -k k7
mutate M7-resume-starts-a-new-reset identity/keyring_reset.py \
'        if marker.attempt in stagings:' '        if False:' \
  "$T" -k k3
mutate M8-committed-xid-treated-as-settled identity/keyring_reset.py \
'    raise ResetRefusedError("ambiguous-state")  # committed without its event, or unknown' \
'    return True' \
  "$T::test_marker_removed_while_activation_is_pending_is_refused"
mutate M9-older-committed-staging-discarded identity/keyring_reset.py \
'            raise ResetRefusedError("ambiguous-state")  # committed but not the newest marker' \
'            pass' \
  "$T::test_staging_of_an_older_committed_reset_is_refused"
mutate M10-other-clients-ignored identity/keyring_reset.py \
'        if require_exclusive and _other_clients():' '        if False:' \
  "$T::test_another_client_connection_refuses_the_reset"
mutate M11-no-reset-lock identity/keyring_reset.py \
'        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)' '        pass' \
  "$T::test_overlapping_resets_are_refused"
mutate M12-retired-ring-world-readable identity/keyring_reset.py \
'                os.chmod(retired, 0o700)' '                os.chmod(retired, 0o755)' \
  "$T::test_k5_mismatched_ring_fails_closed_and_is_quarantined_by_the_reset"
mutate M13-unknown-status-disposable identity/keyring_reset.py \
'    if status == "aborted":
        return True' \
'    if status in ("aborted", None):
        return True' \
  "$C" -k "unknown_status or unknown-status or operator_resolution"
mutate M14-remove-while-classifying identity/keyring_reset.py \
'    disposable = [
        attempt
        for attempt in sorted(stagings)
        if attempt != keep and _known_uncommitted(ring, attempt, stagings[attempt])
    ]' \
'    disposable = []
    for attempt in sorted(stagings):
        if attempt != keep and _known_uncommitted(ring, attempt, stagings[attempt]):
            shutil.rmtree(stagings[attempt])
            disposable.append(attempt)
    disposable = []' \
  "$C" -k "disposable-first"
mutate M15-unconfirmed-reported-as-not-activated identity/keyring_reset_cmd.py \
'            state = "activation not confirmed" if exc.unconfirmed else "not activated"' \
'            state = "not activated"' \
  "$C" -k "after_the_rename"
mutate M16-rerun-does-not-confirm identity/keyring_reset.py \
'                pending = confirm_activation(ring, prepared.attempt, prepared.key_id)' \
'                pending = False' \
  "$C" -k "after_the_rename"
mutate M17-lenient-transaction-record identity/keyring_reset.py \
'    if len(data) > XID_RECORD_MAX or XID_RECORD.fullmatch(data) is None:
        return None
    value = int(data[:-1])' \
'    if not data.strip().isdigit():
        return None
    value = int(data.strip())' \
  "$C" -k "no-terminator or prefix-of-longer-id or double-terminator or crlf or leading-zero"
mutate M18-record-removed-before-read-back identity/keyring_reset.py \
'    if _loaded_active(ring) != kid:
        raise _refused_at("ambiguous-state", "read-back")
    _at("read-back")' \
'    xid_file.unlink(missing_ok=True)
    if _loaded_active(ring) != kid:
        raise _refused_at("ambiguous-state", "read-back")
    _at("read-back")' \
  "$P" -k "processes or declared_loss"
mutate M19-pending-activation-ignored identity/keyring_reset.py \
'        if declared == "pending":' '        if False:' \
  "$P" -k "processes or declared_loss"
mutate M20-loss-without-declaration identity/keyring_reset.py \
'            if named is None or repeat:
                prepared.action, prepared.attempt = "confirm", marker.attempt' \
'            if repeat:
                prepared.action, prepared.attempt = "confirm", marker.attempt' \
  "$P" -k "processes or declared_loss"

mutate M21-plain-run-after-declaration-resets identity/keyring_reset.py \
'            if named != marker.attempt:
                refused = ResetRefusedError(' \
'            if named is not None and named != marker.attempt:
                refused = ResetRefusedError(' \
  "$D" -k "reported_and_continued and staged"
mutate M22-declaration-reported-as-not-changed identity/keyring_reset_cmd.py \
'        if exc.declared:
            return _declared_only(ring, exc)' \
'        if False:
            return _declared_only(ring, exc)' \
  "$D" -k "reported_and_continued and staged"
mutate M23-repeat-refused-as-not-pending identity/keyring_reset.py \
'        if declared == "declared":
            # F-065' \
'        if declared == "declared" and named is None:
            # F-065' \
  "$D" -k "reported_and_continued and staged"
mutate M24-unsynced-rename-not-reported identity/keyring_reset.py \
'        if os.path.lexists(target):
            refused.declared' \
'        if False:
            refused.declared' \
  "$D" -k "reported_and_continued and declared"
mutate M25-repeat-after-replacement-not-recognised identity/keyring_reset.py \
'        repeat = named is not None and named == replaced' \
'        repeat = False' \
  "$D" -k "only_resumes or killed_declaration_is_continued_once and synced"
mutate M26-lost-record-not-kept identity/keyring_reset.py \
'        os.rename(xid_file_of(ring, attempt), target)
        stage = "declare-sync"' \
'        os.rename(xid_file_of(ring, attempt), target)
        os.unlink(target)
        stage = "declare-sync"' \
  "$D" -k "reported_and_continued and staged"

cmp -s "$work/keyring_reset.py" identity/keyring_reset.py && cmp -s "$work/recovery.py" identity/recovery.py \
  && cmp -s "$work/keyring_reset_cmd.py" identity/keyring_reset_cmd.py \
  || { echo "FAIL sources not restored"; failed=1; }
[ "$failed" = 0 ] && echo "I3c reset mutation controls: PASS" || echo "I3c reset mutation controls: FAIL"
exit "$failed"
