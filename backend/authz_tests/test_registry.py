# SPDX-License-Identifier: AGPL-3.0-only
"""Pure registry invariants (no database)."""

import pytest

from authz import registry


def test_platform_administrator_holds_everything() -> None:
    assert registry.BUILTIN_ROLES["platform_administrator"] == registry.ALL


def test_builtin_roles_use_only_registered_permissions() -> None:
    for key, perms in registry.BUILTIN_ROLES.items():
        assert perms <= registry.ALL, key


def test_service_account_subset_is_scoped_only() -> None:
    assert registry.SERVICE_ACCOUNT_PERMISSIONS <= registry.SCOPED
    assert "service_accounts.manage" not in registry.SERVICE_ACCOUNT_PERMISSIONS


def test_scope_of_rejects_unknown_permissions() -> None:
    assert registry.scope_of("domains.view") == "scoped"
    assert registry.scope_of("users.manage") == "global"
    with pytest.raises(KeyError):
        registry.scope_of("made.up")
