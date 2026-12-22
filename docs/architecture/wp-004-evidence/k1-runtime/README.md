# K1 in the product runtime image (DEV-064 / DEV-066, COORD-20261222-PO-014 / PO-017)

## F-069 correction: verification at `a495f40` (DEV-066)

Tested revision `a495f40a14dfc320d4b196248d747593d450247ed48a7d0be68f398c20591fdb`; this
section supersedes the DEV-064 results below for the current tool. Logs: the K1 part of section
90 from the public job logs of [deploy run 51111851138](https://github.com/Patgart/AEGIS/actions/runs/51111851138)
([amd64](logs/deploy-51111851138-amd.txt), [arm64](logs/deploy-51111851138-arm.txt); scratch
paths shortened, `LOGS/` is the uploaded `deploy-logs-*` artifact); accounting
[dev-066.md](../../deploy-accounting/dev-066.md) (851 ok per architecture, the 2 official-image
gates of F-018 unchanged and separate). Regression: [k1-inventory-test-legacy.txt](logs/k1-inventory-test-legacy.txt).

| | linux/amd64 | linux/arm64 |
|---|---|---|
| Image ID (local build of the run) | `sha256:ad5f507fae973c2e05bb58c73d64ccfa89e575fde1809e16debf3c1763e7ba29` | `sha256:1429c0e39fb5346ba2a24703765851f85d30e042f6878049c8b024e69df5c3fc` |
| Wheel SHA-256 (= `uv.lock` = DR-19 pin) | `17805e0fa1d90997b0841d4091e7f96b333af9ad5807f6dfee3ea2e630f5ed54` | `5aab91224c3816f77309554a2ffa0d00df12c335fee028e17d448678a2bd71c3` |
| Native module SHA-256 (loaded = wheel member) | `a4293d463889c7d16c69908e36d32a3ee2c983cfe76eb24ff207bdf9a1a3d424` | `55a2172f3e1f53a30b53b4a9ca603ac81859e6bebc56ef323c9b6c7a02399d50` |
| Bundled / system OpenSSL | 4.1.1 / 3.5.10 | 4.1.1 / 3.5.10 |
| `k1.cdx.json` (record) | `ba3793113b445880898d0fba405b3d159bcbe853decb0b1dcebc1eb0341123e0` | `db59ee1b38ec7fdcbfcd9a06f412078f849570cbc81f8aca9c5ff579c36b820d` |
| `app-image.cdx.json` (Syft) | `b53974aae0193371f952f2aa07ee8f7bd4385358ce1e2e5524b19b674c64ecc4` | `23e48aa05e66bff24352434899dca23e0ff83310e25d894460fc5a5f55bfea5a` |
| `app-image.grype.json` | `84387b6e7c136870c0b616408381e3007e059fb7e879b2b2dca13c39c85053c1` | `8b384bd2ff1e5abf0afbf47033ed8a793eb6f02ce214cf139bfdada41b85f883` |
| `app-k1.cdx.json` (merged) | `6c6842b53e1888cbccb112a58cb93b77e1cb4a719bdc7f296e4a70a8aa4812aa` | `dd87cdc1e6bd6c3125ac0a1e249b1056a9e2e440761a8f7d3df3c89e6cd7e77c` |
| `app-k1.grype.json` | `69ed889cab99cbe054ddcb3bd8a243cee7873046fd6029e54859c0ce7f897c2f` | `273ed502b6f1099b513bbc5d6fa8ae70ca3c7eda53ece9fbcb20e742647786dd` |
| `app-k1-control.cdx.json` (OpenSSL 3.0.0) | `03b6708f63547250a60e1db89be1960679226a78bd2fd0ed7428d03ac0374981` | `fa4fc646dd6cf396433e6e15bf5b91defcf6ad1b721d702819dbf3902e418388` |
| `app-k1-control.grype.json` | `d4c4dc6691e7e07b3aba9de49b9c593a2b6169ad073f3c9bb73371ed6d91fa7b` | `bd621b191cf8dec0c533458d73abcb6fd71636b61115965235de4a3de1d30e3c` |
| `app-k1-unrecognised.grype.json` | `cdaeff100b2c754dba93ca53b09424559ef44a0852b3f7e562d6ca5744d4e986` | `484bacbe8e1f503e6da90ab98a4bc97dc429e498f3c3f01b4dabcd1ee41b047c` |
| `app-candidate.cdx.json` / `.grype.json` | `556eaed9…` / `f65e2d18…` | `ba7cb619…` / `30f63917…` |

Scanner on both: Grype 0.122.1 (pinned digest in `deploy/security/scanners.env`), database built
2026-12-22T06:20:55Z, schema v6.1.11.

Results, identical on both architectures (the extracted range holds 48 steps, 29 expected passes and 19 expected refusals, all ok):

- `observe` in the image as uid 10001 (no network): every record field equals the live image, including the canonical identifiers.
- `validate`: canonical purl, CPE, bom-ref and release version of the OpenSSL component; bundled-by and edge; wheel purl, name, tags, SHA-256 property equal to the single CycloneDX hash; `uv.lock` lists that wheel file with that hash; the DR-19 requirements admit it.
- `wheel`: the staged wheel file's SHA-256 equals the record and its `_rust.abi3.so` member equals the recorded (loaded) module.
- `merge` / `included`: refuse an existing component with the OpenSSL bom-ref, purl or CPE; the final candidate SBOM still has exactly one canonical component and the edge.
- Positive control (OpenSSL 3.0.0, canonical identifiers substituted, none synthesised): **83 matches on the control component itself** (artifact version, purl and CPE all equal); `scanned` PASS.
- Unrelated match: the same control against the real scan of the merged SBOM, whose only `openssl` matches are the Debian package 3.5.10, gives 0 own matches ("2 other openssl matches not counted"): refused.
- Unrecognised control (no CPE, no purl): refused by `scanned`. A component stripped of its identifiers: refused by `control` and by `included` (no repair).
- Old false passes: with `--legacy` (tool at `c352f89`), 34 of the 54 refusal cases of `deploy/tests/k1-inventory-test.py` exited 0 under the old tool; all 60 cases give the expected result with the corrected tool (the commit message of `a495f40` says 64 cases: that count was wrong).

## DEV-064 verification at `c352f89` (history)

Tested revision `c352f895b8896ee57d1feb0680b34a366091a08d0079820d32296678c1d49b73`.
Design and controls: [ADR-034 D4, "Runtime packaging"](../../../adr/ADR-034-local-identity-enrolment-and-sessions.md).
Logs: excerpts of the K1 steps from the public job logs of
[deploy run 51098567110](https://github.com/Patgart/AEGIS/actions/runs/51098567110)
([amd64](logs/deploy-51098567110-amd.txt), [arm64](logs/deploy-51098567110-arm.txt)); full
accounting in [dev-064.md](../../deploy-accounting/dev-064.md). The run's raw scanner reports
(`app-k1.grype.json`, `app-k1-control.grype.json`, `app-candidate.grype.json`) and SBOMs are in
the run's `deploy-logs-ubuntu-24.04[-arm]` artifacts (retention per repository settings).

## Per image

Each image is the candidate built by the deployment suite in that run (system variant, pinned
libpq5). Image IDs are local configuration digests: a rebuild changes them.

| | linux/amd64 | linux/arm64 |
|---|---|---|
| Image ID | `sha256:85a28cb293ea83d3149c224a201ad4b9ce5d6d417f7f06fcaf7f862f491c97ae` | `sha256:09e64a1cfe6d00078e31e53d16e3f47f5b3bf6161b7e475c3399aee11c670c96` |
| Wheel | `cryptography-51.0.1-cp311-abi3-manylinux_2_34_x86_64.whl` | `cryptography-51.0.1-cp311-abi3-manylinux_2_34_aarch64.whl` |
| Wheel SHA-256 (admitted by the lock and DR-19 pins) | `17805e0fa1d90997b0841d4091e7f96b333af9ad5807f6dfee3ea2e630f5ed54` | `5aab91224c3816f77309554a2ffa0d00df12c335fee028e17d448678a2bd71c3` |
| Native module SHA-256 (`_rust.abi3.so`) | `a4293d463889c7d16c69908e36d32a3ee2c983cfe76eb24ff207bdf9a1a3d424` | `55a2172f3e1f53a30b53b4a9ca603ac81859e6bebc56ef323c9b6c7a02399d50` |
| Loaded K1 | cryptography 51.0.1 | cryptography 51.0.1 |
| Bundled OpenSSL (K1 component) | OpenSSL 4.1.1 1 Dec 2026 | OpenSSL 4.1.1 1 Dec 2026 |
| System OpenSSL (Python `ssl`, Debian libssl; not K1) | OpenSSL 3.5.10 1 Dec 2026 | OpenSSL 3.5.10 1 Dec 2026 |
| Re-derivation in the image | 7/7 PASS as uid 10001 (read-only, no capabilities, no network) | 7/7 PASS |
| Notices in the image | `apidev.notices --check` PASS, digest `36f73f88c8f1…` | same |

Same on both: Grype 0.122.1, database built 2026-12-22T06:20:55Z, schema v6.1.11.

## Results (both architectures)

- **Binding:** build stage `PASS exactly one cryptography wheel`, `PASS wheel SHA-256 is admitted by the hash-locked requirements`.
- **Merge:** `merge` and `included` PASS; strict CycloneDX 1.6 schema PASS for the record, the K1-merged SBOM and the candidate SBOM; the candidate SBOM still carries the component and the dependency (`included` after the frontend merge).
- **Scan of the merged SBOM:** 262 matches. The bundled OpenSSL 4.1.1 has **no** match in this database; the two `openssl` matches listed are the Debian package 3.5.10 (Medium, wont-fix), not the K1 component (the summary line filters by name only). No match on `cryptography`, `cffi` or `pycparser`. App-image and app-candidate gates: ok (0 fixable Critical/High, 0 without disposition).
- **Positive control:** OpenSSL component at 3.0.0 → 83 matches (e.g. CVE-2022-0778 High), `scanned` PASS, gate fails as expected.
- **Unrecognised control:** same component without CPE and package URL → 0 matches, `scanned` fails as expected.
- **Missing / inconsistent:** record with another OpenSSL version, native-module digest or machine → `observe` fails; SBOM without the catalogued wheel or with wheel 51.0.0 → `merge` fails; merged SBOM without the component or without the dependency → `included` fails.
- **Image-specific dispositions:** synthetic High on the K1 OpenSSL with a disposition for this image ID passes; the same disposition with another image ID (rebuild), the artifact without an image scope, or a libpq5-scoped disposition fails (out of scope, gate exit 1).

## Not covered

- Release builds (`build-release.sh`) do not yet publish the K1-merged SBOM; release SBOM publication is WP-010.
- Grype's view of the bundled OpenSSL relies on the CPE/purl of the explicit component; if a future Syft release catalogues it itself, `merge` refuses (since F-069 by bom-ref, purl or CPE) and the integration needs review.
