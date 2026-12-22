-- SPDX-License-Identifier: AGPL-3.0-only
-- Rollback of controls.sql (disposable proof): removes the guard and the retention function
-- and restores the application's former table privileges. No event row is touched.
DROP TRIGGER p6_event_insert_guard ON aegis.identity_securityevent;
DROP FUNCTION aegis.p6_event_insert_guard();
DROP FUNCTION aegis.p6_apply_retention(timestamptz, text[]);
GRANT SELECT, INSERT, UPDATE, DELETE ON aegis.identity_securityevent TO p6_app;
REVOKE ALL ON aegis.identity_securityevent FROM p6_maint, p6_host;
