<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# E1 dependency decision evidence: age v1.4.0 (DEV-069, COORD-20261222-PO-022)

> **Historical evaluation.** The human owner has since approved age as the backup encryption
> dependency (COORD-20261223-PO-004). That approves the selection, not this pin or any
> installation; the pin is chosen under DEC-056 at implementation. Delivery comparison, reader
> policy and the acceptance plan: [WP-009 discovery section 4.4.1](../../WP-009-backup-discovery.md#441-d3-decided-age-selected-not-installed-coord-20261223-po-004-dev-079).
> The evidence below is kept unchanged.

DEC-031/034 D3: investigate the maintained age implementation for independent recovery, with one
concrete version, provenance, licences, resource and support assessment, for the human owner's
production dependency decision. **No adoption:** age is not added to any image, lock file, host
prerequisite, CI job or product code. The binaries were downloaded for this evidence only and
are not committed. Summary and integration consequences: [WP-009 discovery section
4.4](../../WP-009-backup-discovery.md#44-key-custody-and-encryption-options-d-3-comparison).

## Candidate

| Item | Value |
|---|---|
| Upstream | https://github.com/FiloSottile/age (Go module `filippo.io/age`), format specification `age-encryption.org/v1` |
| Version | v1.4.0, tag commit `27282b6f4feedd127d810e21e119d1ca61fcbadb`, module time 2026-12-01T13:59:55Z (latest on the module proxy at the time of this evidence) |
| Release archives | `age-v1.4.0-linux-amd64.tar.gz` SHA-256 `63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd`; `age-v1.4.0-linux-arm64.tar.gz` SHA-256 `2d6f8a8c3eb30f365103993601a71fce71e57eeccf6a4c43c42192f899eab436` (each with `age`, `age-keygen`, `age-inspect` and plugins, `LICENSE`) |
| Binaries used by the probe (amd64) | `age` `6626cb0c…`, `age-keygen` `bcc001aa…`, `age-inspect` `8335bc01…` (full digests in the provenance log) |
| Licence | BSD-3-Clause (copyright The age Authors, Google LLC, Filippo Valsorda); LICENSE SHA-256 `c5d65279…` |
| Runtime modules (go.mod) | `filippo.io/edwards25519` v1.2.0, `filippo.io/hpke` v0.4.0, `filippo.io/nistec` v0.0.4, `golang.org/x/crypto` v0.55.0, `golang.org/x/sys` v0.47.0, `golang.org/x/term` v0.45.0: BSD-3-Clause texts (The Go Authors); plus the Go standard library and runtime of the release toolchain (go.mod `toolchain go1.27.0`), BSD-3-Clause |

## Provenance (as run, 2026-12-22, DEV container; [log](logs/provenance.txt))

1. Module: the v1.4.0 zip from `proxy.golang.org`, its dirhash computed locally
   (`h1:1WiolPTPrUqRHJEnqIBkUs31omwmDJTLFwVln7MHorI=`) equals the Go checksum database
   (`sum.golang.org`) record; the tag on GitHub (`git ls-remote`) points to the module's origin
   commit. The checksum-database records of the six runtime modules are in the log.
2. Release binaries: the Sigsum proofs published with the release verify with
   `sigsum-verify` v0.13.1, policy `sigsum-generic-2025-1`, and the two keys published in the
   checksum-verified module's `SIGSUM.md` (the upstream's documented procedure): amd64 exit 0,
   arm64 exit 0; the amd64 archive with one appended byte: exit 1 ("leaf signature not valid").
3. Not checked: reproducing the binaries from source (upstream states binaries are built by
   GitHub Actions and plans local reproduction); a vulnerability scan of the binaries (the
   Grype database host is blocked in the DEV container); the upstream security policy and
   advisories (GitHub API access to the upstream repository is not available here).

## Behaviour (probe, [e1_probe.py](e1_probe.py), [log](logs/e1-probe-amd64.txt))

```
docker run --rm --network none --read-only --tmpfs /tmp:size=1200m --user 10001:10001 \
  --cap-drop ALL --security-opt no-new-privileges:true \
  -v <extracted age/>:/age:ro -v docs/architecture/wp-009-evidence/e1-age:/p:ro \
  python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e \
  python3 -I -B /p/e1_probe.py /age
```

Result: **PASS 6/6** on linux/amd64 (arm64 binaries provenance-checked only, not executed: no
arm64 host here).

| Case | Result |
|---|---|
| A1 two recipients (operator, off-host recovery); each decrypts alone; a third identity cannot | PASS |
| A2 bounded processing: peak RSS 15.5 MiB for encrypt and decrypt of both 8 MiB and 256 MiB | PASS (no growth with input size; overhead 5 248 bytes on 8 MiB, 68 736 bytes on 256 MiB) |
| A3 tampering: flipped payload byte, truncation by a chunk and by a byte, appended byte, swapped chunks, modified header MAC | PASS: all refused with exit 1. **Observation:** for the appended byte the complete plaintext was already written when age refused; the integration must decrypt into a private temporary file and keep it only on exit 0 (discovery section 4.5 step 1) |
| A4 recipient trust: an archive made with only the public recipient decrypts without error | PASS (as expected): decryption proves no origin; only the digest in the protected operator record distinguishes the genuine archive (D11, rule R0) |
| A5 header inspection without an identity (`age-inspect --json`) | PASS: version, stanza types (`mlkem768x25519`: v1.4.0 keys are hybrid post-quantum), sizes; no plaintext |
| A6 recovery with only the binary and the off-host identity, empty environment, no network | PASS |

## Assessment for the decision (DEV view; the decision is the human owner's)

- **Origin and recipient trust:** age authenticates the content to the identity holder but not the
  sender. AEGIS must establish origin and expected set identity from the protected operator
  record (D11, R0); the recipient policy digest in the manifest binds the intended recipients.
- **Bounded processing:** constant memory for streaming; CPU and disk proportional to the archive;
  a restore must bound the decrypted size by the manifest's member sizes and free disk space
  before extracting (not part of age).
- **Recovery:** independent of AEGIS: any v1 implementation with the identity file. The off-host
  identity (and its passphrase protection, if any) is the critical custody item (D4).
- **Update:** pin the archive digest per architecture; re-run both provenance checks on every
  update; record in `docs/THIRD_PARTY.md` with the notices of age and its modules.
- **Rollback:** archives written with post-quantum recipients need age ≥ v1.3.0 (or another
  implementation supporting `mlkem768x25519`); X25519-only recipients stay readable by every v1
  reader. Choose the recipient type before adoption.
- **Support:** single-maintainer project, regular releases since 2019 (v1.2.0 2024-06, v1.2.1
  2024-12, v1.3.0/1 2025-12, v1.3.2 2026-08, v1.4.0 2026-12 per the module proxy), widely packaged;
  no support contract.
- **Shipping options (open):** host prerequisite (operator installs age), or a pinned binary in a
  separate tool image; neither is proposed for approval here.
