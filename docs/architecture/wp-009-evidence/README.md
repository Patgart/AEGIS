# WP-009 discovery evidence (COORD-20261222-PO-015, F-070 correction COORD-20261222-PO-018, F-071/F-072 correction COORD-20261222-PO-022)

Offline, synthetic only. Supports [WP-009-backup-discovery.md](../WP-009-backup-discovery.md).
No archive, dump, key ring, real data, key operation or restore is involved.

- `manifests/*.json`: 35 synthetic backup set manifests in the proposed `aegis-backup/1` shape
  (discovery section 4.3). Every installation id, digest, key id and recipient policy is
  synthetic (digests are SHA-256 of fixed `synthetic:` strings). Each names the case it models
  (test plan T-1 to T-18) and the expected outcome per stage (`preflight`, `cutover`).
  `observed` stands in for what a restore reads from the authenticated container (member list
  as found, dump facts, the ring found in `keyring.tar`, the archive digest); `operator_record`
  for the protected operator record kept outside the archive (D11, R0); `target` for the restore
  target's state (D10, R10); `post_restore` for what the fresh-install verification measures on
  the target (R11, including the measured cluster roles and their local and network access).
- `check_manifests.py`: applies rules R0 to R10 (preflight) and R0 to R11 (cutover) to each
  manifest. Completeness is checked against the members the backup kind requires, never against
  the manifest's own list. Missing R11 evidence never authorises cutover.
- `f070_mutations.py`: 27 deterministic mutations of `full-ok.json` (the four F-070
  reproductions first), each run three times and required to give one stated refusal. With
  `--legacy OLD_CHECKER OLD_FULL_OK` it applies the four F-070 mutations to the first
  submission's shape and prints the old checker's results.
- `f071_f072_mutations.py`: 41 deterministic mutations of `restored-ok.json` with the outcome
  per stage (the PO's seven F-071/F-072 reproductions first), each run three times. With
  `--legacy OLD_CHECKER OLD_RESTORED_OK` it applies the seven reproductions to the DEV-067 shape
  and prints the old checker's results.
- `e1-age/`: E1 (age v1.4.0) dependency decision evidence: provenance log and a disposable probe
  ([README](e1-age/README.md)). No adoption.
- `logs/`: outputs recorded for DEV-069 (`check-manifests.txt`, `f070-mutations.txt`,
  `f071-f072-mutations.txt`, `f071-f072-legacy.txt`) and DEV-067 (`f070-legacy.txt`).

Commands (repository root; Python 3.9+ standard library):

```
python3 -I -B docs/architecture/wp-009-evidence/check_manifests.py
python3 -I -B docs/architecture/wp-009-evidence/f070_mutations.py
python3 -I -B docs/architecture/wp-009-evidence/f071_f072_mutations.py
# F-071/F-072 old outcomes, files from the DEV-067 submission
R=c636a21ee58a905b5b4121d0038b5d1d10548efb3007de78eab339715298ef39
git show $R:docs/architecture/wp-009-evidence/check_manifests.py > /tmp/old-check-067.py
git show $R:docs/architecture/wp-009-evidence/manifests/restored-ok.json > /tmp/old-restored-ok.json
python3 -I -B docs/architecture/wp-009-evidence/f071_f072_mutations.py --legacy /tmp/old-check-067.py /tmp/old-restored-ok.json
# F-070 legacy demonstration, old files from the DEV-065 submission
R=f6e2a1e5c3e207629197a90886a47505af2eb4259913b6124d3a97958643fd92
git show $R:docs/architecture/wp-009-evidence/check_manifests.py > /tmp/old-check.py
git show $R:docs/architecture/wp-009-evidence/manifests/full-ok.json > /tmp/old-full-ok.json
python3 -I -B docs/architecture/wp-009-evidence/f070_mutations.py --legacy /tmp/old-check.py /tmp/old-full-ok.json
```

Results ([logs/](logs/)), DEV-069: 35/35 manifests as expected per stage (preflight `ok` for
19 and refused for 16; cutover `ok` for 4: `restored-ok`, `older-release-restored`,
`database-restored-ok`, `configuration-restored-ok`, i.e. all three kinds and a valid older set;
7 preflight-`ok` sets without R11 evidence give cutover `verification-missing`, 8 are refused by
R11); 42/42 F-071/F-072 cases (base plus 41);
27/27 F-070 mutations. Old outcomes of the DEV-067 checker for the seven PO reproductions:
`acl-mismatch` for the valid bootstrap role (F-071) and `ok` for all six F-072 cases.
DEV-067 results: 23/23, 27/27; the first submission's checker returned `ok` for all four F-070
reproductions. CI runs the three commands (`backend checks`, step "WP-009 backup manifest
rules").

Limits: the checker proves only that the proposed rules distinguish the synthetic cases. It does
not read archives, dumps or key rings, and the consistency prerequisites and observations, the
operator record, the target state and `post_restore` values (roles, access) are modelled, not
measured. No backup, restore, encryption, timing or size was measured.
