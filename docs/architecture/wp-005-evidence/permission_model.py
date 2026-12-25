# SPDX-License-Identifier: AGPL-3.0-only
"""WP-005 reference model of the proposed authorisation rules (design evidence, not product code).

Plain Python, standard library only, never imported by the backend. It states the rules of the
DEC-030 proposal (docs/architecture/WP-005-permission-design.md) precisely enough to evaluate
the synthetic permission matrix (``scenarios.py``) against them. The expected results in the
matrix are written by hand; ``check_matrix.py`` compares them with this model, so a
disagreement shows either a rule gap or a wrong expectation.

Rules modelled (numbers refer to the design, section 4):

R1  A principal is a user account (WP-004) or a service account. No session/token -> 401.
R2  A user in the ``restricted-recovery`` session level, an inactive user, a revoked, expired or
    unknown token, or an inactive or expired service account -> 401 (not authenticated).
R3  Permissions come only from role bindings: (principal, role, scope). Scope is the
    organisation or a non-empty set of domain groups. Nothing is granted by default.
R4  A global permission is effective only through an organisation-scope binding; a binding
    that would grant one with group scope is refused when it is created (validation).
R5  Capability: the caller needs the operation's permission in at least one binding,
    otherwise 403 ``permission-denied`` (before any object lookup).
R6  Visibility: an object is visible for permission p when every domain it is anchored to is
    covered by the bindings that grant p (all-of). Organisation scope covers every domain,
    grouped or not, and objects without a domain anchor (organisation objects). A covered
    domain is one in at least one covered group (union of memberships).
R7  Detail, cancel, evidence and result retrieval of an invisible object -> 404, the same
    answer as for a missing object (ADR-014).
R8  List, search, aggregate and export contents are computed over visible objects only;
    counts and aggregates never include an invisible object; a domain in several groups
    counts once.
R9  Every request evaluates the current bindings, memberships and principal state: a change
    applies to the next request. A stored result (export file, job result) is checked at
    retrieval against the anchors of what it contains.
R10 Service accounts may hold only permissions in ``SERVICE_ACCOUNT_PERMISSIONS``; issuing a
    binding with any other permission is refused, and so is a role edit that would give a
    service-account holder any other permission (R12).
R11 No delegation beyond the issuer (DEC-030-h, F-059): a binding, role edit, membership
    change or token is accepted only if the issuer holds every permission involved with
    **authority** over the whole target scope. Authority is defined by the issuer's own
    bindings, never by current members: organisation scope, or the named groups of the
    issuer's bindings that grant that permission. An empty or later-filled group therefore
    gives no authority to anyone who is not bound to it (or to the organisation). Built-in
    roles cannot be changed.
R12 A custom role edit revalidates every existing binding of the role atomically (R4, R10
    and R11 for each binding's scope, against the editor); if any binding would become
    invalid, the whole edit is refused and nothing changes. Removing permissions is always
    allowed (narrowing).
R13 Every change (binding, role, membership, service-account token) needs a user principal
    in an ``authenticated`` session whose last second-factor confirmation is at most 15
    minutes old (DEC-030-b/c).
R14 A service-account token is issued or replaced only by an organisation-scope holder of
    ``service_accounts.manage`` who satisfies R11 for every permission of every binding of
    the account, only while the account is active and not expired, and with a lifetime of
    1 day up to the account's remaining lifetime (itself at most 365 days).
R15 Migration of existing local accounts (DEC-030): no blanket promotion. Only an account
    with proven prior administrator status gets an organisation-scope
    ``platform_administrator`` binding; its restrictions (inactive, re-enrolment required)
    are kept; every other account gets no binding (default deny) and is reported.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# --- permission registry (proposal; code-defined, not stored as editable rows) -----------------

SCOPED = frozenset(
    {
        "domains.view",
        "domains.manage",
        "assets.view",
        "findings.view",
        "findings.triage",
        "evidence.view",
        "evidence.sensitive.view",
        "assessments.run",
        "reports.view",
        "reports.export",
        "aggregates.view",
        "jobs.view",
        "jobs.cancel",
        "policies.manage",
    }
)
GLOBAL = frozenset(
    {
        "users.manage",
        "roles.manage",
        "service_accounts.manage",
        "integrations.manage",
        "credentials.manage",
        "audit.view",
        "settings.manage",
        "backup.manage",
        "system.health.view",
        # DEC-061 W-6 (design only, PO-003): grants per-asset assessment authorisation (WP-011
        # L2). Global, so organisation scope only (R4); never for service accounts (R10); the
        # operation needs a fresh second factor (R13). Holding it grants no target access.
        "scope.authorise",
    }
)
ALL = SCOPED | GLOBAL

BUILTIN_ROLES: dict[str, frozenset[str]] = {
    "platform_administrator": ALL,
    "security_administrator": SCOPED | {"audit.view", "system.health.view", "scope.authorise"},
    "security_analyst": frozenset(
        {
            "domains.view",
            "assets.view",
            "findings.view",
            "findings.triage",
            "evidence.view",
            "assessments.run",
            "reports.view",
            "reports.export",
            "aggregates.view",
            "jobs.view",
            "jobs.cancel",
        }
    ),
    "domain_manager": frozenset(
        {
            "domains.view",
            "domains.manage",
            "assets.view",
            "findings.view",
            "findings.triage",
            "evidence.view",
            "assessments.run",
            "reports.view",
            "aggregates.view",
            "jobs.view",
            "jobs.cancel",
        }
    ),
    "compliance_auditor": frozenset(
        {
            "domains.view",
            "assets.view",
            "findings.view",
            "evidence.view",
            "reports.view",
            "reports.export",
            "aggregates.view",
            "jobs.view",
            "audit.view",
        }
    ),
    "executive_viewer": frozenset({"reports.view", "aggregates.view"}),
    "integration_administrator": frozenset(
        {
            "integrations.manage",
            "credentials.manage",
            "service_accounts.manage",
            "system.health.view",
            "jobs.view",
        }
    ),
}

SERVICE_ACCOUNT_PERMISSIONS = frozenset(
    {
        "domains.view",
        "assets.view",
        "findings.view",
        "findings.triage",
        "evidence.view",
        "assessments.run",
        "reports.view",
        "reports.export",
        "aggregates.view",
        "jobs.view",
        "jobs.cancel",
    }
)

ORG = "org"
FRESH_SECOND_FACTOR_MINUTES = 15
SERVICE_ACCOUNT_MAX_DAYS = 365

# --- state ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Binding:
    role: str
    scope: frozenset[str] | Literal["org"]


@dataclass
class Principal:
    id: str
    kind: Literal["user", "service_account"]
    bindings: list[Binding] = field(default_factory=list)
    active: bool = True
    session_level: Literal["authenticated", "restricted-recovery"] = "authenticated"
    token_state: Literal["valid", "revoked", "expired", "unknown"] = "valid"
    account_expired: bool = False
    #: users: credentials replaced or reset, host re-enrolment pending (ADR-034 D9) -> 401
    needs_reenrolment: bool = False
    #: users: minutes since the last second-factor confirmation of the session (R13)
    second_factor_age: int = 0
    #: service accounts: days until the account expires (R14)
    expires_in_days: int = 90
    #: service accounts: lifetime in days of the newest token issued (R14)
    token_days: int = 30


@dataclass
class World:
    roles: dict[str, frozenset[str]]
    groups: dict[str, set[str]]  # group -> domains
    domains: set[str]
    principals: dict[str, Principal]
    # object id -> (type, anchors); anchors empty = organisation object
    objects: dict[str, tuple[str, frozenset[str]]]
    # export/job result id -> anchors of the content it holds
    results: dict[str, frozenset[str]]


class Refused(Exception):
    """A change the rules refuse (R4, R10-R14). A refused change leaves the world unchanged."""


# --- evaluation ----------------------------------------------------------------------------------


def authenticated(p: Principal | None) -> bool:
    if p is None:
        return False
    if p.kind == "user":
        return p.active and not p.needs_reenrolment and p.session_level == "authenticated"
    return p.active and not p.account_expired and p.token_state == "valid"


def granting(world: World, p: Principal, permission: str) -> list[Binding]:
    return [b for b in p.bindings if permission in world.roles[b.role]]


def covered(world: World, p: Principal, permission: str) -> set[str] | Literal["org"]:
    """Domains covered for ``permission``; ``"org"`` when an organisation binding grants it."""
    domains: set[str] = set()
    for binding in granting(world, p, permission):
        if binding.scope == ORG:
            return ORG
        if permission in GLOBAL:
            continue  # R4: never effective with group scope (and refused at creation)
        for group in binding.scope:
            domains |= world.groups.get(group, set())
    return domains


def visible(cover: set[str] | Literal["org"], anchors: frozenset[str]) -> bool:
    if cover == ORG:
        return True
    if not anchors:
        return False  # organisation objects need organisation scope
    return anchors <= cover


Outcome = tuple[int, frozenset[str] | None]


def decide(world: World, principal_id: str | None, permission: str, target: str | None) -> Outcome:
    """(status, ids) for one request. ``target`` is an object id, a result id, or
    ``"list:<type>"`` / ``"aggregate:<type>"`` / ``"search:<type>"`` / ``"export:<type>"``
    for collection paths (ids = the objects included), or None for a global action."""
    p = world.principals.get(principal_id) if principal_id else None
    if not authenticated(p):
        return 401, None
    assert p is not None
    if not granting(world, p, permission):
        return 403, None  # R5
    cover = covered(world, p, permission)
    if permission in GLOBAL or target is None:
        return (200, None) if cover == ORG else (403, None)
    if ":" in target:
        _, kind = target.split(":", 1)
        ids = frozenset(
            oid
            for oid, (otype, anchors) in world.objects.items()
            if otype == kind and visible(cover, anchors)
        )
        return 200, ids
    if target in world.results:
        return (200, None) if visible(cover, world.results[target]) else (404, None)
    if target not in world.objects:
        return 404, None
    _, anchors = world.objects[target]
    return (200, None) if visible(cover, anchors) else (404, None)


def aggregate_domains(world: World, principal_id: str | None) -> tuple[int, int | None]:
    """R8: (status, number of distinct domains an aggregate is computed over)."""
    status, ids = decide(world, principal_id, "aggregates.view", "aggregate:domain")
    return status, (None if ids is None else len(ids))


# --- changes (R4, R10-R15) ----------------------------------------------------------------------


def authority(world: World, p: Principal, permission: str) -> set[str] | Literal["org"]:
    """R11: the scope over which ``p`` may delegate ``permission``: ``"org"``, or the group
    names of the bindings that grant it. Independent of the groups' current members."""
    groups: set[str] = set()
    for binding in granting(world, p, permission):
        if binding.scope == ORG:
            return ORG
        if permission not in GLOBAL:
            groups |= binding.scope
    return groups


def covers(world: World, issuer: Principal, permission: str, scope: frozenset[str] | str) -> bool:
    held = authority(world, issuer, permission)
    if held == ORG:
        return True
    if scope == ORG or permission in GLOBAL:
        return False
    return bool(scope) and set(scope) <= held


def require_fresh(actor: Principal) -> None:
    """R13."""
    if (
        actor.kind != "user"
        or not authenticated(actor)
        or actor.second_factor_age > FRESH_SECOND_FACTOR_MINUTES
    ):
        raise Refused("change needs a fresh second factor (R13)")


def validate_binding(
    world: World,
    issuer: Principal | None,
    holder: Principal,
    binding: Binding,
    permissions: frozenset[str],
) -> None:
    """R3/R4/R10/R11 for one binding with the given role permissions."""
    if binding.scope != ORG:
        if not binding.scope:
            raise Refused("group scope must name at least one group (R3)")
        if not set(binding.scope) <= set(world.groups):
            raise Refused("unknown group")
        if permissions & GLOBAL:
            raise Refused("global permission with group scope (R4)")
    if holder.kind == "service_account" and not permissions <= SERVICE_ACCOUNT_PERMISSIONS:
        raise Refused("permission not allowed for service accounts (R10)")
    if issuer is not None:
        for permission in permissions:
            if not covers(world, issuer, permission, binding.scope):
                raise Refused("delegation beyond the issuer's permission or scope (R11)")


def add_binding(
    world: World, creator_id: str | None, principal_id: str, binding: Binding
) -> None:
    """``creator_id`` None = the migration or host repair path (no issuer)."""
    target = world.principals[principal_id]
    creator = None
    if creator_id is not None:
        creator = world.principals[creator_id]
        require_fresh(creator)
        manage = "service_accounts.manage" if target.kind == "service_account" else "users.manage"
        if authority(world, creator, manage) != ORG:
            raise Refused("creator lacks the management permission")
    validate_binding(world, creator, target, binding, world.roles[binding.role])
    target.bindings.append(binding)


def add_group(world: World, actor_id: str, group: str) -> None:
    """A new, empty group. Creating it gives nobody authority over it (R11)."""
    actor = world.principals[actor_id]
    require_fresh(actor)
    if authority(world, actor, "domains.manage") != ORG:
        raise Refused("creating groups needs organisation-scope domains.manage")
    if group in world.groups:
        raise Refused("group exists")
    world.groups[group] = set()


def add_membership(world: World, actor_id: str, domain: str, group: str) -> None:
    """Putting a domain into a group widens who sees it, so the actor needs ``domains.manage``
    authority over the target group itself and over a group that already holds the domain
    (or organisation scope) (R11); an empty target group needs the same authority."""
    actor = world.principals[actor_id]
    require_fresh(actor)
    held = authority(world, actor, "domains.manage")
    if held == ORG:
        world.groups[group].add(domain)
        return
    if group not in held:
        raise Refused("target group outside the actor's authority (R11)")
    if not any(domain in world.groups[g] for g in held):
        raise Refused("domain outside the actor's authority (R11)")
    world.groups[group].add(domain)


def remove_membership(world: World, domain: str, group: str) -> None:
    world.groups[group].discard(domain)


def define_role(world: World, creator_id: str, name: str, permissions: frozenset[str]) -> None:
    """Create or edit a custom role (R11, R12). An edit is validated against every existing
    binding of the role before anything is stored."""
    if name in BUILTIN_ROLES:
        raise Refused("built-in roles are immutable (R11)")
    creator = world.principals[creator_id]
    require_fresh(creator)
    if authority(world, creator, "roles.manage") != ORG:
        raise Refused("creator lacks roles.manage")
    unknown = permissions - ALL
    if unknown:
        raise Refused("unknown permission")
    held = {perm for perm in ALL if granting(world, creator, perm)}
    if not permissions <= held:
        raise Refused("escalation: permission the creator does not hold (R11)")
    added = permissions - world.roles.get(name, frozenset())
    for holder in world.principals.values():
        for binding in holder.bindings:
            if binding.role != name:
                continue
            # R4/R10 on the whole new permission set, R11 on what the edit adds.
            validate_binding(world, None, holder, binding, permissions)
            for permission in added:
                if not covers(world, creator, permission, binding.scope):
                    raise Refused("role edit widens a holder beyond the editor's scope (R12)")
    world.roles[name] = permissions


def issue_token(world: World, actor_id: str, account_id: str, days: int) -> None:
    """Issue or replace a service-account token (R13, R14, R11)."""
    actor = world.principals[actor_id]
    require_fresh(actor)
    account = world.principals[account_id]
    if account.kind != "service_account":
        raise Refused("not a service account")
    if authority(world, actor, "service_accounts.manage") != ORG:
        raise Refused("issuer lacks service_accounts.manage")
    if not account.active or account.account_expired:
        raise Refused("account inactive or expired (R14)")
    if not 1 <= days <= min(account.expires_in_days, SERVICE_ACCOUNT_MAX_DAYS):
        raise Refused("token lifetime outside 1 day .. account expiry (R14)")
    for binding in account.bindings:
        for permission in world.roles[binding.role]:
            if not covers(world, actor, permission, binding.scope):
                raise Refused("token would delegate beyond the issuer (R11, R14)")
    account.token_state = "valid"
    account.token_days = days


# --- migration of existing local accounts (R15) ------------------------------------------------


@dataclass(frozen=True)
class LocalAccount:
    id: str
    proven_admin: bool  # evidence of prior administrator status (enrolment or host creation)
    active: bool = True
    needs_reenrolment: bool = False


def migrate_local_accounts(accounts: list[LocalAccount]) -> dict[str, Principal]:
    """R15: bindings only for proven administrators; restrictions kept; others unbound."""
    result = {}
    for account in accounts:
        bindings = [Binding("platform_administrator", ORG)] if account.proven_admin else []
        result[account.id] = Principal(
            account.id,
            "user",
            bindings,
            active=account.active,
            needs_reenrolment=account.needs_reenrolment,
        )
    return result
