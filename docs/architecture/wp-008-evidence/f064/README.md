<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-064: request data in the web service logs (COORD-20261222-PO-012, DEC-033)

**Finding.** `deploy/image/aegis-serve` started gunicorn with `--access-logfile -` and the
default format. The query string, Referer and User-Agent reached the container log verbatim
(DEV-060 probe F5).

## Correction

- **Launcher:** `deploy/image/aegis-serve` now runs `gunicorn --config python:aegis.ops.gunicorn_conf …`.
  - `backend/src/aegis/ops/gunicorn_conf.py` turns gunicorn's access log off.
  - gunicorn's error log is routed to the JSON formatter.
- **`backend/src/aegis/ops/logs.py`:** `JsonFormatter`, the only formatter of the web service.
  - Every line is one JSON object with allowlisted fields.
  - Records from foreign loggers (Django, gunicorn, libraries) keep **no** message. The
    exceptions are eight gunicorn start-up and shutdown templates.
  - Exception text and tracebacks are never written; `error_class` names the exception type.
  - Django's per-response 4xx warnings are suppressed, because they duplicate the access event.
- **`backend/src/aegis/api/request_id.py`:** one `http.request` event per request, with status,
  duration and the server-generated request ID. There is no event for `/livez` or `/readyz`.
- **`backend/src/aegis/ops/views.py`:**
  - `readiness.changed` is written once per worker per change, with reason classes.
  - A 503 from `/readyz` is no longer logged by Django on every probe.
- **`backend/src/aegis/settings.py`:** `LOGGING = logging_config("INFO")`.
- **`apidev/runtime_smoke.py`:** runs gunicorn with the same config and requires JSON-only output.

## Evidence

| Check | Result |
|---|---|
| [unit-tests.txt](logs/unit-tests.txt) (`backend/tests/test_logs.py`) | 16 passed. Covers: allowlist and types; foreign messages dropped (DisallowedHost, `Internal Server Error: <path>`, gunicorn request errors); exception text; canaries in path, query, Authorization, Cookie, Referer, User-Agent, X-Request-ID and X-Forwarded-For; disallowed host; CSRF-denied POST; malformed percent-encoding; an unhandled exception (class only, status 500, severity error); health probes write no access event; readiness outage, recovery and second outage give exactly 3 change events for 13 probes |
| [after.txt](logs/after.txt) (`failure_probe.py`, the launcher's own options, real gunicorn) | 11/11 PASS. No canary in stdout or stderr: 11 request kinds plus 3 raw malformed requests (bad version, control character in the method, invalid header line). 29 of 29 lines are JSON. The positive access event matches the response's `X-Request-ID`. 1 readiness change for 6 refused probes. A silent database gives 503 after 5.1 s |
| [before-fix-d94cbe8.txt](logs/before-fix-d94cbe8.txt) (the same probe in a worktree at `d94cbe8`) | **FAIL**, as required for the control. Canaries leaked in 7 places: User-Agent, health query, disallowed host, path, query, invalid raw header, Referer. 0 of 52 lines are JSON. No access event and no readiness event |
| [old-launcher-current-app.txt](logs/old-launcher-current-app.txt) (old launcher options with the corrected app) | **FAIL**: 6 canaries through gunicorn's access log, and 17 of 49 lines are JSON. The launcher change is needed on its own |

The **deployment suite** (`deploy/tests/run-deployment-tests.sh`, section 37) runs on the
packaged image, through the packaged Caddy, on amd64 and arm64:

- It sends the same canaries through Caddy. Neither `docker logs` of the app nor of the proxy
  may contain any of them.
- Every app line except `serve check passed` must be JSON with allowlisted access fields.
- The access event must match a response's `X-Request-ID`.
- It then stops the database, probes `/readyz` 6 times, restarts the database and waits until
  the app is ready again. It requires:
  - 1–4 `not-ready` changes with `database-unavailable`;
  - 1–2 recoveries;
  - at most 8 change events in total.

  The health check also probes during this period.

Run locally:

```
cd backend
uv run --no-sync python -I -B ../docs/architecture/wp-008-evidence/failure_probe.py [--launcher FILE]
```

## Limits

- AEGIS's own `aegis.*` messages keep their text. They are templates of bounded codes, counts
  and class names; the identity host commands, which are not in the image, follow the same rule.
- Docker log rotation remains an operator daemon setting (M-10).
- Caddy writes no access log; its own error lines were checked for canaries only.
