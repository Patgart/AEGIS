# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only delivery checks. Run from the repository root with Python 3.11+."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib

P = Path
NARRATIVE = {"project/status/DEVELOPER.md", "project/status/PRODUCT_OWNER.md",
             "project/AGENT_COORDINATION.md", "project/DECISION_LOG.md",
             "project/RISK_REGISTER.md", "project/ROADMAP.md", "project/BACKLOG.md"}
FAST = {"quality", "secret-scan"}
FULL = {"backend", "frontend", "backend-postgres", "k1-probe", "k1-image-probe"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def level(event, ref, draft, paths):
    if event == "push" and ref.startswith("refs/heads/") and ref != "refs/heads/main":
        return "fast"
    if event == "pull_request":
        if paths and all(p in NARRATIVE for p in paths):
            return "fast"
        if draft:
            return "integration"
    return "comprehensive"


def changed(base):
    if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", base):
        return []
    diff = subprocess.run(["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD"],
                          capture_output=True)
    return diff.stdout.decode(errors="replace").rstrip("\0").split("\0") if not diff.returncode else []


def expected(tier, expanded):
    require(tier in ("fast", "integration", "comprehensive"), "Missing verification tier")
    jobs = set(FAST)
    if tier != "fast":
        jobs.update(FULL if expanded else {"backend"})
    if expanded and tier == "comprehensive":
        jobs.add("deployment")
    return jobs


def check_results(tier, expanded, results):
    required = expected(tier, expanded)
    all_jobs = expected("comprehensive", expanded)
    require(set(results) == all_jobs, "Unexpected or missing job")
    for name in all_jobs:
        want = "success" if name in required else "skipped"
        require(results[name]["result"] == want, f"{name} must be {want}")


def verify():
    project = tomllib.loads(P("backend/pyproject.toml").read_text())
    require(project["project"]["license"] == "AGPL-3.0-only", "Review licence change")
    require("GNU AFFERO GENERAL PUBLIC LICENSE" in P("LICENSE").read_text(), "Missing AGPL text")
    tomllib.loads(P("backend/uv.lock").read_text())
    for directory in ("backend", ".github/ci"):
        for path in P(directory).rglob("*.py"):
            if not set(path.parts) & {".venv", "node_modules"}:
                compile(path.read_bytes(), str(path), "exec")
    for wf in P(".github/workflows").glob("*.yml"):
        for action in re.findall(r"(?m)^\s*(?:- )?uses:\s+([^\s]+)", wf.read_text()):
            require(action.startswith("./") or re.fullmatch(r".+@[0-9a-f]{40,64}", action),
                    f"Unpinned action in {wf}")
    backlog = P("project/BACKLOG.md").read_text()
    requirements = P("project/REQUIREMENTS.md").read_text()
    packages = set(re.findall(r"(?m)^\| (WP-\d+) \|", backlog))
    require("WP-001" in packages, "Missing backlog")
    for refs in re.findall(r"(?m)^- \*\*Requirement / epic references:\*\* (.+)", backlog):
        for req in re.findall(r"\b[A-Z]+-\d{3}\b", refs):
            catalog = {"DEC": "DECISION_LOG", "RSK": "RISK_REGISTER"}.get(req.split("-")[0])
            source = P("project", catalog + ".md").read_text() if catalog else requirements
            require(req in source, f"Unknown reference {req}")
    for package in re.findall(r"(?m)^\| AC-[^|]+ \| (WP-\d+) \|", P("project/ACCEPTANCE_CRITERIA.md").read_text()):
        require(package in packages, f"Unmapped acceptance package {package}")
    for path in [P("README.md"), P("AGENTS.md"), *P("project").glob("*.md"),
                 *P("project/prompts").glob("*.md"), P("docs/installation/install-and-upgrade.md")]:
        if not path.exists() or path.name.startswith("COORDINATION_ARCHIVE"):
            continue
        for link in re.findall(r"\]\(([^()\s]+)\)", path.read_text()):
            target = link.split("#")[0]
            if target and ":" not in target and not target.startswith("/"):
                resolved = (path.parent / target).resolve()
                require(resolved.is_relative_to(P.cwd()) and resolved.exists(), f"Broken link in {path}: {target}")
    queue = P("project/AGENT_COORDINATION.md").read_text().split("## 12. Active coordination queue")[-1].split("## 13.")[0]
    for line in queue.splitlines():
        if line.startswith("| COORD-") and "| Open |" in line:
            cols = [item.strip() for item in line.split("|")]
            if len(cols) > 6 and "WP-075" not in cols[4]:
                print(f"Next action: {cols[1]} ({cols[3]})")
    print("Quality checks passed")


if __name__ == "__main__":
    if sys.argv[1] == "plan":
        tier = level(os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF"],
                     os.getenv("DRAFT") == "true", changed(os.getenv("BASE", "")))
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("tier=" + tier, file=out)
        print("Selected", tier, os.environ["GITHUB_SHA"])
    elif sys.argv[1] == "verify":
        verify()
    elif sys.argv[1] == "gate":
        check_results(os.environ["TIER"], P("deploy").is_dir(), json.loads(os.environ["RESULTS"]))
        print("Verified required results for", os.environ["TIER"])
    else:
        raise SystemExit(2)
