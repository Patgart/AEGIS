# AEGIS frontend

WP-002 provides the local application shell and frontend checks for AEGIS-TEST-001 and AEGIS-DOC-001 under ADR-0001. The workspace uses React, TypeScript, Vite, and native HTML/CSS controls. The shell provides a skip link, semantic landmarks, and a persisted System, Light or Dark preference. WP-005 adds the tenant administration screens.

## Run and verify

Use the Node version in `.node-version` and the npm version in `package.json`. From this directory, run:

```sh
npm ci --ignore-scripts
npm run check
npm exec -- playwright install --only-shell chromium
npm run test:browser
```

`check` runs lint, transport tests, type checking and the production build. Playwright serves that build on `127.0.0.1:4173`. On a Linux runner that lacks browser libraries, add `--with-deps` to the Playwright install command. For interactive local development, use `npm run dev`.

## Integration handoff

Developer 1 can call the commands above from `frontend/` in the shared CI workflow. Serve the contents of `frontend/dist/` at the origin root, with the backend handling `/api/v1/` separately. Preserve the fingerprinted files in `dist/assets/`. The frontend runtime contains compiled static files and needs no Node process. For an inventory, use `npm ls --all` and `npm sbom --sbom-format cyclonedx`. Capture the SBOM and applicable notices with the image review before redistribution.

The transport uses versioned, same-origin paths, same-origin cookies, and rejects redirects. Authenticated mutations send the in-memory session CSRF token. Screens can pass an `AbortSignal` and must validate the response with an endpoint decoder. HTTP failures return a status and a structured error code when available. Rate limits can include a retry delay. The synthetic examples in `tests/fixtures/` exercise the transport and do not define a server endpoint or enter the static build. Only the theme preference is persisted by the shell.

WP-005 consumes Developer 1’s reviewed OpenAPI and fixtures for session, membership and domain workflows. The browser checks exercise capability denial, the CSRF contract, and state clearing after tenant changes or sign-out. The administration screens use session, membership and domain operations on the same origin. The browser test suite uses the shared synthetic fixtures. For integrated AC-05, run `npm run test:live` after installing Chromium. It needs a Docker engine with Compose, builds the checked-out API and UI, provisions a fresh loopback stack with PostgreSQL and the development-only DNS fixture, and removes its stack afterward. For WP-009 (manual upload and analytics, AC-06/AC-08), `npm run test:live -- chromium reports` runs the same kind of stack with synthetic report intake and the report worker, and uploads the approved fixtures ([evidence](../docs/quality/WP009_EVIDENCE.md)). [Operator instructions](../docs/operations/ADMINISTRATION.md)
