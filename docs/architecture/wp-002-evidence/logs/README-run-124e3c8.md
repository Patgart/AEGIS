# WP-002 compact deployment evidence at `124e3c8`

These logs are extracted from the GitHub Actions deploy run
[49861986940](https://github.com/Patgart/AEGIS/actions/runs/49861986940) at
`124e3c89687848c78fd19928c0039dec05b782f9ede9c29e4ee203bb55bd17df` (COORD-20261216-DEV-017).
They are the per-section logs that the suite writes and the workflow prints, with the runner
timestamps removed. Throwaway keys passed to one-shot test containers are replaced with
`<redacted>`, and the disposable test signing key fingerprint is omitted.

| Directory | Job |
|---|---|
| `run-124e3c8-arm64/` | 153649286120, attempt 1 (`ubuntu-24.04-arm`) |
| `run-124e3c8-amd64/` | 153663655699, attempt 2 (`ubuntu-24.04`) |

Attempt 1 of the amd64 job (153649287073) hit Docker Hub's anonymous pull rate limit in section 95.
Every pull refusal there failed closed with exit 5. Its summary is kept in
`run-124e3c8-amd64/attempt1-rate-limited.summary.txt`. The job was re-run without changes.

| File | Content |
|---|---|
| `summary.txt` | Matched and mismatched steps per section, and every mismatch |
| `15-release-verification.log` | Signed-package refusals, absent and wrong digest refusals with traced Compose pulls, registration |
| `65-non-atomic-failure-and-recovery.log` | Recover refused by its pull preflight (pin removed, registry blocked) with the journal unchanged, then recovery |
| `69-resolve-preflight.log` | F-022: interrupted update, resolve refused for a missing target-only pin and a missing shared pin with no state-changing call, then resume |
| `95-clean-host-official-images.log` | Clean host: Compose pulls, cache-only restart, update and start refusals without the registry, index and platform manifest digests |
| `90-sbom-and-scan.excerpt.log` | Scanner version and database build time, gate results per image, SQLite shell check on the shipping app image |
