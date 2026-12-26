-- SPDX-License-Identifier: AGPL-3.0-only
-- Roles are created by the installer (host) and by the disposable test setup. Application
-- role: no write to the R15 disposition or to the binding set except through the functions in
-- authz/store.py run as the owner. Migration role: may append disposition rows only.
REVOKE ALL ON SCHEMA authz FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA authz FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA authz FROM PUBLIC;

GRANT USAGE ON SCHEMA authz TO authz_app, authz_migration;
GRANT SELECT ON authz.permission, authz.role, authz.role_permission, authz.domain_group,
    authz.domain_group_member, authz.binding, authz.binding_group, authz.binding_set,
    authz.service_account, authz.service_account_token, authz.r15_disposition TO authz_app;
GRANT INSERT ON authz.r15_disposition TO authz_migration;
GRANT SELECT ON authz.r15_disposition TO authz_migration;
