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
    binding with any other permission is refused.
R11 Custom roles and bindings can only be created with permissions the creator holds for
    that scope (no escalation); built-in roles cannot be changed.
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
    }
)
ALL = SCOPED | GLOBAL

BUILTIN_ROLES: dict[str, frozenset[str]] = {
    "platform_administrator": ALL,
    "security_administrator": SCOPED | {"audit.view", "system.health.view"},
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
    """A change the rules refuse (R4, R10, R11)."""


# --- evaluation ----------------------------------------------------------------------------------


def authenticated(p: Principal | None) -> bool:
    if p is None:
        return False
    if p.kind == "user":
        return p.active and p.session_level == "authenticated"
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


# --- changes (R4, R10, R11) ----------------------------------------------------------------------


def add_binding(
    world: World, creator_id: str | None, principal_id: str, binding: Binding
) -> None:
    role = world.roles[binding.role]
    target = world.principals[principal_id]
    if binding.scope != ORG and role & GLOBAL:
        raise Refused("global permission with group scope (R4)")
    if target.kind == "service_account" and not role <= SERVICE_ACCOUNT_PERMISSIONS:
        raise Refused("permission not allowed for service accounts (R10)")
    if creator_id is not None:
        creator = world.principals[creator_id]
        manage = "service_accounts.manage" if target.kind == "service_account" else "users.manage"
        if covered(world, creator, manage) != ORG:
            raise Refused("creator lacks the management permission")
        for permission in role:
            cover = covered(world, creator, permission)
            if cover == ORG:
                continue
            if binding.scope == ORG:
                raise Refused("escalation: organisation scope beyond the creator's (R11)")
            wanted = set().union(*(world.groups[g] for g in binding.scope))
            if not wanted <= cover:
                raise Refused("escalation beyond the creator's scope (R11)")
    target.bindings.append(binding)


def add_membership(world: World, actor_id: str, domain: str, group: str) -> None:
    """Putting a domain into a group widens who sees it, so the actor needs
    ``domains.manage`` for the domain and for the whole target group (R11)."""
    actor = world.principals[actor_id]
    cover = covered(world, actor, "domains.manage")
    if cover != ORG and not ({domain} | world.groups[group]) <= cover:
        raise Refused("membership change beyond the actor's scope (R11)")
    if cover != ORG and not any(
        b.scope == ORG or group in b.scope for b in granting(world, actor, "domains.manage")
    ):
        raise Refused("target group outside the actor's bindings (R11)")
    world.groups[group].add(domain)


def remove_membership(world: World, domain: str, group: str) -> None:
    world.groups[group].discard(domain)


def define_role(world: World, creator_id: str, name: str, permissions: frozenset[str]) -> None:
    if name in BUILTIN_ROLES:
        raise Refused("built-in roles are immutable (R11)")
    creator = world.principals[creator_id]
    if covered(world, creator, "roles.manage") != ORG:
        raise Refused("creator lacks roles.manage")
    unknown = permissions - ALL
    if unknown:
        raise Refused("unknown permission")
    held = {perm for perm in ALL if granting(world, creator, perm)}
    if not permissions <= held:
        raise Refused("escalation: permission the creator does not hold (R11)")
    world.roles[name] = permissions
