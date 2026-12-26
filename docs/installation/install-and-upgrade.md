# Installing and upgrading AEGIS

**v0.1 is under development.** There is no supported installation bundle or approved upgrade path. Do not deploy a development build on a production host. This guide describes the workflow under review so operators can plan an evaluation.

The reviewed development build provides a shell and public `/api/v1/meta` only for the application API. Seeing the shell does not establish that enrolment or administrator access is available. Do not configure production identity from the draft setup procedures. The separate `fidentity` test image is not an upgrade target. Legacy control dumps contain session credentials. The isolated store omits raw session keys, but restoring a database can reactivate old cookies. The development installer invalidates sessions before selecting an identity-bearing restore or completing a store transition. Tests used disposable fixtures only. A missing invalidation command stops recovery. Keep the installation stopped and follow the [recovery runbook](https://github.com/Patgart/AEGIS/blob/fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27/docs/administration/updates-and-recovery.md). Never bypass the refusal by starting an older image. Keep test state private, never upload raw dumps or observations, and discard disposable environments after testing. No supported rollback from that fixture exists.

## Proxy integration under review

**Use only an isolated, disposable host.** At `4fcea0d4394b`, the installer checks a fixed set of verified containers before edge replacement. Keep other workloads off these networks. Do not attach containers during a transition. See the [review and limits](../../project/AGENT_COORDINATION.md#coord-20261225-po-003--edge-replacement-acceptance).

Use the matching verified `aegisctl` before registering bundles with external networks. It manages backend, edge and ingress. They survive `docker compose down`. Keep `AEGIS_HOME/state/installation.json` and `state/networks.json` with their original installation. The installer generates `state/compose-networks.yaml`. Do not edit records, copy the installation home to initialise another instance or assume an older installer can safely roll back this change.

**If ownership is uncertain, stop and involve the resource owner.** Never stop, disconnect or remove a foreign container or delete an unknown or replacement network. Inspect the exact ID, labels, recorded origin and all running and stopped users. A matching name or legacy record alone cannot authorise removal. Prefer a distinct project name for a new installation.

A refusal can leave this installation's own containers stopped or removed. Read the reported stage and keep the network records. If another container joined after the final check, a stopped container may still reference a removed network. Involve its owner before retrying. Once the conflict is resolved, use `aegisctl start` for normal startup or `aegisctl resolve` for an update at `finalizing`. Verify connectivity and health before restoring access.

A pre-integration legacy edge can require manual reconciliation before upgrade. Save logs, verify backups and stop the installation with `aegisctl stop --all`. Only the authorised owner may remove an obsolete legacy network by full ID. Confirm its exact `legacy-attributed` record, project and role labels, and installation ownership of every running and stopped user. Stop on any uncertainty. Run `aegisctl start` and verify the installation before retrying. Stopped containers referencing the old network may be recreated. Reserve an unused private subnet (IPv4 default `10.174.91.0/24`) and check for LAN conflicts. Use relay trust ranges only in relay mode. Check `aegisctl proxy-check` on integrated bundles and verify application connectivity separately.

### Relay origin

Keep the browser's external HTTPS host and port consistent with the Host received by the application. Do not rewrite the browser Origin or weaken CSRF checks. Identity testing used a default-port origin at the relay. Non-default relay ports have not been verified for sign-in.

## Prepare a test host

Use a disposable Linux host on amd64 or arm64. Check Docker Engine, Compose v2, BuildKit, Python, OpenSSH and file ownership requirements in the [deployment reference](https://github.com/Patgart/AEGIS/blob/fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27/docs/installation/deployment.md). Plan the site name, proxy mode, TLS certificates and access to Docker Hub. Compose pulls official PostgreSQL, Caddy and BusyBox images by pinned digest. These images are separate from the AEGIS bundle.

Match the application image ID and platform to the signed release evidence before installing or upgrading. Rebuilding the same source with the same pins has produced different image IDs. Stop if the SBOM and scan refer to another build.

### Keeping OpenSSL current

AEGIS rates [F-076](../../project/AGENT_COORDINATION.md#coord-20261223-po-005--openssl-severity-and-readiness) Low for CVE-2026-120664. The scanner reported High on the Debian packages. Image approval remains pending. The 25 December scan also reports new curl matches in the separately pulled Caddy image and SQLite matches in the application. Applicability remains under review. The [latest reviewed deployment evidence](https://github.com/Patgart/AEGIS/blob/fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27/docs/architecture/deploy-accounting/dev-098.md) still records failed gates on both platforms. The development image contains both Debian OpenSSL and a separate copy bundled with the Python cryptography wheel. The reviewed scan did not match this CVE to the bundled copy. Treat that gap as unresolved. OS updates alone leave the bundled copy unchanged. Use a verified AEGIS build containing the updated wheel when a fix is required. Check the [component inventory](https://github.com/Patgart/AEGIS/blob/fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27/docs/THIRD_PARTY.md) and the image-specific SBOM and scan results before upgrading.

## Fresh installation

1. Obtain the release and verify the signing key fingerprint through an independent trusted channel. Verify the installer before executing it. Stop if the release, trusted key or verification evidence is missing.
2. Configure the installation directory, trusted signers, site and TLS mode with the host-side installer. Protect generated secrets and private keys. Follow the deployment reference for the selected proxy mode.
3. Register the signed bundle with `aegisctl release-add`. Stop on signature, platform or digest errors. Use `aegisctl install` for the verified version.
4. Check `aegisctl status`, service health, the expected site certificate and database migration result. Resolve failures before enabling access.

## Upgrade and recovery

The [development installer refusal tests](https://github.com/Patgart/AEGIS/blob/4c5dd054659b1c806966749e3002d2dcdeea3c280dd773504f27ee0093f0fa97/docs/administration/updates-and-recovery.md) cover contradictory session rows, missing required tables and incorrect database binding. On exit 4 with STOP_UNVERIFIED, keep writers stopped and preserve the journal, database and evidence. Investigate the mismatch before retrying the recorded operation under §4a of that runbook. Do not remove rows or fabricate tables to force selection. The [key custody workflow under test](https://github.com/Patgart/AEGIS/blob/f7cc9d54df1e08ed7be782ef956b0af780547114d0f82ef8fc6f52690058b316/docs/administration/updates-and-recovery.md) is restricted to disposable fixtures. Do not use init to replace missing keys. Keep services stopped and preserve the original installation, paired evidence and maintenance record if the ring or its parent directories are missing or inconsistent. Reset and restore are still under review.

1. Confirm that the release supports your current version and platform. Review migration and downtime requirements. Record the current version and resolve any open update journal before proceeding.
2. Verify an independently restorable backup of the database, configuration, keys and certificates. The installer's pre-update database dump contains sensitive data and does not cover the whole installation. Full backup and fresh-host restore are still under design. AEGIS has selected `age` for backup encryption. The proposed signed bundle would supply a verified host binary. No binary is shipped yet. Installing age separately does not enable recovery. The pre-update dump remains unencrypted.
3. Verify and register the target release. Use `aegisctl update` during the maintenance window. Check the resulting version, journal and service health before reopening access.
4. A failed network preflight before the update journal leaves the previous release serving. A live failure at `finalizing` can interrupt service after database selection. Keep the journal and selected database intact. Correct the reported network issue, then use `aegisctl resolve` as described in the runbook. Verify the journal outcome, selected release, proxy and application health. Automatic rollback does not apply at this point. Expect downtime until the fault is corrected and finalization succeeds. If the retry fails, leave the journal intact. Do not force a release switch or rerun migrations.
5. On failure, preserve the journal, backup and evidence. Follow the [update and recovery runbook](https://github.com/Patgart/AEGIS/blob/fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27/docs/administration/updates-and-recovery.md) for the recorded state. An interrupted update may require `resolve`. A restore-required state needs verified recovery. If verification fails, keep writers stopped. Replacing the image alone cannot undo a database migration.

The linked technical references describe the reviewed development revision. No release-specific installation or upgrade has been certified.
