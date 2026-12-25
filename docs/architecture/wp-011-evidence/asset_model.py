# SPDX-License-Identifier: AGPL-3.0-only
"""WP-011 reference model of asset identity, inventory attributes and lifecycle (PO-026, DEV-075).

Offline design aid, standard library only. It states the proposed rules precisely so that the
hand-written case matrix (cases.py) can be checked against them. It is not product code: no
schema, no API, no network traffic, no DNS query. Identifiers are deterministic (A1, A2, ...)
so that expectations can name them; the product would use random UUIDs.

Rules (numbered as in WP-011-asset-identity-design.md section 4):
- I1 identity key = (namespace, normalised name); the stable id never derives from the name.
- I2 normalisation: outer whitespace stripped, one trailing root dot removed, ASCII labels lower
  case, non-ASCII labels NFC + lower case and encoded as A-labels; A-label input is validated by
  round trip; LDH rules, label <= 63, name <= 253 octets, at least two labels, no IP literal.
  Characters other than letters, marks, decimal digits and '-' are refused (no UTS #46 mapping
  of invisible characters); ß stays ß (no IDNA 2003 folding to "ss").
- I3 mixed-script labels are accepted with a warning and never merged with a look-alike.
- I4 a name that exists resolves to the existing identity: "duplicate" for a managed asset the
  actor can see; any other state needs its explicit transition; an actor who cannot see the
  existing asset learns only "name-unavailable".
- L1 lifecycle transitions only along ALLOWED; leaving "managed" revokes any assessment
  authorisation; no transition, attribute change, discovery or observation sets it.
- L2 assessment authorisation is a separate grant (op "authorise"), only for a managed asset and
  only by an organisation-scope holder of the proposed global permission "scope.authorise".
- G1 group membership and tags as in WP-005 section 3.3: adding a domain to a group needs
  authority over that group and over a group that already holds it (or organisation scope);
  tags never affect access.
- P1 responsible persons reference active accounts and grant nothing.
- C1 classifications are suggested or confirmed; only confirmed ones drive applicability;
  conflicting confirmed pairs are refused. Criticality is one of four levels or unset.
- D1 observations keep their DNS perspective; perspectives never merge and never change
  identity. Archived and excluded assets are not observed.
- F-078 (PO-003): every actor-facing operation on an existing asset goes through one lookup:
  capability first, then one "not-found" for a missing and a hidden asset, then authority.
- DEC-061 (PO-003): W-3 mixed-script registration needs explicit confirmation; W-5 lifecycle
  state "third-party"; W-6 authorisation needs a fresh second factor and never a service token;
  W-8 v0.2 accepts the public namespace only; W-9 lists hide archived and excluded by default.
"""

from __future__ import annotations

import copy
import re
import unicodedata
from dataclasses import dataclass, field

NAMESPACES = ("public", "internal:corp")
# DEC-061 W-8: v0.2 accepts the public namespace only; internal namespaces wait for AST-010
# (v0.4). The identity key keeps the namespace, so profile "v0.4" (one case) shows that an
# internal name stays a separate identity without re-keying.
PROFILE_NAMESPACES = {"v0.2": ("public",), "v0.4": NAMESPACES}
STATES = ("managed", "discovered", "third-party", "archived", "excluded")
ALLOWED = {
    ("discovered", "managed"): "asset.adopted",
    ("discovered", "third-party"): "asset.marked_third_party",
    ("discovered", "excluded"): "asset.excluded",
    ("third-party", "managed"): "asset.adopted",
    ("third-party", "excluded"): "asset.excluded",
    ("managed", "archived"): "asset.archived",
    ("managed", "third-party"): "asset.marked_third_party",
    ("managed", "excluded"): "asset.excluded",
    ("archived", "managed"): "asset.restored",
    ("archived", "excluded"): "asset.excluded",
    ("excluded", "discovered"): "asset.exclusion_lifted",
}
ORG_ONLY_TARGETS = ("excluded",)  # exclusion and its lifting change discovery for everyone
CLASSES = (
    "sending",
    "receiving-only",
    "non-mail/parked",
    "web",
    "internal",
    "defensive",
    "external",
)
CONFLICTS = (
    frozenset({"sending", "receiving-only"}),
    frozenset({"sending", "non-mail/parked"}),
    frozenset({"receiving-only", "non-mail/parked"}),
    frozenset({"internal", "external"}),
)
CRITICALITY = ("low", "medium", "high", "critical")
RESPONSIBLE_ROLES = ("technical", "business")
FROZEN = ("archived", "excluded")  # attributes read-only, no observation
LDH = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
ORG = "org"

# Principals: permission -> "org" or a set of domain groups (WP-005 bindings, simplified).
ACTORS: dict[str, dict[str, object]] = {
    "admin": {"domains.view": ORG, "domains.manage": ORG, "scope.authorise": ORG},
    "org_manager": {"domains.view": ORG, "domains.manage": ORG},
    "mgr_a": {"domains.view": {"GA"}, "domains.manage": {"GA"}},
    "mgr_b": {"domains.view": {"GB"}, "domains.manage": {"GB"}},
    "mgr_ab": {"domains.view": {"GA", "GB"}, "domains.manage": {"GA", "GB"}},
    "view_a": {"domains.view": {"GA"}},
    "auth_a": {"domains.view": {"GA"}, "scope.authorise": {"GA"}},  # group-scoped: refused
    "svc_token": {"domains.view": ORG, "domains.manage": ORG, "scope.authorise": ORG},  # token
    "p_resp": {},  # an account used as responsible person, no binding
    "system": {},  # discovery and observation jobs (no user permission)
}
ACCOUNTS = {"admin": True, "mgr_a": True, "mgr_b": True, "p_resp": True, "p_gone": False}
GROUPS = ("GA", "GB", "GC")
# DEC-061 W-6: service tokens can never hold scope.authorise (whatever their binding says).
TOKENS = ("svc_token",)


class RefusalError(Exception):
    pass


@dataclass
class Asset:
    ident: str
    namespace: str
    name: str
    display: str
    state: str
    groups: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)
    responsible: dict[tuple[str, str], bool] = field(default_factory=dict)
    criticality: str | None = None
    classes: dict[str, str] = field(default_factory=dict)  # class -> suggested|confirmed
    observations: dict[str, list[str]] = field(default_factory=dict)
    provenance: list[str] = field(default_factory=list)
    authorised: bool = False


@dataclass
class Result:
    result: str
    asset: str | None = None
    event: str | None = None
    warnings: tuple[str, ...] = ()
    name: str | None = None


def _script(ch: str) -> str | None:
    if not unicodedata.category(ch).startswith("L"):
        return None
    return unicodedata.name(ch, "UNKNOWN").split(" ")[0]


class Model:
    """Weakening flags exist only for the mutation check (check_cases.py --mutations)."""

    def __init__(self, profile: str = "v0.2", **weaken: bool) -> None:
        self.w = weaken
        self.namespaces = PROFILE_NAMESPACES[profile]
        self.assets: dict[str, Asset] = {}
        self.accounts = dict(ACCOUNTS)

    # ---- I2 normalisation --------------------------------------------------------------
    def _label(self, label: str) -> tuple[str, str, str | None]:
        """-> (A-label, U-label, script or None)."""
        if label == "":
            raise RefusalError("empty-label")
        if label.isascii():
            low = label.lower()
            if low.startswith("xn--"):
                try:
                    u = low[4:].encode("ascii").decode("punycode")
                except UnicodeError:
                    raise RefusalError("invalid-a-label") from None
                a, u2, script = self._unicode_label(u)
                if a != low or u2 != u:
                    raise RefusalError("invalid-a-label")
                return a, u, script
            if not LDH.fullmatch(low) or (low[2:4] == "--" and not self.w.get("allow_hyphen34")):
                raise RefusalError("invalid-label")
            return low, low, "LATIN" if any(c.isalpha() for c in low) else None
        return self._unicode_label(label)

    def _unicode_label(self, label: str) -> tuple[str, str, str | None]:
        if self.w.get("fold_sharp_s"):
            label = label.casefold()  # IDNA 2003 style: ß -> ss
            if label.isascii():
                return label, label, "LATIN"
        u = unicodedata.normalize("NFC", label).lower()
        if u.isascii():
            raise RefusalError("invalid-a-label")  # an A-label must encode non-ASCII text
        for i, ch in enumerate(u):
            cat = unicodedata.category(ch)
            ok = cat.startswith(("L", "M")) or cat == "Nd" or ch == "-"
            if self.w.get("drop_invisible") and cat == "Cf":
                continue
            if not ok or (i == 0 and cat.startswith("M")):
                raise RefusalError("invalid-label")
        if self.w.get("drop_invisible"):
            u = "".join(c for c in u if unicodedata.category(c) != "Cf")
            if u.isascii():
                return u, u, "LATIN"
        if u.startswith("-") or u.endswith("-"):
            raise RefusalError("invalid-label")
        a = "xn--" + u.encode("punycode").decode("ascii")
        if len(a) > 63:
            raise RefusalError("label-too-long")
        scripts = {s for s in map(_script, u) if s}
        return a, u, ("MIXED" if len(scripts) > 1 else next(iter(scripts), None))

    def normalise(self, raw: object) -> tuple[str, str, tuple[str, ...]]:
        if not isinstance(raw, str):
            raise RefusalError("invalid-name")
        s = raw if self.w.get("no_strip") else raw.strip(" \t")
        if s.endswith(".") and not self.w.get("keep_root_dot"):
            s = s[:-1]
        labels = s.split(".")
        if len(labels) < 2:
            raise RefusalError("single-label")
        parts = [self._label(lab) for lab in labels]
        if all(p[0].isdigit() for p in parts):
            raise RefusalError("ip-literal")
        name = ".".join(p[0] for p in parts)
        if len(name) > 253:
            raise RefusalError("name-too-long")
        warnings = ("mixed-script",) if any(p[2] == "MIXED" for p in parts) else ()
        return name, ".".join(p[1] for p in parts), warnings

    # ---- access -------------------------------------------------------------------------
    def covers(self, actor: str, perm: str, asset: Asset | None, group: str | None = None) -> bool:
        scope = ACTORS[actor].get(perm)
        if scope is None:
            return False
        if scope == ORG:
            return True
        if not isinstance(scope, set):
            raise TypeError(scope)
        if group is not None:
            return group in scope
        return asset is not None and bool(asset.groups & scope)

    def visible(self, actor: str, ident: str) -> bool:
        a = self.assets.get(ident)
        if a is None:
            return False
        if self.w.get("responsible_grants_view") and any(k[0] == actor for k in a.responsible):
            return True
        if self.w.get("tag_grants_view") and f"group:{actor}" in a.tags:
            return True
        return self.covers(actor, "domains.view", a)

    def _lookup(self, ident: object, actor: str, perm: str) -> Asset:
        """F-078: the single entry point of every actor-facing operation on an existing asset.
        Capability first (the actor holds the operation's permission somewhere; the answer does
        not depend on the id), then one answer for a missing and a hidden asset: not-found, no
        id, state, group, name or event."""
        if ACTORS[actor].get(perm) is None:
            raise RefusalError("permission-denied")
        if self.w.get("leak_missing") and ident not in self.assets:
            raise KeyError(ident)
        a = self.assets.get(ident) if isinstance(ident, str) else None
        if a is not None and not self.visible(actor, ident) and self.w.get("forbid_hidden"):
            raise RefusalError("permission-denied")
        if a is None or not self.visible(actor, ident):
            raise RefusalError("not-found")
        return a

    def _system(self, ident: object) -> Asset:
        """System jobs (suggest, observe) name assets they enumerated; an unknown id is refused
        the same way, never a crash."""
        a = self.assets.get(ident) if isinstance(ident, str) else None
        if a is None:
            raise RefusalError("not-found")
        return a

    def _find(self, namespace: str, name: str) -> Asset | None:
        for a in self.assets.values():
            same_ns = self.w.get("ignore_namespace") or a.namespace == namespace
            if same_ns and a.name == name:
                return a
        return None

    def _new(self, namespace: str, name: str, display: str, state: str) -> Asset:
        ident = f"A{len(self.assets) + 1}"
        a = Asset(ident, namespace, name, display, state)
        self.assets[ident] = a
        return a

    # ---- operations ---------------------------------------------------------------------
    def apply(self, op: tuple) -> Result:
        kind, *args = op
        return getattr(self, f"op_{kind}")(*args)

    def op_register(
        self,
        raw: str,
        namespace: str,
        actor: str,
        group: str | None = None,
        confirmed: bool = False,
    ) -> Result:
        manage = ACTORS[actor].get("domains.manage")
        if manage is None:
            raise RefusalError("permission-denied")  # capability before any lookup (revision 5)
        view = ACTORS[actor].get("domains.view")
        if (manage != ORG or view != ORG) and not self.w.get("scoped_registration"):
            # DEC-064 I-3b/I-3c: registration needs organisation-wide view and manage; a scoped
            # manager is refused before any input check or lookup, so the answer is the same for
            # every name (no availability oracle, no pending row)
            raise RefusalError("permission-denied")
        if namespace not in NAMESPACES:
            raise RefusalError("unknown-namespace")
        if namespace not in self.namespaces:
            raise RefusalError("namespace-unsupported")
        if group is not None and group not in GROUPS:
            raise RefusalError("unknown-group")
        if manage != ORG:
            if group is None:
                raise RefusalError("group-required")
            if not self.covers(actor, "domains.manage", None, group):
                raise RefusalError("permission-denied")
        name, display, warnings = self.normalise(raw)
        if warnings and not confirmed and not self.w.get("no_mixed_confirmation"):
            # DEC-061 W-3: before any lookup, so the answer says nothing about existing names
            return Result("confirmation-required", None, None, warnings, name)
        existing = self._find(namespace, name)
        if existing is not None:
            if not self.visible(actor, existing.ident):  # reachable only under scoped_registration
                raise RefusalError("name-unavailable")
            if existing.state == "managed":
                return Result("duplicate", existing.ident, None, warnings, existing.name)
            if self.w.get("register_overrides_state"):
                existing.state = "managed"
                return Result("ok", existing.ident, "asset.registered", warnings, existing.name)
            raise RefusalError(f"asset-{existing.state}")
        a = self._new(namespace, name, display, "managed")
        if group is not None:
            a.groups.add(group)
        a.provenance.append(f"manual:{actor}")
        return Result("ok", a.ident, "asset.registered", warnings, a.name)

    def op_discover(self, raw: str, namespace: str, source: str) -> Result:
        if namespace not in NAMESPACES:
            raise RefusalError("unknown-namespace")
        if namespace not in self.namespaces:
            raise RefusalError("namespace-unsupported")
        name, display, warnings = self.normalise(raw)
        existing = self._find(namespace, name)
        if existing is not None:
            existing.provenance.append(f"discovered:{source}")
            if self.w.get("rediscover_resets") and existing.state == "excluded":
                existing.state = "discovered"
                return Result("ok", existing.ident, "asset.discovered", warnings, existing.name)
            return Result("known", existing.ident, "asset.provenance_added", warnings, name)
        a = self._new(namespace, name, display, "discovered")
        a.provenance.append(f"discovered:{source}")
        return Result("ok", a.ident, "asset.discovered", warnings, a.name)

    def op_transition(self, ident: str, target: str, actor: str) -> Result:
        a = self._lookup(ident, actor, "domains.manage")
        org = ACTORS[actor].get("domains.manage") == ORG
        if not self.covers(actor, "domains.manage", a):
            raise RefusalError("permission-denied")
        if (target in ORG_ONLY_TARGETS or a.state in ORG_ONLY_TARGETS) and not org:
            raise RefusalError("permission-denied")
        event = ALLOWED.get((a.state, target))
        if event is None:
            raise RefusalError("transition-not-allowed")
        leaving_managed = a.state == "managed"
        a.state = target
        if leaving_managed and not self.w.get("keep_authorisation"):
            a.authorised = False
        if target == "managed" and self.w.get("adopt_authorises"):
            a.authorised = True
        return Result("ok", ident, event)

    def op_authorise(self, ident: str, actor: str, fresh: bool = True) -> Result:
        if actor in TOKENS and not self.w.get("token_authorise"):
            raise RefusalError("permission-denied")  # W-6: never a service token
        a = self._lookup(ident, actor, "scope.authorise")
        if ACTORS[actor].get("scope.authorise") != ORG and not self.w.get("group_authorise"):
            raise RefusalError("permission-denied")
        if not fresh and not self.w.get("stale_authorise"):
            raise RefusalError("reauthentication-required")  # W-6: fresh second factor (R13)
        if not self.covers(actor, "scope.authorise", a):
            raise RefusalError("permission-denied")
        if a.state != "managed":
            raise RefusalError("not-managed")
        if a.authorised:
            return Result("no-change", ident)
        a.authorised = True
        return Result("ok", ident, "assessment.authorised")

    def _mutable(self, ident: str, actor: str) -> Asset:
        a = self._lookup(ident, actor, "domains.manage")
        if not self.covers(actor, "domains.manage", a):
            raise RefusalError("permission-denied")
        if a.state in FROZEN:
            raise RefusalError(f"asset-{a.state}")
        return a

    def op_group_add(self, ident: str, group: str, actor: str) -> Result:
        a = self._mutable(ident, actor)
        if group not in GROUPS:
            raise RefusalError("unknown-group")
        if not self.covers(actor, "domains.manage", None, group) and not self.w.get(
            "membership_without_target_authority"
        ):
            raise RefusalError("permission-denied")
        if group in a.groups:
            return Result("no-change", ident)
        a.groups.add(group)
        return Result("ok", ident, "asset.group_added")

    def op_group_remove(self, ident: str, group: str, actor: str) -> Result:
        a = self._mutable(ident, actor)
        if not self.covers(actor, "domains.manage", None, group):
            raise RefusalError("permission-denied")
        if group not in a.groups:
            return Result("no-change", ident)
        a.groups.discard(group)
        return Result("ok", ident, "asset.group_removed")

    def op_tag(self, ident: str, tag: str, actor: str) -> Result:
        a = self._mutable(ident, actor)
        if not re.fullmatch(r"[a-z0-9][a-z0-9:_-]{0,62}", tag):
            raise RefusalError("invalid-tag")
        if tag in a.tags:
            return Result("no-change", ident)
        a.tags.add(tag)
        return Result("ok", ident, "asset.tag_added")

    def op_assign(self, ident: str, account: str, role: str, actor: str) -> Result:
        a = self._mutable(ident, actor)
        if role not in RESPONSIBLE_ROLES:
            raise RefusalError("invalid-role")
        if account not in self.accounts:
            raise RefusalError("unknown-account")
        if not self.accounts[account]:
            raise RefusalError("inactive-account")
        if (account, role) in a.responsible:
            return Result("no-change", ident)
        a.responsible[(account, role)] = True
        return Result("ok", ident, "asset.responsible_assigned")

    def op_unassign(self, ident: str, account: str, role: str, actor: str) -> Result:
        a = self._mutable(ident, actor)
        if a.responsible.pop((account, role), None) is None:
            return Result("no-change", ident)
        return Result("ok", ident, "asset.responsible_removed")

    def op_deactivate(self, account: str) -> Result:
        self.accounts[account] = False
        return Result("ok", None, "account.deactivated")

    def op_criticality(self, ident: str, level: str | None, actor: str) -> Result:
        a = self._mutable(ident, actor)
        if level is not None and level not in CRITICALITY:
            raise RefusalError("invalid-criticality")
        if a.criticality == level:
            return Result("no-change", ident)
        a.criticality = level
        return Result("ok", ident, "asset.criticality_changed")

    def op_suggest(self, ident: str, cls: str, source: str) -> Result:
        a = self._system(ident)
        if cls not in CLASSES:
            raise RefusalError("invalid-classification")
        if a.state in FROZEN:
            raise RefusalError(f"asset-{a.state}")
        if cls in a.classes:
            return Result("no-change", ident)
        a.classes[cls] = "suggested"
        return Result("ok", ident, "asset.classification_suggested")

    def op_confirm(self, ident: str, cls: str, actor: str) -> Result:
        a = self._mutable(ident, actor)
        if cls not in CLASSES:
            raise RefusalError("invalid-classification")
        confirmed = {c for c, s in a.classes.items() if s == "confirmed"}
        if not self.w.get("ignore_conflicts") and any(
            frozenset({cls, c}) in CONFLICTS for c in confirmed
        ):
            raise RefusalError("classification-conflict")
        if a.classes.get(cls) == "confirmed":
            return Result("no-change", ident)
        a.classes[cls] = "confirmed"
        return Result("ok", ident, "asset.classification_confirmed")

    def op_dismiss(self, ident: str, cls: str, actor: str) -> Result:
        a = self._mutable(ident, actor)
        if a.classes.get(cls) != "suggested":
            return Result("no-change", ident)
        del a.classes[cls]
        return Result("ok", ident, "asset.classification_dismissed")

    def op_observe(self, ident: str, perspective: str, answer: str) -> Result:
        a = self._system(ident)
        if a.state in FROZEN:
            raise RefusalError("not-observable")
        key = "any" if self.w.get("merge_perspectives") else perspective
        a.observations.setdefault(key, []).append(answer)
        return Result("ok", ident, "observation.recorded")

    # ---- derived views ------------------------------------------------------------------
    def listing(self, actor: str, include_frozen: bool = False) -> list[str]:
        """DEC-061 W-9: archived and excluded are hidden by default and shown only with an
        explicit filter; visibility applies either way."""
        hide = () if include_frozen or self.w.get("list_frozen") else FROZEN
        return sorted(
            (i for i, a in self.assets.items() if a.state not in hide and self.visible(actor, i)),
            key=lambda i: int(i[1:]),
        )

    def applicable(self, ident: str) -> list[str]:
        a = self.assets[ident]
        ok = ("confirmed", "suggested") if self.w.get("suggested_applies") else ("confirmed",)
        return sorted(c for c, s in a.classes.items() if s in ok)

    def responsible(self, ident: str) -> list[str]:
        a = self.assets[ident]
        return sorted(
            f"{acct}/{role}{'' if self.accounts.get(acct) else ' (inactive)'}"
            for acct, role in a.responsible
        )

    def snapshot_assets(self) -> dict[str, Asset]:
        return copy.deepcopy(self.assets)

    def snapshot(self) -> dict:
        return copy.deepcopy({k: vars(v) for k, v in self.assets.items()}) | {
            "_accounts": dict(self.accounts)
        }


def run(model: Model, op: tuple) -> tuple[Result, bool]:
    """Apply op; a refusal leaves the model unchanged. -> (result, state_changed)."""
    before = model.snapshot()
    try:
        res = model.apply(op)
    except RefusalError as exc:
        if model.snapshot() != before:
            raise AssertionError(f"refused {op} changed state") from None
        return Result(str(exc)), False
    return res, model.snapshot() != before
