# Installing and upgrading AEGIS

**v0.1 is under development.** There is no supported installation bundle or approved upgrade path. Do not deploy a development build on a production host. This guide describes the workflow under review so operators can plan an evaluation.

The reviewed development build provides a shell and public `/api/v1/meta` only for the application API. Seeing the shell does not establish that enrolment or administrator access is available. Do not configure production identity from the draft setup procedures.

## Proxy integration under review

**Do not run the proposed installer on a shared host.** At `8b3555acf3b5`, the installer can select an unrelated Docker network named `<project>_edge` for removal. Use only a disposable, isolated host with no other installations or resources. See [F-091 and F-092](../../project/AGENT_COORDINATION.md#coord-20261224-po-008--edge-and-job-review).

The proposed first upgrade recreates the edge network and stopped application and proxy containers. Automatic rollback across this boundary recreates them again. Save logs externally first. Reserve an unused private subnet (IPv4 default `10.174.91.0/24`) and check for LAN conflicts beyond the host routing table. Use relay trust ranges only in relay mode. On an integrated test bundle, `aegisctl proxy-check` compares the plan with the network and proxy. Verify application connectivity separately. Older bundles lack this check. Transition evidence covers Compose v2.38.2 and v5.7.1 only.

## Prepare a test host

Use a disposable Linux host on amd64 or arm64. Check Docker Engine, Compose v2, BuildKit, Python, OpenSSH and file ownership requirements in the [deployment reference](https://github.com/Patgart/AEGIS/blob/b56cc5ffc6454e556651b6d9662598378bdb254f51852acd11e897a5a8be769e/docs/installation/deployment.md). Plan the site name, proxy mode, TLS certificates and access to Docker Hub. Compose pulls official PostgreSQL, Caddy and BusyBox images by pinned digest. These images are separate from the AEGIS bundle.

Match the application image ID and platform to the signed release evidence before installing or upgrading. Rebuilding the same source with the same pins has produced different image IDs. Stop if the SBOM and scan refer to another build.

### Keeping OpenSSL current

AEGIS rates [F-076](../../project/AGENT_COORDINATION.md#coord-20261223-po-005--openssl-severity-and-readiness) Low for CVE-2026-120664. The scanner reported High on the Debian packages. Image approval remains pending. The [latest reviewed deployment evidence](https://github.com/Patgart/AEGIS/blob/b56cc5ffc6454e556651b6d9662598378bdb254f51852acd11e897a5a8be769e/docs/architecture/deploy-accounting/dev-089.md) still records failed gates on both platforms. The development image contains both Debian OpenSSL and a separate copy bundled with the Python cryptography wheel. The reviewed scan did not match this CVE to the bundled copy. Treat that gap as unresolved. OS updates alone leave the bundled copy unchanged. Use a verified AEGIS build containing the updated wheel when a fix is required. Check the [component inventory](https://github.com/Patgart/AEGIS/blob/b56cc5ffc6454e556651b6d9662598378bdb254f51852acd11e897a5a8be769e/docs/THIRD_PARTY.md) and the image-specific SBOM and scan results before upgrading.

## Fresh installation

1. Obtain the release and verify the signing key fingerprint through an independent trusted channel. Verify the installer before executing it. Stop if the release, trusted key or verification evidence is missing.
2. Configure the installation directory, trusted signers, site and TLS mode with the host-side installer. Protect generated secrets and private keys. Follow the deployment reference for the selected proxy mode.
3. Register the signed bundle with `aegisctl release-add`. Stop on signature, platform or digest errors. Use `aegisctl install` for the verified version.
4. Check `aegisctl status`, service health, the expected site certificate and database migration result. Resolve failures before enabling access.

## Upgrade and recovery

1. Confirm that the release supports your current version and platform. Review migration and downtime requirements. Record the current version and resolve any open update journal before proceeding.
2. Verify an independently restorable backup of the database, configuration, keys and certificates. The installer's pre-update database dump contains sensitive data and does not cover the whole installation. Full backup and fresh-host restore are still under design. AEGIS has selected `age` for backup encryption. The proposed signed bundle would supply a verified host binary. No binary is shipped yet. Installing age separately does not enable recovery. The pre-update dump remains unencrypted.
3. Verify and register the target release. Use `aegisctl update` during the maintenance window. Check the resulting version, journal and service health before reopening access.
4. On failure, preserve the journal, backup and evidence. Follow the [update and recovery runbook](https://github.com/Patgart/AEGIS/blob/b56cc5ffc6454e556651b6d9662598378bdb254f51852acd11e897a5a8be769e/docs/administration/updates-and-recovery.md) for the recorded state. An interrupted update may require `resolve`. A restore-required state needs verified recovery. If verification fails, keep writers stopped. Replacing the image alone cannot undo a database migration.

The linked technical references describe the reviewed development revision. No release-specific installation or upgrade has been certified.
