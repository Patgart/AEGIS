# SPDX-License-Identifier: AGPL-3.0-only
"""WP-014 reference model, part 1: monitoring policy resolution (CORE-002, CORE-003, AST-011).
Offline design aid for COORD-20261223-PO-014 (DEV-086), corrected for COORD-20261224-PO-002
(DEV-087: F-088, DEC-065 D-1 to D-4, D-10). Standard library only.

Not product code: no schema, API, dependency, network or real data. Domains are reserved
example names, groups and actors are synthetic.

Rules (numbered as in WP-014-policy-and-scope-design.md section 3):
- P1 layers: platform default policy, organisation assignment, assignment of the domain's
  primary policy group (ADR-030), domain override. Per check and setting, the most specific
  layer that sets a value wins; the source names the layer, the policy and its version.
- P2 group conflicts: only the primary policy group of a domain contributes. Without a valid
  primary (unset, or no longer a member) the single group with an assigned policy applies; a
  domain in two or more such groups gets no group layer and the display flags "primary-unset"
  with the candidate groups (D-1; the scope guard blocks new active starts until resolved).
  Other groups' policies are listed as not applied. No merging across groups.
- P3 restrictions: platform restrictions (built in) and organisation restrictions; the effective
  restriction is the stricter of the two per field (mandatory check, maximum interval, minimum
  severity). The organisation can tighten but never loosen the platform floor (D-2). A
  restriction value is validated before anything changes (F-088): mandatory is a boolean,
  max_interval one of INTERVALS (an integer, not a boolean), min_severity one of SEVERITIES, and
  a value looser than the platform floor is refused; a refusal is audited without the value and
  changes nothing. Restrictions shape the effective policy only; they never grant assessment
  authority (the scope guard still requires authorisation, window and enablement).
- P3a loosening (D-3): removing or loosening an organisation restriction, which can make
  retained suppressed values effective again, needs an explicit confirmation; without it the
  operation answers "confirmation-required" and changes nothing, and `restriction_effects`
  lists every domain, check and setting whose effective value would change. A confirmed
  loosening is audited with the number of effects.
- P4 write check: a policy version, assignment or override whose value is weaker than the
  effective restriction is refused ("restriction-violated") and changes nothing.
- P5 resolution clamp: if a restriction is tightened later, a stored weaker value stays stored
  but is not applied: the effective value is the restriction's, the source is the restriction,
  and the display lists the suppressed value. Weakening is therefore impossible by any order of
  operations (property PP1).
- P6 a policy below the restriction is free to differ from higher layers: a domain override may
  be less strict than the organisation's policy as long as it respects the restrictions
  (restrictions are floors, policies are defaults).
- P7 authority (WP-005 R3 to R13): custom policies, organisation assignments and restrictions
  are organisation objects (organisation-scope policies.manage; restrictions settings.manage);
  a group assignment needs policies.manage authority over the named group; a primary group or
  override needs policies.manage covering the domain (and authority over the primary group).
  Every change needs a fresh second factor; a service account changes nothing. Capability is
  checked before lookup; a domain the actor cannot see is "not-found" like a missing one.
- P8 display (AST-011): needs domains.view covering the domain; shows value, source, suppressed
  values and conflicts for every check and setting. D-10: a group the viewer has no domains.view
  over is never named: its sources (applied or suppressed) read "group:withheld", conflict
  candidates read "withheld" and not-applied groups "withheld".
- P9 audit: every change records actor, object and the new value; every refused weakening
  records the attempt without changing anything.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

CHECKS: dict[str, str] = {
    "dmarc.policy": "passive",
    "spf.record": "passive",
    "web.tls": "active",
    "subdomain.discovery": "discovery",
}
SETTINGS = ("enabled", "interval", "severity")
SEVERITIES = ("info", "low", "medium", "high", "critical")
INTERVALS = (900, 3600, 21600, 86400, 604800)
DOMAINS = ("a.example", "b.example", "c.example")
GROUPS = ("GA", "GB")
ORG = "org"

BUILTIN: dict[str, dict[str, dict[str, object]]] = {
    "aegis.baseline": {
        "dmarc.policy": {"enabled": True, "interval": 86400, "severity": "high"},
        "spf.record": {"enabled": True, "interval": 86400, "severity": "medium"},
        "web.tls": {"enabled": False, "interval": 86400, "severity": "medium"},
        "subdomain.discovery": {"enabled": False, "interval": 604800, "severity": "low"},
    },
    "aegis.strict": {
        "dmarc.policy": {"enabled": True, "interval": 3600, "severity": "critical"},
        "spf.record": {"enabled": True, "interval": 3600, "severity": "high"},
        "web.tls": {"enabled": True, "interval": 21600, "severity": "high"},
        "subdomain.discovery": {"enabled": False, "interval": 86400, "severity": "medium"},
    },
}
PLATFORM_DEFAULT = "aegis.baseline"
# Built-in floors that no organisation setting can loosen.
PLATFORM_RESTRICTIONS: dict[str, dict[str, object]] = {
    "dmarc.policy": {"mandatory": True, "max_interval": 604800, "min_severity": "medium"},
    "spf.record": {"mandatory": False, "max_interval": 604800, "min_severity": None},
    "web.tls": {"mandatory": False, "max_interval": None, "min_severity": None},
    "subdomain.discovery": {"mandatory": False, "max_interval": None, "min_severity": None},
}
RESTRICTION_FIELDS = ("mandatory", "max_interval", "min_severity")

# Synthetic actors: bindings as (permission, scope) with scope ORG or a group name.
ACTORS: dict[str, dict[str, object]] = {
    "org_admin": {
        "kind": "user",
        "fresh": True,
        "grants": {
            ("policies.manage", ORG),
            ("settings.manage", ORG),
            ("domains.view", ORG),
            ("scope.authorise", ORG),
        },
    },
    "org_admin_stale": {
        "kind": "user",
        "fresh": False,
        "grants": {("policies.manage", ORG), ("settings.manage", ORG), ("domains.view", ORG)},
    },
    "mgr_a": {
        "kind": "user",
        "fresh": True,
        "grants": {("policies.manage", "GA"), ("domains.view", "GA")},
    },
    "viewer_a": {"kind": "user", "fresh": True, "grants": {("domains.view", "GA")}},
    "viewer_b": {"kind": "user", "fresh": True, "grants": {("domains.view", "GB")}},
    "svc": {
        "kind": "service_account",
        "fresh": False,
        "grants": {("domains.view", ORG), ("assessments.run", ORG)},
    },
}

# Mutation switches (counterexamples). Each must be detected by a case or a property.
MUTATIONS: dict[str, str] = {
    "no_write_check": "P4 removed: weaker values are stored",
    "no_clamp": "P5 removed: only the write check protects the restriction",
    "org_loosens_platform": "P3: an organisation restriction replaces the platform floor",
    "first_group_wins": "P2: the first group by name with a policy applies, not the primary",
    "all_groups_stacked": "P2: every group's policy is stacked (the last group by name wins)",
    "least_specific_wins": "P1: the organisation layer beats group and domain",
    "group_authority_by_member": "P7: group authority from current members, not named groups",
    "view_without_cover": "P8: display without domains.view over the domain",
    "no_refusal_audit": "P9: refused weakening not recorded",
    "stale_mfa_accepted": "P7: changes accepted without a fresh second factor",
    "restrict_unvalidated": "P3 (F-088): restriction values stored without type or range checks",
    "loosen_without_confirmation": "P3a (D-3): loosening applies without confirmation",
    "hidden_source_shown": "P8 (D-10): hidden group names shown to the viewer",
}

WITHHELD = "withheld"


def sev_rank(value: object) -> int:
    return SEVERITIES.index(str(value))


@dataclass
class PolicyStore:
    weaken: dict[str, bool] = field(default_factory=dict)
    groups: dict[str, set[str]] = field(
        default_factory=lambda: {"GA": {"a.example", "c.example"}, "GB": {"b.example", "c.example"}}
    )
    primary: dict[str, str] = field(default_factory=dict)
    # custom policies: name -> list of versions (each a partial mapping check -> settings)
    custom: dict[str, list[dict[str, dict[str, object]]]] = field(default_factory=dict)
    assignments: dict[str, str] = field(default_factory=dict)  # "org" or group -> policy name
    overrides: dict[str, dict[str, dict[str, object]]] = field(default_factory=dict)
    org_restrictions: dict[str, dict[str, object]] = field(default_factory=dict)
    events: list[tuple] = field(default_factory=list)

    def clone(self) -> PolicyStore:
        return copy.deepcopy(self)

    # -- restrictions --------------------------------------------------------------------------

    def restriction(self, check: str) -> dict[str, tuple[object, str]]:
        """Effective restriction per field as (value, origin)."""
        out: dict[str, tuple[object, str]] = {}
        plat = PLATFORM_RESTRICTIONS[check]
        org = self.org_restrictions.get(check, {})
        for f in RESTRICTION_FIELDS:
            p, o = plat.get(f), org.get(f)
            if f not in org:
                out[f] = (p, "platform")
            elif self.weaken.get("org_loosens_platform"):
                out[f] = (o, "organisation")
            else:
                out[f] = _stricter(f, p, o)
        return out

    def violation(self, check: str, setting: str, value: object) -> str | None:
        """The restriction field a value would weaken, or None."""
        r = self.restriction(check)
        if setting == "enabled" and r["mandatory"][0] and value is False:
            return "mandatory"
        cap, floor = r["max_interval"][0], r["min_severity"][0]
        if setting == "interval" and cap is not None and int(value) > int(cap):  # type: ignore[arg-type]
            return "max_interval"
        if setting == "severity" and floor is not None and sev_rank(value) < sev_rank(floor):
            return "min_severity"
        return None

    def _restricted_value(self, check: str, f: str) -> object:
        value = self.restriction(check)[f][0]
        return {"mandatory": True}.get(f, value)

    # -- authority -----------------------------------------------------------------------------

    def _has(self, actor: str, perm: str, scope: str) -> bool:
        return (perm, scope) in ACTORS[actor]["grants"]  # type: ignore[operator]

    def _capable(self, actor: str, perm: str) -> bool:
        return any(p == perm for p, _ in ACTORS[actor]["grants"])  # type: ignore[attr-defined]

    def covers(self, actor: str, perm: str, domain: str) -> bool:
        if self._has(actor, perm, ORG):
            return True
        return any(self._has(actor, perm, g) for g in GROUPS if domain in self.groups[g])

    def authority_over_group(self, actor: str, perm: str, group: str) -> bool:
        if self._has(actor, perm, ORG):
            return True
        if self.weaken.get("group_authority_by_member"):
            members = self.groups.get(group, set())
            return bool(members) and all(self.covers(actor, perm, d) for d in members)
        return self._has(actor, perm, group)

    def _gate(self, actor: str, perm: str) -> str | None:
        """Capability and fresh second factor, before any lookup (WP-005 R5, R13)."""
        a = ACTORS[actor]
        if a["kind"] != "user" or not self._capable(actor, perm):
            return "permission-denied"
        if not a["fresh"] and not self.weaken.get("stale_mfa_accepted"):
            return "reauthentication-required"
        return None

    # -- validation ----------------------------------------------------------------------------

    def _validate(self, values: dict[str, dict[str, object]]) -> str | None:
        for check, settings in values.items():
            if check not in CHECKS:
                return "unknown-check"
            for s, v in settings.items():
                if s == "enabled" and not isinstance(v, bool):
                    return "invalid-value"
                if s == "interval" and v not in INTERVALS:
                    return "invalid-value"
                if s == "severity" and v not in SEVERITIES:
                    return "invalid-value"
                if s not in SETTINGS:
                    return "invalid-value"
        return None

    def _weakens(self, actor: str, op: str, obj: str, values: dict) -> str | None:
        if self.weaken.get("no_write_check"):
            return None
        for check in sorted(values):
            for s in sorted(values[check]):
                f = self.violation(check, s, values[check][s])
                if f:
                    if not self.weaken.get("no_refusal_audit"):
                        self.events.append(("policy.change_refused", actor, op, obj, check, s, f))
                    return "restriction-violated"
        return None

    # -- operations ----------------------------------------------------------------------------

    def save_policy(self, actor: str, name: str, values: dict) -> str:
        """Create a custom policy or add a version (organisation object)."""
        g = self._gate(actor, "policies.manage")
        if g or not self._has(actor, "policies.manage", ORG):
            return g or "permission-denied"
        if name in BUILTIN:
            return "built-in-immutable"
        bad = self._validate(values) or self._weakens(actor, "save_policy", name, values)
        if bad:
            return bad
        self.custom.setdefault(name, []).append(copy.deepcopy(values))
        self.events.append(("policy.saved", actor, name, len(self.custom[name])))
        return "ok"

    def assign(self, actor: str, scope: str, name: str | None) -> str:
        """Assign (or with None remove) a policy for the organisation or a group."""
        g = self._gate(actor, "policies.manage")
        if g:
            return g
        if scope == ORG:
            if not self._has(actor, "policies.manage", ORG):
                return "permission-denied"
        elif scope not in GROUPS or not self.authority_over_group(actor, "policies.manage", scope):
            return "permission-denied"
        if name is not None:
            if name not in BUILTIN and name not in self.custom:
                return "unknown-policy"
            bad = self._weakens(actor, "assign", scope, self.policy_values(name)[0])
            if bad:
                return bad
            self.assignments[scope] = name
        else:
            self.assignments.pop(scope, None)
        self.events.append(("policy.assigned", actor, scope, name))
        return "ok"

    def set_primary(self, actor: str, domain: str, group: str | None) -> str:
        g = self._gate(actor, "policies.manage")
        if g:
            return g
        if domain not in DOMAINS or not self.covers(actor, "domains.view", domain):
            return "not-found"
        if not self.covers(actor, "policies.manage", domain):
            return "permission-denied"
        if group is not None:
            if group not in GROUPS or not self.authority_over_group(
                actor, "policies.manage", group
            ):
                return "permission-denied"
            if domain not in self.groups[group]:
                return "not-a-member"
            self.primary[domain] = group
        else:
            self.primary.pop(domain, None)
        self.events.append(("policy.primary_set", actor, domain, group))
        return "ok"

    def override(self, actor: str, domain: str, check: str, setting: str, value: object) -> str:
        g = self._gate(actor, "policies.manage")
        if g:
            return g
        if domain not in DOMAINS or not self.covers(actor, "domains.view", domain):
            return "not-found"
        if not self.covers(actor, "policies.manage", domain):
            return "permission-denied"
        values = {check: {setting: value}}
        bad = self._validate(values) or self._weakens(actor, "override", domain, values)
        if bad:
            return bad
        self.overrides.setdefault(domain, {}).setdefault(check, {})[setting] = value
        self.events.append(("policy.override_set", actor, domain, check, setting, value))
        return "ok"

    def clear_override(self, actor: str, domain: str, check: str, setting: str) -> str:
        g = self._gate(actor, "policies.manage")
        if g:
            return g
        if domain not in DOMAINS or not self.covers(actor, "domains.view", domain):
            return "not-found"
        if not self.covers(actor, "policies.manage", domain):
            return "permission-denied"
        self.overrides.get(domain, {}).get(check, {}).pop(setting, None)
        self.events.append(("policy.override_cleared", actor, domain, check, setting))
        return "ok"

    def restrict(self, actor: str, check: str, f: str, value: object, confirm: bool = False) -> str:
        """Set (or with None remove) an organisation restriction field (P3, P3a)."""
        g = self._gate(actor, "settings.manage")
        if g or not self._has(actor, "settings.manage", ORG):
            return g or "permission-denied"
        if check not in CHECKS or f not in RESTRICTION_FIELDS:
            return "unknown-check"
        bad = (
            None if self.weaken.get("restrict_unvalidated") else restriction_error(check, f, value)
        )
        if bad:
            self.events.append(("policy.restriction_refused", actor, check, f, bad))
            return bad
        before = self.restriction(check)[f][0]
        after = self._with_restriction(check, f, value).restriction(check)[f][0]
        loosens = _looser(f, after, before)
        if loosens and confirm is not True and not self.weaken.get("loosen_without_confirmation"):
            return "confirmation-required"
        effects = len(self.restriction_effects(check, f, value)) if loosens else 0
        self._set_restriction(check, f, value)
        if loosens:
            self.events.append(("policy.restriction_loosened", actor, check, f, value, effects))
        else:
            self.events.append(("policy.restriction_set", actor, check, f, value))
        return "ok"

    def _set_restriction(self, check: str, f: str, value: object) -> None:
        if value is None:
            self.org_restrictions.get(check, {}).pop(f, None)
            if not self.org_restrictions.get(check, True):
                del self.org_restrictions[check]
        else:
            self.org_restrictions.setdefault(check, {})[f] = value

    def _with_restriction(self, check: str, f: str, value: object) -> PolicyStore:
        other = self.clone()
        other._set_restriction(check, f, value)
        return other

    def restriction_effects(self, check: str, f: str, value: object) -> list[tuple]:
        """D-3 preview: (domain, setting, effective now, effective after) for every domain and
        setting of `check` that the change would alter. Changes nothing."""
        other = self._with_restriction(check, f, value)
        out = []
        for d in DOMAINS:
            now, then = self.resolve(d)["checks"][check], other.resolve(d)["checks"][check]
            for s in SETTINGS:
                if now[s]["value"] != then[s]["value"]:
                    out.append((d, s, now[s]["value"], then[s]["value"]))
        return out

    def move(self, domain: str, group: str, member: bool) -> None:
        """Group membership (a WP-005 operation, modelled without its authority checks)."""
        (self.groups[group].add if member else self.groups[group].discard)(domain)

    # -- resolution ----------------------------------------------------------------------------

    def policy_values(self, name: str) -> tuple[dict, str]:
        if name in BUILTIN:
            return BUILTIN[name], f"{name}@1"
        versions = self.custom[name]
        return versions[-1], f"{name}@{len(versions)}"

    def group_layer(self, domain: str) -> tuple[str | None, list[str], list[str]]:
        """(applied group, candidate groups when primary-unset, groups not applied)."""
        with_policy = sorted(
            g for g in GROUPS if domain in self.groups[g] and g in self.assignments
        )
        if self.weaken.get("first_group_wins"):
            return (with_policy[0] if with_policy else None), [], with_policy[1:]
        p = self.primary.get(domain)
        valid = p is not None and domain in self.groups[p]
        if valid:
            applied = p if p in self.assignments else None
            return applied, [], [g for g in with_policy if g != p]
        if len(with_policy) == 1:
            return with_policy[0], [], []
        if with_policy:
            return None, with_policy, with_policy
        return None, [], []

    def resolve(self, domain: str) -> dict:
        """Effective policy: per check and setting the value, its source and what was
        suppressed, plus conflict flags (P1 to P6)."""
        layers: list[tuple[str, dict]] = []
        base, ver = self.policy_values(PLATFORM_DEFAULT)
        layers.append((f"platform:{ver}", base))
        if ORG in self.assignments:
            v, ver = self.policy_values(self.assignments[ORG])
            layers.append((f"organisation:{ver}", v))
        applied, candidates, not_applied = self.group_layer(domain)
        if self.weaken.get("all_groups_stacked"):
            for g in sorted(
                g for g in GROUPS if domain in self.groups[g] and g in self.assignments
            ):
                v, ver = self.policy_values(self.assignments[g])
                layers.append((f"group:{g}:{ver}", v))
        elif applied:
            v, ver = self.policy_values(self.assignments[applied])
            layers.append((f"group:{applied}:{ver}", v))
        if self.overrides.get(domain):
            layers.append((f"domain:{domain}", self.overrides[domain]))
        if self.weaken.get("least_specific_wins"):
            layers = [layers[0], *reversed(layers[1:])]
        effective: dict[str, dict[str, dict]] = {}
        for check in CHECKS:
            effective[check] = {}
            for s in SETTINGS:
                value, source, suppressed = None, None, []
                for name, vals in layers:
                    if s in vals.get(check, {}):
                        if value is not None:
                            suppressed.append((source, value, "more specific layer"))
                        value, source = vals[check][s], name
                f = self.violation(check, s, value)
                if f and not self.weaken.get("no_clamp"):
                    suppressed.append((source, value, f"restriction {f}"))
                    rf = {"enabled": "mandatory", "interval": "max_interval"}.get(s, "min_severity")
                    value = self._restricted_value(check, rf)
                    source = f"restriction:{self.restriction(check)[rf][1]}"
                effective[check][s] = {"value": value, "source": source, "suppressed": suppressed}
        conflicts = {"primary-unset": candidates} if candidates else {}
        return {"checks": effective, "conflicts": conflicts, "not_applied": not_applied}

    def view(self, actor: str, domain: str) -> dict | str:
        """AST-011 display (P8, D-10)."""
        if not self._capable(actor, "domains.view"):
            return "permission-denied"
        if domain not in DOMAINS:
            return "not-found"
        if not self.covers(actor, "domains.view", domain) and not self.weaken.get(
            "view_without_cover"
        ):
            return "not-found"
        r = self.resolve(domain)
        if self._has(actor, "domains.view", ORG) or self.weaken.get("hidden_source_shown"):
            return r
        hidden = {g for g in GROUPS if not self._has(actor, "domains.view", g)}

        def src(source: str | None) -> str | None:
            if source and source.startswith("group:") and source.split(":")[1] in hidden:
                return f"group:{WITHHELD}"
            return source

        for check in r["checks"].values():
            for e in check.values():
                e["source"] = src(e["source"])
                e["suppressed"] = [(src(s), v, why) for s, v, why in e["suppressed"]]
        cands = r["conflicts"].get("primary-unset")
        if cands and hidden & set(cands):
            r["conflicts"]["primary-unset"] = [WITHHELD]
        shown = [g for g in r["not_applied"] if g not in hidden]
        r["not_applied"] = shown + ([WITHHELD] if len(shown) < len(r["not_applied"]) else [])
        return r


def restriction_error(check: str, f: str, value: object) -> str | None:
    """F-088: type, range and enum of a restriction value, and the platform floor (D-2).
    None (clearing) is always well formed."""
    if value is None:
        return None
    plat = PLATFORM_RESTRICTIONS[check][f]
    if f == "mandatory":
        if type(value) is not bool:
            return "invalid-value"
        return "below-platform-floor" if plat and not value else None
    if f == "max_interval":
        if type(value) is not int or value not in INTERVALS:
            return "invalid-value"
        return "below-platform-floor" if plat is not None and value > int(plat) else None  # type: ignore[arg-type]
    if type(value) is not str or value not in SEVERITIES:
        return "invalid-value"
    return "below-platform-floor" if plat is not None and sev_rank(value) < sev_rank(plat) else None


def _looser(f: str, new: object, old: object) -> bool:
    """Whether the effective restriction field `new` is looser than `old`."""
    if f == "mandatory":
        return bool(old) and not new
    if old is None:
        return False
    if new is None:
        return True
    if f == "max_interval":
        return int(new) > int(old)  # type: ignore[call-overload]
    return sev_rank(new) < sev_rank(old)


def _stricter(f: str, a: object, b: object) -> tuple[object, str]:
    if f == "mandatory":
        return (bool(a) or bool(b)), ("platform" if a else "organisation")
    if a is None:
        return b, "organisation"
    if b is None:
        return a, "platform"
    if f == "max_interval":
        return (a, "platform") if int(a) <= int(b) else (b, "organisation")  # type: ignore
    return (a, "platform") if sev_rank(a) >= sev_rank(b) else (b, "organisation")
