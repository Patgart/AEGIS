<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007 outbound client prototype and fixtures (COORD-20261222-PO-010, DEC-032)

This folder is design evidence. The product does not import it, and no dependency was added.
The policy is set out in [WP-007 inventory §4a](../../WP-007-outbound-inventory.md).

| File | Purpose |
|---|---|
| `outbound.py` | Prototype client implementing P1–P9 (standard library only), with 8 mutation switches (`AEGIS_OUTBOUND_MUTATION`) |
| `fixtures.py` | The local fixtures, all on `127.0.0.2` with ephemeral ports. See the list below |
| `check_outbound.py` | Cases N-1 to N-8, standard-library controls, a comparison with requests and urllib3, and the mutation loop |

The fixtures in `fixtures.py` are:

- a synthetic private CA and a rogue CA;
- an HTTPS server with redirect routes;
- a silent server;
- a CONNECT proxy with its own (wrong) name table;
- since F-067: a slow HTTPS server (trickled body, trickled status line and headers, a slow
  success, a redirect chain of 0.3 s hops, a route that advances an injected clock) and a
  CONNECT proxy that trickles its reply.

To run the checks (this needs `cryptography`, from the K1 development environment):

```
/tmp/idk1/bin/python -X warn_default_encoding -W error::EncodingWarning -I -B check_outbound.py
```

The result, in [check-outbound.txt](logs/check-outbound.txt), is 69 cases PASS, with all 8
mutations caught:

- `no-pin`: the client re-resolves at connect;
- `redirect-unchecked`;
- `authorisation-any-name`;
- `proxy-by-name`;
- `first-answer-only`;
- `deadline-per-hop-only`, `no-watchdog`, `resolution-unbounded` (F-067).

## F-067: one monotonic deadline (COORD-20261222-PO-012)

**Finding.** `fetch` compared the elapsed time with the deadline once per hop, after
resolution. A one-second deadline still returned 200 after a simulated four-second read.

**Correction.** One `Deadline` (monotonic clock, injectable) covers the whole fetch:

- **Resolution** runs in a helper thread, joined for the time left. A stalled resolver is
  abandoned with `unavailable:deadline`; `getaddrinfo` cannot be cancelled (see Limits).
- **Every socket operation** gets `min(per-operation timeout, time left)`: connect, the proxy
  CONNECT reply (re-set before each read), the TLS handshake, the request, the headers and
  each body read.
- **A watchdog** shuts the socket down when the deadline passes. It is attached before the
  TLS handshake, so a peer that sends a byte just inside the per-operation timeout cannot
  extend the fetch.
- **No result after the deadline.** The deadline is checked again once a response is
  complete, before it is returned or a redirect is followed. This catches the PO's
  injected-clock case.

**Results.** Ten new cases (P8 in the log). Every slow peer below sends a byte well inside the
0.5 s read timeout:

| Case | Deadline | Result |
|---|---|---|
| Body trickled (4 s in all) | 1.5 s | `unavailable:deadline` at 1.50 s |
| Status line and headers trickled | 1.5 s | `unavailable:deadline` at 1.50 s |
| Redirect chain of 0.3 s hops | 1.0 s | stopped at 1.00 s |
| Stalled resolver (3 s) | 1.0 s | stopped at 1.00 s |
| Proxy CONNECT reply trickled | 1.0 s | stopped at 1.00 s |
| Stalled TLS handshake | 0.3 s | stopped at 0.30 s; the deadline wins over the 0.5 s read timeout |
| Simulated 4 s read (injected clock) | 1 s | no result returned |

Success controls, each `ok`:

- a slow body within the deadline;
- the same 5 redirects with a 5 s deadline;
- a resolver answering in 0.2 s.

Earlier cases N-1 to N-8 are unchanged and pass.

Limits:

- A stalled `getaddrinfo` is abandoned, not cancelled: its daemon thread ends when the system
  resolver returns. A product client needs a bounded resolver pool (or an async resolver) so
  that stalled lookups cannot pile up. This is a design note; nothing is built.
- Timings are wall-clock measurements on a shared container. The bounds checked are
  generous (for example, 1.4–2.0 s for a 1.5 s deadline).

- The resolver is injected; system DNS is not used. "Public" fixture answers are stood in for by
  the authorised `127.0.0.2/32`.
- Address classification uses Python 3.14's `ipaddress` tables. Those already reject the
  mapped and NAT64 forms; the extra embedded-IPv4 check is defence in depth and is unit-checked.
