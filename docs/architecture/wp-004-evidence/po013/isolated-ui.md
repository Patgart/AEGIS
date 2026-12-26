# Isolated setup and sign-in interface (PO-013 item 4)

Status: **isolated draft for PO review**. Not routed, not wired to a server, not part of the
public contract. Revision 5 stays the public API until the PO locks revision 6 (DEC-079 item 7).

## Scope

The interface implements the identity operations of the revision 6 draft
([`aegis-api-v1.rev6-draft.yaml`](../contract-rev6/aegis-api-v1.rev6-draft.yaml)) in
`frontend/src/identity/`:

| File | Purpose |
|---|---|
| `api.ts` | Client for `getAuthCsrf`, `getSetupState`, `verifySetupToken`, `completeSetup`, `createSession`, `verifySessionSecondFactor`, `startTotpEnrolment`, `confirmTotpEnrolment`, `getCurrentSession`, `deleteSession`. CSRF token in `X-CSRFToken`, same-origin credentials, the rotated token adopted after sign-in. Errors become `ApiError` with status, the stable problem `code`, field codes from `errors[]` and `Retry-After`. |
| `SetupView.tsx` | Setup state check, setup token, account form with TOTP enrolment, recovery codes shown once. |
| `SignInView.tsx` | Password, then TOTP code or recovery code; `next: enrol_totp` leads to re-enrolment. Unknown `next` values are refused as unexpected (open enum). |
| `EnrolTotp.tsx`, `TotpSecret.tsx`, `RecoveryCodes.tsx` | TOTP (re-)enrolment, the secret in groups of four, recovery codes with an "I have stored them" confirmation. |
| `Field.tsx`, `FieldError.tsx`, `ProblemMessage.tsx`, `problems.ts` | Labelled inputs, field errors and the safe error message. |

No new dependency. Existing shell classes (`card`, `warning`, `muted`, `choice`, `plain-list`)
are reused; one layout class `field` was added to `styles.css`.

## Behaviour against the PO-013 item 4 list

- **No product route, no network.** `routes.ts` is unchanged; `/setup`, `/sign-in` and `/login`
  show the not-found page, and no product source imports `identity/` (tests). The shell keeps its
  no-network rule (`no-restricted-globals: fetch`): `IdentityApi` has no default transport and is
  given one only by tests. The production build contains no identity code (`dist/` has no
  `api/v1` string). Wiring a real transport and a route is production wiring and waits for the PO.
- **Token expiry.** `context_expires_at` is shown; submitting after it asks for the token again
  without calling `completeSetup`. A server `409 setup-unavailable` also returns to the token
  step; `404 setup-unavailable` shows "setup is already complete".
- **MFA.** TOTP after the password; recovery code alternative; `enrol_totp` re-enrolment with
  new recovery codes; a refused second factor (`401`, expired or used-up context) returns to the
  password step. The password is cleared from the page after the first step.
- **Denied source and safe errors.** One translated message per stable code
  (`invalid-credentials`, `too-many-attempts` with Retry-After in minutes, `identity-unavailable`,
  `source-not-allowed`, `csrf-failed`, `setup-unavailable`, `validation-error`); everything else,
  including non-problem bodies and network failure, gets a generic message. The server's `title`
  and `detail` are never displayed (test checks).
- **Accessibility.** Every input has a `<label for>`; help and field errors are linked with
  `aria-describedby`; refused fields carry `aria-invalid`; the error message is `role="alert"`
  and receives focus; forms set `aria-busy`; the completion message is `role="status"`;
  secrets, codes and times are marked `translate="no"`.
- **Translation readiness.** All text is in `locales/en.json` under `identity.*` (plural forms
  for recovery-code count and retry minutes); the existing key-usage test covers the new keys and
  a pseudo-locale test renders the setup account step and a refused sign-in with no untranslated
  text.

## Verification

`npm run check` in `frontend/` (lint, typecheck, 57 tests including 22 in
`src/identity/identity.test.tsx`, build). Tests use a scripted fake server; they are not a live
integration. The live identity flow is covered by deploy suite §88 (browser and client against
the fidentity fixture), not by this interface.

## Open for the PO

1. Whether the product route and transport are wired with WP-004 activation or a later package.
2. A QR code for the TOTP URI needs a dependency (or a vetted in-repo encoder); not added.

## Real-browser verification (DEC-082 item 4, DEV-100)

The interface now runs end to end in a real browser against the `fidentity` fixture through a
non-shipped harness (section 88 U); two defects it found are fixed (field codes in the draft's
hyphenated form, CSRF refetch after a recovery code and after re-enrolment). See
[po001/ui-harness.md](../po001/ui-harness.md).
