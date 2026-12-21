# SPDX-License-Identifier: AGPL-3.0-only
"""WP-005 synthetic permission matrix (design evidence; planned tests, NOT executed against code).

Every scenario names a principal, an action (permission), a scope/target, the path kind and
the expected result, written by hand. ``check_matrix.py`` evaluates them with the reference
model and checks traceability. Synthetic names only: two disjoint domain groups ``G-A``
(``D-A1``, ``D-A2``) and ``G-B`` (``D-B1``) plus the ungrouped ``D-U``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import permission_model as m
from permission_model import ORG, Binding, Principal, World


def fs(*items: str) -> frozenset[str]:
    return frozenset(items)


def base_world() -> World:
    roles = dict(m.BUILTIN_ROLES)
    roles["finding_reader"] = fs("findings.view")  # a custom role (R11 checked separately)
    roles["sa_reader"] = fs("findings.view", "evidence.view", "reports.export", "jobs.view")
    roles["sa_admin_attempt"] = fs("findings.view", "users.manage")
    org = Binding("platform_administrator", ORG)
    principals = [
        Principal("ADMIN", "user", [org]),
        Principal("SECADM", "user", [Binding("security_administrator", ORG)]),
        Principal("AN-A", "user", [Binding("security_analyst", fs("G-A"))]),
        Principal("AN-B", "user", [Binding("security_analyst", fs("G-B"))]),
        Principal("AN-AB", "user", [Binding("security_analyst", fs("G-A", "G-B"))]),
        Principal("DM-A", "user", [Binding("domain_manager", fs("G-A"))]),
        Principal("AUD", "user", [Binding("compliance_auditor", ORG)]),
        Principal("AUD-A", "user", [Binding("compliance_auditor", fs("G-A"))]),
        Principal("EXEC", "user", [Binding("executive_viewer", ORG)]),
        Principal("INT", "user", [Binding("integration_administrator", ORG)]),
        Principal("CUST-A", "user", [Binding("finding_reader", fs("G-A"))]),
        Principal("NOROLE", "user", []),
        Principal("INACTIVE", "user", [Binding("security_analyst", fs("G-A"))], active=False),
        Principal("RESTRICTED", "user", [org], session_level="restricted-recovery"),
        Principal("SA-A", "service_account", [Binding("sa_reader", fs("G-A"))]),
        Principal(
            "SA-REVOKED",
            "service_account",
            [Binding("sa_reader", fs("G-A"))],
            token_state="revoked",
        ),
        Principal(
            "SA-EXPIRED", "service_account", [Binding("sa_reader", fs("G-A"))], account_expired=True
        ),
        Principal(
            "SA-OFF", "service_account", [Binding("sa_reader", fs("G-A"))], active=False
        ),
        Principal(
            "SA-UNKNOWN", "service_account", [Binding("sa_reader", fs("G-A"))], token_state="unknown"
        ),
    ]
    objects = {
        "D-A1": ("domain", fs("D-A1")),
        "D-A2": ("domain", fs("D-A2")),
        "D-B1": ("domain", fs("D-B1")),
        "D-U": ("domain", fs("D-U")),
        "F-A1": ("finding", fs("D-A1")),
        "F-A2": ("finding", fs("D-A2")),
        "F-B1": ("finding", fs("D-B1")),
        "F-U": ("finding", fs("D-U")),
        "E-A1": ("evidence", fs("D-A1")),
        "E-B1": ("evidence", fs("D-B1")),
        "J-A": ("job", fs("D-A1")),
        "J-B": ("job", fs("D-B1")),
        "J-AB": ("job", fs("D-A1", "D-B1")),
        "J-ORG": ("job", fs()),
        "R-A": ("report", fs("D-A1", "D-A2")),
        "R-ALL": ("report", fs("D-A1", "D-A2", "D-B1", "D-U")),
    }
    return World(
        roles=roles,
        groups={"G-A": {"D-A1", "D-A2"}, "G-B": {"D-B1"}},
        domains={"D-A1", "D-A2", "D-B1", "D-U"},
        principals={p.id: p for p in principals},
        objects=objects,
        results={"X-A": fs("D-A1", "D-A2"), "X-AB": fs("D-A1", "D-B1"), "X-ORG": fs()},
    )


Setup = Callable[[World], None]


@dataclass(frozen=True)
class Scenario:
    id: str
    refs: tuple[str, ...]
    path: str  # list, detail, search, export, aggregate, job, evidence, ui, admin, change
    principal: str | None
    action: str
    target: str | None
    status: int  # expected HTTP status; 0 = change refused (validation, R4/R10/R11)
    ids: frozenset[str] | None = None  # expected visible ids for collection paths
    note: str = ""
    setup: tuple[tuple[str, Setup], ...] = field(default=())


def move(domain: str, src: str, dst: str) -> Setup:
    def run(world: World) -> None:
        world.groups[src].discard(domain)
        world.groups[dst].add(domain)

    return run


def drop_bindings(pid: str) -> Setup:
    def run(world: World) -> None:
        world.principals[pid].bindings.clear()

    return run


def revoke_token(pid: str) -> Setup:
    def run(world: World) -> None:
        world.principals[pid].token_state = "revoked"

    return run


def deactivate(pid: str) -> Setup:
    def run(world: World) -> None:
        world.principals[pid].active = False

    return run


def change_role(role: str, perms: frozenset[str]) -> Setup:
    def run(world: World) -> None:
        world.roles[role] = perms

    return run


ADM4, ADM5, SEC6, SEC7 = "ADM-004", "ADM-005", "SEC-006", "SEC-007"
A_FINDINGS = fs("F-A1", "F-A2")
ALL_FINDINGS = fs("F-A1", "F-A2", "F-B1", "F-U")

S = Scenario
SCENARIOS: list[Scenario] = [
    # --- authentication states (R1, R2) ------------------------------------------------------
    S("AUTH-01", (SEC7,), "list", None, "findings.view", "list:finding", 401, note="no session"),
    S("AUTH-02", (SEC7, ADM4), "list", "INACTIVE", "findings.view", "list:finding", 401,
      note="deactivated user: session no longer authenticates"),
    S("AUTH-03", (SEC7,), "list", "RESTRICTED", "findings.view", "list:finding", 401,
      note="restricted-recovery session has no permission (ADR-034 D4/D9)"),
    S("AUTH-04", (ADM5, SEC7), "list", "SA-REVOKED", "findings.view", "list:finding", 401,
      note="revoked token"),
    S("AUTH-05", (ADM5, SEC7), "list", "SA-EXPIRED", "findings.view", "list:finding", 401,
      note="expired service account"),
    S("AUTH-06", (ADM5, SEC7), "list", "SA-OFF", "findings.view", "list:finding", 401,
      note="deactivated service account: every token fails"),
    S("AUTH-07", (ADM5, SEC7), "list", "SA-UNKNOWN", "findings.view", "list:finding", 401,
      note="unknown token: same answer as revoked (no oracle)"),
    # --- default deny (R3, R5) ---------------------------------------------------------------
    S("DENY-01", (ADM4, SEC6), "list", "NOROLE", "findings.view", "list:finding", 403,
      note="authenticated, no binding: default deny"),
    S("DENY-02", (ADM4, SEC6), "detail", "NOROLE", "findings.view", "F-A1", 403,
      note="capability first: no object lookup, no existence signal"),
    S("DENY-03", (ADM4,), "list", "EXEC", "findings.view", "list:finding", 403,
      note="executive viewer has aggregates and reports only"),
    S("DENY-04", (ADM4,), "admin", "AN-A", "users.manage", None, 403),
    S("DENY-05", (ADM4,), "admin", "SECADM", "users.manage", None, 403,
      note="security administrator does not manage principals"),
    # --- list (R6, R8) -----------------------------------------------------------------------
    S("LIST-01", (ADM4, SEC6), "list", "AN-A", "findings.view", "list:finding", 200, A_FINDINGS),
    S("LIST-02", (ADM4, SEC6), "list", "AN-B", "findings.view", "list:finding", 200, fs("F-B1"),
      note="disjoint group: nothing of G-A"),
    S("LIST-03", (ADM4,), "list", "AN-AB", "findings.view", "list:finding", 200,
      fs("F-A1", "F-A2", "F-B1"), note="union of groups; ungrouped D-U needs organisation scope"),
    S("LIST-04", (ADM4,), "list", "ADMIN", "findings.view", "list:finding", 200, ALL_FINDINGS),
    S("LIST-05", (ADM4, SEC6), "list", "CUST-A", "findings.view", "list:finding", 200, A_FINDINGS,
      note="custom role"),
    S("LIST-06", (ADM4, SEC6), "list", "CUST-A", "evidence.view", "list:evidence", 403,
      note="custom role without evidence.view"),
    S("LIST-07", (ADM5, SEC6, SEC7), "list", "SA-A", "findings.view", "list:finding", 200,
      A_FINDINGS, note="valid token: service account limited to its scope"),
    S("LIST-08", (ADM4, SEC6), "list", "AN-A", "domains.view", "list:domain", 200,
      fs("D-A1", "D-A2")),
    S("LIST-09", (ADM4,), "list", "AUD-A", "domains.view", "list:domain", 200, fs("D-A1", "D-A2"),
      note="auditor with group scope"),
    # --- detail (R7) -------------------------------------------------------------------------
    S("DET-01", (ADM4,), "detail", "AN-A", "findings.view", "F-A1", 200),
    S("DET-02", (SEC6,), "detail", "AN-A", "findings.view", "F-B1", 404,
      note="other group: 404, same as missing"),
    S("DET-03", (SEC6,), "detail", "AN-A", "findings.view", "F-MISSING", 404),
    S("DET-04", (SEC6,), "detail", "AN-B", "findings.view", "F-A1", 404, note="reverse direction"),
    S("DET-05", (SEC6,), "detail", "AN-A", "findings.view", "F-U", 404,
      note="ungrouped domain needs organisation scope"),
    S("DET-06", (ADM5, SEC6), "detail", "SA-A", "findings.view", "F-B1", 404),
    S("DET-07", (ADM4,), "detail", "DM-A", "domains.manage", "D-A1", 200),
    S("DET-08", (SEC6,), "detail", "DM-A", "domains.manage", "D-B1", 404),
    # --- search (R8): same filter as list, per result type -----------------------------------
    S("SRCH-01", (SEC6,), "search", "AN-A", "findings.view", "search:finding", 200, A_FINDINGS,
      note="search results and suggestions from the visible set only"),
    S("SRCH-02", (SEC6,), "search", "AN-B", "domains.view", "search:domain", 200, fs("D-B1")),
    S("SRCH-03", (SEC6,), "search", "NOROLE", "findings.view", "search:finding", 403),
    S("SRCH-04", (SEC6,), "search", "EXEC", "domains.view", "search:domain", 403),
    # --- export (R8, R9) ---------------------------------------------------------------------
    S("EXP-01", (SEC6,), "export", "AN-A", "reports.export", "export:finding", 200, A_FINDINGS,
      note="export content = visible set at execution"),
    S("EXP-02", (SEC6,), "export", "AN-A", "reports.export", "X-A", 200,
      note="retrieve own-scope export"),
    S("EXP-03", (SEC6,), "export", "AN-A", "reports.export", "X-AB", 404,
      note="result holding G-B content: 404 even if the export was started by an org admin"),
    S("EXP-04", (SEC6,), "export", "DM-A", "reports.export", "export:finding", 403,
      note="domain manager has no export permission"),
    S("EXP-05", (ADM5, SEC6), "export", "SA-A", "reports.export", "X-A", 200),
    S("EXP-06", (ADM5, SEC6), "export", "SA-A", "reports.export", "X-AB", 404),
    S("EXP-07", (SEC6,), "export", "AUD", "reports.export", "X-AB", 200),
    S("EXP-08", (SEC6,), "export", "AN-AB", "reports.export", "X-ORG", 404,
      note="organisation-wide result needs organisation scope"),
    # --- aggregate (R8) ----------------------------------------------------------------------
    S("AGG-01", (SEC6,), "aggregate", "AN-A", "aggregates.view", "aggregate:domain", 200,
      fs("D-A1", "D-A2"), note="score/count over 2 domains, never 4"),
    S("AGG-02", (SEC6,), "aggregate", "AN-B", "aggregates.view", "aggregate:domain", 200,
      fs("D-B1")),
    S("AGG-03", (SEC6,), "aggregate", "EXEC", "aggregates.view", "aggregate:domain", 200,
      fs("D-A1", "D-A2", "D-B1", "D-U")),
    S("AGG-04", (SEC6,), "aggregate", "NOROLE", "aggregates.view", "aggregate:domain", 403),
    S("AGG-05", (SEC6,), "aggregate", "CUST-A", "aggregates.view", "aggregate:domain", 403),
    S("AGG-06", (SEC6,), "aggregate", "AN-A", "reports.view", "R-ALL", 404,
      note="organisation report spans G-B and D-U: all-of rule"),
    S("AGG-07", (SEC6,), "aggregate", "AN-A", "reports.view", "R-A", 200),
    # --- jobs (R6, R7; revision 5 listJobs/getJob/cancelJob) ---------------------------------
    S("JOB-01", (SEC6,), "job", "AN-A", "jobs.view", "list:job", 200, fs("J-A"),
      note="J-AB spans G-B, J-ORG has no domain: both invisible"),
    S("JOB-02", (SEC6,), "job", "AN-B", "jobs.view", "list:job", 200, fs("J-B")),
    S("JOB-03", (SEC6,), "job", "AN-AB", "jobs.view", "list:job", 200, fs("J-A", "J-B", "J-AB")),
    S("JOB-04", (SEC6,), "job", "ADMIN", "jobs.view", "list:job", 200,
      fs("J-A", "J-B", "J-AB", "J-ORG")),
    S("JOB-05", (SEC6,), "job", "AN-A", "jobs.view", "J-B", 404),
    S("JOB-06", (SEC6,), "job", "AN-A", "jobs.cancel", "J-A", 200),
    S("JOB-07", (SEC6,), "job", "AN-A", "jobs.cancel", "J-AB", 404,
      note="cannot cancel a job that touches another group"),
    S("JOB-08", (SEC6,), "job", "AUD", "jobs.cancel", "J-A", 403,
      note="auditor views but cannot cancel (rev 5: permission before visibility)"),
    S("JOB-09", (ADM5, SEC6), "job", "SA-A", "jobs.view", "list:job", 200, fs("J-A")),
    S("JOB-10", (ADM5, SEC6), "job", "SA-A", "jobs.cancel", "J-A", 403,
      note="sa_reader has no jobs.cancel"),
    S("JOB-11", (SEC6,), "job", "INT", "jobs.view", "J-ORG", 200,
      note="integration administrator sees organisation jobs (organisation scope)"),
    # --- evidence (R6, R7) -------------------------------------------------------------------
    S("EVD-01", (SEC6,), "evidence", "AN-A", "evidence.view", "E-A1", 200),
    S("EVD-02", (SEC6,), "evidence", "AN-A", "evidence.view", "E-B1", 404),
    S("EVD-03", (SEC6,), "evidence", "EXEC", "evidence.view", "E-A1", 403),
    S("EVD-04", (SEC6,), "evidence", "AN-A", "evidence.sensitive.view", "E-A1", 403,
      note="sensitive report content (RUF) needs its own permission"),
    S("EVD-05", (SEC6,), "evidence", "SECADM", "evidence.sensitive.view", "E-B1", 200),
    S("EVD-06", (ADM5, SEC6), "evidence", "SA-A", "evidence.view", "E-B1", 404),
    # --- UI/API parity: the UI calls the same operations; navigation follows these answers --
    S("UI-01", (ADM4,), "ui", "AN-A", "findings.view", "list:finding", 200, A_FINDINGS,
      note="Findings view = listFindings answer"),
    S("UI-02", (ADM4,), "ui", "EXEC", "findings.view", "list:finding", 403,
      note="navigation hides Findings because the API answers 403; hiding is not the control"),
    S("UI-03", (ADM4,), "ui", "AN-A", "users.manage", None, 403,
      note="Administration hidden and refused by the API"),
    # --- global permissions (R4) -------------------------------------------------------------
    S("GLB-01", (ADM4,), "admin", "AUD", "audit.view", None, 200),
    S("GLB-02", (ADM4,), "admin", "AUD-A", "audit.view", None, 403,
      note="global permission through a group-scope binding is never effective"),
    S("GLB-03", (ADM5,), "admin", "INT", "service_accounts.manage", None, 200),
    S("GLB-04", (ADM5,), "admin", "SA-A", "service_accounts.manage", None, 403,
      note="a service account cannot manage service accounts"),
    # --- changes between requests (R9) -------------------------------------------------------
    S("CHG-01", (ADM4, SEC6), "change", "AN-A", "findings.view", "list:finding", 200, fs("F-A1"),
      note="D-A2 moved to G-B: next request no longer lists it",
      setup=(("move D-A2 G-A->G-B", move("D-A2", "G-A", "G-B")),)),
    S("CHG-02", (SEC6,), "change", "AN-B", "findings.view", "F-A2", 200,
      note="and the receiving group sees it",
      setup=(("move D-A2 G-A->G-B", move("D-A2", "G-A", "G-B")),)),
    S("CHG-03", (SEC6,), "change", "AN-A", "reports.export", "X-A", 404,
      note="stored export containing D-A2 is withheld after D-A2 left G-A",
      setup=(("move D-A2 G-A->G-B", move("D-A2", "G-A", "G-B")),)),
    S("CHG-04", (SEC6,), "change", "AN-A", "aggregates.view", "aggregate:domain", 200,
      fs("D-A1"), note="aggregate shrinks with membership",
      setup=(("move D-A2 G-A->G-B", move("D-A2", "G-A", "G-B")),)),
    S("CHG-05", (ADM4,), "change", "AN-A", "findings.view", "list:finding", 403,
      note="binding removed: next request 403",
      setup=(("remove AN-A bindings", drop_bindings("AN-A")),)),
    S("CHG-06", (ADM5, SEC7), "change", "SA-A", "findings.view", "list:finding", 401,
      note="token revoked between requests",
      setup=(("revoke SA-A token", revoke_token("SA-A")),)),
    S("CHG-07", (SEC7,), "change", "AN-A", "findings.view", "list:finding", 401,
      note="account deactivated between requests",
      setup=(("deactivate AN-A", deactivate("AN-A")),)),
    S("CHG-08", (ADM4,), "change", "CUST-A", "findings.view", "list:finding", 403,
      note="custom role edited: permission removed applies to every holder",
      setup=(("finding_reader := {}", change_role("finding_reader", fs())),)),
    S("CHG-09", (ADM5, SEC6), "change", "SA-A", "jobs.view", "J-A", 404,
      note="job of a domain that left the service account's scope",
      setup=(("move D-A1 G-A->G-B", move("D-A1", "G-A", "G-B")),)),
]

#: Changes that the rules must refuse (status 0 in the matrix).
@dataclass(frozen=True)
class Change:
    id: str
    refs: tuple[str, ...]
    actor: str | None
    description: str
    run: Callable[[World], None]
    refused: bool


def bind(actor: str | None, target: str, role: str, scope: frozenset[str] | str) -> Callable[[World], None]:
    return lambda w: m.add_binding(w, actor, target, Binding(role, scope))  # type: ignore[arg-type]


CHANGES: list[Change] = [
    Change("VAL-01", (ADM4,), "ADMIN", "auditor role (has audit.view, global) bound with group scope",
           bind("ADMIN", "NOROLE", "compliance_auditor", fs("G-A")), True),
    Change("VAL-02", (ADM5,), "ADMIN", "service account bound to a role with users.manage",
           bind("ADMIN", "SA-A", "sa_admin_attempt", ORG), True),
    Change("VAL-03", (ADM5,), "INT", "integration administrator binds sa_reader on G-A to SA-A",
           bind("INT", "SA-A", "sa_reader", fs("G-A")), True),
    Change("VAL-04", (ADM4,), "AN-A", "analyst binds analyst role to NOROLE (no users.manage)",
           bind("AN-A", "NOROLE", "security_analyst", fs("G-A")), True),
    Change("VAL-05", (ADM4,), "ADMIN", "platform administrator binds analyst on G-B to NOROLE",
           bind("ADMIN", "NOROLE", "security_analyst", fs("G-B")), False),
    Change("VAL-06", (ADM4,), "ADMIN", "edit built-in role security_analyst",
           lambda w: m.define_role(w, "ADMIN", "security_analyst", fs()), True),
    Change("VAL-07", (ADM4,), "SECADM", "security administrator defines a custom role (no roles.manage)",
           lambda w: m.define_role(w, "SECADM", "x", fs("findings.view")), True),
    Change("VAL-08", (ADM4,), "ADMIN", "platform administrator defines custom role finding_triage",
           lambda w: m.define_role(w, "ADMIN", "finding_triage", fs("findings.view", "findings.triage")), False),
    Change("VAL-09", (ADM4, SEC6), "DM-A", "domain manager of G-A adds D-B1 to G-A (pulls a foreign domain in)",
           lambda w: m.add_membership(w, "DM-A", "D-B1", "G-A"), True),
    Change("VAL-10", (ADM4, SEC6), "DM-A", "domain manager of G-A adds D-A1 to G-B (pushes into a foreign group)",
           lambda w: m.add_membership(w, "DM-A", "D-A1", "G-B"), True),
    Change("VAL-11", (ADM4,), "ADMIN", "platform administrator adds D-U to G-A",
           lambda w: m.add_membership(w, "ADMIN", "D-U", "G-A"), False),
]
