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

## Walk through synthetic reports and analytics

This walkthrough (WP-009-04) runs report intake, the report worker and the analytics view on a separate, disposable loopback stack. It uses only the two approved synthetic fixtures and a synthetic TXT answer, so no real report, mailbox or DNS server is involved. Report intake stays off in production while DR-002 is open. [Reports](../api/REPORTS.md) · [Analytics](../api/ANALYTICS.md)

### Start a disposable stack

Run every command below from the repository root, in the same shell. The project name is newly reserved, so the clean-up at the end can only remove this stack. The stack listens on port 8010 so that it can run next to the core walkthrough.

```bash
source scripts/lib/compose-project.sh
export COMPOSE_PROJECT_NAME="$(reserve_compose_project aegis-reports-walkthrough)"
export COMPOSE_FILE=compose.yaml:deploy/compose.synthetic-reports.yaml
export COMPOSE_PROFILES=reports
export AEGIS_ENVIRONMENT=development AEGIS_REPORT_INTAKE_ENABLED=true
export AEGIS_API_PORT=8010 AEGIS_PUBLIC_ORIGIN=http://127.0.0.1:8010
export AEGIS_SYNTHETIC_DNS_DIR="$(mktemp -d)"
chmod 755 "$AEGIS_SYNTHETIC_DNS_DIR"
echo '{}' > "$AEGIS_SYNTHETIC_DNS_DIR/records.json"
chmod 644 "$AEGIS_SYNTHETIC_DNS_DIR/records.json"
echo "project $COMPOSE_PROJECT_NAME, synthetic DNS folder $AEGIS_SYNTHETIC_DNS_DIR"

scripts/generate-dev-secrets.sh
docker compose build migrate
docker compose up -d --wait
curl -fsS http://127.0.0.1:8010/health/ready
docker compose ps worker
```

Note the printed project name and folder. `up --wait` returns once PostgreSQL, the API and the report worker are healthy. `docker compose ps worker` shows the worker as `healthy`. [`deploy/compose.synthetic-reports.yaml`](../../deploy/compose.synthetic-reports.yaml) points the API's domain verification at the JSON file in the synthetic DNS folder.

### Create the operator and tenant

Enter a synthetic password when prompted and keep it out of transcripts and evidence.

```bash
docker compose run --rm api python -m app.cli bootstrap --login reports-operator
docker compose run --rm api python -m app.cli create-tenant --as reports-operator --name "Synthetic Reports" --admin reports-operator
```

### Sign in at the exact origin

Open exactly `http://127.0.0.1:8010` in Chromium or Firefox. `localhost:8010` is a different origin: sign-in there is refused with **Your session could not authorize this request.** Sign in as `reports-operator` and select **Synthetic Reports** under **Tenant**.

### Verify the synthetic domain

1. Under **Domain name**, enter `example.com` and select **Add domain**.
2. In the `example.com` panel, select **Generate TXT record**. The record name is `_aegis-challenge.example.com`. Copy the **Record value**.
3. Publish the value as the synthetic answer. Put the copied value between the quotes:

   ```bash
   value='paste the record value here'
   printf '{"_aegis-challenge.example.com": ["%s"]}\n' "$value" > "$AEGIS_SYNTHETIC_DNS_DIR/records.json"
   ```

4. Select **Check TXT record**. The panel shows **Domain ownership verified.**
5. Reload the page and select **Synthetic Reports** again. The analytics view reads the list of verified domains when the page loads.

Verify the domain before uploading. A report for a domain that is not verified is kept as **Domain not verified** and never counted.

### Upload the two fixtures

In **DMARC reports**, use **Aggregate report file** and **Upload report** for each of these files. Each upload shows **Report received.**

- `backend/tests/fixtures/reports/rfc9990-example.com.xml`
- `backend/tests/fixtures/reports/rfc7489-example.com.xml`

Select **Refresh status** until both uploads show **Processed**. This usually takes a few seconds. To check deduplication, upload `rfc9990-example.com.xml` again: the page reports that it was already uploaded to this tenant, and no row is added.

### Confirm the expected totals

In **DMARC analytics**, keep `example.com` as the domain, set **From (UTC)** and **To (UTC)** to `2026-12-11`, and select **Show analytics**. Both fixtures cover that UTC day. The totals must match exactly:

| Figure | Expected |
| --- | --- |
| Messages | 172 |
| DMARC pass | 160 |
| DMARC fail | 12 |
| Reports | 2 |
| Disposition: None (delivered), Pass, Quarantine, Reject | 42, 120, 7, 3 |
| Sending sources, by messages | 192.0.2.10: 160 · 2001:db8::25: 7 · 198.51.100.77: 3 · 203.0.113.5: 2 |

Select **Show evidence for 192.0.2.10**. The evidence lists 2 records, one from `receiver.example` (report `synthetic-9990-0001`) and one from `legacy-receiver.example` (report `legacy-7489-0001`). Press Escape to close the evidence. Focus returns to the button. [Expected numbers](../api/WP009_CONSUMER_CONTRACT.md)

### Remove the stack

In the same shell, run:

```bash
docker compose down --volumes
rm -rf "$AEGIS_SYNTHETIC_DNS_DIR"
docker volume ls --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" -q
```

The last command prints nothing once the stack's volumes are gone. Only resources of the reserved project are removed. The `aegis-backend:local` image and the files in `secrets/` are shared with the core walkthrough and stay. If the shell was closed, find the project with `docker compose ls -a --filter name=aegis-reports-walkthrough`. Then run `docker compose -p <project> --profile reports down --volumes` from the repository root and delete the synthetic DNS folder that was printed at the start.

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
npm run test:live -- chromium reports
```

| Criterion | Evidence to collect on the candidate revision |
| --- | --- |
| AC-01 | Compose smoke verifies startup, migration, readiness, database outage and loopback ingress. |
| AC-02 | PostgreSQL integration checks and the live browser suite verify tenant boundaries and workspace isolation. |
| AC-03 | Backend identity checks, immediate sign-in smoke, and Firefox verify session handling and exact-origin denial. |
| AC-04 | Backend checks and the live browser suite verify DNS outcomes using controlled answers. The recovery rehearsal also verifies a domain through the server resolver. |
| AC-05 | Fixture and live Chromium results cover keyboard navigation, viewport and theme behavior, permissions, and late responses. The Firefox run records the browser version, configured and observed origin, endpoint and status. |
| AC-06 manual upload, AC-08 | The reports live suite uploads both fixtures through the browser, waits for the worker and checks the totals above, tenant separation, an unverified domain and viewer access. [WP-009 evidence](../quality/WP009_EVIDENCE.md) |
| AC-09 recovery subset | The Linux rehearsal verifies encrypted backup and isolated restore. Retention and real-data recovery remain separate acceptance work. |
| Proposed AC-10 | Record the reference host and workload separately. Thresholds remain provisional under DR-001. |

Use fresh synthetic accounts for browser evidence. Record only the listed request metadata. [Backend evidence and AC-10 workload](../quality/PHASE1_BACKEND_EVIDENCE.md)
