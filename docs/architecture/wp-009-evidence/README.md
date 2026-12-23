# WP-009 discovery evidence (COORD-20261222-PO-015, F-070 correction COORD-20261222-PO-018, F-071/F-072 correction COORD-20261222-PO-022, F-072 reopened COORD-20261222-PO-025, F-077 COORD-20261223-PO-003)

Offline, synthetic only. Supports [WP-009-backup-discovery.md](../WP-009-backup-discovery.md).
No archive, dump, key ring, real data, key operation or restore is involved.

- `manifests/*.json`: 39 synthetic backup set manifests in the proposed `aegis-backup/1` shape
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
- `f072_kinds_mutations.py` (DEV-073, PO-025): 22 mutations, each applied to all three kinds
  (`restored-ok`, `database-restored-ok`, `configuration-restored-ok`), 66 cases plus the three
  bases, each run three times: impossible calendar instants, empty, nil and non-canonical ids,
  incomplete or padded digests, malformed or different release image and manifest digest,
  changed recipient policy, failed or over-limit decryption and its output disposal, off-host
  operator record unavailable or different, local record different or absent. With
  `--legacy OLD_CHECKER OLD_MANIFEST_DIR` it applies the same mutations to the DEV-069 shape and
  prints the old checker's outcomes.
- `f077_count_mutations.py` (DEV-077, PO-003): 31 mutations of the decryption counts, each
  applied to all three kinds (93 cases, each run three times, plus the three bases): the PO's
  probes (bytes, limit) = (-1, 100), (-1, -1), (0, 0); exact limit and trusted budget
  (accepted); overflow by one byte with output kept or discarded; limit zero, negative or above
  the budget; bytes zero, negative, not whole tar records, one record more or less, members
  larger than the plaintext; manifest.json size zero, negative, above its bound, at its bound
  (accepted), inconsistent; wrong types and a missing field; exit 1 or killed with output kept
  or discarded, output streamed onward or discarded after success. `--legacy` as for the kinds
  mutations.
- `e1-age/`: E1 (age v1.4.0) dependency decision evidence: provenance log and a disposable probe
  ([README](e1-age/README.md)); historical evaluation. age is selected by the human owner (COORD-20261223-PO-004) but not installed; see discovery section 4.4.1.
- `logs/`: outputs recorded for DEV-077 (`check-manifests.txt`, `f070-mutations.txt`,
  `f071-f072-mutations.txt`, `f072-kinds-mutations.txt`, `f077-count-mutations.txt`,
  `f077-count-legacy-1929cb6.txt`); for DEV-073 (`check-manifests.txt`, `f070-mutations.txt`,
  `f071-f072-mutations.txt`, `f072-kinds-mutations.txt`, `f072-kinds-legacy-010495e.txt`);
  earlier ones for DEV-069 (`check-manifests.txt`, `f070-mutations.txt`,
  `f071-f072-mutations.txt`, `f071-f072-legacy.txt`) and DEV-067 (`f070-legacy.txt`).

Commands (repository root; Python 3.9+ standard library):

```
python3 -I -B docs/architecture/wp-009-evidence/check_manifests.py
python3 -I -B docs/architecture/wp-009-evidence/f070_mutations.py
python3 -I -B docs/architecture/wp-009-evidence/f071_f072_mutations.py
python3 -I -B docs/architecture/wp-009-evidence/f072_kinds_mutations.py
python3 -I -B docs/architecture/wp-009-evidence/f077_count_mutations.py
# F-077 (PO-003) old outcomes, checker and manifests of the DEV-075 submission
mkdir -p /tmp/old077 && git archive 1929cb6 docs/architecture/wp-009-evidence | tar -x -C /tmp/old077
O=/tmp/old077/docs/architecture/wp-009-evidence
python3 -I -B docs/architecture/wp-009-evidence/f077_count_mutations.py --legacy $O/check_manifests.py $O/manifests
# F-072 (PO-025) old outcomes, checker and manifests of the DEV-069 submission
mkdir -p /tmp/old009 && git archive 010495e docs/architecture/wp-009-evidence | tar -x -C /tmp/old009
O=/tmp/old009/docs/architecture/wp-009-evidence
python3 -I -B docs/architecture/wp-009-evidence/f072_kinds_mutations.py --legacy $O/check_manifests.py $O/manifests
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

Results ([logs/](logs/)), DEV-077: 39/39 manifests (every manifest now records
`manifest_bytes` and the byte count of the canonical tar; outcomes unchanged); 93/93 count
mutations; 69/69 kinds mutations, 42/42 F-071/F-072 cases and 27/27 F-070 mutations unchanged.
The DEV-073 checker (submission 1929cb6) accepted 45 of the 93 cases at both stages, among them
the PO's three probes in every kind; the fields it did not know (`manifest_bytes`) account for
15 of them. CI runs the five commands.

Earlier results, DEV-073: 39/39 manifests (four new: off-host record unavailable,
records in conflict, failed decryption with output discarded, and with output retained);
69/69 kinds mutations; 42/42 F-071/F-072 cases and 27/27 F-070 mutations unchanged. The DEV-069
checker returned `ok` at both stages for 19 of the 22 mutations in every kind (57 old false
passes); the remaining three were already refused, by other rules (upper-case set id
`format-unsupported`, short digest `archive-incomplete`, time 24:00:00 `inconsistent-set`).
CI runs the four commands.

Earlier results, DEV-069: 35/35 manifests as expected per stage (preflight `ok` for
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
