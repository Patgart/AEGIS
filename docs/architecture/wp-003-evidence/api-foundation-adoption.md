<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# API foundation: DRF and drf-spectacular placement (DEC-056)
> **Historical (COORD-20261217-PO-004).** `backend/api_foundation/` was moved into the backend (`backend/src/aegis/api/`, `backend/apidev/`) and removed. Current evidence: [api-meta-slice.md](api-meta-slice.md). Paths below refer to the removed directory at `8362ed67fb2c`.


Proposed in DEV-021; decided by the PO in [COORD-20261217-PO-003](../../../project/AGENT_COORDINATION.md#coord-20261217-po-003--wp-003-retry-budget-and-api-dependency-separation): DRF 3.18.3 in the bounded backend runtime candidate on Django 6.1.4 and CPython 3.14; drf-spectacular 0.30.0 in development and CI only. This page records the F-028 evidence for that placement. The candidate is `backend/api_foundation/` with its own `uv.lock`; the product lock `backend/uv.lock` is unchanged until product integration is authorised.

## Tuple

| Package | Version | Latest stable (PyPI, 2026-12-17) | Licence | Placement |
|---|---|---|---|---|
| Django | 6.1.4 | 6.1.4 | BSD-3-Clause | runtime (already in the product lock) |
| djangorestframework | 3.18.3 | 3.18.3 | BSD-3-Clause | runtime |
| drf-spectacular | 0.30.0 | 0.30.0 | BSD-3-Clause | `schema` dependency group, development and CI only |

drf-spectacular declares classifiers only up to Django 6.0; generation, parity and OpenAPI 3.1 validation pass on Django 6.1.4. Review triggers (PO-003): upstream expansion of declared support, any selected-version change, or a parity failure.

## Effective closures (from `uv.lock`, Linux, CPython 3.14)

`harness/closure.py` computes them; `tests/test_adoption.py` and the runtime smoke check fail on any difference.

| Closure | Packages | Licences |
|---|---|---|
| Runtime (`uv sync --no-default-groups`) | asgiref 3.14.0, Django 6.1.4, djangorestframework 3.18.3, sqlparse 0.6.1 | BSD-3-Clause (sqlparse: BSD classifier, BSD-3-Clause text) |
| Added by the `schema` group | drf-spectacular 0.30.0, uritemplate 4.2.0, inflection 0.6.1, PyYAML 6.0.5, jsonschema 4.26.0, jsonschema-specifications 2025.9.1, referencing 0.37.0, attrs 26.1.0, rpds-py 2026.9.1 | BSD-3-Clause, MIT, BSD-3-Clause OR Apache-2.0 |
| `test` group | pytest, pytest-django, openapi validators, pip-audit, mypy and stubs (pins in `pyproject.toml`) | development only |

All are the latest PyPI releases on 2026-12-17. `tzdata` is Windows-only and not installed. Only the runtime closure is redistributed with the product; its licence texts are in [`backend/api_foundation/THIRD-PARTY-NOTICES.txt`](../../../backend/api_foundation/THIRD-PARTY-NOTICES.txt), generated from the installed distributions by `python -m harness.notices --write` and checked by the runtime smoke check.

**DRF optional imports.** `rest_framework.compat` imports `yaml`, `uritemplate`, `inflection` and `requests` when they are installed. With the `schema` group installed they are loaded by DRF itself, without any schema code. The runtime install leaves them out, and the smoke check confirms none is installed or imported. The product image must therefore be built from the runtime dependencies alone.

## Runtime-only verification (F-028)

`harness/runtime_smoke.py` in the CI backend job, after `uv sync --locked --no-default-groups` into a separate environment:

- installed distributions are exactly the runtime closure;
- `drf_spectacular`, `uritemplate`, `inflection`, `jsonschema`, `yaml`, `pytest`, `pytest_django` and `openapi_spec_validator` are not installed, and no schema or test module is imported after serving requests;
- Django starts with the candidate URL configuration (`aegis_api.urls`, only `getApiMeta`) and `manage.py check` reports no issues;
- `GET /api/v1/meta` is 200 `application/json` with the version-only body and an `X-Request-ID`; `?format=json` is 400 `unknown-parameter`; `/api/v1/session` and `/api/v1/jobs` are 404 problems (not served);
- `THIRD-PARTY-NOTICES.txt` matches the installed licence files.

## Development verification

In the full install: ruff, strict mypy (including `schema_tools`), the behaviour tests (`tests/`) with the runtime settings, and `schema_tests/` with `harness.schema_settings`: generated OpenAPI 3.1 is valid, the served set is exactly `getApiMeta`, the operation equals the contract after resolving references, a drift self-test, and a check that the runtime view module carries no schema declarations. A fresh interpreter started with the runtime settings in the full install does not import `drf_spectacular`, `schema_tools` or `jsonschema`.

## Audit

`pip-audit 2.10.1 --strict --require-hashes` over the hashed exports of the runtime closure, the `schema` group and all groups: no known vulnerabilities (locally on 2026-12-17; CI results in the DEV-022 handoff).

## What the foundation verifies

| Area | Evidence (`backend/api_foundation/`) |
|---|---|
| Problem responses | `tests/test_problems.py`: 401 with challenge, 404 for unknown URLs, 405 with `Allow`, 406, 500 without internals, server-generated unique `X-Request-ID`; every body validates against the contract `Problem` |
| Strict query parsing | `tests/test_query.py`: 20 rejection cases, aggregated value errors, unknown names first, no `?format=`; the listJobs declaration equals the contract |
| Meta | `tests/test_meta.py`: equals the contract example and schema, no installation details, no cookie, no CSRF needed |
| Isolation | `tests/test_isolation.py`: product lock has no DRF, product code imports nothing from the foundation, runtime modules import no schema tooling (AST), runtime settings in a fresh interpreter load no `drf_spectacular`, `schema_tools` or `jsonschema`, no sessions or database |
| Adoption | `tests/test_adoption.py`: tuple, runtime and schema closures from `uv.lock`, notices file current |
| Parity (dev only) | `schema_tests/test_parity.py` with `harness.schema_settings`: generated OpenAPI 3.1 is valid; served set is exactly `getApiMeta`; the operation equals the contract after resolving references; a drift self-test; the runtime view carries no schema declarations |
| Runtime-only start | `harness/runtime_smoke.py` in an environment synced with `--no-default-groups` |

CI for `1e89233` ([run 49958941593](https://github.com/Patgart/AEGIS/actions/runs/49958941593), backend job 153989090143):

- Runtime-only step: 20 `PASS` lines, including "installed distributions are exactly the runtime closure", "drf_spectacular is not installed", `GET /api/v1/meta` 200, and the notices check; "runtime-only smoke check passed".
- Development step: ruff clean, mypy strict clean (27 source files), `tests/` 42 passed, `schema_tests/` 5 passed.
- `pip-audit` over runtime, `schema` and all-group exports: "No known vulnerabilities found" three times.

Typing tools in the foundation's test group: mypy 2.4.1 (not 2.5.0: django-stubs 6.1.3 supports mypy below 2.5; same pin as the backend), django-stubs 6.1.3, djangorestframework-stubs 3.18.2.

## Findings for adoption

- With no authentication class, DRF turns `NotAuthenticated` into 403. The product needs the `AEGIS-Session` authentication class (probe finding) so that 401 carries the challenge.
- DRF's default `URL_FORMAT_OVERRIDE` accepts `?format=`; it must be off for strict queries.
- `instance` and `errors` are reserved attribute names on DRF serializers; the `Problem` schema serializer declares them with a typed override.
- Response headers in the generated schema need `OpenApiParameter(..., response=...)` to match the contract.
- DRF's `rest_framework.compat` imports `yaml`, `uritemplate`, `inflection` and `requests` when they happen to be installed. Only an install without the `schema` and `test` groups keeps them out of the process; the runtime-only smoke check is the evidence for that, not the import test in the development install.
