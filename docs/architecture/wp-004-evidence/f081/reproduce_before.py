# SPDX-License-Identifier: AGPL-3.0-only
"""F-081 before reproduction: run retention_and_cap() of a given (legacy) throttle-admission.py so
that its address spray crosses a real 15-minute boundary.

Usage: python3 -I reproduce_before.py <DSN of a disposable database> <path of the probe to load>
Waits until 3 s before the next boundary of the 15-minute grid aligned to the epoch.
Legacy probe:
  git show 06eed6f:docs/architecture/wp-004-evidence/probes/throttle-admission.py
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import time

dsn, path = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("legacy_probe", path)
mod = importlib.util.module_from_spec(spec)
sys.modules["legacy_probe"] = mod
spec.loader.exec_module(mod)
now = time.time()
boundary = (int(now) // 900 + 1) * 900
time.sleep(max(0.0, boundary - 3 - now))
print("boundary", dt.datetime.fromtimestamp(boundary, dt.UTC).isoformat())
t0 = dt.datetime.now(dt.UTC)
ok, summary = mod.retention_and_cap(dsn)
t1 = dt.datetime.now(dt.UTC)
verdict = "PASS" if ok else "FAIL"
print(f"{t0:%H:%M:%S.%f}..{t1:%H:%M:%S.%f} {verdict} retention and address cap:", summary)
