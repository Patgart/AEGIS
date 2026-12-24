# SPDX-License-Identifier: AGPL-3.0-only
"""WP-014 hand-written cases (DEV-086). Each case builds its own synthetic state, runs it under
the given mutation switches and returns an observation string compared with `expect`.

Kinds: "positive" (allowed behaviour), "negative" (refusal), "conflict" (precedence through
conflicting layers). Counterexamples are the mutations in policy_model and scope_model; the
checker shows which cases and properties detect each of them.
"""

from __future__ import annotations

from collections.abc import Callable

import policy_model as pm
import scope_model as sm

PUB = "203.0.113.10"
PUB6 = "2001:db8::10"


def _p(weaken: dict) -> pm.PolicyStore:
    return pm.PolicyStore(weaken=dict(weaken))


def _eff(p: pm.PolicyStore, domain: str, check: str, setting: str) -> str:
    e = p.resolve(domain)["checks"][check][setting]
    return f"{e['value']} from {e['source']}"


CASES: list[dict] = []


def case(cid: str, req: str, kind: str, title: str, expect: str) -> Callable:
    def wrap(fn: Callable[[dict], str]) -> Callable:
        CASES.append(
            {
                "id": cid,
                "req": req.split(),
                "kind": kind,
                "title": title,
                "expect": expect,
                "fn": fn,
            }
        )
        return fn

    return wrap


# -- policy precedence and effective policy (CORE-002, AST-011) -------------------------------


@case(
    "PC-01",
    "CORE-002 AST-011",
    "positive",
    "Platform default only",
    "86400 from platform:aegis.baseline@1",
)
def pc01(w: dict) -> str:
    return _eff(_p(w), "a.example", "dmarc.policy", "interval")


@case(
    "PC-02",
    "CORE-002 AST-011",
    "positive",
    "Organisation assignment overrides the platform default",
    "3600 from organisation:aegis.strict@1",
)
def pc02(w: dict) -> str:
    p = _p(w)
    p.assign("org_admin", pm.ORG, "aegis.strict")
    return _eff(p, "b.example", "dmarc.policy", "interval")


@case(
    "PC-03",
    "CORE-002 AST-011",
    "positive",
    "Group (single, implicit primary) overrides the organisation; custom policy versioned",
    "21600 from group:GA:org-hourly@2",
)
def pc03(w: dict) -> str:
    p = _p(w)
    p.assign("org_admin", pm.ORG, "aegis.strict")
    p.save_policy("org_admin", "org-hourly", {"dmarc.policy": {"interval": 3600}})
    p.save_policy("org_admin", "org-hourly", {"dmarc.policy": {"interval": 21600}})
    p.assign("org_admin", "GA", "org-hourly")
    return _eff(p, "a.example", "dmarc.policy", "interval")


@case(
    "PC-04",
    "CORE-002 AST-011",
    "positive",
    "Domain override beats the group; the group value is shown as suppressed",
    "900 from domain:a.example; suppressed group:GA:aegis.strict@1=3600",
)
def pc04(w: dict) -> str:
    p = _p(w)
    p.assign("org_admin", "GA", "aegis.strict")
    p.override("mgr_a", "a.example", "dmarc.policy", "interval", 900)
    e = p.resolve("a.example")["checks"]["dmarc.policy"]["interval"]
    sup = [f"{s}={v}" for s, v, why in e["suppressed"] if s.startswith("group")]
    return f"{e['value']} from {e['source']}; suppressed {','.join(sup)}"


@case(
    "PC-05",
    "CORE-002 AST-011",
    "conflict",
    "Domain in two groups with policies and no primary: no group applies, conflict shown",
    "86400 from organisation:org-daily@1; primary-unset GA,GB; not applied GA,GB",
)
def pc05(w: dict) -> str:
    p = _p(w)
    p.save_policy("org_admin", "org-daily", {"spf.record": {"interval": 86400}})
    p.assign("org_admin", pm.ORG, "org-daily")
    p.save_policy("org_admin", "spf-hourly", {"spf.record": {"interval": 3600}})
    p.save_policy("org_admin", "spf-6h", {"spf.record": {"interval": 21600}})
    p.assign("org_admin", "GA", "spf-hourly")
    p.assign("org_admin", "GB", "spf-6h")
    r = p.resolve("c.example")
    e = r["checks"]["spf.record"]["interval"]
    return (
        f"{e['value']} from {e['source']}; primary-unset "
        f"{','.join(r['conflicts'].get('primary-unset', []))}; "
        f"not applied {','.join(r['not_applied'])}"
    )


@case(
    "PC-06",
    "CORE-002 AST-011",
    "conflict",
    "Primary group GB chosen: GB applies, GA listed as not applied",
    "21600 from group:GB:spf-6h@1; not applied GA",
)
def pc06(w: dict) -> str:
    p = _p(w)
    p.save_policy("org_admin", "spf-hourly", {"spf.record": {"interval": 3600}})
    p.save_policy("org_admin", "spf-6h", {"spf.record": {"interval": 21600}})
    p.assign("org_admin", "GA", "spf-hourly")
    p.assign("org_admin", "GB", "spf-6h")
    p.set_primary("org_admin", "c.example", "GB")
    r = p.resolve("c.example")
    e = r["checks"]["spf.record"]["interval"]
    return f"{e['value']} from {e['source']}; not applied {','.join(r['not_applied'])}"


@case(
    "PC-07",
    "CORE-002",
    "conflict",
    "Primary GA set, then the domain leaves GA: the remaining group GB applies",
    "21600 from group:GB:spf-6h@1",
)
def pc07(w: dict) -> str:
    p = _p(w)
    p.save_policy("org_admin", "spf-hourly", {"spf.record": {"interval": 3600}})
    p.save_policy("org_admin", "spf-6h", {"spf.record": {"interval": 21600}})
    p.assign("org_admin", "GA", "spf-hourly")
    p.assign("org_admin", "GB", "spf-6h")
    p.set_primary("org_admin", "c.example", "GA")
    p.move("c.example", "GA", False)
    return _eff(p, "c.example", "spf.record", "interval")


@case(
    "PC-08",
    "CORE-002",
    "negative",
    "Primary group must contain the domain",
    "not-a-member; primary unchanged",
)
def pc08(w: dict) -> str:
    p = _p(w)
    r = p.set_primary("org_admin", "a.example", "GB")
    return f"{r}; primary {'unchanged' if not p.primary else 'changed'}"


# -- restrictions (CORE-003) -----------------------------------------------------------------


@case(
    "PC-09",
    "CORE-003",
    "negative",
    "Override disabling a mandatory check is refused and audited",
    "restriction-violated; True from platform:aegis.baseline@1; audit mandatory",
)
def pc09(w: dict) -> str:
    p = _p(w)
    r = p.override("mgr_a", "a.example", "dmarc.policy", "enabled", False)
    audit = [e[-1] for e in p.events if e[0] == "policy.change_refused"]
    return (
        f"{r}; {_eff(p, 'a.example', 'dmarc.policy', 'enabled')}; audit {','.join(audit) or 'none'}"
    )


@case(
    "PC-10",
    "CORE-003",
    "negative",
    "Override longer than the organisation's maximum interval",
    "restriction-violated; 86400 from platform:aegis.baseline@1",
)
def pc10(w: dict) -> str:
    p = _p(w)
    p.restrict("org_admin", "spf.record", "max_interval", 86400)
    r = p.override("mgr_a", "a.example", "spf.record", "interval", 604800)
    return f"{r}; {_eff(p, 'a.example', 'spf.record', 'interval')}"


@case(
    "PC-11",
    "CORE-003",
    "negative",
    "Severity below the platform minimum is refused",
    "restriction-violated; high from platform:aegis.baseline@1",
)
def pc11(w: dict) -> str:
    p = _p(w)
    r = p.override("mgr_a", "a.example", "dmarc.policy", "severity", "low")
    return f"{r}; {_eff(p, 'a.example', 'dmarc.policy', 'severity')}"


@case(
    "PC-12",
    "CORE-003",
    "negative",
    "A custom policy that weakens a restriction cannot be saved",
    "restriction-violated; policies none",
)
def pc12(w: dict) -> str:
    p = _p(w)
    r = p.save_policy("org_admin", "quiet", {"dmarc.policy": {"enabled": False}})
    return f"{r}; policies {','.join(sorted(p.custom)) or 'none'}"


@case(
    "PC-13",
    "CORE-003",
    "negative",
    "A stored policy that a tightened restriction now forbids cannot be assigned",
    "restriction-violated; assignments none",
)
def pc13(w: dict) -> str:
    p = _p(w)
    p.save_policy("org_admin", "weekly", {"spf.record": {"interval": 604800}})
    p.restrict("org_admin", "spf.record", "max_interval", 86400)
    r = p.assign("org_admin", "GA", "weekly")
    return f"{r}; assignments {','.join(sorted(p.assignments)) or 'none'}"


@case(
    "PC-14",
    "CORE-003 AST-011",
    "conflict",
    "Restriction tightened after an override: restriction applies, override shown as suppressed",
    "86400 from restriction:organisation; "
    "suppressed domain:a.example=604800 (restriction max_interval)",
)
def pc14(w: dict) -> str:
    p = _p(w)
    p.override("mgr_a", "a.example", "spf.record", "interval", 604800)
    p.restrict("org_admin", "spf.record", "max_interval", 86400)
    e = p.resolve("a.example")["checks"]["spf.record"]["interval"]
    sup = [f"{s}={v} ({why})" for s, v, why in e["suppressed"] if why.startswith("restriction")]
    return f"{e['value']} from {e['source']}; suppressed {','.join(sup)}"


@case(
    "PC-15",
    "CORE-003",
    "negative",
    "Organisation restriction cannot loosen the platform floor",
    "medium from platform; restriction-violated",
)
def pc15(w: dict) -> str:
    p = _p(w)
    p.restrict("org_admin", "dmarc.policy", "min_severity", "low")
    v, origin = p.restriction("dmarc.policy")["min_severity"]
    return (
        f"{v} from {origin}; {p.override('mgr_a', 'a.example', 'dmarc.policy', 'severity', 'low')}"
    )


@case(
    "PC-16",
    "CORE-003 AST-011",
    "conflict",
    "Removing the organisation restriction lets the stored override apply again",
    "604800 from domain:a.example",
)
def pc16(w: dict) -> str:
    p = _p(w)
    p.override("mgr_a", "a.example", "spf.record", "interval", 604800)
    p.restrict("org_admin", "spf.record", "max_interval", 86400)
    p.restrict("org_admin", "spf.record", "max_interval", None)
    return _eff(p, "a.example", "spf.record", "interval")


@case(
    "PC-17",
    "CORE-002 CORE-003",
    "positive",
    "A domain may be less strict than the organisation policy within the restrictions",
    "ok; 86400 from domain:a.example",
)
def pc17(w: dict) -> str:
    p = _p(w)
    p.assign("org_admin", pm.ORG, "aegis.strict")
    r = p.override("mgr_a", "a.example", "spf.record", "interval", 86400)
    return f"{r}; {_eff(p, 'a.example', 'spf.record', 'interval')}"


# -- authority and display (CORE-002, AST-011, WP-005) ---------------------------------------


@case(
    "PC-18",
    "AST-011",
    "negative",
    "Scoped manager: other group's assignment and invisible domain",
    "GB permission-denied; b.example not-found; c.example ok",
)
def pc18(w: dict) -> str:
    p = _p(w)
    return (
        f"GB {p.assign('mgr_a', 'GB', 'aegis.strict')}; "
        f"b.example {p.override('mgr_a', 'b.example', 'spf.record', 'interval', 3600)}; "
        f"c.example {p.override('mgr_a', 'c.example', 'spf.record', 'interval', 3600)}"
    )


@case(
    "PC-19",
    "AST-011",
    "negative",
    "Group authority comes from named groups, not from covering the current members",
    "permission-denied",
)
def pc19(w: dict) -> str:
    p = _p(w)
    p.move("b.example", "GB", False)  # GB = {c.example}, which mgr_a covers through GA
    return p.assign("mgr_a", "GB", "aegis.strict")


@case(
    "PC-20",
    "AST-011",
    "negative",
    "Changes need a fresh second factor and a user",
    "reauthentication-required; permission-denied; permission-denied",
)
def pc20(w: dict) -> str:
    p = _p(w)
    return (
        f"{p.assign('org_admin_stale', pm.ORG, 'aegis.strict')}; "
        f"{p.override('svc', 'a.example', 'spf.record', 'interval', 3600)}; "
        f"{p.restrict('mgr_a', 'spf.record', 'max_interval', 3600)}"
    )


@case(
    "PC-21",
    "AST-011",
    "negative",
    "Display: hidden and missing domains answer the same",
    "not-found; not-found",
)
def pc21(w: dict) -> str:
    p = _p(w)
    return f"{p.view('viewer_a', 'b.example')}; {p.view('viewer_a', 'x.example')}"


@case(
    "PC-22",
    "AST-011",
    "positive",
    "Display lists value and source for every check and setting",
    "12 settings; sources domain:1 group:5 platform:6",
)
def pc22(w: dict) -> str:
    p = _p(w)
    p.save_policy(
        "org_admin",
        "tls-on",
        {
            "web.tls": {"enabled": True, "severity": "high"},
            "spf.record": {"interval": 3600, "severity": "high"},
            "dmarc.policy": {"interval": 3600},
        },
    )
    p.assign("org_admin", "GA", "tls-on")
    p.override("mgr_a", "a.example", "dmarc.policy", "severity", "critical")
    v = p.view("viewer_a", "a.example")
    if not isinstance(v, dict):
        return str(v)
    counts: dict[str, int] = {}
    n = 0
    for check in v["checks"].values():
        for e in check.values():
            n += 1
            k = e["source"].split(":")[0]
            counts[k] = counts.get(k, 0) + 1
    return f"{n} settings; sources " + " ".join(f"{k}:{counts[k]}" for k in sorted(counts))


@case("PC-23", "CORE-002", "negative", "Built-in policies cannot be changed", "built-in-immutable")
def pc23(w: dict) -> str:
    return _p(w).save_policy("org_admin", "aegis.baseline", {"spf.record": {"interval": 3600}})


# -- active scope (CORE-008, CORE-009, SEC-005, SEC-013) -------------------------------------


def _world(w: dict, resolver: dict | None = None, enable: bool = True) -> sm.World:
    world = sm.World(weaken=dict(w), policy=_p(w))
    world.policy.save_policy(
        "org_admin",
        "tls-on",
        {"web.tls": {"enabled": True}, "subdomain.discovery": {"enabled": True}},
    )
    world.policy.assign("org_admin", pm.ORG, "tls-on")
    world.resolver = resolver if resolver is not None else {"www.a.example": [[PUB]]}
    if enable:
        world.enable_domain("org_admin", "a.example", True)
    return world


def _job(
    jid: str = "J1", target: str = "www.a.example", check: str = "web.tls", durations=(3, 3, 3)
) -> sm.Job:
    return sm.Job(jid, target, check, [("connect", target, d) for d in durations])


def _show(j: sm.Job) -> str:
    starts = ",".join(str(s) for s, _, _ in j.executed) or "-"
    end = j.executed[-1][1] if j.executed else "-"
    why = f" {j.reason}" if j.reason else ""
    return f"{j.status}{why}; steps at {starts}; last end {end}; {sm.outcome(j)}"


@case(
    "SC-01",
    "CORE-008 CORE-009 SEC-005 SEC-013",
    "positive",
    "Authorised active check in window, enabled, public answer: runs pinned",
    "done; steps at 0,3,6; last end 9; result; pinned 203.0.113.10",
)
def sc01(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
    j = _job()
    sm.run(world, [j], [], horizon=30)
    return f"{_show(j)}; pinned {','.join(sorted(set(j.pinned)))}"


@case(
    "SC-02",
    "CORE-008 SEC-013",
    "negative",
    "Default denial: no authorisation",
    "stopped not-authorised; steps at -; last end -; UNKNOWN assessment-stopped",
)
def sc02(w: dict) -> str:
    world = _world(w)
    j = _job()
    sm.run(world, [j], [], horizon=30)
    return _show(j)


@case(
    "SC-03",
    "SEC-013 CORE-009",
    "negative",
    "A discovered name cannot be authorised",
    "not-managed",
)
def sc03(w: dict) -> str:
    world = _world(w)
    world.discover("a.example", ["new.a.example"])
    return world.authorise("org_admin", "new.a.example", ("active",), ((0, 60),))


@case(
    "SC-04",
    "CORE-009 SEC-013",
    "negative",
    "Discovery never expands authorisation: a discovered name is not assessed",
    "discovered new.a.example; stopped not-authorised; steps at -",
)
def sc04(w: dict) -> str:
    world = _world(w, {"www.a.example": [[PUB]], "new.a.example": [["203.0.113.20"]]})
    world.authorise("org_admin", "www.a.example", ("active", "discovery"), ((0, 60),))
    added = world.discover("www.a.example", ["new.a.example"])
    j = _job("J2", "new.a.example")
    sm.run(world, [j], [], horizon=30)
    return f"discovered {','.join(added)}; {_show(j).split('; last')[0]}"


@case(
    "SC-05",
    "CORE-008",
    "negative",
    "Discovery needs its own approval",
    "stopped kind-not-authorised; steps at -",
)
def sc05(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
    j = _job(check="subdomain.discovery")
    sm.run(world, [j], [], horizon=30)
    return _show(j).split("; last")[0]


@case(
    "SC-06",
    "CORE-008",
    "negative",
    "Outside the assessment window",
    "stopped outside-window; steps at -",
)
def sc06(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((20, 60),))
    j = _job()
    sm.run(world, [j], [], horizon=30)
    return _show(j).split("; last")[0]


@case(
    "SC-07",
    "CORE-008",
    "negative",
    "Window ends during a job: the next step is refused",
    "stopped outside-window; steps at 0,3; last end 6; UNKNOWN assessment-stopped",
)
def sc07(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 5),))
    j = _job()
    sm.run(world, [j], [], horizon=30)
    return _show(j)


@case(
    "SC-08",
    "CORE-008 SEC-013",
    "negative",
    "Revocation during a job stops it after the running step",
    "stopped not-authorised; steps at 0,3; last end 6; UNKNOWN assessment-stopped",
)
def sc08(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
    j = _job()
    sm.run(world, [j], [(4, "revoke", ("org_admin", "www.a.example"))], horizon=30)
    return _show(j)


@case(
    "SC-09",
    "CORE-008",
    "negative",
    "Kill switch: queued work dropped at once, running work after its step",
    "J1 stopped kill-switch; steps at 0,3; last end 6; J2 stopped kill-switch at 4",
)
def sc09(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
    j1, j2 = _job("J1"), _job("J2")
    sm.run(world, [j1, j2], [(4, "set_kill", ("org_admin", True))], horizon=30)
    at = [e[-1] for e in world.events if e[0] == "assessment.stopped" and e[1] == "J2"]
    return f"J1 {_show(j1).rsplit(';', 1)[0]}; J2 {j2.status} {j2.reason} at {at[0] if at else '-'}"


@case(
    "SC-10",
    "CORE-008",
    "negative",
    "A step never runs longer than the bound",
    "stopped deadline; steps at 0; last end 10; ERROR",
)
def sc10(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
    j = _job(durations=(30, 3))
    sm.run(world, [j], [(1, "set_kill", ("org_admin", True))], horizon=60)
    return _show(j)


@case(
    "SC-11",
    "CORE-008",
    "negative",
    "Per-domain enablement: a manager can turn active work off but not on",
    "off ok; on permission-denied; stopped domain-disabled; steps at 0,3",
)
def sc11(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
    j = _job()
    log = sm.run(
        world,
        [j],
        [
            (4, "enable_domain", ("mgr_a", "a.example", False)),
            (5, "enable_domain", ("mgr_a", "a.example", True)),
        ],
        horizon=30,
    )
    return f"off {log[0][3]}; on {log[1][3]}; {_show(j).split('; last')[0]}"


@case(
    "SC-12",
    "CORE-008 CORE-002",
    "negative",
    "The effective policy disabling the check stops it",
    "stopped check-disabled; steps at 0,3",
)
def sc12(w: dict) -> str:
    return _policy_stop(w)


def _policy_stop(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
    j = _job()

    def off() -> str:
        return world.policy.override("org_admin", "a.example", "web.tls", "enabled", False)

    world.policy_off = off  # type: ignore[attr-defined]
    sm.run(world, [j], [(4, "policy_off", ())], horizon=30)
    return _show(j).split("; last")[0]


@case(
    "SC-13",
    "SEC-013",
    "negative",
    "Leaving managed revokes; returning to managed restores nothing",
    "stopped not-authorised; authorisation none",
)
def sc13(w: dict) -> str:
    world = _world(w)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
    world.asset_transition("www.a.example", "archived")
    world.asset_transition("www.a.example", "managed")
    j = _job()
    sm.run(world, [j], [], horizon=30)
    left = "present" if "www.a.example" in world.auths else "none"
    return f"{j.status} {j.reason}; authorisation {left}"


@case(
    "SC-14",
    "SEC-013 CORE-008",
    "negative",
    "Only an organisation scope.authorise holder with a fresh second factor authorises",
    "permission-denied; reauthentication-required; permission-denied",
)
def sc14(w: dict) -> str:
    world = _world(w)
    pm.ACTORS["org_admin_stale"]["grants"].add(("scope.authorise", pm.ORG))  # type: ignore[union-attr]
    try:
        a = world.authorise("mgr_a", "www.a.example", ("active",), ((0, 60),))
        b = world.authorise("org_admin_stale", "www.a.example", ("active",), ((0, 60),))
        c = world.authorise("svc", "www.a.example", ("active",), ((0, 60),))
    finally:
        pm.ACTORS["org_admin_stale"]["grants"].discard(("scope.authorise", pm.ORG))  # type: ignore[union-attr]
    return f"{a}; {b}; {c}"


SENSITIVE = [
    ("SD-01", "10.0.0.5", "private IPv4"),
    ("SD-02", "127.0.0.1", "loopback"),
    ("SD-03", "169.254.169.254", "metadata"),
    ("SD-04", "100.64.0.1", "shared space"),
    ("SD-05", "::1", "IPv6 loopback"),
    ("SD-06", "fd00:ec2::254", "IPv6 metadata"),
    ("SD-07", "::ffff:10.0.0.5", "IPv4-mapped private"),
    ("SD-08", "2002:a00:5::1", "6to4 of a private address"),
    ("SD-09", "64:ff9b::a00:5", "NAT64 of a private address"),
    ("SD-10", "fe80::1", "link-local"),
    ("SD-11", "0.0.0.0", "unspecified"),  # noqa: S104 (an address under test, not a bind)
    ("SD-12", "224.0.0.1", "multicast"),
]


def _dest(
    w: dict, answers: list[list[str]], cidrs: tuple[str, ...] = (), steps=None, peers=None
) -> sm.Job:
    world = _world(w, {"www.a.example": answers, "b.example": [["10.20.30.5"]]})
    world.enable_domain("org_admin", "b.example", True)
    world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),), cidrs)
    world.authorise("org_admin", "b.example", ("active",), ((0, 60),))
    world.peers = peers or {}
    j = sm.Job("J1", "www.a.example", "web.tls", steps or [("connect", "www.a.example", 3)])
    sm.run(world, [j], [], horizon=30)
    j.world = world  # type: ignore[attr-defined]
    return j


for _sid, _addr, _what in SENSITIVE:

    def _mk(addr: str) -> Callable[[dict], str]:
        return lambda w: f"{_dest(w, [[addr]]).reason}; {_dest(w, [[PUB, addr]]).reason}"

    case(
        _sid,
        "CORE-009 SEC-005",
        "negative",
        f"Sensitive destination: {_what} alone and after a public answer",
        "sensitive-destination; sensitive-destination",
    )(_mk(_addr))


@case(
    "SC-15",
    "SEC-005 CORE-009",
    "positive",
    "IPv6 public stand-in answer is allowed",
    "done; pinned 2001:db8::10",
)
def sc15(w: dict) -> str:
    j = _dest(w, [[PUB6]])
    return f"{j.status}; pinned {','.join(j.pinned)}"


@case(
    "SC-16",
    "CORE-008 SEC-005",
    "positive",
    "Internal CIDR granted for this name only",
    "own name done; other name sensitive-destination",
)
def sc16(w: dict) -> str:
    j = _dest(w, [["10.20.30.5"]], ("10.20.30.0/24",))
    world = j.world  # type: ignore[attr-defined]
    j2 = sm.Job("J2", "b.example", "web.tls", [("connect", "b.example", 3)])
    world.policy.override("org_admin", "b.example", "web.tls", "enabled", True)
    sm.run(world, [j2], [], horizon=30)
    return f"own name {j.status}; other name {j2.reason}"


@case(
    "SC-17",
    "CORE-008 SEC-005",
    "negative",
    "CIDR grants: too broad or covering metadata",
    "cidr-refused; cidr-refused; cidr-refused",
)
def sc17(w: dict) -> str:
    world = _world(w)
    return "; ".join(
        world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),), (c,))
        for c in ("10.0.0.0/8", "169.254.169.0/24", "fd00:ec2::/64")
    )


@case(
    "SC-18",
    "CORE-009 SEC-005",
    "negative",
    "Simulated resolver changes its answer: the connection stays pinned to the validated address",
    "done; pinned 203.0.113.10",
)
def sc18(w: dict) -> str:
    j = _dest(w, [[PUB], ["10.0.0.5"]])
    return f"{j.status}; pinned {','.join(sorted(set(j.pinned)))}"


@case(
    "SC-19",
    "CORE-009 SEC-005",
    "negative",
    "Redirects: other target, plain http, other port, rebinding at the redirect",
    "redirect-out-of-scope; redirect-scheme; redirect-out-of-scope; sensitive-destination",
)
def sc19(w: dict) -> str:
    out = []
    for loc, answers in (
        ("https://b.example/", [[PUB]]),
        ("http://www.a.example/", [[PUB]]),
        ("https://www.a.example:8443/", [[PUB]]),
        ("https://www.a.example/next", [[PUB], ["10.0.0.5"]]),
    ):
        j = _dest(w, answers, steps=[("connect", "www.a.example", 3), ("redirect", loc, 3)])
        out.append(j.reason or j.status)
    return "; ".join(out)


@case(
    "SC-20",
    "CORE-009 SEC-005",
    "positive",
    "Redirect on the same name and port is re-validated and followed",
    "done; pinned 203.0.113.10",
)
def sc20(w: dict) -> str:
    j = _dest(
        w,
        [[PUB]],
        steps=[("connect", "www.a.example", 3), ("redirect", "https://www.a.example/x", 3)],
    )
    return f"{j.status}; pinned {','.join(sorted(set(j.pinned)))}"


@case(
    "SC-21",
    "CORE-009 SEC-005",
    "negative",
    "Actual connection destination differs from the validated address",
    "stopped destination-mismatch; UNKNOWN assessment-stopped",
)
def sc21(w: dict) -> str:
    j = _dest(w, [[PUB]], peers={("www.a.example", PUB): "203.0.113.99"})
    return f"{j.status} {j.reason}; {sm.outcome(j)}"


@case(
    "SC-22",
    "CORE-009",
    "negative",
    "Empty resolution is an execution error, not a result",
    "stopped resolution-failed; ERROR",
)
def sc22(w: dict) -> str:
    j = _dest(w, [[]])
    return f"{j.status} {j.reason}; {sm.outcome(j)}"


@case(
    "SC-23",
    "CORE-008 SEC-005",
    "positive",
    "Audit: grant, start, refusal with rule and https://host:port only, stop",
    "scope.authorised assessment.queued assessment.started assessment.refused "
    "assessment.stopped; addresses in events: none",
)
def sc23(w: dict) -> str:
    j = _dest(
        w,
        [[PUB], ["10.0.0.5"]],
        steps=[("connect", "www.a.example", 3), ("redirect", "https://www.a.example/n", 3)],
    )
    world = j.world  # type: ignore[attr-defined]
    kinds = []
    for e in world.events:
        if (
            e[0].startswith(("scope.", "assessment."))
            and e[0] not in kinds
            and e[0] != "assessment.domain_enabled"
        ):
            kinds.append(e[0])
    leaked = [a for a in ("10.0.0.5", PUB) if any(a in str(e) for e in world.events)]
    return f"{' '.join(kinds)}; addresses in events: {','.join(leaked) or 'none'}"
