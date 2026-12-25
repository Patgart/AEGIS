# Installing and upgrading AEGIS

**v0.1 is under development.** There is no supported installation bundle or approved upgrade path. Do not deploy a development build on a production host. This guide describes the workflow under review so operators can plan an evaluation.

The reviewed development build provides a shell and public `/api/v1/meta` only for the application API. Seeing the shell does not establish that enrolment or administrator access is available. Do not configure production identity from the draft setup procedures.

## Proxy integration under review

**Use only an isolated, disposable host.** At `ea29a9aff8ca`, a container joining the edge network during replacement can be stopped and removed even if it belongs to another installation. Do not share the Docker project or attach unrelated containers. See [F-091 and F-094](../../project/AGENT_COORDINATION.md#coord-20261225-po-001--network-transition-review).

Use the matching verified `aegisctl` before registering bundles with external networks. It manages backend, edge and ingress. They survive `docker compose down`. Keep `AEGIS_HOME/state/installation.json` and `state/networks.json` with their original installation. The installer generates `state/compose-networks.yaml`. Do not edit records, copy the installation home to initialise another instance or assume an older installer can safely roll back this change.

**If ownership is uncertain, stop and involve the resource owner.** Do not follow any instruction to delete a foreign or replacement network. Inspect the exact ID, labels, recorded origin and all running and stopped users. A matching name or legacy record alone cannot authorise removal. Prefer a distinct project name for a new installation.

A pre-integration legacy edge can require manual reconciliation before upgrade. Save logs, verify backups and stop the installation with `aegisctl stop --all`. Only an authorised operator who has independently verified exclusive ownership and checked for other users may remove the obsolete network by its full ID. Run `aegisctl start` and verify the installation before retrying. Stopped containers referencing the old network may be recreated. Reserve an unused private subnet (IPv4 default `10.174.91.0/24`) and check for LAN conflicts. Use relay trust ranges only in relay mode. Check `aegisctl proxy-check` on integrated bundles and verify application connectivity separately.

## Prepare a test host

Use a disposable Linux host on amd64 or arm64. Check Docker Engine, Compose v2, BuildKit, Python, OpenSSH and file ownership requirements in the [deployment reference](https://github.com/Patgart/AEGIS/blob/3c9eae8122031ef3c655891e7b49053697d2c0f0cac680d80dde5e2b43ef8e7d/docs/installation/deployment.md). Plan the site name, proxy mode, TLS certificates and access to Docker Hub. Compose pulls official PostgreSQL, Caddy and BusyBox images by pinned digest. These images are separate from the AEGIS bundle.

Match the application image ID and platform to the signed release evidence before installing or upgrading. Rebuilding the same source with the same pins has produced different image IDs. Stop if the SBOM and scan refer to another build.

### Keeping OpenSSL current

AEGIS rates [F-076](../../project/AGENT_COORDINATION.md#coord-20261223-po-005--openssl-severity-and-readiness) Low for CVE-2026-120664. The scanner reported High on the Debian packages. Image approval remains pending. The [latest reviewed deployment evidence](https://github.com/Patgart/AEGIS/blob/3c9eae8122031ef3c655891e7b49053697d2c0f0cac680d80dde5e2b43ef8e7d/docs/architecture/deploy-accounting/dev-093.md) still records failed gates on both platforms. The development image contains both Debian OpenSSL and a separate copy bundled with the Python cryptography wheel. The reviewed scan did not match this CVE to the bundled copy. Treat that gap as unresolved. OS updates alone leave the bundled copy unchanged. Use a verified AEGIS build containing the updated wheel when a fix is required. Check the [component inventory](https://github.com/Patgart/AEGIS/blob/3c9eae8122031ef3c655891e7b49053697d2c0f0cac680d80dde5e2b43ef8e7d/docs/THIRD_PARTY.md) and the image-specific SBOM and scan results before upgrading.

## Fresh installation

1. Obtain the release and verify the signing key fingerprint through an independent trusted channel. Verify the installer before executing it. Stop if the release, trusted key or verification evidence is missing.
2. Configure the installation directory, trusted signers, site and TLS mode with the host-side installer. Protect generated secrets and private keys. Follow the deployment reference for the selected proxy mode.
3. Register the signed bundle with `aegisctl release-add`. Stop on signature, platform or digest errors. Use `aegisctl install` for the verified version.
4. Check `aegisctl status`, service health, the expected site certificate and database migration result. Resolve failures before enabling access.

## Upgrade and recovery

1. Confirm that the release supports your current version and platform. Review migration and downtime requirements. Record the current version and resolve any open update journal before proceeding.
2. Verify an independently restorable backup of the database, configuration, keys and certificates. The installer's pre-update database dump contains sensitive data and does not cover the whole installation. Full backup and fresh-host restore are still under design. AEGIS has selected `age` for backup encryption. The proposed signed bundle would supply a verified host binary. No binary is shipped yet. Installing age separately does not enable recovery. The pre-update dump remains unencrypted.
3. Verify and register the target release. Use `aegisctl update` during the maintenance window. Check the resulting version, journal and service health before reopening access.
4. A failed network preflight before the update journal leaves the previous release serving. A live failure at `finalizing` can interrupt service after database selection. Keep the journal and selected database intact. Correct the reported network issue, then use `aegisctl resolve` as described in the runbook. Verify the journal outcome, selected release, proxy and application health. Automatic rollback does not apply at this point. Expect downtime until the fault is corrected and finalization succeeds. If the retry fails, leave the journal intact. Do not force a release switch or rerun migrations.
5. On failure, preserve the journal, backup and evidence. Follow the [update and recovery runbook](https://github.com/Patgart/AEGIS/blob/3c9eae8122031ef3c655891e7b49053697d2c0f0cac680d80dde5e2b43ef8e7d/docs/administration/updates-and-recovery.md) for the recorded state. An interrupted update may require `resolve`. A restore-required state needs verified recovery. If verification fails, keep writers stopped. Replacing the image alone cannot undo a database migration.

The linked technical references describe the reviewed development revision. No release-specific installation or upgrade has been certified.
