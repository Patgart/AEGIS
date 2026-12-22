# K1 in the product runtime image (DEV-064, COORD-20261222-PO-014)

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
- Grype's view of the bundled OpenSSL relies on the CPE/purl of the explicit component; if a future Syft release catalogues it itself, `merge` will refuse the duplicate only by bom-ref, so a second `openssl` component would need review (named in the handoff).
