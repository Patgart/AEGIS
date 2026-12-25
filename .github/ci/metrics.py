# SPDX-License-Identifier: AGPL-3.0-only
"""Evidence only. The merge gate evaluates needs independently of this report."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.request import Request, urlopen

env = os.environ


def api(path):
    req = Request(f"https://api.github.com/repos/{env['GITHUB_REPOSITORY']}/{path}",
                  headers={"Authorization": "Bearer " + env["GH_TOKEN"]})
    with urlopen(req, timeout=12) as response:
        return json.load(response)


def timings(jobs):
    times = [(dt.datetime.fromisoformat(j["started_at"]), dt.datetime.fromisoformat(j["completed_at"]))
             for j in jobs if j["status"] == "completed" and j["conclusion"] != "skipped"
             and j.get("started_at") and j.get("completed_at")]
    if not times:
        return "Unavailable"
    minutes = [(end - start).total_seconds() / 60 for start, end in times]
    wall = (max(b for _, b in times) - min(a for a, _ in times)).total_seconds() / 60
    return f"{wall:.1f} elapsed min, {sum(minutes):.1f} runner min, {max(minutes):.1f} longest job min"


def main():
    report = [f"## AEGIS delivery · {env['TIER']}", f"Tested SHA \x60{env['GITHUB_SHA']}\x60",
              f"Event {env['GITHUB_EVENT_NAME']} · attempt {env['GITHUB_RUN_ATTEMPT']}"]
    for name, result in json.loads(env["RESULTS"]).items():
        report.append(f"- {name} — {result['result']}")
    queue = Path("project/AGENT_COORDINATION.md").read_text()
    active = re.findall(r"(?m)^\| (COORD-[\w-]+) \|.*? \| (PO → DEV|DEV → PO) \| WP-(?!075)\d+ .*? \| Open \|", queue)
    report.extend(f"- Next action {key} ({direction})" for key, direction in active)
    backlog = Path("project/BACKLOG.md").read_text()
    accepted = set(re.findall(r"(?m)^\| (WP-\d+) \| .*? \| Accepted \|", backlog))
    baseline = subprocess.run(["git", "show", "refs/remotes/origin/main:project/INTEGRATED.md"],
                              capture_output=True, text=True)
    integrated = set(re.findall(r"(?m)^- (WP-\d+) ", baseline.stdout))
    report.append("Accepted without recorded integration on main — " +
                  (", ".join(sorted(accepted - integrated)) or "none"))
    try:
        run = env["GITHUB_RUN_ID"]
        jobs = api(f"actions/runs/{run}/jobs?per_page=100")
        if jobs["total_count"] > len(jobs["jobs"]):
            raise ValueError("partial response")
        report.append("Completed jobs excluding reporting overhead — " + timings(jobs["jobs"]))
        pulls = api("pulls?state=open&per_page=100")
        heads = [(pr["head"]["label"], pr["head"]["sha"]) for pr in pulls]
        report.append(f"Open PRs {len(heads)}, duplicate PR heads {len(heads) - len(set(heads))} (first 100)")
    except Exception as exc:
        report.append(f"Remote timing or PR data unavailable ({type(exc).__name__})")
    with open(env["GITHUB_STEP_SUMMARY"], "a") as out:
        print("\n\n".join(report), file=out)


if __name__ == "__main__":
    main()
