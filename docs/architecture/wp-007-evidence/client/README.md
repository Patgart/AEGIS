<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007 outbound client prototype and fixtures (COORD-20261222-PO-010, DEC-032)

This folder is design evidence. The product does not import it, and no dependency was added.
The policy is set out in [WP-007 inventory §4a](../../WP-007-outbound-inventory.md).

| File | Purpose |
|---|---|
| `outbound.py` | Prototype client implementing P1–P9 (standard library only), with 5 mutation switches (`AEGIS_OUTBOUND_MUTATION`) |
| `fixtures.py` | The local fixtures, all on `127.0.0.2` with ephemeral ports. See the list below |
| `check_outbound.py` | Cases N-1 to N-8, standard-library controls, a comparison with requests and urllib3, and the mutation loop |

The fixtures in `fixtures.py` are:

- a synthetic private CA and a rogue CA;
- an HTTPS server with redirect routes;
- a silent server;
- a CONNECT proxy with its own (wrong) name table.

To run the checks (this needs `cryptography`, from the K1 development environment):

```
/tmp/idk1/bin/python -X warn_default_encoding -W error::EncodingWarning -I -B check_outbound.py
```

The result, in [check-outbound.txt](logs/check-outbound.txt), is 59 cases PASS, with all 5
mutations caught:

- `no-pin`: the client re-resolves at connect;
- `redirect-unchecked`;
- `authorisation-any-name`;
- `proxy-by-name`;
- `first-answer-only`.

Limits:

- The resolver is injected; system DNS is not used. "Public" fixture answers are stood in for by
  the authorised `127.0.0.2/32`.
- Address classification uses Python 3.14's `ipaddress` tables. Those already reject the
  mapped and NAT64 forms; the extra embedded-IPv4 check is defence in depth and is unit-checked.
