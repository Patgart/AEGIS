# WP-013 assessment result and evidence replay (COORD-20261223-PO-009, DEV-082)

Offline, synthetic, standard library only. Supports
[WP-013-assessment-evidence-design.md](../WP-013-assessment-evidence-design.md). No schema,
product code, API, dependency, DNS query, network traffic, live target or real data. Assets are
synthetic WP-011 identities under reserved example domains; evidence is hand-written.

- `assessment_model.py`: the reference model, covering the following. Weakening flags exist
  only for the counterexample check.
  - the result contract `aegis.assessment.v1` and the evidence contract `aegis.evidence.dns.v1`;
  - canonical JSON and SHA-256 ids;
  - evidence selection by `as_of`;
  - the state rules of three illustrative passive checks and one active check;
  - perspectives and confidence;
  - findings;
  - access and redaction.
- `replay_fixtures.py`: 25 replay fixtures, 5 finding sequences and 5 access cases, each with
  its requirement references and hand-written expectation.
- `golden.json`: the result ids recorded from the model (`--record`). They are compared exactly.
- `check_replay.py`: checks the following, and writes [replay-matrix.md](replay-matrix.md) with
  `--markdown`:
  - the fixtures, golden ids and an independent re-derivation of every id;
  - the eight states;
  - the properties D, R, F and A;
  - 12 counterexamples;
  - the hash-seed comparison.
- `logs/check-replay.txt`: recorded output.

Commands (repository root; Python 3.10+):

```
python3 -I -B docs/architecture/wp-013-evidence/check_replay.py
python3 -I -B docs/architecture/wp-013-evidence/check_replay.py --markdown > docs/architecture/wp-013-evidence/replay-matrix.md
```

Results for DEV-082 ([log](logs/check-replay.txt)):
- 25/25 fixtures, with result ids equal to `golden.json` and to an independent re-derivation.
- 8/8 states produced.
- Properties: 0 failures.
- 12/12 counterexamples detected.
- Result ids identical under `PYTHONHASHSEED` 0 and 1.

Limits: a specification aid only. It has no DNS client or DNSSEC, no real check catalogue, no
storage, retention, jobs or scoring.
