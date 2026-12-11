"""Role to capability mapping (docs/architecture/IDENTITY_AND_TENANCY.md section 2).

Endpoints check capabilities, never role names, so finer-grained roles can be added
without touching endpoint code.
"""

from __future__ import annotations

from enum import StrEnum


class Capability(StrEnum):
    MEMBERSHIPS_READ = "memberships:read"
    MEMBERSHIPS_MANAGE = "memberships:manage"
    DOMAINS_READ = "domains:read"
    DOMAINS_MANAGE = "domains:manage"
    AUDIT_READ = "audit:read"
    REPORTS_READ = "reports:read"
    REPORTS_SUBMIT = "reports:submit"
    ANALYTICS_READ = "analytics:read"


class TenantRole(StrEnum):
    TENANT_ADMIN = "tenant_admin"
    VIEWER = "viewer"


ROLE_CAPABILITIES: dict[TenantRole, frozenset[Capability]] = {
    TenantRole.TENANT_ADMIN: frozenset(Capability),
    TenantRole.VIEWER: frozenset(
        {
            Capability.MEMBERSHIPS_READ,
            Capability.DOMAINS_READ,
            Capability.REPORTS_READ,
            Capability.ANALYTICS_READ,
        }
    ),
}


def capabilities_for(role: str) -> list[Capability]:
    return sorted(ROLE_CAPABILITIES[TenantRole(role)])
