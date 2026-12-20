# WP-003 F-042: deterministic metadata throttle identity evidence

Correction under [COORD-20261220-PO-005](../../../project/AGENT_COORDINATION.md#coord-20261220-po-005--wp-003-metadata-throttle-verification).
Tested revision `a1ff461861cb76758f7bda68769e26b24a36ea68c046e206ed9c89dd4a368704` (branch
`claude/project-thread-phgq1p`). Disposable test tooling and evidence only. The runtime throttle
policy (option C), proxy trust, the image's worker default (`AEGIS_WEB_WORKERS`, default 2 in
`deploy/image/aegis-serve`), routes, contract, Compose files and image recipe are unchanged.

## Finding

At `89ef653`, section 38's forced-integrated relay contrast ran with two gunicorn workers. Each
worker keeps its own request history (DRF in Django's per-process memory cache). The first burst
of 40 was allowed 7 times (range 5..10). That does not show that both worker buckets were full. The
second source, behind the same relay address, then had one request allowed, while the test
required zero. The original failing attempt is kept at
[`run-89ef653-arm64-pr-attempt1/38-packaged-preview.log`](../wp-002-evidence/logs/run-89ef653-arm64-pr-attempt1/38-packaged-preview.log).
That observation fits the approved two-worker best-effort model, so it is not a runtime defect.

The integrated part of section 38 had the same pattern: a 2-worker burst followed by a
`0:0` burst with spoofed forwarding headers. It passed in every recorded run, but for the same
reason it was not a proof. It is corrected in the same way.

## Change

- **`deploy/tests/throttle-contrast.py`** (new; standard library only) judges two kept burst
  summaries. The second burst comes from a source that should share the first burst's limiter
  identity.
  - **One worker (identity proof):** the first burst must be exactly L 200 responses, then only
    429s. This proves the single bucket is full. The second burst must have no 200 at all.
  - **W workers (approved aggregate):** the first burst must allow between L and W×L requests and
    contain at least one 429. The two bursts together must allow at most W×L.
  - **Always:**
    - both client summaries passed their own checks (only 200 and 429; every 429 is the
      `rate-limited` problem with `Retry-After` 1..60 and a request ID; every 200 is the version-only
      JSON);
    - every burst that saw a 429 reported `Retry-After`;
    - the second burst started after the first ended;
    - both bursts fit within the window minus 5 s. Otherwise the result is FAIL (inconclusive),
      never a pass. DRF drops an entry only once it is a full window old.
- **`deploy/tests/throttle-contrast-test.py`** (new, runs in the `ci` workflow): 18 synthetic
  cases. They include these negative controls, which must FAIL:
  - sources keyed separately;
  - one request of the second source allowed;
  - throttling absent, judged both as one worker and as two workers;
  - first bucket not exhausted;
  - first burst no larger than the limit;
  - outside the window;
  - out of order;
  - a failed client check;
  - a missing `Retry-After`;
  - an empty second burst;
  - the exact F-042 observation (7 then 1) judged as a one-worker proof.

  The same observation judged as the two-worker aggregate passes.
- **`deploy/tests/api-preview-client.py`:** burst summaries now record start and end times (epoch
  seconds).
- **Section 38 of `deploy/tests/run-deployment-tests.sh`:**
  - `envover` takes an optional third argument that sets the fixture value `AEGIS_WEB_WORKERS`.
    It is environment-only, like the existing overlays.
  - `app_workers N` reads `docker top` and requires exactly one gunicorn master and N child workers.
  - `burst_to` keeps each burst's JSON summary, and `contrast` runs the judge.

### Section 38 sequence (fixture rate 5/min)

| Part | Workers | Steps | Expected |
|---|---|---|---|
| Integrated, identity | 1 | client a: 40; then client a with `X-Forwarded-For`, `X-Real-IP` and `Forwarded`: 6 | exactly 5, then 0; `contrast … 1` PASS |
| Integrated, negative control (live) | 1 | client b (another container address): 12 | exactly 5; `contrast a b 1` must FAIL |
| Integrated, aggregate | 2 | client a: 40; then client a spoofed: 6 | first 5..10; `contrast … 2` PASS; client b 5..10 |
| Relay mode, negative control (live) | 2, then 1 | 40 at the fixture rate; 40 from 127.0.0.1 and 6 from 127.0.0.2 | all allowed (option C: no app-side limiter in relay mode); `contrast … 1` must FAIL |
| Forced integrated behind the relay, identity | 1 | 40 from 127.0.0.1; 6 from 127.0.0.2; 6 from 127.0.0.3 with `X-Forwarded-For` | exactly 5, then 0, then 0; both `contrast … 1` PASS |
| Forced integrated behind the relay, aggregate | 2 | 40 from 127.0.0.1; 6 from 127.0.0.2 | first 5..10; `contrast … 2` PASS |
| Back to default | 2 | `defapp`, `app_workers 2` | product default restored |

These checks are unchanged:

- the 60/min two-worker default (150 requests, 60..120 allowed);
- relay mode without an overlay (150/150 and 40/40);
- the invalid-mode refusals (empty, `Relay`, an unknown value, `off`), with the value not logged;
- the shell and status checks.

## Results at `a1ff461`

ci [50637615871](https://github.com/Patgart/AEGIS/actions/runs/50637615871) succeeded:
fixtures 18/18, ruff and ShellCheck. PR runs 50637620187 and 50637619635 also succeeded.
PostgreSQL 19 comparison [50637615900](https://github.com/Patgart/AEGIS/actions/runs/50637615900)
succeeded.

Deployment suite: six jobs, all on their first attempt with no rerun. Section 38 has 124 ok and
0 mismatches in each. The only failing checks in each job are the two F-018 official-image gates
(`image-db.grype`, `image-proxy.grype`). Every job has 784 ok in total.

| Run | Job | Arch | App image ID |
|---|---|---|---|
| push [50637615877](https://github.com/Patgart/AEGIS/actions/runs/50637615877) | 156250341107 | amd64 | `sha256:9f4504abf4e39763be208768eaff475b1a2d38f05640fb30e2c6b1e451398c86` |
| push 50637615877 | 156250340930 | arm64 | `sha256:ae28b2096a0394f29821466559f9a5e909e878cafefcc5d9dc56a2f626a98aa7` |
| PR [50637620183](https://github.com/Patgart/AEGIS/actions/runs/50637620183) | 156250354502 | amd64 | `sha256:db01a253…9f28` |
| PR 50637620183 | 156250354233 | arm64 | `sha256:ac7018ea…33ad` |
| PR [50637619713](https://github.com/Patgart/AEGIS/actions/runs/50637619713) | 156250352792 | amd64 | `sha256:33ca795d…1300` |
| PR 50637619713 | 156250353037 | arm64 | `sha256:ee08b51f…20a6` |

Allowed/limited counts were identical in all six jobs:

| Burst | int1-a | int1-spoof | int1-b | int2-a | int2-spoof | rel1-a | rel1-b | relint1-a | relint1-b | relint1-c | relint2-a | relint2-b |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| allowed/limited | 5/35 | 0/6 | 5/7 | 10/30 | 0/6 | 40/0 | 6/0 | 5/35 | 0/6 | 0/6 | 10/30 | 0/6 |

- **One-worker identity proofs (3 per job):** PASS. Each first burst was
  `.....` followed by 35 `x`.
- **Negative controls (2 per job):** FAIL as required.
  - Separate keys: `FAIL shared: second allowed 5 of 12`.
  - Throttling absent: `FAIL exhausted` and `FAIL shared: second allowed 6 of 6`.
- **Two-worker aggregates (2 per job):** PASS.
- **Gunicorn workers:** `app_workers` saw 1 master with 1 worker, or 1 master with 2 workers, as
  configured.
- **Timing:** the longest pair took 3.226 s from the first burst's start to the second burst's
  end, against a 55 s limit.
- **`Retry-After`:** every 429 carried it, with values from 58 to 60.

Logs, with the synthetic secret value redacted:

- [`logs/run-a1ff461-amd64/`](logs/run-a1ff461-amd64/) and
  [`logs/run-a1ff461-arm64/`](logs/run-a1ff461-arm64/): section 38 and `summary.txt` of the push
  jobs.
- The other jobs' logs are available through the Actions API.

Local (DEV container): fixtures 18/18, ruff, and ShellCheck 0.9.0 passed. `app_workers` parsing was
checked against `docker top` of a gunicorn started from the app image with `--workers 1` (1 master,
1 child). The full suite was not run locally (Docker Hub rate limits).

## Scope and limits

- `AEGIS_WEB_WORKERS=1` is a fixture value used only to make the identity assertion
  deterministic. The product default stays at 2 workers, and the approved per-worker best-effort
  policy is unchanged.
- The two-worker aggregate check is an upper bound (at most W×L for one identity). It cannot tell
  a shared key from separate keys when each separate key gets exactly L. The identity property is
  proved only by the one-worker checks.
- The judge measures time on the client. The app counts on server time on the same host, so the
  5 s margin covers clock and request delays.
- **Observed, not changed (PO direction requested):** section 37, the API preview overlay from
  COORD-20261217-PO-006, has the same two-worker `burst … 0:0` pattern:
  - client a with spoofed headers;
  - relay sources 127.0.0.2 and 127.0.0.3.

  Its identity is proved separately by worker-independent `ident` checks, and the pattern has not
  failed in recorded runs. The same one-worker correction can be applied there if the PO wants it.

## F-043: section 37 (COORD-20261220-PO-006)

PO-006 accepted the section 38 correction above and raised F-043. Section 37 is the pre-registration
API preview overlay (COORD-20261217-PO-006). It still expected zero allowed in follow-up bursts that
came after a two-worker first burst.

The tested revision is `7ff5ac13099bc85539e4aea921e95b9759b12f2ca9898119718fc3651dcacd8e`. It
changes only test tooling: runtime throttle policy, forwarding trust and worker defaults are
unchanged.

### Change

- **Unchanged checks:** the direct identity checks (`ident`: one throttle identity per host client,
  spoofed forwarding headers ignored, distinct ingress clients, every relay client presents the
  operator proxy's address) and the trusted-proxy checks (relay mTLS, refusals without the operator
  certificate).
- **Two kinds of burst assertion.** The section log now explains the difference before the bursts
  run.
  - *Aggregate*, at the default two workers. A follow-up burst is judged by
    `throttle-contrast.py --workers 2`:
    - the first burst allows 5..10 and includes a 429;
    - both bursts together allow at most 10.

    This replaces the zero-only assertions for client a with spoofed headers and for relay clients
    127.0.0.2 and 127.0.0.3. Capacity left in the other worker is valid at this point, because the
    identity has already been shown by `ident`.
  - *Identity proof*, with one worker (`preview <rate> 1`, an `AEGIS_WEB_WORKERS=1` fixture value)
    and a `workersA 1` check:
    - the first burst must be exactly 5 allowed, then only 429s;
    - the follow-up must get no 200 at all (`throttle-contrast.py --workers 1`).

    This applies to client a with three spoofed forwarding headers (integrated), and to relay
    clients 127.0.0.2 and 127.0.0.3 (one with `X-Forwarded-For`).
- **Live negative controls,** which must FAIL:
  - Identity regression: client b, a separate key, allowed exactly 5 of 12. The identity judgement
    `a1`/`b1` must exit non-zero.
  - Throttling absent: a fixture rate of 1000/min with one worker allowed 40 of 40 and 6 of 6. Both
    the identity and the aggregate judgements must exit non-zero.
- **Unchanged as well:**
  - Every 429 is still checked by the client for the `rate-limited` problem and `Retry-After`
    1..60.
  - After the largest `Retry-After`, client a is allowed again.
  - The 60/min default allows 60..120 of 150.
  - The host client second-source burst stays informational (`~`), because loopback host clients
    share one identity through the published port.
- **Shared helpers:** `gunicorn_workers`, `burst_to` and `contrast` are now shared by sections 37
  and 38. Section 38's assertions are unchanged.
- **New fixtures (20 cases in all):**
  - residual capacity (5 then 5) passes as an aggregate;
  - a regression (10, then 5 more) fails.

### Results at `7ff5ac1`

- ci [50646013305](https://github.com/Patgart/AEGIS/actions/runs/50646013305) green, with fixtures
  20/20. PR runs 50646019593 and 50646016758 also green.
- PostgreSQL 19 [50646013257](https://github.com/Patgart/AEGIS/actions/runs/50646013257) green.
- Deployment suite: push [50646013247](https://github.com/Patgart/AEGIS/actions/runs/50646013247)
  and PR runs [50646019583](https://github.com/Patgart/AEGIS/actions/runs/50646019583) and
  [50646016701](https://github.com/Patgart/AEGIS/actions/runs/50646016701). All six jobs passed on
  their first attempt, with no rerun:
  - 807 ok in each job;
  - section 35: 17/0; section 37: 89/0 (2 info); section 38: 125/0;
  - the only failures are the two F-018 official-image gates (`image-db.grype`, `image-proxy.grype`).
- Section 37 allowed/limited counts were identical in all six jobs:

| Burst | a2 | a2-spoof | r2 | r2-b | r2-c | a1 | a1-spoof | b1 | a1-open | a1-open-spoof | r1 | r1-b | r1-c |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| workers | 2 | 2 | 2 | 2 | 2 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| allowed/limited | 10/30 | 0/6 | 10/30 | 0/6 | 0/6 | 5/35 | 0/6 | 5/7 | 40/0 | 6/0 | 5/35 | 0/6 | 0/6 |

- Judgements per job:
  - section 37: 3 identity PASS (a1/a1-spoof, r1/r1-b, r1/r1-c); 2 identity FAIL as required (a1/b1,
    open); 3 aggregate PASS; 1 aggregate FAIL as required (open);
  - section 38: the same as at `a1ff461`.

  In these runs the two-worker follow-ups happened to get 0 allowed. The aggregate judgement would
  also pass with capacity left in one worker: see the synthetic cases "F-042 observation (7 then 1)
  as aggregate" and "residual capacity 5 then 5".
- Logs:
  - [`logs/run-7ff5ac1-amd64/`](logs/run-7ff5ac1-amd64/) and
    [`logs/run-7ff5ac1-arm64/`](logs/run-7ff5ac1-arm64/): sections 35, 37 and 38, the summary,
    the finding map and the SEC-009 record of the push jobs.
  - The original F-042 failure: `../wp-002-evidence/logs/run-89ef653-arm64-pr-attempt1/`.
- Local: fixtures 20/20; ruff; ShellCheck 0.9.0. The full suite was not run locally (Docker Hub
  limits).
