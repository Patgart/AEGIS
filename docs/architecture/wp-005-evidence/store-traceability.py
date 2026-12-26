# SPDX-License-Identifier: AGPL-3.0-only
"""Traceability of permission-matrix rows to the store-level tests (F-122, PO-020).

Writes store-traceability.md. Checks that every matrix ID exists in permission-matrix.md and that
every test named here exists in backend/authz_tests. Rows not listed are open: they need the HTTP,
UI, export, job or second-factor layers that the store does not have yet.
Run: python3 store-traceability.py   (from this folder)
"""

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MATRIX = HERE / "permission-matrix.md"
TESTS = HERE.parents[2] / "backend" / "authz_tests"

FULL, PARTIAL = "covered", "partial"
MAP = {
    # Authentication: the store answers the same way for revoked, expired, unknown tokens.
    "AUTH-02": (PARTIAL, "test_policy.py::test_inactive_or_restricted_user_has_no_capability",
                "store denies; the 401 answer is HTTP and open"),
    "AUTH-03": (PARTIAL, "test_policy.py::test_inactive_or_restricted_user_has_no_capability",
                "store denies; the 401 answer is HTTP and open"),
    "AUTH-04": (FULL, "test_service_accounts.py::test_revocation_applies_at_the_next_request", ""),
    "AUTH-05": (FULL, "test_service_accounts.py::test_expired_account_authenticates_nothing", ""),
    "AUTH-06": (FULL, "test_attacks.py::test_service_account_deactivation_stops_its_tokens_at_the_next_request", ""),
    "AUTH-07": (FULL, "test_service_accounts.py::test_unknown_token_is_not_authenticated", ""),
    # Denial and capability before visibility.
    "DENY-01": (FULL, "test_policy.py::test_default_deny_without_binding", ""),
    "DENY-02": (FULL, "test_policy.py::test_capability_before_visibility", ""),
    "DENY-03": (FULL, "test_policy.py::test_capability_before_visibility", ""),
    # Lists and counts: store-level analogues of the scenarios with the same rule.
    "LIST-01": (PARTIAL, "test_policy.py::test_group_scope_all_of_anchors", "same rule, different fixture ids"),
    "LIST-02": (PARTIAL, "test_policy.py::test_union_of_groups_and_membership_change_applies_next_request", "same rule"),
    "LIST-03": (PARTIAL, "test_policy.py::test_union_of_groups_and_membership_change_applies_next_request", "same rule"),
    "AGG-01": (PARTIAL, "test_policy.py::test_count_is_taken_over_visible_objects_only", "count over the list form"),
    # Grants and validation.
    "VAL-01": (FULL, "test_policy.py::test_global_permission_refused_with_group_scope_and_audited", ""),
    "VAL-02": (FULL, "test_service_accounts.py::test_service_account_gets_scoped_subset_only", ""),
    "VAL-04": (PARTIAL, "test_policy.py::test_editor_cannot_delegate_beyond_its_own_authority", "same rule"),
    "VAL-06": (FULL, "test_attacks.py::test_builtin_roles_cannot_be_edited", ""),
    "VAL-07": (FULL, "test_attacks.py::test_custom_role_creation_needs_roles_manage_and_the_permissions", ""),
    "VAL-09": (FULL, "test_attacks.py::test_manager_of_one_group_cannot_pull_a_domain_held_by_another", ""),
    "VAL-10": (FULL, "test_attacks.py::test_val10_domain_manager_cannot_push_a_domain_into_a_foreign_group", "exact fixture"),
    "VAL-12": (FULL, "test_attacks.py::test_val12_integration_admin_cannot_bind_a_role_it_does_not_hold_to_a_service_account", "exact fixture"),
    "VAL-13": (FULL, "test_attacks.py::test_val13_admin_cannot_widen_a_service_role_with_a_scoped_non_service_permission", "exact fixture"),
    "VAL-14": (FULL, "test_attacks.py::test_val14_admin_cannot_widen_a_service_role_with_a_global_permission", "exact fixture"),
    "VAL-15": (FULL, "test_attacks.py::test_val15_group_scoped_role_cannot_gain_a_global_permission", "exact fixture"),
    "VAL-16": (PARTIAL, "test_attacks.py::test_val16_a_group_scoped_editor_cannot_widen_a_role_held_elsewhere", "refused at the roles.manage check (permission-denied), not by group"),
    "VAL-27": (FULL, "test_attacks.py::test_unknown_group_in_a_binding_is_refused_not_a_database_error", ""),
    "VAL-17": (FULL, "test_attacks.py::test_narrowing_to_no_permission_is_accepted_and_grants_nothing", ""),
    "VAL-19": (FULL, "test_attacks.py::test_editor_holding_the_account_permissions_can_issue", "accepted path"),
    "VAL-21": (PARTIAL, "test_policy.py::test_editor_cannot_delegate_beyond_its_own_authority", "same rule, no empty group"),
    "VAL-22": (PARTIAL, "test_policy.py::test_editor_cannot_delegate_beyond_its_own_authority", "same rule"),
    "VAL-23": (FULL, "test_attacks.py::test_val23_domain_manager_cannot_add_a_domain_to_an_empty_group", "exact fixture"),
    "VAL-26": (FULL, "test_attacks.py::test_empty_group_set_is_refused_and_binds_nothing", ""),
    "VAL-28": (PARTIAL, "test_service_accounts.py::test_service_account_gets_scoped_subset_only", "subset rule, not the manage-permission case"),
    "VAL-32": (FULL, "test_attacks.py::test_editor_holding_the_account_permissions_can_issue", "30-day token"),
    "VAL-33": (FULL, "test_attacks.py::test_editor_must_hold_every_permission_of_the_account_bindings", ""),
    "VAL-34": (FULL, "test_service_accounts.py::test_token_lifetime_cannot_exceed_the_account", ""),
    "VAL-35": (FULL, "test_attacks.py::test_lifetime_outside_one_to_365_days_is_refused", "0 days"),
    "VAL-36": (FULL, "test_attacks.py::test_expired_or_deactivated_account_gets_no_token", ""),
    "VAL-37": (FULL, "test_attacks.py::test_expired_or_deactivated_account_gets_no_token", ""),
    "VAL-39": (FULL, "test_attacks.py::test_a_service_account_cannot_issue_a_token", ""),
}
# Not yet covered by the store tests, with the reason, so the gaps are visible.
GAPS = {
    "VAL-40": "scope.authorise is not in the registry; W-6 not modelled",
    "VAL-24": "no group-creation operation in the store",
    "VAL-25": "no group-creation operation in the store",
    "VAL-29": "second factor (fresh MFA within 15 minutes) is not modelled in the store",
    "VAL-30": "second factor is not modelled in the store",
    "VAL-31": "second factor is not modelled in the store",
    "VAL-38": "second factor is not modelled in the store",
    "DENY-04": "users.manage is an HTTP administration path; no principal administration in the store",
    "DENY-05": "users.manage is an HTTP administration path; no principal administration in the store",
    "AUTH-01": "no session: HTTP layer",
}


def matrix_ids() -> list[str]:
    text = MATRIX.read_text(encoding="utf-8")
    ids = re.findall(r"^\| ((?:AUTH|DENY|LIST|DET|SRCH|AGG|EXP|JOB|EVD|CHG|OVL|GLB|UI|ROLE|MIG|LATER|F059|VAL)-\d+) \|", text, re.M)
    ids += re.findall(r"^\| (VAL-\d+) \|", text, re.M)
    return sorted(set(ids), key=lambda x: (x.split("-")[0], int(x.split("-")[1])))


def test_exists(ref: str) -> bool:
    file_name, func = ref.split("::")
    path = TESTS / file_name
    return path.exists() and re.search(rf"^def {re.escape(func)}\(", path.read_text(encoding="utf-8"), re.M) is not None


def main() -> int:
    ids = matrix_ids()
    problems = []
    for key, (_status, ref, _note) in MAP.items():
        if key not in ids:
            problems.append(f"{key} is not a matrix row")
        if not test_exists(ref):
            problems.append(f"{ref} does not exist")
    for key in GAPS:
        if key not in ids:
            problems.append(f"gap {key} is not a matrix row")
    if problems:
        print("\n".join(problems))
        return 1
    open_ids = [i for i in ids if i not in MAP]
    lines = [
        "# Store-level traceability of the permission matrix (F-122, PO-020)",
        "",
        "Generated by `store-traceability.py` from `permission-matrix.md` and `backend/authz_tests`.",
        "It checks that every ID and test exists. It does not run the tests; run `authz_tests` for that.",
        "",
        f"Matrix rows: {len(ids)}. Covered by a named store test: {sum(1 for v in MAP.values() if v[0] == FULL)}."
        f" Partly covered (same rule, different fixture or path): {sum(1 for v in MAP.values() if v[0] == PARTIAL)}."
        f" Open: {len(open_ids)}.",
        "",
        "## Covered and partly covered",
        "",
        "| Matrix row | Status | Store test | Note |",
        "|---|---|---|---|",
    ]
    for key in sorted(MAP, key=lambda x: (x.split("-")[0], int(x.split("-")[1]))):
        status, ref, note = MAP[key]
        lines.append(f"| {key} | {status} | `{ref}` | {note} |")
    lines += ["", "## Open, with the reason", "", "| Matrix row | Reason |", "|---|---|"]
    for key in sorted(GAPS, key=lambda x: (x.split("-")[0], int(x.split("-")[1]))):
        lines.append(f"| {key} | {GAPS[key]} |")
    lines += [
        "",
        "## Open, no store test yet",
        "",
        "These rows need the HTTP, UI, export, job or evidence layers that are not in the draft store.",
        "",
        ", ".join(i for i in open_ids if i not in GAPS),
        "",
    ]
    (HERE / "store-traceability.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"matrix rows {len(ids)}, mapped {len(MAP)}, open {len(open_ids)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
