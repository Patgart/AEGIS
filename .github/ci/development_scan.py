# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-081. Classify completed development runs only. Never change SEC-009 evidence."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys

LABELS = ("app-image", "app-candidate", "image-db", "image-proxy")
SECTION = "90-sbom-and-scan"
PREFIX = SECTION + ": exit=1 expected==0 :: "
FAIL = "--- exit=1 expected==0 MISMATCH"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fingerprint(block, platform):
    artifact, = [s for s in block if s.startswith("artifact: ")]
    require(artifact.endswith(" platform: " + platform), "Unexpected architecture")
    db, = [json.loads(s[10:]) for s in block if s.startswith("grype db: ")]
    require(db["valid"] is True and db["built"] and db["schemaVersion"], "Invalid database")
    summary, = [s for s in block if s.startswith("fixable Critical/High: ")]
    rows = sorted(" ".join(s.split()) for s in block if s.startswith(("High ", "Critical ")))
    require(rows, "Missing findings")
    # Per-build image IDs vary. Keep the immutable base digest, libpq pin and platform.
    artifact = re.sub(r";image=sha256:[0-9a-f]{64}(?= platform: )", "", artifact)
    digest = hashlib.sha256("\n".join(rows).encode()).hexdigest()
    return dict(artifact=artifact, summary=summary, count=len(rows), sha256=digest)


def records(lines, platform):
    result = {}
    cmd = None
    for i, line in enumerate(lines):
        if line.startswith("--- [") and "] $ " in line:
            cmd = line.split("] $ ", 1)[1]
            start = i + 1
        if line.startswith("--- exit="):
            if line.endswith(" MISMATCH"):
                require(cmd and line == FAIL, "Unexpected deployment failure")
                args = cmd.split()
                label = Path(args[2]).name.removesuffix(".grype.json")
                require(label in LABELS and label not in result, "Unknown or duplicate scan")
                require(args[0] == "python3" and args[1].endswith("/deploy/security/check-scan.py")
                        and args[2].endswith("/" + label + ".grype.json")
                        and args[3].endswith("/deploy/security/vulnerability-dispositions.json")
                        and args[5:7] == [platform, "system"], "Unexpected scan command")
                block = lines[start:i]
                require("artifact: " + args[4] + " platform: " + platform in block, "Wrong artifact")
                result[label] = (PREFIX + cmd, fingerprint(block, platform), block)
            cmd = None
    return result


def compare(found, baseline, failures):
    require(set(found) == set(LABELS), "Incomplete failure set, review changed evidence")
    require(Counter(failures) == Counter(x[0] for x in found.values()), "Unrelated suite failure")
    for label, (_, signature, _) in found.items():
        require(signature == baseline[label], "Changed scan evidence for " + label)


def validate_report(scan, block):
    def item(match):
        v, a = match["vulnerability"], match["artifact"]
        state = (v.get("fix") or {}).get("state", "unknown")
        return f"{v['severity']} {v['id']} {a['name']} {a['version']} type={a.get('type')} fix={state}"

    raw = Counter(item(m) for m in scan["matches"] if m["vulnerability"]["severity"] in ("Critical", "High"))
    logged = Counter(" ".join(s.split(" disposition=")[0].split())
                     for s in block if s.startswith(("High ", "Critical ")))
    require(raw and raw == logged, "Raw scan differs from gate output")


def main():
    root = Path(os.environ["RUNNER_TEMP"])
    logs = root / "deploy-logs"
    platform = {"X64": "linux/amd64", "ARM64": "linux/arm64"}[os.environ["RUNNER_ARCH"]]
    require(os.environ["GITHUB_EVENT_NAME"] == "pull_request"
            and os.environ["GITHUB_BASE_REF"] == "claude/project-thread-phgq1p"
            and re.fullmatch(r"ci/wp-004-delivery|(?:feature|fix)/[Ww][Pp]-004-[a-z0-9-]+",
                             os.environ["GITHUB_HEAD_REF"]), "Strict release policy")
    failures = (logs / "expectations.txt").read_text().splitlines()
    end = ["done: logs in " + str(logs), "EXPECTATION MISMATCHES:", *failures]
    require((root / "console.txt").read_text(errors="replace").splitlines()[-len(end):] == end,
            "Incomplete deployment suite")
    summary = (logs / "summary.txt").read_text().splitlines()
    require(summary[-1].startswith("99-teardown ") and sum(
        int(re.search(r"mismatch=(\d+)", row)[1]) for row in summary) == len(failures),
        "Incomplete or inconsistent accounting")
    found = records((logs / (SECTION + ".log")).read_text(errors="replace").splitlines(), platform)
    compare(found, json.loads(Path(__file__).with_suffix(".json").read_text())[platform], failures)
    for label, (_, _, block) in found.items():
        require(json.loads((logs / (label + ".cdx.json")).read_text())["components"], "Missing SBOM")
        validate_report(json.loads((logs / (label + ".grype.json")).read_text()), block)
    message = (f"{platform} SEC-009 FAILED for app-image and app-candidate (F-076, WP-010), "
               "PostgreSQL and Caddy (F-018, WP-075). Exact DEC-081 development baseline only. "
               "No release clearance. See deployment artifacts.")
    print("::warning::" + message)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(message, file=out)


if __name__ == "__main__":
    main()
