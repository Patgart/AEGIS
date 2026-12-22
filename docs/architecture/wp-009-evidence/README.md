# WP-009 discovery evidence (COORD-20261222-PO-015)

Offline, synthetic only. Supports [WP-009-backup-discovery.md](../WP-009-backup-discovery.md).

- `manifests/*.json`: 13 synthetic backup manifests in the proposed `aegis-backup/1` shape
  (section 4.3 of the discovery). Every installation id, digest, key id and recipient is
  synthetic (digests are SHA-256 of fixed `synthetic:` strings); no archive exists behind them.
  Each names the case it models (T-1 to T-10 of the test plan) and the expected outcome. The
  `observed` section stands in for what a restore would read from the decrypted members.
- `check_manifests.py`: applies the proposed rules R1 to R8 to each manifest.
  Run from the repository root: `python3 -I -B docs/architecture/wp-009-evidence/check_manifests.py`
  Result at submission: 13/13 manifests as expected (3 accepted, 10 refused, one per refusal
  class plus a truncated variant). Not product code and not a design approval.

Limits: the checker proves only that the proposed rules distinguish the synthetic cases; it does
not read archives, dumps or key rings, and no backup, restore, encryption, timing or size was
measured. No mutation controls were run for this checker.
