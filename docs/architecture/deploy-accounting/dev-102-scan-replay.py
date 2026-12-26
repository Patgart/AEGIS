# SPDX-License-Identifier: AGPL-3.0-only
"""DEV-102 (F-105, DEC-081/084) negative replays of the development scan comparison.

Usage: dev-102-scan-replay.py <repo> <amd64 scan job log> <arm64 scan job log> [<older amd64> <older arm64>]

Reads section 90 of each hosted scan job log (as deploy_cases.job_log does), rebuilds the four
failure records with development_scan.records and compares them with the committed
development_scan.json: unchanged evidence must be accepted; a changed, missing or additional
Critical/High row, a changed summary, a missing scan and an unrelated extra failure must be
refused. Older logs (the run before the dispositions) must be refused too. In memory only."""

import json
import runpy
import sys
from pathlib import Path

repo = Path(sys.argv[1])
dc = runpy.run_path(str(repo / ".github/ci/deploy_cases.py"))
ds = runpy.run_path(str(repo / ".github/ci/development_scan.py"))
baseline = json.loads((repo / ".github/ci/development_scan.json").read_text())
ROW = ("High ", "Critical ")
SYNTHETIC = "High       CVE-2099-0001        libsynthetic 1 type=deb fix=not-fixed disposition=MISSING"


def found_from(lines, platform):
    return ds["records"](lines, platform)


def rebuild(found, label, mutate, platform):
    prefix, _, block = found[label]
    block = mutate(list(block))
    out = dict(found)
    out[label] = (prefix, ds["fingerprint"](block, platform), block)
    return out


def verdict(found, platform, failures=None):
    failures = [v[0] for v in found.values()] if failures is None else failures
    try:
        ds["compare"](found, baseline[platform], failures)
        return "accepted"
    except ValueError as exc:
        return f"refused ({exc})"


def first_row(block):
    return next(i for i, s in enumerate(block) if s.startswith(ROW))


def main():
    pairs = [(sys.argv[2], "linux/amd64"), (sys.argv[3], "linux/arm64")]
    for path, platform in pairs:
        _, _, _, sections = dc["job_log"](path)
        found = found_from(sections["90-sbom-and-scan"], platform)
        print(f"{platform} unchanged: {verdict(found, platform)}")
        for label in ("app-image", "app-candidate", "image-db"):

            def changed(b):
                i = next(i for i, s in enumerate(b) if "CVE-2026-159452" in s)
                b[i] = (
                    b[i].replace("disposition=not-applicable", "disposition=MISSING")
                    if "not-applicable" in b[i]
                    else b[i].replace("3.46.1-7+deb13u2", "3.46.1-7+deb13u3")
                )
                return b

            def missing(b):
                del b[first_row(b)]
                return b

            def additional(b):
                b.insert(first_row(b), SYNTHETIC)
                return b

            def duplicated(b):
                i = first_row(b)
                b.insert(i, b[i])
                return b

            def summary(b):
                i = next(i for i, s in enumerate(b) if s.startswith("fixable Critical/High: "))
                b[i] = b[i].replace("without in-scope disposition: ", "without in-scope disposition: 1")
                return b

            for name, fn in (
                ("changed row", changed),
                ("missing row", missing),
                ("additional row", additional),
                ("duplicated row", duplicated),
                ("changed summary", summary),
            ):
                print(f"{platform} {label} {name}: {verdict(rebuild(found, label, fn, platform), platform)}")
        less = {k: v for k, v in found.items() if k != "image-proxy"}
        print(f"{platform} missing scan (image-proxy): {verdict(less, platform)}")
        print(
            f"{platform} unrelated extra failure: "
            f"{verdict(found, platform, [v[0] for v in found.values()] + ['unrelated'])}"
        )
    for path, platform in zip(sys.argv[4:6], ("linux/amd64", "linux/arm64")):
        _, _, _, sections = dc["job_log"](path)
        print(
            f"{platform} older run without the dispositions: "
            f"{verdict(found_from(sections['90-sbom-and-scan'], platform), platform)}"
        )


if __name__ == "__main__":
    main()
