# SPDX-License-Identifier: AGPL-3.0-only
"""PO-007 regressions (DEV-090): the reproductions of F-089 and F-090 exactly as the PO ran
them, against a given job_model.py. Standard library only; exit 0 when every check holds.

    python3 -I -B po007_regressions.py                 # the corrected model next to this file
    python3 -I -B po007_regressions.py --model OLD.py  # e.g. the DEV-088 model (8b031cd): fails
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def load(path: Path):
    spec = importlib.util.spec_from_file_location("job_model_under_test", path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["job_model_under_test"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def queued(st) -> int:
    return sum(j.status == "queued" for j in st.jobs.values())


def f089(m, variant: str) -> tuple[bool, str]:
    """Store({}): submit and claim one job at tick 0, fill four queue slots with distinct keys,
    then a transient commit at tick 1 or the reconciliation at LEASE."""
    st = m.Store({})
    st.submit(0, "a.example", "k0")
    token = st.claim("J1", 0)
    answers = [st.submit(0, f"t{i}.example", f"k{i}")[0] for i in range(1, 5)]
    if variant == "transient commit at 1":
        st.commit("J1", token, 1, "transient")
    else:
        st.reconcile(m.LEASE, m.Broker())
    n = queued(st)
    ok = n <= m.QUEUE_BOUND and all(a in ("created", "queue-full") for a in answers)
    return ok, f"answers {answers}; queued {n} (bound {m.QUEUE_BOUND})"


def f090(m) -> tuple[bool, str]:
    """Claim 30 ticks of work at 0, revoke at 1, renew at ticks 1 to 15, commit at 16."""
    st = m.Store({})
    st.submit(0, "a.example", "k1", work=30)
    token = st.claim("J1", 0)
    st.revoked["a.example"] = 1
    renewals = [st.renew("J1", token, t) for t in range(1, 16)]
    status_15 = st.jobs["J1"].status
    commit = st.commit("J1", token, 16, "ok")
    continued = renewals.count("continue")
    ok = continued == 0 and status_15 not in ("running", "cancelling") and not st.results
    return ok, (
        f"renewals continue {continued}/15 (first: {renewals[0]}); status after renewals "
        f"{status_15}; commit at 16 {commit}; results {len(st.results)}"
    )


def main(argv: list[str]) -> int:
    path = (
        Path(argv[argv.index("--model") + 1])
        if "--model" in argv
        else Path(__file__).with_name("job_model.py")
    )
    m = load(path)
    ok_all = True
    for name, (ok, seen) in (
        ("F-089 transient commit at 1", f089(m, "transient commit at 1")),
        ("F-089 lease expiry at LEASE", f089(m, "lease expiry")),
        ("F-090 renew after revocation", f090(m)),
    ):
        ok_all &= ok
        print(f"{'PASS' if ok else 'FAIL'} {name}: {seen}")
    print(f"PO-007 regressions: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
