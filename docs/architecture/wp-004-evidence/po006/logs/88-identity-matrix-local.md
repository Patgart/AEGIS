# Identity operation matrix (revision 6 draft vs. observed HTTPS responses)

382 observed responses. Draft operations without observation: none (jobs out of scope).

| Operation | Method and path | Observed status (count) | Parity errors | Cases |
|---|---|---|---|---|
| completeSetup | POST /api/v1/setup/complete | 201 (2), 400 (5), 403 (2), 409 (18), 415 (1), 503 (3) | 0 | 29 |
| confirmTotpEnrolment | POST /api/v1/session/totp/confirm | 200 (2), 400 (3), 401 (1), 403 (1), 415 (1), 503 (3) | 0 | 9 |
| createSession | POST /api/v1/session | 200 (4), 400 (2), 401 (57), 403 (8), 415 (1), 429 (12), 503 (3) | 0 | 81 |
| deleteSession | DELETE /api/v1/session | 204 (8), 403 (7), 415 (1) | 0 | 11 |
| getApiMeta | GET /api/v1/meta | 200 (2) | 0 | 1 |
| getAuthCsrf | GET /api/v1/auth/csrf | 200 (109) | 0 | 91 |
| getCurrentSession | GET /api/v1/session | 200 (11), 401 (28) | 0 | 30 |
| getSetupState | GET /api/v1/setup | 200 (3), 404 (3) | 0 | 3 |
| startTotpEnrolment | POST /api/v1/session/totp | 200 (4), 401 (2), 403 (1), 415 (1), 503 (5) | 0 | 10 |
| verifySessionSecondFactor | POST /api/v1/session/second_factor | 200 (3), 400 (3), 401 (11), 403 (1), 415 (1), 503 (3) | 0 | 20 |
| verifySetupToken | POST /api/v1/setup/token | 200 (18), 400 (4), 403 (8), 409 (5), 415 (2), 503 (3) | 0 | 38 |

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
