# Identity operation matrix (revision 6 draft vs. observed HTTPS responses)

312 observed responses. Draft operations without observation: none (jobs out of scope).

| Operation | Method and path | Observed status (count) | Parity errors | Cases |
|---|---|---|---|---|
| completeSetup | POST /api/v1/setup/complete | 201 (2), 400 (3), 403 (1), 409 (16), 503 (2) | 0 | 23 |
| confirmTotpEnrolment | POST /api/v1/session/totp/confirm | 200 (2), 400 (1), 503 (2) | 0 | 4 |
| createSession | POST /api/v1/session | 200 (4), 401 (57), 403 (7), 429 (12), 503 (2) | 0 | 77 |
| deleteSession | DELETE /api/v1/session | 204 (4), 403 (1) | 0 | 4 |
| getApiMeta | GET /api/v1/meta | 200 (2) | 0 | 1 |
| getAuthCsrf | GET /api/v1/auth/csrf | 200 (94) | 0 | 86 |
| getCurrentSession | GET /api/v1/session | 200 (9), 401 (25) | 0 | 29 |
| getSetupState | GET /api/v1/setup | 200 (3), 404 (2) | 0 | 3 |
| startTotpEnrolment | POST /api/v1/session/totp | 200 (2), 401 (1), 503 (2) | 0 | 4 |
| verifySessionSecondFactor | POST /api/v1/session/second_factor | 200 (3), 400 (1), 401 (11), 503 (2) | 0 | 16 |
| verifySetupToken | POST /api/v1/setup/token | 200 (18), 400 (2), 403 (7), 409 (3), 415 (1), 503 (2) | 2 | 32 |

## Parity findings (discrepancies for PO decision)

- [documented] verifySetupToken 415 problem-code: code unsupported-media-type not among documented ['internal-error']
- [documented] verifySetupToken 415 status-undeclared: 415 is not declared (falls to default)

## Cookies set (attributes, never values)

- `__Host-aegis_session`: {"deleted": false, "domain": false, "httponly": true, "max-age": "43200", "path": "/", "samesite": "Lax", "secure": true}
- `__Host-aegis_session`: {"deleted": true, "domain": false, "httponly": false, "max-age": "0", "path": "/", "samesite": "Lax", "secure": true}
- `csrftoken`: {"deleted": false, "domain": false, "httponly": false, "max-age": "31449600", "path": "/", "samesite": "Lax", "secure": true}

## Requests outside the draft's operations

- GET /api/v1/identity-not-a-route -> 404: 2
- HEAD /api/v1/setup -> 200: 2
- POST /api/v1/meta -> 405: 2
