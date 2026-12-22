<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 F-062: atomic password-verified context and sign-in event rows (COORD-20261222-PO-006)

**Defect (PO-005).** `signin.password_step` created the `PendingSecondFactor` context and then
wrote `sign-in-password-verified` as a separate statement. If the event insert failed, the
context stayed behind without its event (an orphan; the request ended in a 500). There was also
no test asserting the rows of `sign-in-password-verified`, `sign-in-completed`,
`sign-in-failed` and `session-signed-out` (WP-006 G2).

**Correction** (`backend/identity/signin.py`, `backend/identity/views.py`):

- The context and its event are created in one `transaction.atomic()` block.
- A `DatabaseError` there rolls both back. The log says
  `security event not recorded (action=sign-in-password-verified, error=<class>); sign-in
  refused` and contains no exception text.
- The service raises `IdentityUnavailableError`, which the session view maps to 503
  `identity-unavailable`. That response is in the revision 6 draft of `createSession`.
- The admission attempt that was already counted stays counted.
- No other write mode changed. Refusal and failure events stay best effort (F-048).

**Tests** (`backend/identity_tests/test_signin_audit.py`, 4; through the internal views with a
controlled clock and synthetic accounts):

| Case | Assertion |
|---|---|
| Successful sign-in, then sign-out | Three rows with exact actor (account id), action, target (`""`, `level:authenticated`, `""`), time (the controlled clock at each step), outcome, client address and request id (each response's `X-Request-ID`) |
| Wrong password, unknown user, wrong code | `sign-in-failed` rows with actor `anonymous`, target `account:<id>` or empty, outcome `failed`, exact time, address and request id. The stored events contain neither the password nor the unknown username. |
| Event failure at `sign-in-password-verified` (injected `OperationalError` quoting a canary) | No context (checked first), 503 `identity-unavailable`, no new event, no session. The next step gets 401. Neither the response nor the log contains the canary or the password. The log names `OperationalError`. |
| Audit sink back | The next sign-in completes normally; one `sign-in-password-verified` row. |

Against the previous `signin.py`/`views.py` (from `c6ea139`) the two failure cases fail
(orphan context `1 == 0`; 500 instead of 503), and the two row tests pass, because they test
existing behaviour ([before-fix.txt](logs/before-fix.txt)). With the correction: 4 passed
([signin-audit-tests.txt](logs/signin-audit-tests.txt)).

**WP-006 inventory:** `check_inventory.py` and the generated table now list
`test_signin_audit.py` for the four actions and the password-verified write as in-transaction.
G2 is closed for these four actions, and G8 is corrected. The checker still detects references,
not row assertions; that is part of the PO-007 audit-control proposal.

**Limits:** the injected failure replaces the event manager's `create`. A real audit-table
outage, such as a revoked privilege, was not provoked.
