# Synthetic report fixtures (WP-008)

Synthetic only: documentation domains (RFC 2606) and addresses (RFC 5737, RFC 3849). No real report data.

| File | Format | Records | Messages | Expected outcome in a tenant with example.com verified |
| --- | --- | --- | --- | --- |
| `rfc9990-example.com.xml` | RFC 9990 | 3 | 130 | applied |
| `rfc7489-example.com.xml` | RFC 7489 | 2 | 42 | applied |
| `failure-report.eml` | RFC 6591 failure report | – | – | 422 `failure_report_disabled` before storage when sent through a supported wrapper. The worker quarantines it only if it encounters an existing pending copy. |

Adversarial inputs (entity expansion, external entities, decompression bombs, malformed and nested archives) are generated in `tests/unit/test_report_parser.py`, so no hostile file is stored in the repository.
