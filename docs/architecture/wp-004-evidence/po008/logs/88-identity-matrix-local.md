# Identity operation matrix (revision 6 draft vs. observed HTTPS responses)

449 observed responses. Draft operations without observation: none (jobs out of scope).

| Operation | Method and path | Observed status (count) | Parity errors | Cases |
|---|---|---|---|---|
| completeSetup | POST /api/v1/setup/complete | 201 (3), 400 (5), 403 (2), 409 (18), 415 (1), 503 (4) | 0 | 29 |
| confirmTotpEnrolment | POST /api/v1/session/totp/confirm | 200 (2), 400 (3), 401 (1), 403 (1), 415 (1), 503 (4) | 0 | 9 |
| createSession | POST /api/v1/session | 200 (8), 400 (2), 401 (57), 403 (8), 415 (1), 429 (12), 503 (4) | 0 | 85 |
| deleteSession | DELETE /api/v1/session | 204 (12), 403 (9), 415 (1) | 0 | 13 |
| getApiMeta | GET /api/v1/meta | 200 (2) | 0 | 1 |
| getAuthCsrf | GET /api/v1/auth/csrf | 200 (124) | 0 | 101 |
| getCurrentSession | GET /api/v1/session | 200 (25), 401 (42) | 0 | 44 |
| getSetupState | GET /api/v1/setup | 200 (3), 404 (4) | 0 | 3 |
| startTotpEnrolment | POST /api/v1/session/totp | 200 (4), 401 (2), 403 (1), 415 (1), 503 (7) | 0 | 10 |
| verifySessionSecondFactor | POST /api/v1/session/second_factor | 200 (7), 400 (3), 401 (11), 403 (1), 415 (1), 503 (4) | 0 | 24 |
| verifySetupToken | POST /api/v1/setup/token | 200 (19), 400 (4), 403 (8), 409 (5), 415 (2), 503 (4) | 0 | 38 |

## Parity errors (none tolerated)

None.

Unsafe operations without an observed 415: none.

## Cookies set (attributes, never values)

- `__Host-aegis_session`: {"deleted": false, "domain": false, "httponly": true, "max-age": "43200", "path": "/", "samesite": "Lax", "secure": true}
- `__Host-aegis_session`: {"deleted": true, "domain": false, "httponly": false, "max-age": "0", "path": "/", "samesite": "Lax", "secure": true}
- `csrftoken`: {"deleted": false, "domain": false, "httponly": false, "max-age": "31449600", "path": "/", "samesite": "Lax", "secure": true}

## Requests outside the draft's operations

- GET /api/v1/identity-not-a-route -> 404: 2
- HEAD /api/v1/setup -> 200: 2
- POST /api/v1/meta -> 405: 2
