<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-010 foundation evidence index (offline)

| Field | Value |
|---|---|
| Assignment | [COORD-20261222-PO-023](../../project/AGENT_COORDINATION.md#coord-20261222-po-023--wp-010-foundation-evidence-index) (DEV-070): offline documentation only; refreshed for [COORD-20261222-PO-025](../../project/AGENT_COORDINATION.md#coord-20261222-po-025--foundation-corrections) F-074 (DEV-074); refreshed for [COORD-20261223-PO-010](../../project/AGENT_COORDINATION.md#coord-20261223-po-010--application-image-follow-up) (DEV-083): DEC-063 outcomes, deploy run 51328051146, gap G-7 |
| Anchors | WP-010 acceptance criteria ([BACKLOG](../../project/BACKLOG.md#wp-010--foundation-release-gate)), NFR-001, NFR-005, SEC-009, TGT-001, TGT-006, SC-01/02/16/18/19/22 (core only), DEC-050, [DEFINITION_OF_DONE](../../project/DEFINITION_OF_DONE.md) section 6 REL-001 to REL-008 |
| Status | DEV index for PO review. **No release, readiness or acceptance claim.** No build, signing, integration or publication was performed for this index. Gate decisions, owners of governance gaps and acceptance are the PO's. |
| Evidence base | Repository at the DEV-070 submission (PR #3, branch `claude/project-thread-phgq1p`). Deployment evidence of the last fully accounted revision `c636a21ee58a905b5b4121d0038b5d1d10548efb3007de78eab339715298ef39` (deploy runs 51121024928, 51121041868, 51121041709: 851 ok and the 2 F-018 gates per platform), plus the runs named per row. Latest accounted deploy run: [51328051146](https://github.com/Patgart/AEGIS/actions/runs/51328051146) at `bcf365bfb0de7364ff58e43dee3d6f278809592dab3980c09c56dedee05cd6f5` (870 ok, 4 mismatches, 10 info per platform, [dev-083.md](deploy-accounting/dev-083.md)) |
| Coverage check | [wp-010-evidence/check_index.py](wp-010-evidence/check_index.py): every v0.1 acceptance criterion, all six v0.1 gate scenarios derived from the gate row (SC-01, 02, 16, 18, 19 with its qualifier "core only", 22), the anchors and REL-001 to REL-008 have a substantive row here (a table row led by the identifier with no empty cell, not an incidental mention), and every relative link resolves ([log](wp-010-evidence/logs/check-index.txt)). `--self-test` shows that deleting only the SC-22 row, dropping the SC-19 qualifier or emptying a cell fails; the DEV-070 checker missed SC-22 entirely ([F-074 log](wp-010-evidence/logs/f074-legacy-764854d.txt)). Parser limits are listed in the script's docstring |

State legend: **E** evidence exists for the stated scope at the stated revision; **P** partial
(design, isolated or development evidence only, or a scope gap named); **N** no evidence yet.
"Owner" is the role that must act next on the gap (PO for decisions and acceptance, DEV for
implementation and evidence, human owner where AGENTS.md section 6 reserves the decision).

## 1. Accepted and submitted revisions (reference)

| Item | Revision | Record |
|---|---|---|
| WP-001 accepted | `75b44e1dd4909383e632628015a6671b434c363b124d6e1e48bd24ba56675f04` | [PO status](../../project/status/PRODUCT_OWNER.md); main integration pending |
| WP-004 I1 accepted | `c2ea8625300d…` | [ADR-034](../adr/ADR-034-local-identity-enrolment-and-sessions.md) status |
| WP-004 I2 accepted in isolation | `392da3b207f7…` | same |
| WP-004 I3a accepted in isolation | `9e2abc18e0e7…` | same |
| WP-004 I3b accepted in isolation | `4150fff9a53b…` | same |
| WP-004 I3c, F-064, F-065 accepted (isolated) | `17a2af3fb3ea…` (F-064), `d4d3d4b4af56…` (F-065) | [DECISION_LOG](../../project/DECISION_LOG.md) "DEC-029/033 — Isolated recovery and logging corrections" |
| F-066–F-068 design evidence accepted | `8ae817b9dc36…` | DECISION_LOG "DEC-030/032 — Design evidence corrections" |
| F-069 K1 correction accepted (development images) | `a495f40a14dfc320d4b196248d747593d450247ed48a7d0be68f398c20591fdb` | DECISION_LOG "DEC-029/056/060 — K1 runtime and assignment gate"; [k1-runtime evidence](wp-004-evidence/k1-runtime/README.md) |
| Third-party inventory baseline accepted | `269e227dd2e7…` (baseline `a495f40`) | [THIRD_PARTY.md](../THIRD_PARTY.md) |
| WP-009 F-070 closed in discovery | `3aa33a76e161…` | [WP-009 discovery](WP-009-backup-discovery.md) |
| WP-002, WP-003 | Ready for Review (formal reviews outstanding) | [BACKLOG](../../project/BACKLOG.md) execution queue |
| G-3 accepted for the two locked development wheels (DEC-056) | `764854d5ca39…` | DECISION_LOG "DEC-056 — Development inventory G-3"; section 4.5 |
| Reviewed in PO-024 | DEV-068 Changes Requested (F-073); DEV-069 F-071 closed, F-072 open; DEV-070 F-074; contention test F-075 | [PO-024](../../project/AGENT_COORDINATION.md#coord-20261222-po-024--proxy-backup-and-evidence-review) |
| Reviewed in PO-001 (2026-12-23) | DEV-071 F-073 accepted in isolation (`c88e3b9…`, fixture `3641d1f…`); DEV-072 F-075 accepted (`e8832e8…`); DEV-073 F-072 closed in the model (`65915e0…`); DEV-074 F-074 accepted (`57320fa…`); DEV-075 WP-011 reviewed, W-1 to W-9 in DEC-061 | [PO-001](../../project/AGENT_COORDINATION.md#coord-20261223-po-001--corrections-and-asset-discovery) |
| Reviewed in PO-007 (DEC-063) | DEV-076 F-076 evidence reviewed, Changes Requested stays (F-076 Low, both app-image gates fail, R5 declined); DEV-077 F-077 and DEV-078 F-078 closed for the models; DEV-079 age delivery H chosen for design; DEV-080 WP-012 Changes Requested (F-079, F-080) | [PO-007](../../project/AGENT_COORDINATION.md#coord-20261223-po-007--evidence-and-import-review), DECISION_LOG DEC-063 |
| Reviewed in PO-011 (DEC-064) | DEV-081 and DEV-082 Changes Requested (F-082 to F-085); DEV-083 accepted for the reconciliation; F-081 raised for the WP-004 throttle probe | [PO-011](../../project/AGENT_COORDINATION.md#coord-20261223-po-011--import-replay-and-image-review), DECISION_LOG DEC-064 |
| Reviewed in PO-001 (DEC-065, 2026-12-24) | DEV-084 accepted (probe correction only), F-081 closed; DEV-085 F-082 to F-085 closed in the models, interpretations A-4a, A-4b, C3a, C2a and A-6a confirmed, X-1 and A-7b decided; DEV-086 WP-014 Changes Requested (F-086, F-087, F-088), directions D-1 to D-11 | [PO-001](../../project/AGENT_COORDINATION.md), DECISION_LOG DEC-065, DEC-066 |
| Submitted, awaiting review (DEC-065 order) | DEV-087 PO-002 WP-014 corrections and WP-013 A-7b ([decision proposal revision 2](WP-014-policy-and-scope-design.md), [deploy reconciliation](deploy-accounting/dev-087.md)); DEV-088 PO-003 WP-015 durable job discovery ([decision proposal](WP-015-durable-jobs-design.md), [offline matrix](wp-015-evidence/README.md)) | [AGENT_COORDINATION](../../project/AGENT_COORDINATION.md) DEV entries |

## 2. WP-010 gate criteria

| Gate item | State | Evidence (revision, command, result) | Gap | Owner |
|---|---|---|---|---|
| WP-010 AC 1: PO reviews every v0.1 requirement and cross-cutting control; fresh-instance recovery; core-only SC-19 with independent lab mail and DNS | N | Section 3 maps each v0.1 criterion; fresh-instance recovery (section 4.1) and SC-19 (section 4.2) have no executed evidence | Formal reviews of WP-002/003; WP-004 O1, WP-005 to WP-009 implementation; SC-19 lab | PO (reviews), DEV (implementation, lab) |
| WP-010 AC 2: DEC-050 signing trust; signed candidates with SBOM and verification; per-platform binding of the merged SBOM to the signed distributed image | P | Release bundle signing and verification exist for development candidates (section 4.3); per-platform SBOM bound to the tested image ID (section 4.4) | DEC-050 open; no signed release candidate; binding to a **signed distributed** digest not done | PO and human owner (DEC-050), DEV (candidate pipeline) |
| WP-010 AC 3: security, regression, documentation and operational checks pass, linked to the tested revision | P | CI and deploy suite per revision (section 5); deploy fails only on F-018 official-image gates | F-018 (WP-075/v1.0 scope by PO decision); no release candidate revision | PO |
| NFR-001 documented Compose deployment, no default password, secure bootstrap | P | `c636a21`: deploy suite `20-install`, `35-containers-and-network`, `95-clean-host-official-images` ok on amd64 and arm64 ([accounting](deploy-accounting/dev-066.md) for `a495f40`; c636a21 runs in the DEV-068 handoff); [deployment.md](../installation/deployment.md) | Enrolment is internal only (WP-004 O1 not wired); PO install guide covers development candidates only | DEV (O1), PO (guide) |
| NFR-005 / SC-19 (core only) core outage does not interrupt mail or DNS | N | Design only: the Compose bundle contains no SMTP, DNS resolver or authoritative DNS service ([compose.yaml](../../deploy/bundle/compose.yaml)); AGENTS.md section 7 | Lab outage simulation with independent mail and DNS services not built | DEV (lab fixture), PO (acceptance) |
| SEC-009 pins, scans, SBOM, signed public artifacts, verification before update | P | Hash-locked Python (`backend/uv.lock`), npm lock, digest-pinned images; Syft/Grype per platform in suite section `90-sbom-and-scan`; signed release verification in `15-release-verification` (untrusted key, edited manifest, altered image/bundle, wrong namespace refused); `release-add` verifies staged copies (F-016) | Public artifacts not signed (DEC-050); 2 official images fail the gate (F-018); the app image fails its scan gate on CVE-2026-120664: **scanner rating High** (Grype 0.122.1, database 2026-12-23T06:20:21Z, Debian OpenSSL 3.5.10), **project rating Low** (DEC-062, F-076 open); bundled OpenSSL 4.1.1 affected but unmatched (known scanner miss, recorded per DEC-063); evidence and options in [F-076](wp-002-evidence/f076/README.md); reconciled unchanged at `bcf365b` with no section 7 trigger fired (DEV-083, [section 8.1](wp-002-evidence/f076/README.md#81-follow-up-reassessment-at-bcf365b-dev-083-coord-20261223-po-010)); DEC-063: R5 declined, R4 deferred, R1/R2 then R3 when published, no pin changed. F-105 (DEC-084, DEV-102): five new app rows (CVE-2026-159452 SQLite FTS5, CVE-2026-144715 Kerberos KDB, not fixed in trixie) proposed not applicable with runtime probes in sections 38, 88 and 90 and a separate scan of the exact section 88 candidate image: [scan review](wp-004-evidence/po003/scan-review.md) | PO/human (DEC-050, F-076 decision), DEV (WP-075, F-076 evidence) |
| TGT-001 fresh install under 10 minutes | P | Indicative only: suite step timestamps at `c636a21` give about 108–110 s from first to last step of `95-clean-host-official-images` (clean host, bootstrap, release-add, image pulls, install, start) on both CI platforms | Not a timed operator installation following the guide; CI host, not a reference host | DEV (timed run), PO (method) |
| TGT-006 no unresolved release-blocking findings | P | DEC-060 after the latest review: 0 applicable Critical, 0 High (PO record, PO-005); the scanner's High for CVE-2026-120664 stays visible in the failing app-image gate and is counted as Low under DEC-062 | F-076 Low (scan gate fails; DEC-063 keeps both gates and declines R5); F-077 and F-078 closed for the models (DEC-063); F-079 and F-080 Medium (WP-012 design, DEV-081 submitted); F-018 scoped to WP-075/v1.0 | PO |
| SC-01 secure deployment (clean stack, concurrent enrolment, restart) | P | Suite `20`, `35` (no public database or broker port, hardening), `25` (restart and upgrade keep configuration); enrolment race in I1 tests and probe | Enrolment through the product route (O1) | DEV, PO |
| SC-02 access isolation (groups, scoped analyst, auditor, token revocation) | N | WP-005 design only | Implementation and negative matrix | DEV |
| SC-16 backup and restore (encrypted full backup, clean instance) | N | WP-009 discovery and manifest rules (section 4.1) | Backup, encryption (age selected by the human owner, not installed; delivery method and reader policy for PO decision, WP-009 section 4.4.1), fresh restore, timing | DEV, PO |
| SC-18 restricted network (no egress, local DNS fixtures) | P | No-egress checks in suite `35`/`85`; WP-007 fixtures N-1..N-10 | Product restricted-network run with local DNS fixtures | DEV |
| SC-22 secrets and audit (fake secrets absent, rotation, audit records) | P | gitleaks in CI; F-064 log allowlist and negative canaries; identity security events; key ring reset (I3c) | Shared audit service, exports, diagnostics (WP-006/008) | DEV |
| DEC-050 signing trust | N | Development signer flow exists (allowed signers file, `ssh-keygen -Y verify` namespace) | Decision pending; production signer, key custody, rotation and revocation undefined | PO, human owner |

## 3. v0.1 acceptance criteria

| Criterion | WP (state) | Evidence | Gap | Owner |
|---|---|---|---|---|
| AC-ADM-001 secure first-start enrolment | WP-004 (In Progress) | I1 accepted at `c2ea8625300d…`: [i1 evidence](wp-004-evidence/i1/README.md), enrolment race probe and tests Isolated integration over HTTPS on the packaged stack (test-only release `fidentity`, suite section 88) submitted in DEV-095 for PO review: [po004](wp-004-evidence/po004/README.md). Isolated setup and sign-in interface against the revision 6 draft, not routed (DEV-099, PO-013 item 4): [isolated-ui](wp-004-evidence/po013/isolated-ui.md). Real-browser setup, errors and accessibility through the non-shipped harness against `fidentity` (section 88 U, DEV-100, DEC-082 item 4): [ui-harness](wp-004-evidence/po001/ui-harness.md), [accounting](deploy-accounting/dev-100.md). DEC-083 isolated full-build candidate (DEV-101): host setup token on a terminal, routed `/setup` and `/sign-in` in a real browser, clean install, setup race, interruption and recovery limits on the candidate (section 88 I, R, U): [candidate](wp-004-evidence/po002/candidate.md), [accounting](deploy-accounting/dev-101.md). F-106 fresh installations without a prior product install (DEV-102, section 88 F and G: custody bootstrap, interrupted init and install, setup race, browser enrolment): [fresh-install](wp-004-evidence/po003/fresh-install.md), [accounting](deploy-accounting/dev-102.md). In the standard product build (DEC-085, DEV-103): upgrade from the pre-integration product and fresh installation of the product release (section 88 I, R, U, F, G): [dec085](wp-004-evidence/dec085/README.md), [accounting](deploy-accounting/dev-103.md). | PO review of product parity, revision 6 lock and activation (DEC-079/085); public activation not done | DEV, PO (O1 decision) |
| AC-ADM-002 local accounts, TOTP, sessions, emergency administrator | WP-004 | I2 `392da3b207f7…`, I3a `9e2abc18e0e7…`, I3c (accepted in isolation); [i2](wp-004-evidence/i2/README.md), [i3a](wp-004-evidence/i3a/README.md), [i3c](wp-004-evidence/i3c/README.md) Isolated integration over HTTPS on the packaged stack (test-only release `fidentity`, suite section 88) submitted in DEV-095 for PO review: [po004](wp-004-evidence/po004/README.md). F-099 refusals of the installer session step on real PostgreSQL (section 88 Y, DEV-099): [local log](wp-004-evidence/po013/logs/local-section88-Y.log), [accounting](deploy-accounting/dev-099.md). Browser sign-in, TOTP recovery with re-enrolment and revocation (section 88 U) and installer key ring custody, reset and terminal-only recover (section 88 Z), DEV-100: [ui-harness](wp-004-evidence/po001/ui-harness.md), [custody](wp-004-evidence/po001/custody.md). F-103 custody parents and maintenance binding, F-104 affirmative first use (section 88 Z8/Z9), MFA, recovery and revocation on the DEC-083 candidate (DEV-101): [custody](wp-004-evidence/po001/custody.md), [candidate](wp-004-evidence/po002/candidate.md). Accounts, passwords, TOTP, sessions, revocation and the emergency administrator in the standard product build (DEC-085, DEV-103): [dec085](wp-004-evidence/dec085/README.md). | PO review of product parity, revision 6 lock and activation (DEC-079/085); public activation not done | DEV, PO |
| AC-ADM-004 RBAC and domain-group scope | WP-005 (Ready, design only) | [WP-005 design](WP-005-permission-design.md) | No implementation; negative permission matrix not executed | DEV after design approval |
| AC-ADM-005 service accounts and token revocation | WP-005 | Design only (same) | As above | DEV |
| AC-ADM-008 full, database, configuration backup; encrypted; fresh-installation restore | WP-009 (Changes Requested, discovery) | [WP-009 discovery](WP-009-backup-discovery.md), [manifest rules and E1 evidence](wp-009-evidence/README.md) with D12 custody and decryption quarantine modelled (F-072, DEV-073); in-installation recovery `cmd_recover` in suite sections `55`, `65`, `66` | No backup command, encryption (D3: age selected, delivery H host binary chosen for design in DEC-063, not installed) or fresh-installation restore; F-077 bounded counts modelled (DEV-077) | DEV after design approval (PO) |
| AC-ADM-012 host-side update, controlled migrations, recovery, no Docker socket | WP-002 (Ready for Review) | Suite sections `25-upgrade` to `69-resolve-preflight`, `35` (no socket, hardening) at `c636a21` | Formal WP-002 review | PO |
| AC-ADM-013 health, liveness/readiness, worker/job status, storage metrics | WP-008 (Proposed) | `livez`/`readyz` (suite `37`, `38`); [WP-008 inventory](WP-008-operational-health-inventory.md) | Worker/job status, integration health, storage metrics | DEV |
| AC-ADM-014 sanitised diagnostics, Prometheus metrics | WP-008 | F-064 structured logs with allowlist accepted at `17a2af3fb3ea…` | Diagnostic bundle and metrics not implemented | DEV |
| AC-ADM-015 proxy, DNS resolvers, trusted CA | WP-007 (Proposed) | [WP-007 outbound inventory](WP-007-outbound-inventory.md), verified CA fixtures accepted at `8ae817b9dc36…` | Product implementation | DEV |
| AC-ADM-016 integrated or existing proxy, custom certificates, optional ACME | WP-002 | Suite `70-relay-mode`, `75-internal-ca`, `80-acme-local-ca`, `85-ipv6` at `c636a21` | Formal review; public ACME policy gated | PO |
| AC-ADM-018 i18n, appearance, navigation | WP-003 (Ready for Review) | [WP-003 design](WP-003-shell-and-api-design.md); frontend tests in CI; suite `38-packaged-preview` | Formal review | PO |
| AC-ADM-019 audit events | WP-006 (Proposed) | [WP-006 inventory](WP-006-audit-inventory.md), [controls proposal](WP-006-audit-controls-proposal.md); identity security events (I2–I3) | Shared audit service | DEV |
| AC-ADM-020 source-IP restriction and login rate limit | WP-004 | I3b accepted at `4150fff9a53b…` ([i3b](wp-004-evidence/i3b/README.md)); D7 peer verification submitted in DEV-068, Changes Requested (F-073), corrected in DEV-071: one validated edge allocation, private ranges, unambiguous header guard ([proxy-peer](wp-004-evidence/proxy-peer/README.md)) Isolated integration over HTTPS on the packaged stack (test-only release `fidentity`, suite section 88) submitted in DEV-095 for PO review: [po004](wp-004-evidence/po004/README.md). Source denial shown in the browser (section 88 U, DEV-100): [ui-harness](wp-004-evidence/po001/ui-harness.md). Installer-validated source policy (`aegisctl identity source-policy`, same rule as the app) denying and admitting over IPv4 and IPv6, throttling with Retry-After in the browser, relay and integrated modes on the DEC-083 candidate (DEV-101): [candidate](wp-004-evidence/po002/candidate.md). Source policy, relay and integrated modes and throttling in the standard product build with the bundle's own wiring (DEC-085, DEV-103): [dec085](wp-004-evidence/dec085/README.md). | PO review of product parity, revision 6 lock and activation (DEC-079/085); public activation not done | DEV, PO |
| AC-ADM-021 encrypted integration credentials, protected report data, key recovery | WP-006 | K1 sealing in identity (I2), key ring reset (I3c); [K1 runtime](wp-004-evidence/k1-runtime/README.md); key custody and host wrapper proposal (DEV-099): [key-custody-proposal](wp-004-evidence/po013/key-custody-proposal.md), decided by DEC-082 and implemented in the installer for test releases (DEV-100): [custody](wp-004-evidence/po001/custody.md) | Integration credential store; key recovery in backups (WP-009) | DEV |
| AC-ADM-022 outbound allowlists, restricted network | WP-007 | DEC-032 policy and N-1..N-10 fixtures (WP-007 inventory); no-egress checks in suite `35` and `85` (`route-check.py`) | Product destination validation | DEV |
| AC-CORE-012 versioned REST API, pagination, errors, jobs | WP-003 | Contract revision 5 checks in CI (`backend checks`), [WP-003 design](WP-003-shell-and-api-design.md); suite `37-api-preview`. Revision 6 staged from the reviewed draft with served-operation parity tests (DEV-103, [dec085](wp-004-evidence/dec085/README.md)) | Formal review; revision 6 lock pending (WP-004, PO parity review) | PO |
| AC-INT-001 common connector contract | WP-007 | Inventory only | Adapter conformance suite | DEV |

## 4. Focus topics

### 4.1 Fresh-host recovery

- **Exists (E, development candidates):** clean-host installation from the signed release with
  only official images pulled (suite `95-clean-host-official-images`, both platforms at
  `c636a21`); in-installation recovery from the pre-update dump with evidence binding (`55`,
  `60`, `65`, `66`, `68`, `69`).
- **Missing (N):** a backup that can be restored onto a fresh host (SC-16, AC-ADM-008): backup
  command, encryption (D3), operator record (D11, D-12), restore to a fresh installation, R11
  verification on a real cluster, RPO/RTO drill (TGT-004). Design state: [WP-009
  discovery](WP-009-backup-discovery.md) sections 4 to 10. The human owner selected age for D3
  (COORD-20261223-PO-004); it is not installed. Owner: DEV after PO design approval, including
  the delivery method and reader policy (WP-009 section 4.4.1).

### 4.2 Service independence (NFR-005, SC-19)

- **Exists (P, design):** no mail or DNS service in the stack; outbound policy (WP-007) keeps
  AEGIS off production traffic paths. Optional MTA-STS hosting does not exist yet.
- **Missing (N):** the lab test: independent SMTP and DNS services observed while the AEGIS core
  is stopped. Owner: DEV (fixture), PO (acceptance).

### 4.3 Signing trust (DEC-050)

- **Exists (P):** release bundles are signed with an SSH signing key and verified by `aegisctl`
  (`allowed_signers`, namespace) before any image is loaded; the suite proves refusals of an
  untrusted key, an edited manifest, an altered image or bundle and a wrong namespace
  (`15-release-verification`), and that only staged, verified copies are loaded (F-016). The
  signer in CI is synthetic.
- **Missing (N):** DEC-050: the production signer, key custody, rotation and revocation, the
  public distribution channel, and verification before update for public artifacts. Owner: PO
  and human owner.

### 4.4 Per-platform SBOM binding

- **Exists (E for development images):** per architecture, suite `90-sbom-and-scan` generates
  the app SBOM (Syft), merges the K1 component record (`/app/k1.cdx.json`) and the frontend
  fragment, scans them (Grype) and binds them to the image configuration ID; `k1-inventory.py
  validate` checks the record (F-069 accepted at `a495f40`). Image IDs and checksums of the
  tested builds: [k1-runtime evidence](wp-004-evidence/k1-runtime/README.md).
- **Missing (N):** binding the reviewed merged SBOM and its verification evidence to the
  **signed distributed** image digest of each platform, and verifying that binding (WP-010 AC 2).
  No SBOM is signed or committed (inventory G-1). Owner: DEV (candidate pipeline) after DEC-050.

### 4.5 Third-party inventory gaps G-1 to G-7

From [THIRD_PARTY.md](../THIRD_PARTY.md) section 8.

| Gap | State | Evidence or finding | Owner |
|---|---|---|---|
| G-1 SBOMs not committed or signed | N | Per-run CI artifacts only (limited retention) | DEV after DEC-050 |
| G-2 base OS packages only in the generated SBOM | P | Generated base SBOM per run (`90`) | DEV |
| G-3 `boolean-py`, `license-expression` reported UNKNOWN (dev only) | **E (accepted for the two locked development wheels, DEC-056 at `764854d`)** | Locked wheels downloaded and hash-checked against `backend/uv.lock`: `boolean-py` 5.0 declares `License: BSD-2-Clause` and ships a two-clause BSD text (`LICENSE.txt`, copyright Sebastian Kraemer and others); `license-expression` 30.4.4 declares `License: Apache-2.0`, ships the Apache-2.0 text and a NOTICE (nexB Inc. and others), and bundles a public-domain `_pyahocorasick.py` and a CC-BY-4.0 licence index data file (per its `.ABOUT` files). UNKNOWN arises because neither wheel has a `License-Expression` field or licence classifier; the free-text `License` field is not read by the parser. Both are development-only (via `cyclonedx-bom`), never shipped. [log](wp-010-evidence/logs/g3-licences.txt) | None for the inventory: THIRD_PARTY.md G-3 updated (DEV-074); parser limitation, notices and bundled-data obligations kept; no redistribution clearance (DEC-056) |
| G-4 frontend dev licences summarised from the lock | P | Lock `license` fields | DEV |
| G-5 host prerequisites are floors, not pins | P (by design) | [deployment.md](../installation/deployment.md) | PO (guide) |
| G-6 two official runtime images fail the SEC-009 gate | P | F-018, WP-075 survey scheduled; every deploy run since DEV-061 shows exactly these 2 gates, last at `bcf365b` (run 51328051146) | DEV (WP-075), PO |
| G-7 app image fails its SEC-009 scan gate on CVE-2026-120664; bundled OpenSSL 4.1.1 not matched | P (kept failing by DEC-063) | Every deploy run since the Grype database of 2026-12-23, last at `bcf365b`: 3 Debian packages High `wont-fix` without disposition, bundled `openssl 4.1.1` evaluated with `matches=0` (known miss); retained reports linked in [dev-083.md](deploy-accounting/dev-083.md); no Debian fix (postponed) and no cryptography release after 51.0.1 on 2026-12-23 | DEV (R1/R2 and R3 proposals when fixes are published), PO |

#### G-7 addendum: CVE-2026-144715 (krb5, scanner Unknown), DEV-089 triage

Requested by [COORD-20261224-PO-006](../../project/AGENT_COORDINATION.md#coord-20261224-po-006--wp-004-o1-proxy-integration) item 4; first seen in DEV-087 ([dev-087.md](deploy-accounting/dev-087.md)). Evidence: [krb5-cve-2026-144715.txt](wp-010-evidence/logs/krb5-cve-2026-144715.txt). No disposition is added, nothing is dismissed by its Unknown label, and no gate changes (SEC-009 gates on Critical/High).

| Item | Record |
|---|---|
| Advisory | CVE-2026-144715, Debian source `krb5`; Debian tracker (fetched 2026-12-24): vulnerable in bookworm (1.20.1-2+deb12u5), trixie (1.21.3-5+deb13u1), trixie-security (1.21.3-5+deb13u2), forky and sid (1.22.3-1); unstable unfixed; no urgency, no DSA; note links Red Hat bug 2601850. No severity or description is available to the scanner (Grype DB 2026-12-24T06:22:58Z: Unknown, `not-fixed`). |
| Packages and version | `libgssapi-krb5-2`, `libk5crypto3`, `libkrb5-3`, `libkrb5support0`, all `1.21.3-5+deb13u2` (trixie-security). |
| Where matched | Four matches per report in 9 raw reports per job: the app image scan (and its candidate and K1 variants) and the official PostgreSQL image `postgres:18-trixie@sha256:768da55b…`. Not in Caddy or busybox. |
| Applicability, app image | Present as dependencies of Debian `libpq5` (Dockerfile, ADR-005); loaded with libpq. The app sets `gssencmode=disable` and the database offers only SCRAM-SHA-256 for host connections (`--auth-host=scram-sha-256`), so the app's libpq takes no GSSAPI path in the shipped configuration. Not dismissed: the libraries are loaded, and the vulnerable function is unknown. |
| Applicability, PostgreSQL | **Reachable before authentication from the internal `backend` network.** `postgres` links `libgssapi_krb5`/`libkrb5`, and the pinned image answers an unauthenticated GSSENCRequest with `G` (GSSAPI encryption accepted for negotiation) while it refuses SSL (`N`), probed on a disposable local container of the same digest. Only the app and the one-shot migration job are on that network (internal, no published port), so the exposure is to a compromised app or migration container, not to clients. Whether the flaw is in the GSSAPI acceptor path cannot be assessed until the advisory is published. |
| Project position | Open, below the SEC-009 gate (scanner Unknown); recorded beside G-6/G-7; no DEV disposition; PO to assign severity when the advisory is public. |

#### G-7 addendum: SQLite Medium deltas of the Grype database of 2026-12-25 (DEV-095)

Requested by [COORD-20261225-PO-004](../../project/AGENT_COORDINATION.md) item 4. Itemised in
[dev-095.md](deploy-accounting/dev-095.md) from the section 90 reports of the push runs before and
after the database change (identical on amd64 and arm64). No disposition is added and no gate
changes (SEC-009 gates on Critical and High; these are Medium). Caddy matches (curl, 15 High and 3
Medium) stay with F-018/WP-075 and are not repeated here.

| Item | Record |
|---|---|
| Advisories | CVE-2026-159502 (stack exhaustion through a crafted database file with nested views), CVE-2026-159503 (session extension changeset over-read), CVE-2026-159504 (FTS5 out-of-bounds read; needs SQL execution). Medium, `not-fixed`. |
| Package and version | Debian `libsqlite3-0` 3.46.1-7+deb13u2 (trixie); Debian tracker: trixie vulnerable, fixed in forky/sid 3.55.0-1. |
| Where matched | App image reports (`app-image`, `app-candidate`, `app-control`, `app-k1-control`) and the pinned PostgreSQL image (`image-db`). |
| Applicability, app image | Present as a Debian dependency (`liblastlog2-2`) and through Python's optional `_sqlite3` module. AEGIS uses PostgreSQL only; no AEGIS code imports `sqlite3`; no process of the running app maps `libsqlite3` (`/proc/*/maps`, fidentity app, local section 88 run). |
| Applicability, PostgreSQL | The server binaries do not link `libsqlite3`; only `gpg` and `lslogins` do (ldd over the pinned image), neither run by AEGIS. |
| Retest trigger | A Debian trixie `sqlite3` fix (rebuilt base or PostgreSQL image), a new Grype database, or a repin. |
| Project position | Open, below the SEC-009 gate; recorded; no DEV disposition. |
| Retest trigger | A Debian `krb5` update for trixie (DSA/DLA or a trixie point release), a severity or description in the NVD, Debian or Red Hat record, a new pinned PostgreSQL digest or app base image, or a change to libpq connection options or `pg_hba` methods. Then re-run deploy sections 90/95 and this probe. |
| Inventory impact of PO-006 | None: the O1 proxy integration adds no package, image, dependency or layer; the bundle gains `aegis_edge.py` and two Caddy snippets (AEGIS code, AGPL-3.0-only). |

## 5. Verification commands per revision

| Check | Command | Where | Latest result |
|---|---|---|---|
| Backend, identity, schema tests, lint, types | `.github/workflows/ci.yml` jobs `backend checks`, `backend-postgres`, `frontend checks`, `secret scan`, K1 probes | CI per push | `c636a21`: ci 51121024997 success (PO-verified); `c88e3b9` (DEV-071): ci 51259746613 success; `e8832e8` (DEV-072): ci 51266176715; `65915e0` (DEV-073): ci 51273185051; `57320fa` (DEV-074): ci 51276982646; `3641d1f`: ci 51280666700 (push runs; pull-request runs in the handoffs) |
| Deployment suite (both platforms) | `AEGIS_TEST_DISPOSABLE=1 deploy/tests/run-deployment-tests.sh <work> <logs>` | `deploy.yml` | `c636a21`: 851 ok + 2 F-018 gates per platform, three runs; `6b671ed`: 853 ok + the same 2 F-018 gates per platform, three runs, section 86 PASS 36/36 dual-stack ([dev-068.md](deploy-accounting/dev-068.md)); `9351f24` and `c88e3b9`: 853 ok + the same 2 F-018 gates per platform in all jobs, section 86 44/44 at `c88e3b9` ([dev-071.md](deploy-accounting/dev-071.md)); `e8832e8`: the same in 5 of 6 jobs, one arm64 job also failed the fixture's IPv6 expectation (fixture defect, [dev-072.md](deploy-accounting/dev-072.md)); `3641d1f`: fixture 44/44 in all six jobs; 851 ok, the 2 F-018 gates and a new app-image scan failure (CVE-2026-120664, Grype database of 2026-12-23) per platform ([dev-071.md](deploy-accounting/dev-071.md)); `88c90a9` (DEV-076, F-076 evidence steps): 870 ok, the same 4 mismatches (2 app-image gates on CVE-2026-120664, 2 F-018) per platform; section 95 had been undercounted by a truncated section log since its digest step was added ([dev-076.md](deploy-accounting/dev-076.md)); `bcf365b` (run 51328051146): identical per section to `88c90a9`, same scan results, new image IDs from unchanged inputs ([dev-083.md](deploy-accounting/dev-083.md)); `143a6ea` (run 51353069026, push, plus 2 pull-request runs): the same per job, new image IDs again, K1 record digest unchanged; `a300541` (run 51459250114, push, plus 2 pull-request runs): the same in all six jobs ([dev-084.md](deploy-accounting/dev-084.md)); `e447dc2` (run 51466033307, push, plus 2 pull-request runs): the same in all six jobs ([dev-085.md](deploy-accounting/dev-085.md)); `842c68d` (run 51472331266, push, plus 2 pull-request runs): the same in all six jobs ([dev-086.md](deploy-accounting/dev-086.md)); `87a9cf3` (head run 51478584130, push, plus 51478590440 and 51478591098): the same in all six jobs, per section and in the normalised scan lines ([dev-087.md](deploy-accounting/dev-087.md)) |
| Per-check accounting | `python3 -I -B docs/architecture/deploy-accounting/account.py <job log> <job> <run> <rev>` | DEV | [deploy-accounting/](deploy-accounting/) |
| Deployment groups (F-100) | `python3 -I -B .github/ci/deploy_groups.py static` and `check <group>`; per-case mapping `python3 -I -B docs/architecture/deploy-accounting/group-map.py <baseline> <groups>...` | CI `quality` and each deployment job | [dev-099.md](deploy-accounting/dev-099.md); per-case evidence `python3 -I -B .github/ci/deploy_cases.py` check, write and compare (F-100, DEV-100): [dev-100.md](deploy-accounting/dev-100.md) |
| PostgreSQL contention (WP-003 F-063, F-075) | CI job `backend PostgreSQL contention (F-027)`; F-075 [hand-off probe](wp-003-evidence/f075/README.md) `handoff_probe.py --container <pg> --trials 5` | CI per push; probe local | F-075 (DEV-072, local, disposable PostgreSQL 18): ungated hand-off gives 202 in 5/5 trials with a stalled waiter, gated 409 in 5/5; corrected suite 10 consecutive runs of 37 passed; forced-failure teardown shown. Hosted results in the DEV-072 handoff |
| WP-009 rules | `python3 -I -B docs/architecture/wp-009-evidence/check_manifests.py` (and the four mutation scripts) | CI `backend checks` | 39/39, 27/27, 42/42, 69/69, F-077 93/93 (DEV-077; the `1929cb6` checker accepted 45 of the 93); 39/39, 27/27, 42/42, 69/69 (DEV-073); 35/35, 27/27, 42/42 (DEV-069) |
| This index | `python3 -I -B docs/architecture/wp-010-evidence/check_index.py` and `--self-test` (F-074) | CI `backend checks` | [log](wp-010-evidence/logs/check-index.txt) |

## 6. REL checklist (DEFINITION_OF_DONE section 6)

| Item | State | Note | Owner |
|---|---|---|---|
| REL-001 scope and traceability | P | Sections 2 and 3 trace v0.1 criteria to WPs and evidence | PO |
| REL-002 scenario suites against the exact candidate | N | No release candidate; scenarios SC-01/02/16/18/19/22 partly covered (section 2) | DEV, PO |
| REL-003 findings, dependencies, licences | P | THIRD_PARTY.md baseline accepted; G-3 investigated here; DEC-060 0 Critical/High; G-7 (F-076: scanner High, project Low, app scan gate failing, bundled copy unmatched; unchanged at `bcf365b`, section 4.5) | PO |
| REL-004 deployment, migrations, upgrade, backup, recovery | P | Deployment, migrations, upgrade and in-installation recovery evidenced; backup missing | DEV |
| REL-005 performance targets at required milestones | N | TGT-001 indicative only | DEV, PO |
| REL-006 artifacts, SBOM, signatures, integrity | P | Development signing and per-platform SBOM; DEC-050 open | PO, human owner |
| REL-007 documentation current | P | Technical docs per WP; PO install guide for development candidates | PO, DEV |
| REL-008 PO release acceptance against commit and digests | N | Not applicable before a candidate | PO, human owner |

## 7. Limits

This index is assembled from repository records and recorded CI results. It runs no build,
deployment, signing or scan of its own except the G-3 wheel inspection (hash-checked downloads
of two locked development wheels) and the coverage/link check. States are DEV's reading for the
PO; the PO's records are authoritative. No readiness claim follows from any **E** row.
