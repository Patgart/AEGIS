# WP-009 discovery evidence (COORD-20261222-PO-015, F-070 correction COORD-20261222-PO-018)

Offline, synthetic only. Supports [WP-009-backup-discovery.md](../WP-009-backup-discovery.md).
No archive, dump, key ring, real data, key operation or restore is involved.

- `manifests/*.json`: 23 synthetic backup set manifests in the proposed `aegis-backup/1` shape
  (discovery section 4.3). Every installation id, digest, key id and recipient policy is
  synthetic (digests are SHA-256 of fixed `synthetic:` strings). Each names the case it models
  (test plan T-1 to T-14) and the expected outcome. `observed` stands in for what a restore reads
  from the authenticated container (member list as found, dump facts, the ring found in
  `keyring.tar`); `post_restore` for what the fresh-install verification measures (R11).
- `check_manifests.py`: applies rules R1 to R11 to each manifest. Completeness is checked against
  the members the backup kind requires, never against the manifest's own list.
- `f070_mutations.py`: 27 deterministic mutations of `full-ok.json` (the four F-070
  reproductions first), each run three times and required to give one stated refusal. With
  `--legacy OLD_CHECKER OLD_FULL_OK` it applies the four F-070 mutations to the first
  submission's shape and prints the old checker's results.
- `logs/`: outputs recorded for DEV-067.

Commands (repository root; Python 3.9+ standard library):

```
python3 -I -B docs/architecture/wp-009-evidence/check_manifests.py
python3 -I -B docs/architecture/wp-009-evidence/f070_mutations.py
# legacy demonstration, old files from the DEV-065 submission
R=f6e2a1e5c3e207629197a90886a47505af2eb4259913b6124d3a97958643fd92
git show $R:docs/architecture/wp-009-evidence/check_manifests.py > /tmp/old-check.py
git show $R:docs/architecture/wp-009-evidence/manifests/full-ok.json > /tmp/old-full-ok.json
python3 -I -B docs/architecture/wp-009-evidence/f070_mutations.py --legacy /tmp/old-check.py /tmp/old-full-ok.json
```

Results ([logs/](logs/)): 23/23 manifests as expected (7 accepted: `full-ok`, `declared-lost`,
`older-release`, `database-ok`, `configuration-ok`, `active-and-historical-ok`, `restored-ok`;
16 refused); 27/27 mutations refused as stated; the old checker returned `ok` for all four F-070
reproductions (false passes) while still passing its own 13 manifests. CI runs both commands
(`backend checks`, step "WP-009 backup manifest rules").

Limits: the checker proves only that the proposed rules distinguish the synthetic cases. It does
not read archives, dumps or key rings, and the consistency prerequisites and `post_restore`
values are modelled, not measured. No backup, restore, encryption, timing or size was measured.
