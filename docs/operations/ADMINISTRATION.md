# Tenant administration

The Security workspace uses the Phase 1 same-origin API. Sign in with an operator-provisioned account and select a tenant. The role and capabilities assigned by the server determine which actions appear. Signing out clears the workspace immediately. If AEGIS cannot confirm sign-out, retry it from the sign-out screen.

## Members

Open the Members section to see accounts and roles for the selected tenant. A tenant administrator can change a member’s role or confirm removal. The server requires at least one active administrator. An instance administrator provisions accounts and adds tenant members using the operator CLI described in [Identity and tenancy](../architecture/IDENTITY_AND_TENANCY.md).

## Verify domain ownership

1. Select the tenant that owns the domain. Enter the domain name and choose **Add domain**.
2. Select the pending domain and choose **Generate TXT record**. Copy the record name, type, and value shown by AEGIS.
3. Publish that record through your DNS provider, then choose **Check TXT record**. DNS propagation can take time.
4. If the record is missing or the value differs, check the exact name and value and try again. A resolver error is shown separately. If the challenge expired, replace the TXT record with a newly generated value.

The record value is shown once when generated. Switching tenants, signing out, or refreshing discards the displayed value. Generating a replacement invalidates the previous value. The backend performs the lookup and reports verified ownership. [Domain API and approved resolver policy](../api/DOMAINS.md)

## Verification environment

Frontend browser tests consume the published synthetic fixtures from the Phase 1 contract. The production bundle calls the same-origin API directly. In environments where WP-004 domain routes are unavailable, the Domains section reports that the resource is unavailable. Integrated acceptance of the live DNS workflow requires those routes and the approved DNS setup. [Phase 1 contract](../../contracts/phase1/README.md)
