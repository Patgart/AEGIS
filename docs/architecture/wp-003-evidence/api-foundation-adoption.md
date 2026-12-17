<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# API foundation: DRF and drf-spectacular adoption proposal (DEC-056)

For PO adoption review under [COORD-20261217-PO-002](../../../project/AGENT_COORDINATION.md#coord-20261217-po-002--wp-003-retry-contract-and-isolated-api-foundation). Nothing here is adopted: the product lock `backend/uv.lock` is unchanged and contains neither package. The isolated foundation `backend/api_foundation/` uses exactly this tuple, with its own `uv.lock`.

## Proposed runtime tuple

| Package | Version | Latest stable (PyPI, 2026-12-17) | Release | Licence | Declared support |
|---|---|---|---|---|---|
| Django | 6.1.4 | 6.1.4 | (product lock already) | BSD-3-Clause | Python 3.12 to 3.15 |
| djangorestframework | 3.18.3 | 3.18.3 | 2026-10-06 | BSD-3-Clause | Django 5.2, 6.0, 6.1; Python 3.10 to 3.15; requires `django>=5.2` |
| drf-spectacular | 0.30.0 | 0.30.0 | 2026-07-06 | BSD-3-Clause | Classifiers up to Django 6.0 and Python 3.14; `Django>=2.2`, `djangorestframework>=3.10.3`, no upper bounds |

Supported tuple: CPython 3.14 (CI 3.14.10), Django 6.1.4, DRF 3.18.3, drf-spectacular 0.30.0, OpenAPI 3.1.0 output. drf-spectacular declares no Django 6.1 classifier. The foundation tests (schema generation, parity, OpenAPI 3.1 validation) and the earlier probe pass on Django 6.1.4. Review trigger: a drf-spectacular release that declares Django 6.1 or later, or any failure of the parity job.

## Transitive runtime closure (Linux, CPython 3.14)

From `backend/api_foundation/uv.lock` (`tests/test_adoption.py` computes it and fails on any other package or licence):

| Package | Version | Licence | Needed by | Note |
|---|---|---|---|---|
| asgiref | 3.14.0 | BSD-3-Clause | Django | already in the product lock |
| sqlparse | 0.6.1 | BSD (classifier; BSD-3-Clause text) | Django | already in the product lock |
| uritemplate | 4.2.0 | BSD-3-Clause OR Apache-2.0 | drf-spectacular | new |
| inflection | 0.6.1 | MIT | drf-spectacular | new |
| PyYAML | 6.0.5 | MIT | drf-spectacular | new at runtime (dev-only in the product lock today); C extension wheels |
| jsonschema | 4.26.0 | MIT | drf-spectacular | new |
| jsonschema-specifications | 2025.9.1 | MIT | jsonschema | new |
| referencing | 0.37.0 | MIT | jsonschema | new |
| attrs | 26.1.0 | MIT | jsonschema, referencing | new |
| rpds-py | 2026.9.1 | MIT | jsonschema, referencing | new; Rust extension, manylinux wheels for amd64 and arm64 |

Every package is at its latest PyPI release on 2026-12-17. All licences are permissive and compatible with AGPL-3.0-only distribution (DEC-026); notices must be carried in the product SBOM and notices. `tzdata` is only for Windows and not installed.

drf-spectacular brings jsonschema, referencing, attrs and rpds-py into the runtime for its own schema validation. If the PO prefers a smaller runtime, schema generation can run in CI only (the runtime then serves no generated schema, which the contract does not ask for), keeping drf-spectacular in a dev group. The parity check works either way. DEV recommends the dev-group placement for the first product adoption.

## Audit

`pip-audit 2.10.1 --strict --require-hashes` over the hashed exports of the runtime closure and of all groups: **no known vulnerabilities** (local 2026-12-17 and CI [run 49956097200](https://github.com/Patgart/AEGIS/actions/runs/49956097200)).

## What the foundation verifies

| Area | Evidence (`backend/api_foundation/tests/`) |
|---|---|
| Problem responses | `test_problems.py`: 401 with challenge, 404 for unknown URLs, 405 with `Allow`, 406, 500 without internals, server-generated unique `X-Request-ID`; every body validates against the contract `Problem` |
| Strict query parsing | `test_query.py`: 20 rejection cases, aggregated value errors, unknown names first, no `?format=`; the listJobs declaration equals the contract |
| Meta | `test_meta.py`: equals the contract example and schema, no installation details, no cookie, no CSRF needed |
| Parity | `test_parity.py`: generated OpenAPI 3.1 is valid; served set is exactly `getApiMeta`; the operation equals the contract after resolving references; a drift self-test |
| Isolation | `test_isolation.py`: product lock has no DRF, product code imports nothing from the foundation, no sessions or database |
| Adoption | `test_adoption.py`: tuple and closure as above |

CI: backend job step "WP-003 isolated API foundation", 43 passed, mypy strict and ruff clean ([run 49956097200](https://github.com/Patgart/AEGIS/actions/runs/49956097200)).

Typing tools in the foundation's test group: mypy 2.4.1 (not 2.5.0: django-stubs 6.1.3 supports mypy below 2.5; same pin as the backend), django-stubs 6.1.3, djangorestframework-stubs 3.18.2.

## Findings for adoption

- With no authentication class, DRF turns `NotAuthenticated` into 403. The product needs the `AEGIS-Session` authentication class (probe finding) so that 401 carries the challenge.
- DRF's default `URL_FORMAT_OVERRIDE` accepts `?format=`; it must be off for strict queries.
- `instance` and `errors` are reserved attribute names on DRF serializers; the `Problem` schema serializer declares them with a typed override.
- Response headers in the generated schema need `OpenApiParameter(..., response=...)` to match the contract.
