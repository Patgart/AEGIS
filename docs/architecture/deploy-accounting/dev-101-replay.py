# SPDX-License-Identifier: AGPL-3.0-only
"""DEV-101 negative replays: substitute one recorded step or result in hosted deployment job logs
and require the F-100 case gate to refuse it. Usage: dev-101-replay.py <deploy_cases.py> <deploy-cases.json> <job log>..."""
import json, runpy, sys
api = runpy.run_path(sys.argv[1])
man = json.load(open(sys.argv[2]))
for path in sys.argv[3:]:
    runner, group, projects, sections = api["job_log"](path)
    def run(label, mutate):
        s = {k: mutate(k, list(v)) for k, v in sections.items()}
        try:
            n, r = api["check"](group, man, s, projects); print(f"{runner} {group} {label}: ACCEPTED {n} cases {r} results")
        except Exception as e:
            print(f"{runner} {group} {label}: refused ({str(e).splitlines()[0][:110]})")
    run("unchanged", lambda k, v: v)
    if group != "identity": continue
    def sub(old, new, only_first=True):
        def m(k, v):
            if k != "88-identity-integration": return v
            for i, l in enumerate(v):
                if old in l:
                    v[i] = l.replace(old, new); break
            return v
        return m
    run("y-old check 401 -> 200", sub("y_browser y-old check 401", "y_browser y-old check 200"))
    run("expected =4 -> =0", sub("expected==4", "expected==0"))
    run("U throttle result 6/6 -> 5/5", sub("[throttle] 6/6 identity", "[throttle] 5/5 identity"))
    run("U denied source line dropped", lambda k, v: [l for l in v if "[denied] 7/7" not in l] if k == "88-identity-integration" else v)
    run("candidate update -> product", sub("update candidate", "update product"))
