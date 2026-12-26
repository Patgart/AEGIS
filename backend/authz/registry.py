# SPDX-License-Identifier: AGPL-3.0-only
"""Permission registry and built-in roles (WP-005 design section 3; ADR-018).

Code-defined and immutable. Values are the reviewed set of the DEV-052/055/078 model
(docs/architecture/wp-005-evidence/permission_model.py); a test checks that both agree.
"""

from __future__ import annotations

SCOPED: frozenset[str] = frozenset(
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
GLOBAL: frozenset[str] = frozenset(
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
        "scope.authorise",
    }
)
ALL: frozenset[str] = SCOPED | GLOBAL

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

SERVICE_ACCOUNT_PERMISSIONS: frozenset[str] = frozenset(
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


def scope_of(permission: str) -> str:
    """``scoped`` or ``global``. Unknown permissions raise, so nothing is granted by default."""
    if permission in SCOPED:
        return "scoped"
    if permission in GLOBAL:
        return "global"
    raise KeyError(permission)
