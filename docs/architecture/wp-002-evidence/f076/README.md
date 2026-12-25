<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-076: CVE-2026-120664 and the two OpenSSL copies of the app image (DEV-076, COORD-20261223-PO-002)

Evidence for the PO's decision on F-076 (SEC-009, DR-19, DEC-056, DEC-062, RSK-018/021). Nothing
here changes a runtime pin, the scan policy, a disposition or the product: the only changes are
evidence steps in the deployment suite and the read-only script
[`deploy/security/openssl-inventory.py`](../../../../deploy/security/openssl-inventory.py). Only
safe configuration inspection and ordinary validation tests were run (loopback, synthetic
certificates, no adversarial input, no live traffic to third parties).

**Ratings kept apart (DEC-062, PO-005).** Scanner output: Grype 0.122.1 rates CVE-2026-120664
**High** on the three Debian packages; that result is unchanged and still fails both app-image
SEC-009 gates on both platforms. Project rating: **Low** (human owner, DEC-062). Vendor rating:
OpenSSL **Low**. Nothing below disposes of, suppresses or accepts the finding.

## 1. Summary

| Copy | Version | Affected (advisory) | Vendor fix | Scanner | Reachable condition in AEGIS | DEV assessment |
|---|---|---|---|---|---|---|
| Debian `libssl3t64` / `libcrypto.so.3` (`openssl`, `openssl-provider-legacy` from the same source) | 3.5.10-1~deb13u1 | Yes (3.5.0 to before 3.5.11) | Upstream 3.5.11, release scheduled 26 Jan 2027; Debian trixie: `<postponed>` ("Minor issue, fix along with next DSA"), no fixed version in any suite | Matched, High, `wont-fix`, 3 packages | None found: every verifier in the image keeps OpenSSL's verdict on an error (section 4) | Present, not reachable in the shipped configuration; proposal for non-applicability with scope and triggers (section 7) |
| Statically linked in `cryptography` 51.0.1 (`_rust.abi3.so`) | 4.1.1 | Yes (4.1.0 to before 4.1.2) | Upstream 4.1.2 on 26 Jan 2027; needs a cryptography release that bundles it (none yet; 51.0.1 is the latest on PyPI) | **Not matched** (false negative against the advisory, section 5) | None: no code in the image reaches the bundled `X509_verify_cert` (section 4) | Present, not reachable; the missing match is a scanner gap the gate cannot see |

No remediation is available today for either copy without building OpenSSL ourselves, which DR-19
and the image design do not allow. The smallest supported remediation is to take the vendor
fixes when they are published (section 6).

## 2. Exact images and pins

Pins (unchanged by this work): base `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e`;
`libpq5` 17.12-0+deb13u1 held ([libpq5.version](../../../../deploy/image/libpq5.version));
Debian updates `login.defs`, `passwd` 1:4.17.5-0+deb13u1 ([debian-updates.txt](../../../../deploy/image/debian-updates.txt));
`cryptography==51.0.1` hash-locked ([uv.lock](../../../../backend/uv.lock), DR-19).

Per platform (deployment suite of the tested revision, section 8):

| Platform | App image ID (tested) | Job | SBOM SHA-256 (`app-image.cdx.json`, Syft) | Merged SBOM (`app-k1.cdx.json`) | K1 record (`/app/k1.cdx.json`) |
|---|---|---|---|---|---|
| linux/amd64 | `sha256:480f74e485b3df5e878492b9ad89999e2a828565b4314138d4fcd626b8f53b13` | 158512948486 | `1d39052b9eafccdc88ea0e056ce75ab3c89d9f136075bd59250e76ae1e8e1647` | `2e5ce52813524660648cc4ed1585b087b47ab02c4b37d6942d740d0cf70bc79b` | `ba3793113b445880898d0fba405b3d159bcbe853decb0b1dcebc1eb0341123e0` |
| linux/arm64 | `sha256:f7382e99b7e89cf81d8609f331017d04674185bd464b38bab83a919d78b9a9d9` | 158512947972 | `d7aeac8278dd715d82721577397998f4ee0244452a77e5df60d1fa78d8d8d618` | `ca496af6fd8270e1a620459af85423a1c898ff51622df0e8051b3099baddd741` | `db59ee1b38ec7fdcbfcd9a06f412078f849570cbc81f8aca9c5ff579c36b820d` |

Wheels (from the K1 record, DR-19 hashes): amd64 `cryptography-51.0.1-cp311-abi3-manylinux_2_34_x86_64.whl`
`17805e0f…5ed54`, native module `a4293d46…a3d424`; arm64 `…manylinux_2_34_aarch64.whl` `5aab9122…bd71c3`,
native module `55a2172f…399d50`. The image IDs differ from earlier handoffs because the app code
layer changes with every revision; base, packages and wheels are the same.

The image inventory (section 90 step `openssl-inventory.py image`, run inside the exact image
with `--network none --read-only --cap-drop ALL --user 10001:10001`) printed on both platforms:

- Debian packages: `libssl3t64`, `openssl`, `openssl-provider-legacy` 3.5.10-1~deb13u1 (source
  `openssl`); `libpq5` 17.12-0+deb13u1; `ca-certificates` 20250419+deb13u1.
- `ssl.OPENSSL_VERSION`: OpenSSL 3.5.10 1 Dec 2026; `cryptography` 51.0.1 bundles OpenSSL 4.1.1
  1 Dec 2026; psycopg 3.3.10, pure Python implementation, libpq 170012.
- **Exactly two OpenSSL copies** (every ELF object under `/usr`, `/opt`, `/app` that embeds an
  OpenSSL version string and does not itself load libcrypto): `/usr/lib/<arch>-linux-gnu/libcrypto.so.3`
  (3.5.10) and `cryptography/hazmat/bindings/_rust.abi3.so` (4.1.1, statically linked: its
  `DT_NEEDED` names no libssl or libcrypto).
- **Dependants of the Debian copy** (`DT_NEEDED` names `libssl.so.3` or `libcrypto.so.3`), all
  expected, anything else fails the step:

  | Dependant | Use in the running app |
  |---|---|
  | `libssl.so.3` | Loaded (via `_ssl`); no TLS client or server in the product |
  | Python `_ssl`, `_hashlib` (lib-dynload) | `_ssl` loaded by the Python standard library; `_hashlib` for hashes |
  | `libpq.so.5.17` (positive control) | Loaded by psycopg; TLS never negotiated (section 4.2) |
  | `libldap.so.2`, `libsasl2.so.2`, `krb5/plugins/preauth/spake.so` | libpq's own dependencies (LDAP service lookup, SASL, Kerberos pre-authentication); not configured (`gssencmode=disable`, no service file) |
  | `/usr/bin/openssl`, `engines-3/*.so`, `ossl-modules/legacy.so` | Command line tool and optional modules; never run or loaded by AEGIS |
  | coreutils digest tools (`cksum`, `md5sum`, `sha*sum`) | Not used at runtime |
  | `/usr/lib/apt/methods/http`, `libapt-pkg.so.7.0` | Image build only; the runtime has no network path to an archive |

  The first hosted run (`f2c6c99`) failed this step on both platforms solely because the three
  libpq dependencies were not yet listed; DEV had built the list on a local image without libpq.
  Corrected in `5b2a006`; passes at `88c90a9` on both platforms.
- **Mapped in the running product** (section 38, `maps` in every gunicorn process of the
  installed release, with a control): Debian `libssl.so.3`, `libcrypto.so.3`, Python `_ssl`
  (all processes) and `libpq.so.5.17`, `_hashlib` (workers); the wheel's `_rust` module is
  mapped by none (section 8).

## 3. Advisory and vendor evidence (fetched 2026-12-23 about 10:08 UTC)

| Source | SHA-256 of the fetched document | Content used |
|---|---|---|
| [OpenSSL advisory 20261222](https://openssl-library.org/news/secadv/20261222.txt) | `4e036c2a868fd0ca0f5618476877f2e48ac9f4df8f1d06df000f55feb3fecbe3` | CVE-2026-120664 Low, CWE-407; affected 4.1, 4.0, 3.5, 3.0, 1.1.1, 1.0.2; fixed in 4.1.2, 4.0.5, 3.5.11 (and premium 3.0.25, 1.1.1zl, 1.0.2zu); releases scheduled 26 January 2027; fix commits already public |
| [OpenSSL 3.5 vulnerabilities](https://openssl-library.org/news/vulnerabilities-3.5/#CVE-2026-120664) | `afd1b36bee0752b2f6d8dbf79a58f3a8e154088bb96aab6919d9e56990f981b1` | Affected from 3.5.0 before 3.5.11 |
| [OpenSSL vulnerabilities (all)](https://openssl-library.org/news/vulnerabilities/) | `c7e344ad498457f80f23806b5ee1d762f21c918d28e00c0015f563f29ef5e4b0` | Affected from 4.1.0 before 4.1.2 |
| [Debian tracker CVE-2026-120664](https://security-tracker.debian.org/tracker/CVE-2026-120664) | `9b7367487c122d57334b6422c971cf704749f74e6f4f4ccd0c13cb201339c1e9` (HTML) | bookworm 3.0.20 and 3.0.22, trixie 3.5.9, trixie-security 3.5.10-1~deb13u1, forky/sid 3.6.5-2: vulnerable; no fixed version; trixie `<postponed>` (Minor issue, fix along with next DSA) |

Mechanism, from the advisory: the quadratic cost arises only when the application's verify
callback **accepts** `X509_V_ERR_INVALID_EXTENSION` (and, to grow with the issuer count,
`X509_V_ERR_UNNESTED_RESOURCE`) and path validation continues; with a callback that keeps the
error, `X509_verify_cert()` stops at the first error. The chain is rejected in the end; no memory
corruption or disclosure; outside the FIPS boundary.

The same advisory also covers two other issues that Grype matched on the Debian packages:
CVE-2026-121481 (Grype Medium) is stated as **not affecting 3.5** (an over-match by the scanner
database, not acted on), and CVE-2026-95690 (DTLS reassembly, advisory Low, Grype Medium) needs
DTLS, which nothing in the image uses. Neither is Critical or High, so neither fails the gate.

## 4. Certificate-validation paths

### 4.1 Debian copy

| Path | Verify callback | Reaches the cost? |
|---|---|---|
| Python `ssl` (CPython 3.14.11 `Modules/_ssl.c`, source SHA-256 `45be8caa…`, tag v3.14.11) | `_ssl_verify_callback` is installed on every context; when `preverify_ok` is 0 it returns 0 unchanged (it only adds a rejection for distrusted keys) | No: validation stops at the first error. Holds for `CERT_REQUIRED` and `CERT_NONE` alike, because the callback is installed in both modes |
| libpq 17.12 (`src/interfaces/libpq/fe-secure-openssl.c`, REL_17_12, SHA-256 `ee2345aa…`) | `verify_cb(int ok, X509_STORE_CTX *ctx) { return ok; }` | No; besides, TLS is never negotiated (section 4.2) |
| `openssl` CLI, engines, legacy provider, apt, coreutils, LDAP/SASL/Kerberos | Not invoked by AEGIS at runtime | No |

Ordinary validation tests inside the exact image (loopback, a synthetic CA and server certificate
generated per run with cryptography): the default client context is `CERT_REQUIRED` with host
name checking and `VERIFY_X509_STRICT`; an untrusted issuer is refused ("unable to get local
issuer certificate"), a trusted chain with the right name is accepted (positive control), a host
name mismatch is refused. Passed on both platforms.

### 4.2 libpq and the database

`backend/src/aegis/settings.py` sets no `sslmode` (libpq default `prefer`) and `gssencmode=disable`;
the app container has no `PGSSL*` variable; the database server of the installed release reports
`ssl=off` and **0 of the app's connections use TLS** (section 38, both platforms). libpq therefore
never validates a certificate.

### 4.3 Bundled 4.1.1 copy

The only Python path to the bundled `X509_verify_cert` is the raw cffi binding
`cryptography.hazmat.bindings.openssl` (as used by pyOpenSSL). In the image: pyOpenSSL is not
installed; no module outside the cryptography package imports the raw binding; AEGIS uses only
AES-GCM, HKDF and hashes (`identity/keyring.py`); the product code under `/app/src` imports no TLS
client module. cryptography's own X.509 verification (`cryptography.x509.verification`) is
implemented in Rust and does not call OpenSSL's verifier.

## 5. What the scanner evaluated

Scanner Grype 0.122.1 (image digest pinned in the suite), database schema v6.1.11, **built
2026-12-23T06:20:21Z**, SBOM by Syft per platform plus the K1 record merged with a
`cryptography -> openssl` dependency (C-15i).

Raw reports (in the run's `deploy-logs-<runner>` artifacts, section 90; SHA-256 printed by the suite):

| Report | amd64 | arm64 |
|---|---|---|
| `app-image.grype.json` (Syft SBOM of the image) | `69eb1436f012b593bc75237bf525619a5ab311203411b822894700c8b6bbb580` | `7f744604168ec2e49b58b6597bad22feece52b19c99cc5e288e31f580f011fc0` |
| `app-k1.grype.json` (merged with the K1 record) | `c2e72a4073e92f78e057d40db2c98e1a3fb2a66ea3c5ce6fdfda7c9b035887c4` | `ee00e7a23a2a2f6139d1471fa9a163e5e89cc1e4a45f3e2fe5c9acce087d5775` |
| `app-k1-control.cdx.json` / `.grype.json` (K1 OpenSSL set to 3.0.0) | `2c63279746e40c91ed24c1bd53b5866e36587414eb922f8f95c1c37e22bdea6f` / `9b7ada8b131c3b15305e2dcff6aaa6cd2944f97e7a09c4eb6522e50effaf85ef` | `576dd96666c2852241b6ae2a11c7378657bf8f676417036bf1208f03dc29c1ce` / `b502651a03baf6e7692fc8aac1c3e3cc40e2e54f71f0ce0e4c6f31a17e656915` |
| `app-k1-unrecognised.grype.json` | `c422ad0b14be971c083e4bd7f5afccec4b82baeef1e453bc7719143a38b1e004` | `f16695a5507530bb10713a95066134553f3ba70f3337eb59ae4665119bdcd8d3` |
| `app-candidate.cdx.json` / `.grype.json` (plus the frontend fragment) | `7ecddb3bf4b4a1421ae4149a4a7b2f6e3a76e62ddc52a30ea1c87ee0b3e65e8b` / `3eab89e9aee90ab37bf4f614a88738c4c4f10918181dd624dd8b34c90222bee8` | `c638b4a397806681e2fcb76b84bdabf63044bae350589be11c5b7187f64ab957` / `7c9c58df28c3615c534a92ef6478c200d1a90073bb6528e08c2cb458bc5f46cf` |

Artifacts: `deploy-logs-ubuntu-24.04` id 17656466307 (`sha256:d410dfaa4cb68cfb7377f6ae866bba452fc046c2aca315079dd93463e41964c7`),
`deploy-logs-ubuntu-24.04-arm` id 17655807010 (`sha256:a39786a49cb8cd1e6d0ac79c234480b21c1060ba9cd3f959c56dd6300f41eb12`), run
[51311838675](https://github.com/Patgart/AEGIS/actions/runs/51311838675).

Per-copy listing (`openssl-inventory.py scan`), identical on both platforms apart from the `arch` qualifier:

| SBOM component | Identifiers | How the scanner searched | CVE-2026-120664 | Other OpenSSL matches |
|---|---|---|---|---|
| `openssl` 3.5.10-1~deb13u1 (deb) | `pkg:deb/debian/openssl@3.5.10-1~deb13u1?arch=…&distro=debian-13.8` | `exact-direct-match`, namespace `debian:distro:debian:13` | **High, wont-fix** | CVE-2026-121481 Medium, CVE-2026-95690 Medium |
| `libssl3t64` 3.5.10-1~deb13u1 (deb) | `pkg:deb/debian/libssl3t64@…&upstream=openssl` | `exact-indirect-match` (source package `openssl`), same namespace | **High, wont-fix** | same two |
| `openssl-provider-legacy` 3.5.10-1~deb13u1 (deb) | `pkg:deb/debian/openssl-provider-legacy@…&upstream=openssl` | `exact-indirect-match`, same namespace | **High, wont-fix** | same two |
| `openssl` 4.1.1 (K1 record, bundled) | `pkg:generic/openssl@4.1.1`, `cpe:2.3:a:openssl:openssl:4.1.1:*:*:*:*:*:*:*` | CPE match, namespace `nvd:cpe` (the control proves this component is consumed) | **no match** | none (0 matches) |
| control: `openssl` 3.0.0 (same identifiers, version 3.0.0) | `pkg:generic/openssl@3.0.0`, `cpe:2.3:a:openssl:openssl:3.0.0:…` | `cpe-match`, `nvd:cpe` | **no match**, although 3.0.0 is in the advisory's affected range | 83 matches (positive control passes) |

**Finding (scanner data, not a weakening):** the database of 2026-12-23T06:20:21Z holds
CVE-2026-120664 only in the Debian namespace; there is no `nvd:cpe` record for it, so no generic
(non-distribution) OpenSSL component can match it, whatever its version. The bundled 4.1.1 copy is
therefore **evaluated but unmatched**: a false negative against the advisory that the gate cannot
detect. The suite now prints this per run (`CVE-2026-120664 among generic matches: False` on the
control), so a later database that adds the CPE record becomes visible immediately (trigger 7).
The Debian High is the scanner's rating; the advisory rates the issue Low and the project rates it
Low (DEC-062).

App-image gate result (both platforms, `app-image` and `app-candidate`): 265 raw matches; fixable
Critical/High 0; the only Critical/High lines without an in-scope disposition are the three
CVE-2026-120664 lines above, so both steps fail as before (the 2 Critical in the raw report have
existing dispositions, unchanged).

## 6. Remediation options (for PO decision; none applied)

| Option | Effect on each copy | Licence | Compatibility | Rollback | Retest | Availability |
|---|---|---|---|---|---|---|
| R1 Debian security update: add `libssl3t64`, `openssl`, `openssl-provider-legacy` at the fixed trixie-security version to [debian-updates.txt](../../../../deploy/image/debian-updates.txt) (held, like the shadow update) | Debian copy fixed; matches clear | Apache-2.0, unchanged | Same ABI (3.5 series, stable soname); no AEGIS code change | Previous release image (the update is per release) | Full deployment suite both platforms, exact-image scan, inventory step (version check) | Not available: Debian has postponed the fix, no fixed version in any suite |
| R2 New pinned base image digest that already contains the fixed package | As R1, plus whatever else the base rebuild changes | As today | Larger change: Python patch level and every base package may move | Previous release image | As R1 plus the full CI and base SBOM diff | After Debian publishes the fix and the Python image is rebuilt |
| R3 cryptography release bundling OpenSSL ≥ 4.1.2 | Bundled copy fixed | Apache-2.0 OR BSD-3-Clause, unchanged | Expected compatible within the 51.x series; AEGIS uses a small API | Previous lock and image | New DR-19 hash approval (DEC-056), K1 record and probes, identity tests, suite both platforms | Upstream OpenSSL release 26 Jan 2027, then a cryptography release; none yet |
| R4 Remove the unused `openssl` CLI and `openssl-provider-legacy` from the image | Two of the three Debian matches disappear; `libssl3t64` stays (needed by `_ssl` and libpq) | n/a | Product image change (not allowed in this assignment) | Previous image | Suite both platforms | Possible now, does not fix the copy in use |
| R5 Image-scoped disposition through the existing gate mechanism (`image=<ID>` scope, PO-014) | None; documents non-applicability per exact image until a trigger | n/a | No change | Delete the disposition | Gate passes only for the exact image IDs; any rebuild fails again | Needs PO decision and independent review (PO-002) |

**DEV recommendation:** keep the gate failing (no disposition) until a trigger or a fix, or, if the
PO wants passing exact-image gates before the vendor fix, R5 scoped to the exact image IDs with the
section 7 scope and triggers; apply R1 (or R2) and R3 as soon as each fix is published. R4 is a
surface reduction the PO may schedule separately. No step is taken without the PO's decision.

## 7. Non-applicability proposal (not a disposition)

**Positive evidence:** sections 2, 4 and 8: both copies identified on both platforms; every
dependant of the Debian copy known; the verifier of every runtime TLS path keeps OpenSSL's verdict;
no code path reaches the bundled verifier; the database connection uses no TLS.

**Exact scope:** CVE-2026-120664 only; the app images listed in section 2 (exact image IDs, both
platforms); Debian openssl 3.5.10-1~deb13u1 and cryptography 51.0.1 / OpenSSL 4.1.1; AEGIS
revision `88c90a9` configuration. Not the official PostgreSQL, Caddy and busybox images (F-018).

**Invalidation triggers** (any one ends the proposal and needs reassessment):

1. A new TLS client or server in the product (outbound HTTP, SMTP, LDAP, webhooks, WP-007 fetchers), or Python `ssl` used with a custom verify flag set the PO has not reviewed.
2. pyOpenSSL, another binding of OpenSSL, or any import of `cryptography.hazmat.bindings.openssl` outside cryptography; a C extension that installs its own verify callback.
3. libpq `sslmode` set (any value that negotiates TLS), `PGSSL*` variables, the database server with `ssl=on`, or Kerberos/LDAP service lookup configured.
4. A change of CPython (`_ssl_verify_callback`), libpq (`verify_cb`), Debian openssl or the cryptography wheel; a new base image digest.
5. A new dependant of either copy (the suite's inventory step fails), a third OpenSSL copy, or the bundled copy linked dynamically.
6. A revised advisory (affected versions, mechanism or severity), a Debian fix, or exploitation reports that do not need an error-accepting callback.
7. New scanner data that matches CVE-2026-120664 on the bundled copy, or any other OpenSSL finding.

## 8. Hosted evidence and regression

| Revision | Run | Event | Result |
|---|---|---|---|
| `f2c6c99` (evidence steps added) | deploy [51305300670](https://github.com/Patgart/AEGIS/actions/runs/51305300670) | push | amd64 job 158490330019, arm64 job 158490329465: the new image step failed on the three libpq dependencies (section 2); section 38 and 95 logs truncated by `tee /dev/stderr` (pre-existing in 95, new in 38); ci [51305300648](https://github.com/Patgart/AEGIS/actions/runs/51305300648) and both pull-request ci runs success |
| `5b2a006` (dependants, log truncation) | deploy 51311662819 | push | cancelled by the next push (concurrency) |
| **`88c90a9`** (tested revision) | deploy [51311838675](https://github.com/Patgart/AEGIS/actions/runs/51311838675) | push | both jobs: **870 ok, 4 mismatches, 10 info**: every F-076 step passes (image inventory, scan listing, control listing, maps, `ssl=off`, no `PGSSL*`); mismatches are the 2 app-image gates (CVE-2026-120664 only) and the 2 F-018 official-image gates ([accounting](../../deploy-accounting/dev-076.md)) |
| `88c90a9` | ci [51311838545](https://github.com/Patgart/AEGIS/actions/runs/51311838545) (push), 51311846886 and 51311849394 (pull request); official-images 51311838435; postgres-major-comparison 51311838567 | | success |

Regression: apart from the two app-image scan gates (unchanged since the database of
2026-12-23) and F-018, every deployment-suite section passes on both platforms, including
release verification (94), install, upgrade, recovery and restore sections, the packaged
preview (128, now with a complete log) and the clean-host section 95 (53). Local: the
script's modes run against a local image (`python:3.14-slim-trixie` pin plus the locked wheels,
without libpq), ruff (deploy configuration) and `bash -n` pass; shellcheck warnings unchanged
(9, pre-existing).

`maps` in the installed release (section 38), both platforms: gunicorn master (pid 1) maps Debian
`libcrypto.so.3`, `libssl.so.3` and `_ssl`; both workers additionally `libpq.so.5.17` and
`_hashlib`. **No process maps the wheel's `_rust` module**: the cryptography wheel is installed but
not imported by the running product (K1 is not wired into a request path yet). `ssl=off`;
`app connections 0, with TLS 0` at the moment of the query (connections are per request), so the
server setting, not the count, is the evidence that no TLS is negotiated.

### 8.1 Follow-up reassessment at `bcf365b` (DEV-083, COORD-20261223-PO-010)

Deploy run [51328051146](https://github.com/Patgart/AEGIS/actions/runs/51328051146) (push,
revision `bcf365b`) is reconciled job by job with the tested revision `88c90a9` in
[dev-083.md](../../deploy-accounting/dev-083.md): both jobs **870 ok, 4 mismatches, 10 info**,
identical per section; the same pins, the same two OpenSSL copies and wheel digests, the same
Grype database (2026-12-23T06:20:21Z) and the same scan-result lines once image IDs are
normalised. The bundled `openssl 4.1.1` component is still evaluated with `matches=0`; the
3.0.0 positive control still gives 83 matches. **Known miss (DEC-063):** the bundled copy is
affected by CVE-2026-120664 (4.1.0 to before 4.1.2) but the scanner database holds no record that
matches it; the control shows generic CPE matching only, not coverage of this CVE. Retained
reports, with the SHA-256 of each SBOM and raw scan per platform: amd64 artifact
[17663230453](https://github.com/Patgart/AEGIS/actions/runs/51328051146/artifacts/17663230453),
arm64 artifact [17662388343](https://github.com/Patgart/AEGIS/actions/runs/51328051146/artifacts/17662388343),
both kept until 2027-01-22 (digests in dev-083.md). The app image IDs changed on both platforms
(amd64 `sha256:c1c20841…`, arm64 `sha256:f6e5059f…`) although the inputs did not: the build is
not bit-reproducible, so the exact image IDs in section 7's scope cover `88c90a9` only. The deploy run at
`633e806` ([51340549166](https://github.com/Patgart/AEGIS/actions/runs/51340549166)) gives the same
counts and scan results with a third pair of image IDs.

Section 7 triggers, checked on 2026-12-23 at 13:14 UTC:

| Trigger | Check | Fired |
|---|---|---|
| 1, 2 New TLS client or server, another OpenSSL binding, a verify callback | `git diff 88c90a9 633e806 -- backend deploy frontend`: no change (the later commits change design evidence, docs and `ci.yml` only) | No |
| 3 libpq TLS, `PGSSL*`, server `ssl=on`, Kerberos/LDAP lookup | Section 38 of both jobs: `ssl=off`, no `PGSSL*` | No |
| 4 CPython, libpq, Debian openssl, the wheel or the base digest changed | Same base digest, `libpq5`, Debian 3.5.10-1~deb13u1 and wheel digests (dev-083.md) | No |
| 5 New dependant, third copy, bundled copy linked dynamically | `PASS exactly two OpenSSL copies`; `_rust.abi3.so` needs no `libssl`/`libcrypto` on both platforms | No |
| 6 Revised advisory, Debian fix, exploitation reports | [Advisory 20261222](https://openssl-library.org/news/secadv/20261222.txt) unchanged (last modified 2026-12-22T14:45:27Z, `Severity: Low`, fixed in 3.5.11 and 4.1.2), still the newest in the advisory index; [Debian tracker](https://security-tracker.debian.org/tracker/CVE-2026-120664): trixie and trixie-security 3.5.10-1~deb13u1 vulnerable, `<postponed>` (fix with the next DSA), unstable unfixed. No exploitation reports were searched for beyond these two sources. | No |
| 7 New scanner data for the bundled copy, other OpenSSL findings | Same database; the Debian copy also carries CVE-2026-121481 and CVE-2026-95690 (Medium, `wont-fix`), unchanged since DEV-076 and below the gate | No |

Upstream releases checked at the same time: `cryptography` latest is still 51.0.1 (PyPI,
uploaded 2026-12-04), so R3 has nothing to adopt; no fixed Debian package exists for R1, and
therefore no base image for R2.

**Fix proposal, no pin changed (DEC-063 R1/R2 preferred plus R3).** When Debian publishes the
fixed openssl in trixie-security, DEV compares R1 (hold `libssl3t64`, `openssl` and
`openssl-provider-legacy` at that version in `debian-updates.txt`) with R2 (a
`python:3.14-slim-trixie` digest that already carries it: base SBOM diff and Python patch level)
and proposes one; when a cryptography release bundles
OpenSSL ≥ 4.1.2, DEV proposes R3 with the DR-19 hash approval. Each proposal goes to the PO with
its retest plan (section 6) before any pin changes. The reassessment is repeated on any section 7
trigger and before a candidate is approved.

## 9. Decisions needed (PO)

**Decided in DEC-063 (PO-007), so the items below are closed:** F-076 stays Low and both
app-image SEC-009 gates stay failing; R5 declined (item 1); R4 deferred because `libssl` stays
required (item 2); R1 (supported Debian fix) or R2 (fixed base, after comparing the two) preferred,
plus R3 independently; known scanner misses are recorded next to the per-copy SBOM and the raw
scans even when the control passes (item 3; section 5 and the bundled-copy row in section 8.1).
The PO also noted that the 3.0.0 control shows generic CPE matching, not coverage of this CVE, and
that the raw job logs were not available to the PO: section 8.1 links the retained reports.

1. F-076 disposition path: keep the gates failing until vendor fixes, or an image-scoped disposition (R5) with section 7's scope and triggers after independent review.
2. Whether to schedule R4 (remove the unused `openssl` CLI and legacy provider) as a separate product change.
3. Scanner gap: the bundled OpenSSL copy is evaluated but not matched for this CVE; whether release evidence must list such known misses explicitly (as section 5 does) until the scanner data catches up.

No material risk to escalate to the human owner beyond DEC-062: no reachable path was found.
