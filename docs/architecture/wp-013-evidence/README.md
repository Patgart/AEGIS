# WP-013 assessment result and evidence replay (COORD-20261223-PO-009, DEV-082; revision 2 COORD-20261223-PO-013, DEV-085; revision 3 COORD-20261224-PO-002, DEV-087)

Offline, synthetic, standard library only. Supports
[WP-013-assessment-evidence-design.md](../WP-013-assessment-evidence-design.md). No schema,
product code, API, dependency, DNS query, network traffic, live target or real data. Assets are
synthetic WP-011 identities under reserved example domains; evidence is hand-written.

- `assessment_model.py`: the reference model, covering the following. Weakening flags exist
  only for the counterexample check.
  - the result contract `aegis.assessment.v2` and the evidence contract `aegis.evidence.dns.v1`
    (evidence as received bytes);
  - the strict canonical form (no floats or coercion) and SHA-256 ids;
  - safe validation before field use, isolation of later, unrelated and unreadable records,
    and deterministic invalid ties (F-083);
  - the state rules of three illustrative passive checks (freshness per check version) and one
    active check;
  - required perspectives, coverage and confidence (DEC-064 A-1 to A-4);
  - a findings ledger: historical and duplicate results change nothing, only a current, fully
    covered PASS resolves, prolonged uncertainty flags unverified (F-084, A-4, A-6);
  - frozen input references and replay (A-8);
  - access and redaction, with unavailable evidence explicit (A-7), and opaque handles
    instead of result ids for viewers without evidence.view (DEC-065 A-7b).
- `replay_fixtures.py`: 45 replay fixtures, 14 finding sequences, 5 replay cases and 9 access
  cases, each with its requirement references and hand-written expectation.
- `golden.json`: the result ids recorded from the model (`--record`), re-recorded for
  revision 2. They are compared exactly.
- `check_replay.py`: checks the following, and writes [replay-matrix.md](replay-matrix.md) with
  `--markdown`:
  - the fixtures, golden ids and an independent re-derivation of every id;
  - the eight states;
  - the properties D, R, I, F, P, C and A;
  - 23 counterexamples;
  - the hash-seed comparison, with a control that the seed takes effect (F-085).
- `po013_probe.py`: the PO-013 reproductions (F-083, F-084) against any extracted tree.
- `logs/`: recorded output: `check-replay.txt`, `po013-probe.txt` and
  `po013-probe-before.txt` (the DEV-082 tree at `a300541`), and the F-085 evidence
  `f085-before.txt` and `f085-after.txt` (seed control and output encodings for the WP-011,
  WP-012 and WP-013 scripts).

Every script writes UTF-8 whatever the console or locale default (F-085).

Commands (repository root; Python 3.10+):

```
python3 -I -B docs/architecture/wp-013-evidence/check_replay.py
python3 -I -B docs/architecture/wp-013-evidence/check_replay.py --markdown > docs/architecture/wp-013-evidence/replay-matrix.md
python3 -I -B docs/architecture/wp-013-evidence/po013_probe.py
mkdir /tmp/before013 && git archive a300541 docs/architecture | tar -x -C /tmp/before013
python3 -I -B docs/architecture/wp-013-evidence/po013_probe.py /tmp/before013
```

Results for DEV-087 ([log](logs/check-replay.txt)):
- 45/45 fixtures, with result ids equal to `golden.json` and to an independent re-derivation.
- 8/8 states produced; 14 finding sequences, 5 replay cases and 9 access cases as expected.
- Properties: 0 failures (22,764 finding sequences against an oracle, 224 historical
  evaluations, 8 noise records per fixture).
- 23/23 counterexamples detected (DEC-065 A-7b added `result_id_in_summary` and
  `handle_from_digest`; AC-08 now expects `not-confirmable`, AC-09 is the restricted-view
  fixture).
- The seed control is effective; result ids identical under `PYTHONHASHSEED` 0 and 1.

The DEV-082 tree at `a300541` ([log](logs/po013-probe-before.txt)) changed the reason and id
when two invalid records were reversed, let a later malformed record change a PASS, raised
`AttributeError` for `Evidence(None)`, and resolved an open finding with an earlier PASS, a PASS
plus timeout and a single-perspective PASS.

Limits: a specification aid only. It has no DNS client or DNSSEC, no real check catalogue, no
storage, retention, jobs or scoring.
