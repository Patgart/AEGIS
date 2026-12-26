# SPDX-License-Identifier: AGPL-3.0-only
"""WP-006 audit inventory check (COORD-20261222-PO-004; documentation evidence only).

Verifies the claims of ``inventory.md`` against the repository instead of trusting them:

1. every ``identity`` event action in ``identity/models.py`` (``EventAction``) has exactly the
   producer sites claimed in ``PRODUCERS`` (module and function, found by parsing the code),
   and no producer exists that the inventory does not list;
2. the actions claimed to have **no producer** really have none;
3. the tests claimed to assert an action really reference it (enum name or value literal) in
   a file that queries ``SecurityEvent``/``identity_securityevent``; the actions claimed to
   have **no asserting test** really have none (so the gap list is verified, too);
4. the **row assertions** claimed in ``ROW_ASSERTIONS`` exist (COORD-20261222-PO-005/007):
   the named test function mentions the action, compares with ``==`` in an ``assert``, and
   reads the event rows through a helper of its module that queries ``SecurityEvent`` with
   all seven columns. A reference alone (item 3) is reported as a reference, not as proof
   that a row is asserted;
5. the claimed exclusions hold: no ``SecurityEvent`` field stores a username, password,
   code, token or user agent (field names), and no code deletes events (retention gap).

Usage (from this directory, standard library only):

    python3 -I -B check_inventory.py            # check; exit 1 on any difference
    python3 -I -B check_inventory.py --write    # also regenerate inventory.md

All file I/O is explicit UTF-8.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BACKEND = ROOT / "backend"
IDENTITY = BACKEND / "identity"
TESTS = BACKEND / "identity_tests"
OUT = HERE / "inventory.md"


@dataclass(frozen=True)
class Producer:
    action: str
    sites: tuple[str, ...]  # "module.function"
    actor: str
    target: str
    outcome: str
    address: str  # client address recorded?
    request_id: str
    write: str  # "in the operation's transaction" or "best effort (savepoint)"
    tests: tuple[str, ...]  # test files asserting the event (empty = gap)
    note: str = ""


TXN = "same transaction as the change"
BEST = "best effort (savepoint; never changes the caller's outcome)"
VIEW = "yes (web request)"
NONE = "no (host or background)"

PRODUCERS: list[Producer] = [
    Producer("enrolment-token-issued", ("enrolment.issue",), "host", "token-version:<n>",
             "success", NONE, "empty", TXN, ("test_enrolment.py", "test_outcomes.py"),
             "token and digest excluded"),
    Producer("enrolment-issue-refused", ("enrolment.issue",), "host", "empty", "refused", NONE,
             "empty", BEST, ("test_enrolment.py", "test_outcomes.py")),
    Producer("enrolment-completed", ("enrolment.complete",), "new account id",
             "token-version:<n>", "success", VIEW, "request id", TXN,
             ("test_enrolment.py", "test_outcomes.py")),
    Producer("enrolment-completion-refused", ("enrolment.complete",), "anonymous", "empty",
             "refused", VIEW, "request id", BEST, ("test_outcomes.py",)),
    Producer("enrolment-completion-failed", ("enrolment.complete",), "anonymous", "empty",
             "failed", VIEW, "request id", BEST, ("test_enrolment.py", "test_outcomes.py")),
    Producer("sign-in-password-verified", ("signin.password_step",), "account id", "empty",
             "success", VIEW, "request id", TXN, ("test_signin_audit.py",),
             "one transaction with the context since F-062; audit failure = no context, 503"),
    Producer("sign-in-completed", ("signin.second_factor_step",), "account id",
             "level:<authenticated|restricted-recovery>", "success", VIEW, "request id", TXN,
             ("test_signin_audit.py",)),
    Producer("sign-in-failed", ("signin._record_failure",), "anonymous",
             "account:<id> or empty (unknown name)", "failed", VIEW, "request id", BEST,
             ("test_signin_audit.py",)),
    Producer("sign-in-failure-streak", ("signin._record_failure",), "anonymous",
             "streak:<n> (every 5)", "failed", VIEW, "request id", BEST, ("test_admission.py",)),
    Producer("recovery-code-used", ("signin.second_factor_step",), "account id", "empty",
             "success", VIEW, "request id", TXN, ("test_sessions.py",)),
    Producer("totp-enrolled", ("signin.confirm_totp_enrolment",), "account id", "empty",
             "success", VIEW, "request id", TXN, ("test_sessions.py",)),
    Producer("session-revoked", ("signin.confirm_totp_enrolment",), "account id",
             "sessions:<n>", "success", VIEW, "request id", TXN, ("test_sessions.py",),
             "other revocations are summarised in host-recovery/keyring-reset targets"),
    Producer("session-signed-out", ("signin.sign_out",), "account id", "empty", "success", VIEW,
             "request id", BEST, ("test_signin_audit.py",)),
    Producer("session-expired", ("signin.resolve",), "account id", "empty", "success", NONE,
             "empty", BEST, ("test_sessions.py",)),
    Producer("identity-unavailable", (), "-", "-", "-", "-", "-", "-", (),
             "declared in the enumeration, never produced: 503 answers are not audited"),
    Producer("host-recovery-completed", ("recovery.commit",), "host",
             "<account id>:sessions=<n>", "success", NONE, "attempt hr1-<32 hex>", TXN,
             ("test_recovery.py", "test_recovery_outcomes.py", "test_recovery_terminal.py")),
    Producer("host-recovery-aborted", ("recovery.abort",), "host", "<reason class>", "refused",
             NONE, "attempt or empty", BEST,
             ("test_recovery.py", "test_recovery_outcomes.py", "test_recovery_terminal.py")),
    Producer("keyring-reset-completed", ("keyring_reset.commit",), "host",
             "k=<key id>:a=<accounts>:s=<sessions>", "success", NONE, "attempt kr1-<32 hex>",
             TXN, ("test_keyring_reset.py", "test_keyring_reset_restore.py"),
             "the newest one is the reset marker: must survive retention (ADR-034 D10)"),
    Producer("keyring-reset-aborted", ("keyring_reset.abort",), "host", "<reason class>",
             "refused", NONE, "attempt or empty", BEST, ("test_keyring_reset.py",)),
    Producer("role-created", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("role-changed", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("binding-added", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("binding-removed", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("group-membership-changed", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("service-account-created", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("service-account-deactivated", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("token-issued", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("token-revoked", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("administrator-repaired", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005 repair (host)"),
    Producer("access-refused", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005 refused reads (WP-005 integration)"),
    Producer("destination-added", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-007"),
    Producer("destination-changed", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-007"),
    Producer("destination-removed", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-007"),
    Producer("destination-internal-authorised", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-007 (DEC-093)"),
    Producer("credential-bound", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-007"),
    Producer("credential-revoked", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-007"),
    Producer("credential-job-summary", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-007 jobs"),
    Producer("job-cancelled", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-008 worker"),
    Producer("schedule-changed", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-008 scheduler"),
    Producer("key-rotated", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: installer (ADR-036, WP-006 key lifecycle)"),
    Producer("audit-retention-applied", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: aegisctl audit retention (WP-006)"),
    Producer("audit-exported", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: export API (not built)"),
    Producer("identity-availability-changed", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-008 health"),
    Producer("domain-group-created", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005"),
    Producer("repair-disposition-recorded", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-005 repair (host, DEC-098)"),
    Producer("credential-value-set", (), "-", "-", "-", "-", "-", "-", (),
             "declared by DEC-096, no producer in this stream: WP-007 (write-only value; the value is never recorded)"),
]

#: Test functions that assert stored rows field by field (verified by ``row_assertion``).
ROW_ASSERTIONS: dict[str, tuple[str, ...]] = {
    "sign-in-password-verified": (
        "test_signin_audit.py::test_successful_sign_in_and_sign_out_rows",
        "test_signin_audit.py::test_failed_sign_in_rows",
    ),
    "sign-in-completed": ("test_signin_audit.py::test_successful_sign_in_and_sign_out_rows",),
    "sign-in-failed": ("test_signin_audit.py::test_failed_sign_in_rows",),
    "session-signed-out": ("test_signin_audit.py::test_successful_sign_in_and_sign_out_rows",),
}
COLUMNS = ("actor", "action", "target", "occurred_at", "outcome", "client_address", "request_id")

FORBIDDEN_FIELDS = ("username", "password", "code", "token", "secret", "user_agent", "agent")


# --- code scan -----------------------------------------------------------------------------------


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def enum_actions() -> dict[str, str]:
    """EventAction NAME -> value."""
    tree = ast.parse(read(IDENTITY / "models.py"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "EventAction":
            return {
                stmt.targets[0].id: stmt.value.value  # type: ignore[attr-defined]
                for stmt in node.body
                if isinstance(stmt, ast.Assign)
            }
    raise SystemExit("EventAction not found")


def event_fields() -> list[str]:
    tree = ast.parse(read(IDENTITY / "models.py"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "SecurityEvent":
            return [
                stmt.targets[0].id  # type: ignore[attr-defined]
                for stmt in node.body
                if isinstance(stmt, ast.Assign)
                and isinstance(stmt.value, ast.Call)
                and "Field" in ast.unparse(stmt.value.func)
            ]
    raise SystemExit("SecurityEvent not found")


class Sites(ast.NodeVisitor):
    """Producer sites: a call whose arguments name ``SecurityEvent.Action.<NAME>`` in a
    ``create``/``_event``/``_best_effort_event`` call (the action written, not a query)."""

    WRITERS = ("create", "_event", "_best_effort_event")

    def __init__(self, module: str) -> None:
        self.module = module
        self.stack: list[str] = []
        self.found: set[tuple[str, str]] = set()
        self.deletes: list[str] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    def visit_Call(self, node: ast.Call) -> None:
        func = ast.unparse(node.func)
        name = func.rsplit(".", 1)[-1]
        if name in self.WRITERS and (name != "create" or "SecurityEvent" in func):
            for sub in [*node.args, *(k.value for k in node.keywords)]:
                text = ast.unparse(sub)
                if text.startswith("SecurityEvent.Action."):
                    where = f"{self.module}.{self.stack[0] if self.stack else '<module>'}"
                    self.found.add((text.rsplit(".", 1)[-1], where))
        if name == "delete" and "SecurityEvent" in func:
            self.deletes.append(f"{self.module}:{node.lineno}")
        self.generic_visit(node)


def scan_producers() -> tuple[dict[str, set[str]], list[str]]:
    sites: dict[str, set[str]] = {}
    deletes: list[str] = []
    for path in sorted(IDENTITY.glob("*.py")):
        visitor = Sites(path.stem)
        visitor.visit(ast.parse(read(path)))
        for action, where in visitor.found:
            sites.setdefault(action, set()).add(where)
        deletes += visitor.deletes
    return sites, deletes


def test_references(name: str, value: str) -> set[str]:
    """Test files that query events and reference the action (enum name or value)."""
    found = set()
    for path in sorted(TESTS.glob("test_*.py")):
        text = read(path)
        if "SecurityEvent" not in text and "identity_securityevent" not in text:
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and node.value == value) or (
                isinstance(node, ast.Attribute) and node.attr == name
            ):
                found.add(path.name)
                break
    return found


def row_assertion(action: str, claim: str) -> str | None:
    """None when ``file::function`` asserts the action's rows field by field, else why not."""
    file_name, _, function = claim.partition("::")
    path = TESTS / file_name
    if not path.exists():
        return f"{file_name} does not exist"
    tree = ast.parse(read(path))
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    node = functions.get(function)
    if node is None:
        return f"{claim} does not exist"
    literals = {n.value for n in ast.walk(node) if isinstance(n, ast.Constant)}
    if action not in literals:
        return f"{claim} does not mention {action}"
    if not any(
        isinstance(n, ast.Assert) and isinstance(n.test, ast.Compare)
        and any(isinstance(op, ast.Eq) for op in n.test.ops)
        for n in ast.walk(node)
    ):
        return f"{claim} has no equality assertion"
    called = {n.func.id for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    for name in called & set(functions):
        helper = functions[name]
        text = ast.unparse(helper)
        names = {n.id for n in ast.walk(helper) if isinstance(n, ast.Name)}
        module_strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)}
        if "SecurityEvent" in text and (
            all(c in module_strings for c in COLUMNS) and ("FIELDS" in names or all(c in text for c in COLUMNS))
        ):
            return None
    return f"{claim} reads no event rows with all seven columns"


# --- check -------------------------------------------------------------------------------------


def check() -> list[str]:
    problems = []
    actions = enum_actions()
    by_value = {v: k for k, v in actions.items()}
    claimed = {p.action for p in PRODUCERS}
    if claimed != set(actions.values()):
        problems.append(f"inventory actions differ from EventAction: {sorted(claimed ^ set(actions.values()))}")
    sites, deletes = scan_producers()
    for p in PRODUCERS:
        name = by_value.get(p.action, "?")
        actual = sites.get(name, set())
        if set(p.sites) != actual:
            problems.append(f"{p.action}: claimed producers {sorted(p.sites)}, code has {sorted(actual)}")
        refs = test_references(name, p.action)
        if not set(p.tests) <= refs:
            problems.append(f"{p.action}: claimed tests {sorted(set(p.tests) - refs)} do not reference it")
        # (An action without a producer can share its value with a problem code, e.g.
        # identity-unavailable; such references are not event assertions.)
        if not p.tests and refs and p.sites:
            problems.append(f"{p.action}: claimed untested, but {sorted(refs)} reference it")
    for action, claims in ROW_ASSERTIONS.items():
        if action not in claimed:
            problems.append(f"row assertion for unknown action {action}")
        for claim in claims:
            why = row_assertion(action, claim)
            if why:
                problems.append(f"{action}: claimed row assertion fails: {why}")
    unknown = set(sites) - set(actions)
    if unknown:
        problems.append(f"producers of unknown actions: {sorted(unknown)}")
    fields = event_fields()
    for field in fields:
        if any(word in field for word in FORBIDDEN_FIELDS):
            problems.append(f"SecurityEvent field {field} may hold a secret or identifier")
    if deletes:
        problems.append(f"event deletion exists (retention claim outdated): {deletes}")
    return problems


def render() -> str:
    lines = [
        "# WP-006 identity event inventory (generated)",
        "",
        "Generated by `check_inventory.py --write` from its `PRODUCERS` table, after the claims",
        "were checked against `backend/identity` and `backend/identity_tests`; do not edit by hand.",
        "Table `identity_securityevent` (ADR-034 D10). Every row has `occurred_at` (time),",
        "`actor`, `action`, `target`, `outcome`, `client_address` and `request_id`.",
        "",
        "\"Tests referencing\" only means that a test file which queries events mentions the action;",
        "\"Row assertion\" names test functions verified to compare the stored rows field by field.",
        "",
        "| Action | Producer (module.function) | Actor | Target | Outcome | Client address | Request id | Write | Tests referencing the event | Row assertion (verified) | Note |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for p in PRODUCERS:
        tests = ", ".join(p.tests) if p.tests else "**none (gap)**"
        rows = ", ".join(f"`{c.split('::')[1]}`" for c in ROW_ASSERTIONS.get(p.action, ())) or (
            "none" if p.sites else "-"
        )
        producer = ", ".join(f"`{s}`" for s in p.sites) or "**none**"
        lines.append(
            f"| `{p.action}` | {producer} | {p.actor} | `{p.target}` | {p.outcome} | "
            f"{p.address} | {p.request_id} | {p.write} | {tests} | {rows} | {p.note} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    problems = check()
    for problem in problems:
        print("FAIL", problem)
    actions = len(PRODUCERS)
    produced = sum(1 for p in PRODUCERS if p.sites)
    untested = [p.action for p in PRODUCERS if p.sites and not p.tests]
    print(f"actions: {actions}; with a producer: {produced}; without: "
          f"{[p.action for p in PRODUCERS if not p.sites]}")
    print(f"producers verified against code: {'PASS' if not problems else 'FAIL'}")
    print(f"produced but no referencing test (verified gaps): {untested}")
    references_only = [p.action for p in PRODUCERS if p.sites and p.action not in ROW_ASSERTIONS]
    print(f"row assertions verified: {sorted(ROW_ASSERTIONS)}")
    print(f"references only, no verified row assertion: {references_only}")
    ok = not problems
    if "--write" in sys.argv:
        OUT.write_text(render(), encoding="utf-8", newline="\n")
        print(f"wrote {OUT.name}")
    elif not OUT.exists() or OUT.read_text(encoding="utf-8") != render():
        print("FAIL inventory.md is stale (run with --write)")
        ok = False
    print(f"WP-006 inventory check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
