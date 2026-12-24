# SPDX-License-Identifier: AGPL-3.0-only
"""F-091/F-092 probe (COORD-20261224-PO-009): the installer's edge ownership and attachment
checks against recorded Docker responses.

The aegisctl under test is loaded from a path (default: this checkout's bundle) and its ``run``
is replaced by a Docker double that answers from an in-memory set of networks and containers
and records every command; nothing reaches a Docker engine and nothing is deleted. Each case
names the expected verdict; the probe exits 0 only if every case holds. Run it against an
earlier aegisctl with ``--aegisctl PATH`` to reproduce the findings before the correction.

Standard library only; synthetic names and RFC 1918 / ULA addresses.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
EDGE_PY = REPO / "backend" / "identity" / "edge.py"
MUTATING = {("network", "rm"), ("rm",), ("network", "create"), ("network", "connect"), ("network", "disconnect")}


class Docker:
    """A Docker CLI double: networks and containers by full ID, a command record."""

    def __init__(self) -> None:
        self.networks: dict[str, dict[str, Any]] = {}
        self.containers: dict[str, dict[str, Any]] = {}
        self.calls: list[list[str]] = []
        self.next = 0

    def nid(self, tag: str) -> str:
        self.next += 1
        return hashlib.sha256(f"{tag}/{self.next}".encode()).hexdigest()

    def network(self, name: str, subnets: list[tuple[str, str, str]], labels: dict[str, str] | None = None) -> str:
        nid = self.nid("n" + name[:6])
        self.networks[nid] = {
            "Name": name,
            "Id": nid,
            "Created": "2026-12-24T10:00:00.000000000Z",
            "Labels": labels or {},
            "IPAM": {"Config": [{"Subnet": s, "IPRange": r, "Gateway": g} for s, r, g in subnets]},
            "Containers": {},
        }
        return nid

    def container(self, name: str, labels: dict[str, str], running: bool, networks: dict[str, str]) -> str:
        """networks: network ID -> IPv4 address."""
        cid = self.nid("c" + name[:6])
        nets = {}
        for nid, addr in networks.items():
            nets[self.networks[nid]["Name"]] = {"NetworkID": nid, "IPAddress": addr, "GlobalIPv6Address": ""}
            if running:
                self.networks[nid]["Containers"][cid] = {"Name": name}
        self.containers[cid] = {
            "Id": cid,
            "Name": "/" + name,
            "State": {"Running": running, "Status": "running" if running else "exited"},
            "Config": {"Labels": labels},
            "NetworkSettings": {"Networks": nets},
        }
        return cid

    def find_net(self, ref: str) -> dict[str, Any] | None:
        for net in self.networks.values():
            if ref in (net["Name"], net["Id"]) or (len(ref) >= 12 and net["Id"].startswith(ref)):
                return net
        return None

    def find_ctr(self, ref: str) -> dict[str, Any] | None:
        for ctr in self.containers.values():
            if ref in (ctr["Id"], ctr["Name"].lstrip("/")) or (len(ref) >= 12 and ctr["Id"].startswith(ref)):
                return ctr
        return None

    def __call__(self, cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(list(cmd))
        out, rc, err = self.answer(cmd[1:])
        if kw.get("check", True) and rc != 0:
            raise RuntimeError(f"command failed ({rc}): {' '.join(cmd[:6])} ... {err}")
        return subprocess.CompletedProcess(cmd, rc, out.encode(), err.encode())

    def answer(self, a: list[str]) -> tuple[str, int, str]:
        fmt = a[a.index("--format") + 1] if "--format" in a else None
        plain = [
            x for i, x in enumerate(a) if not x.startswith("-") and (i == 0 or a[i - 1] not in ("--format", "--filter"))
        ]
        if a[:2] == ["network", "ls"]:
            if fmt == "{{.Name}}":
                return "".join(n["Name"] + "\n" for n in self.networks.values()), 0, ""
            if fmt == "{{.ID}} {{.Name}}":
                return "".join(f"{n['Id']} {n['Name']}\n" for n in self.networks.values()), 0, ""
        if a[:2] == ["network", "inspect"]:
            nets = [self.find_net(r) for r in plain[2:]]
            if any(n is None for n in nets):
                return "[]\n", 1, "Error response from daemon: network not found"
            if fmt is None:
                return json.dumps(nets), 0, ""
            net = nets[0]
            if fmt == "{{json .}}":
                return json.dumps(net), 0, ""
            if fmt == "{{json .IPAM.Config}}":
                return json.dumps(net["IPAM"]["Config"]), 0, ""
            if fmt == "{{range .IPAM.Config}}{{.Subnet}} {{end}}":
                return "".join(c["Subnet"] + " " for c in net["IPAM"]["Config"]), 0, ""
        if a[:2] == ["network", "rm"]:
            for ref in plain[2:]:
                net = self.find_net(ref)
                if net is None or net["Containers"]:
                    return "", 1, "cannot remove"
                del self.networks[net["Id"]]
            return "", 0, ""
        if a[0] == "ps":
            filters = [a[i + 1] for i, x in enumerate(a) if x == "--filter"]
            found = []
            for ctr in self.containers.values():
                if "-a" not in a and "-aq" not in a and not ctr["State"]["Running"]:
                    continue
                labels = ctr["Config"]["Labels"]
                ok = all(labels.get(f[6:].partition("=")[0]) == f[6:].partition("=")[2] for f in filters)
                if ok:
                    found.append(ctr["Id"] if "--no-trunc" in a else ctr["Id"][:12])
            return "".join(x + "\n" for x in found), 0, ""
        if a[0] == "inspect":
            ctrs = [self.find_ctr(r) for r in plain[1:]]
            if any(c is None for c in ctrs):
                return "[]\n", 1, "Error: No such object"
            if fmt is None:
                return json.dumps(ctrs), 0, ""
            if fmt == "{{json .NetworkSettings.Networks}}":
                return json.dumps(ctrs[0]["NetworkSettings"]["Networks"]), 0, ""
        if a[0] == "rm":
            for ref in plain[1:]:
                ctr = self.find_ctr(ref)
                if ctr is None or ctr["State"]["Running"]:
                    return "", 1, "cannot remove"
                for net in self.networks.values():
                    net["Containers"].pop(ctr["Id"], None)
                del self.containers[ctr["Id"]]
            return "", 0, ""
        raise AssertionError(f"Docker double: unexpected command docker {' '.join(a)}")

    def mutations(self) -> list[str]:
        return [" ".join(c) for c in self.calls if tuple(c[1:3]) in MUTATING or tuple(c[1:2]) in MUTATING]


def load(path: Path) -> Any:
    loader = importlib.machinery.SourceFileLoader("aegisctl_probe", str(path))
    spec = importlib.util.spec_from_loader("aegisctl_probe", loader)
    if spec is None:
        raise SystemExit(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["aegisctl_probe"] = module
    loader.exec_module(module)
    return module


class World:
    """One installation (home, config, a release with the edge plan) and a Docker double."""

    def __init__(self, ctl: Any, root: Path, name: str, ipv6: bool = False, project: str = "aegis") -> None:
        self.ctl = ctl
        self.home = root / name
        (self.home / "config").mkdir(parents=True)
        (self.home / "state").mkdir()
        cfg = f"AEGIS_SITE=aegis.test\nAEGIS_PROXY_MODE=integrated\nAEGIS_TLS_MODE=internal\nAEGIS_PROJECT={project}\n"
        if ipv6:
            cfg += "AEGIS_IPV6=1\n"
        (self.home / "config" / "aegis.env").write_text(cfg)
        bundle = self.home / "releases" / "fedge" / "bundle"
        bundle.mkdir(parents=True)
        shutil.copy(EDGE_PY, bundle / "aegis_edge.py")
        (bundle / "compose.yaml").write_text("services: {}\n")
        self.inst = ctl.Install(self.home)
        self.docker = Docker()
        ctl.run = self.docker
        ctl.Install.host_routes = staticmethod(lambda: [])
        self.ctx = ("fedge", "sha256:" + "a" * 64, "aegis")
        self.cfg = self.inst.config()
        self.edge = self.inst.edge_settings(bundle, self.cfg)

    def labels(self, home: Path | None = None, project: str = "aegis", service: str = "app") -> dict[str, str]:
        home = home or self.home
        files = f"{home}/releases/fedge/bundle/compose.yaml"
        return {
            "com.docker.compose.project": project,
            "com.docker.compose.service": service,
            "com.docker.compose.oneoff": "False",
            "com.docker.compose.project.working_dir": str(home),
            "com.docker.compose.project.config_files": files,
        }

    def planned(self) -> list[tuple[str, str, str]]:
        return [(c["subnet"], c["ip_range"], c["gateway"]) for c in self.edge["plan"].ipam()]

    def effective(self) -> dict[str, Any]:
        """A rendered Compose model that equals the plan (as `docker compose config` gives it)."""
        plan, env = self.edge["plan"], self.edge["env"]
        ipv6 = self.cfg["AEGIS_IPV6"] == "1"
        return {
            "networks": {
                "edge": {"internal": True, "enable_ipv6": ipv6, "ipam": {"config": plan.ipam()}},
                "backend": {"internal": True},
                "ingress": {},
            },
            "services": {
                "app": {"environment": dict(plan.env()), "networks": {"backend": None, "edge": None}},
                "proxy": {
                    "environment": {k: env[k] for k in ("AEGIS_CLIENT_TRUST", "AEGIS_RELAY_TRUSTED_CIDRS")},
                    "networks": {"edge": dict(plan.addresses()), "ingress": None},
                },
            },
        }


def attempt(fn: Any) -> tuple[str, Any]:
    try:
        return "ok", fn()
    except Exception as exc:  # the verdict is the exception's type and text
        return type(exc).__name__, str(exc)


def cases(ctl: Any, root: Path) -> list[tuple[str, str, bool, str]]:
    out: list[tuple[str, str, bool, str]] = []

    def record(cid: str, title: str, ok: bool, detail: str) -> None:
        out.append((cid, title, ok, detail))

    # EO-1 (F-091, the PO's reproduction): an unlabelled network of another owner named like this
    # installation's edge network, on the default plan's subnet, no dynamic range, no endpoints.
    w = World(ctl, root, "eo1")
    w.docker.network("aegis_edge", [("10.174.91.0/24", "", "10.174.91.1")])
    taken = attempt(lambda: w.inst.taken_networks(w.cfg, ()))
    settle = attempt(lambda: w.inst.settle_edge_network(w.ctx))
    muts = w.docker.mutations()
    ok = taken[0] == "Refused" and settle[0] == "Refused" and not muts
    record(
        "EO-1",
        "F-091 foreign unlabelled aegis_edge: refused, nothing removed",
        ok,
        f"taken={taken} settle={settle[0]} mutations={muts}",
    )

    # EO-2: the same name and Compose labels, but the network and its stopped containers belong to
    # another installation (another home): refused, neither its network nor its containers touched.
    w = World(ctl, root, "eo2")
    other = root / "other-home"
    nid = w.docker.network(
        "aegis_edge",
        [("172.30.0.0/16", "", "172.30.0.1")],
        {"com.docker.compose.project": "aegis", "com.docker.compose.network": "edge"},
    )
    w.docker.container("aegis-app-1", w.labels(other), False, {nid: "172.30.0.3"})
    w.docker.container("aegis-proxy-1", w.labels(other, service="proxy"), False, {nid: "172.30.0.2"})
    settle = attempt(lambda: w.inst.settle_edge_network(w.ctx))
    muts = w.docker.mutations()
    ok = settle[0] == "Refused" and not muts and len(w.docker.containers) == 2
    record(
        "EO-2",
        "same name and labels, other installation's stopped containers: refused, untouched",
        ok,
        f"settle={settle[0]} mutations={muts}",
    )

    # EO-3: this installation's legacy network (Compose labels, only its own stopped containers):
    # attributed; the stopped containers and the network are removed by ID; a stopped neighbour
    # of another project on another network is untouched.
    w = World(ctl, root, "eo3")
    nid = w.docker.network(
        "aegis_edge",
        [("172.30.0.0/16", "", "172.30.0.1")],
        {"com.docker.compose.project": "aegis", "com.docker.compose.network": "edge"},
    )
    other_net = w.docker.network("other_default", [("172.31.0.0/16", "", "172.31.0.1")])
    a = w.docker.container("aegis-app-1", w.labels(), False, {nid: "172.30.0.3"})
    p = w.docker.container("aegis-proxy-1", w.labels(service="proxy"), False, {nid: "172.30.0.2"})
    n = w.docker.container("neighbour", {"com.docker.compose.project": "other"}, False, {other_net: "172.31.0.2"})
    settle = attempt(lambda: w.inst.settle_edge_network(w.ctx))
    muts = w.docker.mutations()
    ok = (
        settle[0] == "ok"
        and nid not in w.docker.networks
        and a not in w.docker.containers
        and p not in w.docker.containers
    )
    ok = ok and n in w.docker.containers and other_net in w.docker.networks
    record(
        "EO-3",
        "legacy own network: attributed by its containers, removed with them; neighbour untouched",
        ok,
        f"settle={settle[0]} mutations={muts}",
    )
    by_id = all(m.split()[-1] in (nid, a, p) or nid in m.split() for m in muts)
    record("EO-3b", "removals name immutable IDs", ok and by_id and bool(muts), f"mutations={muts}")

    # EO-4: a running container of another owner is attached to the network: refused.
    w = World(ctl, root, "eo4")
    nid = w.docker.network(
        "aegis_edge",
        [("172.30.0.0/16", "", "172.30.0.1")],
        {"com.docker.compose.project": "aegis", "com.docker.compose.network": "edge"},
    )
    w.docker.container("aegis-app-1", w.labels(), False, {nid: "172.30.0.3"})
    w.docker.container("intruder", {}, True, {nid: "172.30.0.9"})
    settle = attempt(lambda: w.inst.settle_edge_network(w.ctx))
    taken = attempt(lambda: w.inst.taken_networks(w.cfg, ()))
    ok = settle[0] == "Refused" and taken[0] == "Refused" and not w.docker.mutations()
    record(
        "EO-4",
        "a running container outside the installation uses it: refused",
        ok,
        f"settle={settle[0]} taken={taken[0]} mutations={w.docker.mutations()}",
    )

    # EO-5: the installation recorded the network's ID; the network was replaced (same name,
    # labels, IPAM) by another ID: refused before reuse or removal.
    w = World(ctl, root, "eo5")
    labels = {"com.docker.compose.project": "aegis", "com.docker.compose.network": "edge"}
    old = w.docker.network("aegis_edge", w.planned(), labels)
    rec = getattr(w.inst, "save_network_record", None)
    if rec is not None:
        rec("aegis_edge", "edge", old, "probe")
    del w.docker.networks[old]
    w.docker.network("aegis_edge", [("172.30.0.0/16", "", "172.30.0.1")], labels)
    settle = attempt(lambda: w.inst.settle_edge_network(w.ctx))
    ok = rec is not None and settle[0] == "Refused" and not w.docker.mutations()
    record(
        "EO-5",
        "recorded ID differs from the live network: refused",
        ok,
        f"settle={settle[0]} mutations={w.docker.mutations()}",
    )

    # EO-6: own recorded network already equal to the plan: kept (no removal), collisions exempt it.
    w = World(ctl, root, "eo6")
    nid = w.docker.network("aegis_edge", w.planned(), labels)
    if rec is not None:
        w.inst.save_network_record("aegis_edge", "edge", nid, "probe")
    settle = attempt(lambda: w.inst.settle_edge_network(w.ctx))
    taken = attempt(lambda: w.inst.taken_networks(w.cfg, ()))
    ok = settle[0] == "ok" and taken == ("ok", []) and not w.docker.mutations()
    record(
        "EO-6", "own recorded network equal to the plan: kept, not a collision", ok, f"settle={settle[0]} taken={taken}"
    )

    # EO-7: the installation's own containers recreated with an operator Compose overlay after the
    # release bundle (suite section 37) still belong to it; a container whose first Compose file is
    # not a bundle of this installation (overlay first, or a bundle of another home) does not.
    results = []
    for tag, first, expect in (("own", "bundle", "ok"), ("overlay-first", "overlay", "Refused")):
        w = World(ctl, root, f"eo7-{tag}")
        nid = w.docker.network("aegis_edge", w.planned(), labels)
        lab = w.labels()
        bundle_file = lab["com.docker.compose.project.config_files"]
        overlay = str(root / f"eo7-{tag}-overlay.yaml")
        files = [bundle_file, overlay] if first == "bundle" else [overlay, bundle_file]
        lab["com.docker.compose.project.config_files"] = ",".join(files)
        w.docker.container("aegis-app-1", lab, True, {nid: "172.30.0.3"})
        settle = attempt(lambda w=w: w.inst.settle_edge_network(w.ctx))
        results.append((tag, settle[0], expect, w.docker.mutations()))
    ok = all(got == exp and not muts for _, got, exp, muts in results)
    record(
        "EO-7",
        "bundle first plus operator overlay: own; overlay first: refused",
        ok,
        " ".join(f"{t}={g}" for t, g, _, _ in results),
    )

    # F-092: effective configuration without the app's edge attachment, IPv4 and dual stack.
    for v6 in (False, True):
        w = World(ctl, root, f"ea-{int(v6)}", ipv6=v6)
        eff = w.effective()
        base = w.inst.edge_config_problems(copy.deepcopy(eff), w.edge, w.cfg)
        del eff["services"]["app"]["networks"]["edge"]
        missing = w.inst.edge_config_problems(eff, w.edge, w.cfg)
        eff2 = w.effective()
        del eff2["services"]["proxy"]["networks"]["edge"]
        proxy_missing = w.inst.edge_config_problems(eff2, w.edge, w.cfg)
        ok = base == [] and any("app" in p and "edge" in p for p in missing) and bool(proxy_missing)
        fam = "dual stack" if v6 else "IPv4"
        record(
            f"EA-{1 + int(v6)}",
            f"F-092 effective app without edge attachment refused ({fam})",
            ok,
            f"valid={base} app={missing} proxy={proxy_missing}",
        )

    # F-092 live: proxy and app running, the app attached to a network of the same name pattern
    # but another ID (wrong live network), and an app not attached to edge at all.
    for variant in ("wrong-network", "detached", "valid"):
        w = World(ctl, root, f"el-{variant}")
        nid = w.docker.network("aegis_edge", w.planned(), labels)
        if rec is not None:
            w.inst.save_network_record("aegis_edge", "edge", nid, "probe")
        backend = w.docker.network(
            "aegis_backend",
            [("172.29.0.0/16", "", "172.29.0.1")],
            {"com.docker.compose.project": "aegis", "com.docker.compose.network": "backend"},
        )
        peer = w.edge["plan"].addresses()["ipv4_address"]
        w.docker.container("aegis-proxy-1", w.labels(service="proxy"), True, {nid: peer})
        app_nets = {backend: "172.29.0.3"}
        if variant == "valid":
            app_nets[nid] = "10.174.91.130"
        elif variant == "wrong-network":
            stray = w.docker.network("stray", [("10.99.0.0/24", "", "10.99.0.1")])
            w.docker.container("aegis-app-1", w.labels(), True, {**app_nets, stray: "10.99.0.5"})
            w.docker.containers[next(iter(k for k, c in w.docker.containers.items() if c["Name"] == "/aegis-app-1"))][
                "NetworkSettings"
            ]["Networks"]["aegis_edge"] = {
                "NetworkID": stray,
                "IPAddress": "10.99.0.5",
                "GlobalIPv6Address": "",
            }
        if variant != "wrong-network":
            w.docker.container("aegis-app-1", w.labels(), True, app_nets)
        live = attempt(lambda w=w: w.inst.edge_running_problems(w.edge, w.cfg))
        bad = live[0] == "ok" and any("app" in p for p in live[1])
        ok = live == ("ok", []) if variant == "valid" else bad
        record(f"EL-{variant}", f"F-092 live app membership ({variant})", ok, f"live={live}")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--aegisctl", type=Path, default=REPO / "deploy" / "bundle" / "aegisctl")
    args = parser.parse_args()
    ctl = load(args.aegisctl)
    ctl.log = lambda msg: None
    with tempfile.TemporaryDirectory() as tmp:
        results = cases(ctl, Path(tmp))
    for cid, title, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'} {cid} {title}")
        print(f"     {detail}")
    passed = sum(ok for _, _, ok, _ in results)
    print(f"edge ownership probe: {passed}/{len(results)} {'PASS' if passed == len(results) else 'FAIL'}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
