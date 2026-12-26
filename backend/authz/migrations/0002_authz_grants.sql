-- SPDX-License-Identifier: AGPL-3.0-only
-- Least-privilege grants (F-121). Roles are created by the installer and by the disposable test
-- setup. Two operating roles:
--   authz_app       administration and policy decisions (the application)
--   authz_migration host maintenance: the R15 disposition row and the administrator repair
-- Neither role may update or delete disposition rows; the trigger in 0001 refuses it anyway.
REVOKE ALL ON SCHEMA authz FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA authz FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA authz FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA authz FROM PUBLIC;

GRANT USAGE ON SCHEMA authz TO authz_app, authz_migration;

-- Decision functions (no write, no privilege beyond their reads).
GRANT EXECUTE ON FUNCTION authz.principal_active(text, uuid),
    authz.org_grant(text, uuid, text),
    authz.covered_domains(text, uuid, text),
    authz.has_capability(text, uuid, text),
    authz.object_visible(text, uuid, text, uuid[]),
    authz.visibility_scope(text, uuid, text)
    TO authz_app, authz_migration;

-- Application role: reads for policy and administration.
GRANT SELECT ON authz.permission, authz.role, authz.role_permission, authz.domain_group,
    authz.domain_group_member, authz.binding, authz.binding_group, authz.binding_set,
    authz.service_account, authz.service_account_token TO authz_app;

-- Application role: administration writes. No DELETE on bindings, no change to tokens'
-- digests, no change to disposition rows.
GRANT INSERT ON authz.role, authz.role_permission, authz.domain_group, authz.binding,
    authz.binding_group, authz.service_account, authz.service_account_token TO authz_app;
GRANT INSERT ON authz.domain_group_member TO authz_app;
GRANT DELETE ON authz.domain_group_member, authz.role_permission TO authz_app;
GRANT UPDATE (version) ON authz.role TO authz_app;
GRANT UPDATE (revoked_at) ON authz.binding, authz.service_account_token TO authz_app;
GRANT UPDATE (is_active) ON authz.service_account TO authz_app;
GRANT UPDATE (version) ON authz.binding_set TO authz_app;
GRANT INSERT ON authz.audit_draft TO authz_app;
GRANT USAGE ON SEQUENCE authz.audit_draft_id_seq TO authz_app, authz_migration;

-- Host maintenance role: disposition rows (append only), the repair's binding insert, the
-- binding-set lock and the audit write.
GRANT SELECT, INSERT ON authz.r15_disposition TO authz_migration;
GRANT SELECT ON authz.role, authz.role_permission, authz.binding, authz.binding_group,
    authz.binding_set, authz.domain_group, authz.domain_group_member,
    authz.service_account TO authz_migration;
GRANT INSERT ON authz.binding TO authz_migration;
GRANT UPDATE (version) ON authz.binding_set TO authz_migration;
GRANT INSERT ON authz.audit_draft TO authz_migration;
