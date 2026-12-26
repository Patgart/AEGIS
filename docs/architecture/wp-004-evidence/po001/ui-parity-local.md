# Identity operation matrix: browser observations of section 88 U only (local run)

DEV-100, local harness run 2026-12-26 03:16Z (Docker 29.9.3 on Linux amd64, Chromium
158.0.8127.88), `identity-parity.py` over the 41 responses the real browser received through the
non-shipped UI harness (setup, sign-in, source denial, recovery). Generated output, unedited below
this note. The unobserved getApiMeta and the 415 cases are not UI paths; the suite's HTTPS client
covers them (section 88 I4b) and the CI matrix of the whole section includes these observations.


41 observed responses. Draft operations without observation: getApiMeta (jobs out of scope).

| Operation | Method and path | Observed status (count) | Parity errors | Cases |
|---|---|---|---|---|
| completeSetup | POST /api/v1/setup/complete | 201 (1), 400 (2) | 0 | 3 |
| confirmTotpEnrolment | POST /api/v1/session/totp/confirm | 200 (1) | 0 | 1 |
| createSession | POST /api/v1/session | 200 (4), 403 (2) | 0 | 6 |
| deleteSession | DELETE /api/v1/session | 204 (3) | 0 | 3 |
| getApiMeta | GET /api/v1/meta | not observed | 0 | 0 |
| getAuthCsrf | GET /api/v1/auth/csrf | 200 (12) | 0 | 12 |
| getCurrentSession | GET /api/v1/session | 200 (4), 401 (3) | 0 | 7 |
| getSetupState | GET /api/v1/setup | 200 (2) | 0 | 2 |
| startTotpEnrolment | POST /api/v1/session/totp | 200 (1) | 0 | 1 |
| verifySessionSecondFactor | POST /api/v1/session/second_factor | 200 (3), 401 (1) | 0 | 4 |
| verifySetupToken | POST /api/v1/setup/token | 200 (1), 409 (1) | 0 | 2 |

## Parity errors (none tolerated)

None.

Unsafe operations without an observed 415: verifySetupToken, completeSetup, createSession, verifySessionSecondFactor, startTotpEnrolment, confirmTotpEnrolment, deleteSession.

## Cookies set (attributes, never values)

- `__Host-aegis_session`: {"deleted": false, "domain": false, "httponly": true, "max-age": "43200", "path": "/", "samesite": "Lax", "secure": true}
- `__Host-aegis_session`: {"deleted": true, "domain": false, "httponly": false, "max-age": "0", "path": "/", "samesite": "Lax", "secure": true}
- `csrftoken`: {"deleted": false, "domain": false, "httponly": false, "max-age": "31449600", "path": "/", "samesite": "Lax", "secure": true}

## Requests outside the draft's operations

None.
