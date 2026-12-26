# SPDX-License-Identifier: AGPL-3.0-only
"""F-100 (PO-001, DEC-082): positive completion evidence for each deployment group.

A group run passes only if every section log it produced holds exactly the expected cases: the
same multiset of checked steps (the command, normalised only for values shown to differ per run,
with its expected exit condition and recorded outcome, ``=0 ok`` / ``=401 ok`` / ``!0 ok`` /
``~ info`` / ``=0 MISMATCH``) and the same result lines (``14/14 browser identity checks
passed``, ``proxy peer fixture: PASS (44/44)``). A missing, empty, partial, skipped, duplicated,
substituted or differently ending case fails, as does a section log of another group. The
expected cases are committed in ``deploy-cases.json`` and generated from the logs of a reviewed
run (``write``); a change to the suite changes that file in the same reviewed diff.

Commands:
  check <group> <logs dir> <console>          compare a group's section logs with the manifest
  write <job log>...                          regenerate the manifest from GitHub job logs
  compare <monolith job log> <job log>...     case-level comparison of a grouped run with an
                                              ungrouped (monolith) run, for accounting
Standard library only, Python 3.11+, explicit UTF-8.
"""
import collections
import hashlib
import json
from pathlib import Path
import re
import sys

MANIFEST = Path(__file__).with_name("deploy-cases.json")
STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ")
GROUP_LOG = re.compile(r"^##\[group\](\d\d-[a-z0-9-]+)\.log$")
JOB_NAME = re.compile(r"Complete job name: .*\(([a-z0-9.-]+), (core|identity|scan)\)")
COMMAND = re.compile(r"^--- \[[^\]]+\] \$ (.*)$")
STATUS = re.compile(r"^--- exit=\S+ expected=(\S+) (ok|MISMATCH|info)\b")
RESULT = re.compile(r"^(?:.*\D)?(\d+)/(\d+) [a-z ]*checks passed$|^.*: PASS \((\d+)/(\d+)\)$")
# Values that legitimately differ between runs and architectures; anything else is identity.
# F-100 (PO-002): numbers are never normalised as such. An HTTP status, an exit code, a count, a
# port or an option value is part of what a step checks (``check 401`` and ``check 200`` are
# different cases). Two complete grouped runs on both architectures (runs 51890420781 and
# 51894162518, the DEV-100 runs) agree on every case without a number rule; a value that
# is shown to vary later gets a rule for its own context here, never a global one.
NORMALISE = (
    (r"/home/runner/work/_temp|/home/runner/work/AEGIS/AEGIS", "R"),      # runner paths
    (r"/tmp/[A-Za-z0-9_.-]+\.[A-Za-z0-9]{6}", "T"),                       # mktemp names
    (r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "U"),  # UUIDs
    (r"aegis_r[0-9a-f]{8}_", "aegis_rX_"),                                # restore databases
    (r"chrome-headless-shell-linux(64|-arm64)", "CHS"),                   # browser build
    (r"linux/(amd64|arm64)", "PLAT"),
    (r"sha256:[0-9a-f]{64}", "H"),
    (r"\b\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z\b", "TS"),             # recorded container start times
    (r"fd00:[0-9a-f]{1,4}:[0-9a-f]{1,4}:", "fd00:V:V:"),                  # per-run IPv6 prefix
    (r"AEGIS_IPV4_EDGE (\d{1,3}\.){3}\d{1,3}/\d{1,2}", "AEGIS_IPV4_EDGE V4"),  # per-run edge subnet (DEV-103: from the runner's route table)
    (r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{6,}\b", "X"),                         # ids and digests (with a letter)
    (r"[A-Za-z0-9+/]{43}=", "K"),                                         # pinned key (base64)
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


PROJECTS = re.compile(r"Compose projects for this run: (aegistest[0-9a-f]+) (aegistest6[0-9a-f]+)$")


def projects_of(console_lines):
    """The run's two Compose project names, from the suite's console (never guessed)."""
    for line in console_lines:
        m = PROJECTS.search(STAMP.sub("", line))
        if m:
            return m[2], m[1]  # the longer one first
    raise ValueError("the run does not name its Compose projects")


def normalise(command, projects=()):
    for name, repl in zip(projects, ("P6", "P")):
        command = command.replace(name, repl)
    for pattern, repl in NORMALISE:
        command = re.sub(pattern, repl, command)
    return command


def case_id(command, projects=()):
    return hashlib.sha256(normalise(command, projects).encode()).hexdigest()[:16]


def parse_section(lines, projects=()):
    """Cases and result lines of one section log: ([(id, outcome, label)], [result line])."""
    cases, results, command = [], [], None
    for line in lines:
        m = COMMAND.match(line)
        if m:
            command = m[1]  # output may quote step lines (a printed log): the last one is the step
            continue
        m = STATUS.match(line)
        if m:
            require(command is not None, "an outcome without a step")
            # The expected exit condition is part of the case: "=0 ok" and "=5 ok" differ.
            cases.append((case_id(command, projects), f"{m[1]} {m[2]}", normalise(command, projects)[:100]))
            command = None
            continue
        m = RESULT.match(line.strip())
        if m:
            got, want = (m[1], m[2]) if m[1] else (m[3], m[4])
            require(got == want, "result line below its total: " + line.strip()[:100])
            results.append(line.strip())  # exact: the totals are part of the evidence
    require(command is None, "the last step has no recorded outcome (interrupted section)")
    return cases, results


def compare(group, section, want, got):
    """Exact multiset equality of cases and result lines; the message names every difference."""
    problems = []
    w = collections.Counter((c[0], c[1]) for c in want["cases"])
    g = collections.Counter((c[0], c[1]) for c in got["cases"])
    labels = {(c[0], c[1]): c[2] for c in [*want["cases"], *got["cases"]]}
    for key, n in sorted((w - g).items()):
        problems.append(f"{section}: missing {n} x [{key[1]}] {labels[key]}")
    for key, n in sorted((g - w).items()):
        problems.append(f"{section}: unexpected {n} x [{key[1]}] {labels[key]}")
    wr, gr = collections.Counter(want["results"]), collections.Counter(got["results"])
    for line, n in sorted((wr - gr).items()):
        problems.append(f"{section}: missing result {n} x {line}")
    for line, n in sorted((gr - wr).items()):
        problems.append(f"{section}: unexpected result {n} x {line}")
    return problems


def check(group, manifest, section_logs, projects=()):
    """section_logs: {section: [lines]} as found in the logs directory of one group run."""
    require(group in manifest, "no expected cases for group " + repr(group))
    expected = manifest[group]
    problems = [f"{s}: section log missing" for s in expected if s not in section_logs]
    problems += [f"{s}: section log not expected in group {group}" for s in section_logs
                 if s not in expected]
    for section, want in expected.items():
        require(want["cases"], f"{group}/{section}: the manifest has no cases (refusing)")
        if section not in section_logs:
            continue
        try:
            cases, results = parse_section(section_logs[section], projects)
        except ValueError as exc:
            problems.append(f"{section}: {exc}")
            continue
        problems += compare(group, section, want, {"cases": cases, "results": results})
    require(not problems, f"{group}: case evidence differs from {MANIFEST.name}:\n  "
            + "\n  ".join(problems[:60]) + ("" if len(problems) <= 60 else f"\n  ... {len(problems)} in all"))
    return sum(len(v["cases"]) for v in expected.values()), sum(len(v["results"]) for v in expected.values())


def job_log(path):
    """(runner, group, projects, {section: [lines]}) from a GitHub job log of deploy.yml."""
    text = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    runner = group = None
    sections, current = {}, None
    for raw in text:
        line = STAMP.sub("", raw)
        m = JOB_NAME.search(line)
        if m:
            runner, group = m[1], m[2]
        m = GROUP_LOG.match(line)
        if m:
            current = sections.setdefault(m[1], [])
            continue
        if line.startswith("##[endgroup]"):
            current = None
        elif current is not None:
            current.append(line)
    sections.pop("summary", None)
    return runner, group, projects_of(text), sections


def manifest_from(paths):
    """The manifest from one job log per group (the other architecture must agree)."""
    out, seen = {}, {}
    for path in paths:
        runner, group, projects, sections = job_log(path)
        require(group, f"{path}: not a grouped deployment job log")
        built = {}
        for section, lines in sorted(sections.items()):
            cases, results = parse_section(lines, projects)
            built[section] = {"cases": sorted(cases), "results": sorted(results)}
        if group in out:
            for section in set(out[group]) | set(built):
                p = compare(group, section, out[group].get(section, {"cases": [], "results": []}),
                            built.get(section, {"cases": [], "results": []}))
                require(not p, f"{group}: {seen[group]} and {runner} disagree:\n  " + "\n  ".join(p[:20]))
        else:
            out[group], seen[group] = built, runner
    return dict(sorted(out.items()))


def monolith_compare(monolith, grouped):
    """Case-level comparison: every monolith case once per architecture in exactly one group."""
    _, _, base_projects, base = job_log(monolith)
    base_cases = {s: parse_section(v, base_projects) for s, v in base.items()}
    rows = []
    for path in grouped:
        runner, group, projects, sections = job_log(path)
        for section, lines in sorted(sections.items()):
            cases, results = parse_section(lines, projects)
            want = base_cases.get(section, ([], []))
            p = compare(group, section, {"cases": want[0], "results": want[1]},
                        {"cases": cases, "results": results})
            rows.append((runner, group, section, len(want[0]), len(cases), p))
    return rows


def main(argv):
    if len(argv) == 5 and argv[1] == "check":
        logs = Path(argv[3])
        projects = projects_of(Path(argv[4]).read_text(encoding="utf-8", errors="replace").splitlines())
        section_logs = {p.stem: p.read_text(encoding="utf-8", errors="replace").splitlines()
                        for p in sorted(logs.glob("[0-9][0-9]-*.log"))}
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        n, r = check(argv[2], manifest, section_logs, projects)
        print(f"Deployment group {argv[2]}: all {n} expected cases and {r} result lines present, "
              "each exactly once with its expected outcome")
    elif len(argv) >= 3 and argv[1] == "write":
        MANIFEST.write_text(json.dumps(manifest_from(argv[2:]), indent=1) + "\n", encoding="utf-8")
        print("wrote", MANIFEST)
    elif len(argv) >= 4 and argv[1] == "compare":
        for runner, group, section, nb, ng, problems in monolith_compare(argv[2], argv[3:]):
            print(f"{runner} {group} {section}: monolith {nb}, group {ng}, "
                  + ("identical" if not problems else f"{len(problems)} differences"))
            for p in problems:
                print("    " + p)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
