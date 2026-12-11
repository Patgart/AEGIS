# Phase 1 synthetic preview

The walkthrough uses the Compose core profile on a clean, loopback-only instance. Use synthetic accounts and domains. [Runtime and prerequisites](RUNTIME.md)

## Start the application

From the repository root on Linux, run:

```bash
scripts/generate-dev-secrets.sh
docker compose build migrate
docker compose up -d --wait
curl -fsS http://127.0.0.1:8000/health/ready
```

Open `http://127.0.0.1:8000` in Chromium or Firefox. If the port changes, set `AEGIS_API_PORT` and `AEGIS_PUBLIC_ORIGIN` to match before starting Compose. Keep the same scheme, host and port in the address bar. In particular, `localhost` and `127.0.0.1` are different origins for sign-in.

## Verify tenant access

Provision accounts and tenants from the host. Enter synthetic passwords when prompted and keep them out of terminal transcripts and evidence.

```bash
docker compose run --rm api python -m app.cli bootstrap --login preview-operator
docker compose run --rm api python -m app.cli create-account --as preview-operator --login preview-admin-b
docker compose run --rm api python -m app.cli create-account --as preview-operator --login preview-viewer
docker compose run --rm api python -m app.cli create-tenant --as preview-operator --name "Preview A" --admin preview-operator
docker compose run --rm api python -m app.cli create-tenant --as preview-operator --name "Preview B" --admin preview-admin-b
```

Set `tenant_a` and `tenant_b` to the tenant IDs printed by the two `create-tenant` commands, then run:

```bash
docker compose run --rm api python -m app.cli add-member --as preview-operator --tenant "$tenant_a" --login preview-viewer --role viewer
docker compose run --rm api python -m app.cli add-member --as preview-operator --tenant "$tenant_b" --login preview-operator --role viewer
```

Sign in as `preview-operator`. In Preview A, confirm that you can add a domain and manage member roles. Switch to Preview B and confirm that the previous tenant's rows and editing actions disappear. Sign out and confirm that the tenant workspace closes. [Administration guide](ADMINISTRATION.md)

## Verify a domain and rehearse recovery

Use the controlled resolver in `npm run test:live` for a complete synthetic TXT proof. The command provisions an isolated loopback stack, exercises missing, mismatched and unavailable DNS alongside successful verification, and removes the stack and volume it created. On a regular local deployment with the default resolver, the UI reports DNS unavailable. [Resolver configuration](../api/DOMAINS.md)

Run `scripts/restore-rehearsal.sh` on a Docker-enabled Linux host for the synthetic recovery rehearsal. It creates and removes its own source and restored projects. Use the resulting job summary for backup integrity, restore timing, tenant isolation, and audit evidence. [Recovery runbook](BACKUP_RESTORE.md)

## Acceptance evidence

Run the browser commands from `frontend/` after installing the locked dependencies and Playwright's browser binaries:

```bash
npm ci --ignore-scripts
npm exec -- playwright install --with-deps --only-shell chromium
npm exec -- playwright install --with-deps firefox
npm run check
npm run test:browser
npm run test:live
npm run test:live -- firefox
```

| Criterion | Evidence to collect on the candidate revision |
| --- | --- |
| AC-01 | Compose smoke verifies startup, migration, readiness, database outage and loopback ingress. |
| AC-02 | PostgreSQL integration checks and the live browser suite verify tenant boundaries and workspace isolation. |
| AC-03 | Backend identity checks, immediate sign-in smoke, and Firefox verify session handling and exact-origin denial. |
| AC-04 | Backend checks and the live browser suite verify DNS outcomes using controlled answers. The recovery rehearsal also verifies a domain through the server resolver. |
| AC-05 | Fixture and live Chromium results cover keyboard navigation, viewport and theme behavior, permissions, and late responses. The Firefox run records the browser version, configured and observed origin, endpoint and status. |
| AC-09 recovery subset | The Linux rehearsal verifies encrypted backup and isolated restore. Retention and real-data recovery remain separate acceptance work. |
| Proposed AC-10 | Record the reference host and workload separately. Thresholds remain provisional under DR-001. |

Use fresh synthetic accounts for browser evidence. Record only the listed request metadata. [Backend evidence and AC-10 workload](../quality/PHASE1_BACKEND_EVIDENCE.md)
