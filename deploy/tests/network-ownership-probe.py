# SPDX-License-Identifier: AGPL-3.0-only
"""F-091 / F-092 probe (COORD-20261224-PO-013, COORD-20261225-PO-002; DEC-071, DEC-072): the
installer's network provenance, ownership, attachment and edge replacement checks against a Docker
double.

The aegisctl under test is loaded from a path (default: this checkout's bundle) and its ``run``
is replaced by a Docker double that keeps networks and containers in memory, answers the
commands the installer sends (networks, containers and ``docker compose``) and records every
command; nothing reaches a Docker engine. A competitor can act inside a Compose command or just
before the installer's own ``docker network create``, and the double can be told to accept
duplicate network names (Docker does not guarantee name-conflict detection). Each case names
its expected verdict; the probe exits 0 only if every case holds. ``--aegisctl PATH`` runs the
same cases against an earlier installer (CI: the DEV-092 one at 807a920 and the DEV-093 one at
ea29a9a, the before logs). One-shot hooks run before or after a stop, rm or network rm, so a
container of another owner can join at a chosen moment of an edge replacement.

Standard library only; synthetic names, RFC 1918 and unique-local addresses.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
EDGE_PY = REPO / "backend" / "identity" / "edge.py"
KEYS = ("backend", "edge", "ingress")
MUTATING = {
    ("network", "rm"),
    ("rm",),
    ("stop",),
    ("network", "create"),
    ("network", "connect"),
    ("network", "disconnect"),
}
COMPOSE_LABELS = {"com.docker.compose.project": "aegis"}


class Interrupt(Exception):
    """The installer process ends at a fault point (kill)."""


class Docker:
    """A Docker CLI double: networks and containers by full ID, a command record."""

    def __init__(self) -> None:
        self.networks: dict[str, dict[str, Any]] = {}
        self.containers: dict[str, dict[str, Any]] = {}
        self.calls: list[list[str]] = []
        self.next = 0
        self.duplicates = False  # accept a second network of an existing name
        self.before_create: Callable[[Docker], None] | None = None  # runs before a network create
        self.during_compose: Callable[[Docker], None] | None = None  # runs inside docker compose
        self.compose_rc = 0
        self.own_labels: Callable[[str], dict[str, str]] | None = None
        # one-shot hooks around a command, keyed by ("before" | "after", "stop" | "rm" | "network rm")
        self.hooks: dict[tuple[str, str], Callable[[Docker], None]] = {}

    def nid(self, tag: str) -> str:
        self.next += 1
        return hashlib.sha256(f"{tag}/{self.next}".encode()).hexdigest()

    def network(
        self,
        name: str,
        subnets: list[tuple[str, str, str]],
        labels: dict[str, str] | None = None,
        *,
        internal: bool = True,
        ipv6: bool = False,
        created: float | None = None,
    ) -> str:
        nid = self.nid("n" + name[:6])
        when = dt.datetime.fromtimestamp(created if created is not None else time.time(), dt.timezone.utc)
        self.networks[nid] = {
            "Name": name,
            "Id": nid,
            "Created": when.strftime("%Y-%m-%dT%H:%M:%S.%f000Z"),
            "Scope": "local",
            "Driver": "bridge",
            "EnableIPv4": True,
            "EnableIPv6": ipv6,
            "Internal": internal,
            "ConfigOnly": False,
            "ConfigFrom": {"Network": ""},
            "Labels": dict(labels or {}),
            "IPAM": {"Config": [{"Subnet": s, "IPRange": r, "Gateway": g} for s, r, g in subnets]},
            "Containers": {},
        }
        return nid

    def named(self, name: str) -> list[str]:
        return [n["Id"] for n in self.networks.values() if n["Name"] == name]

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
        verb = " ".join(cmd[1:3]) if cmd[1:3] == ["network", "rm"] else cmd[1]
        hook = self.hooks.pop(("before", verb), None)
        if hook is not None:
            hook(self)
        self.calls.append(list(cmd))
        out, rc, err = self.answer(cmd[1:])
        hook = self.hooks.pop(("after", verb), None) if rc == 0 else None
        if hook is not None:
            hook(self)
        if kw.get("check", True) and rc != 0:
            raise RuntimeError(f"command failed ({rc}): {' '.join(cmd[:6])} ... {err}")
        return subprocess.CompletedProcess(cmd, rc, out.encode(), err.encode())

    def create(self, a: list[str]) -> tuple[str, int, str]:
        """docker network create [options] NAME"""
        if self.before_create is not None:
            hook, self.before_create = self.before_create, None
            hook(self)
        labels: dict[str, str] = {}
        subnets: list[list[str]] = []
        internal = ipv6 = False
        i = 2
        while i < len(a) - 1:
            opt = a[i]
            if opt in ("--internal", "--ipv6"):
                internal, ipv6 = internal or opt == "--internal", ipv6 or opt == "--ipv6"
                i += 1
                continue
            val = a[i + 1]
            if opt == "--label":
                k, _, v = val.partition("=")
                labels[k] = v
            elif opt == "--subnet":
                subnets.append([val, "", ""])
            elif opt == "--ip-range":
                subnets[-1][1] = val
            elif opt == "--gateway":
                subnets[-1][2] = val
            i += 2
        name = a[-1]
        if self.named(name) and not self.duplicates:
            return "", 1, f"Error response from daemon: network with name {name} already exists"
        if not any(":" not in s[0] for s in subnets):  # Docker assigns an IPv4 subnet
            subnets.insert(0, [f"172.{20 + len(self.networks) % 10}.0.0/16", "", ""])
        nid = self.network(name, [tuple(s) for s in subnets], labels, internal=internal, ipv6=ipv6)  # type: ignore[misc]
        return nid + "\n", 0, ""

    def compose(self, a: list[str]) -> tuple[str, int, str]:
        files = [a[i + 1] for i, x in enumerate(a) if x == "-f"]
        project = a[a.index("-p") + 1]
        external = any(f.endswith("compose-networks.yaml") for f in files)
        sub = next((x for i, x in enumerate(a) if x in ("up", "run", "create", "config", "stop", "down")), "")
        if sub not in ("up", "run", "create"):
            return "", 0, ""
        if self.during_compose is not None:
            hook, self.during_compose = self.during_compose, None
            hook(self)
        ids = {}
        for key in KEYS:
            name = f"{project}_{key}"
            found = self.named(name)
            if external:  # Compose only looks the network up by name
                if len(found) != 1:
                    return "", 1, f"network {name} declared as external, but could not be found"
                ids[key] = found[0]
            elif found:  # Compose reuses a network carrying its labels
                ids[key] = found[0]
            else:  # Compose creates the network it manages
                labels = {"com.docker.compose.project": project, "com.docker.compose.network": key}
                ids[key] = self.network(name, [("172.29.0.0/16", "", "172.29.0.1")], labels, internal=key != "ingress")
        if self.compose_rc != 0:
            return "", self.compose_rc, "compose: simulated failure"
        if sub == "up" and self.own_labels is not None:
            for svc, keys in (("app", ("backend", "edge")), ("proxy", ("edge", "ingress"))):
                old = self.find_ctr(f"{project}-{svc}-1")
                if old is not None:
                    for net in self.networks.values():
                        net["Containers"].pop(old["Id"], None)
                    del self.containers[old["Id"]]
                lab = self.own_labels(svc)
                lab["com.docker.compose.project.config_files"] = ",".join(files)
                self.container(f"{project}-{svc}-1", lab, True, {ids[k]: "" for k in keys})
        return "", 0, ""

    def answer(self, a: list[str]) -> tuple[str, int, str]:
        fmt = a[a.index("--format") + 1] if "--format" in a else None
        plain = [
            x for i, x in enumerate(a) if not x.startswith("-") and (i == 0 or a[i - 1] not in ("--format", "--filter"))
        ]
        if a[0] == "compose":
            return self.compose(a)
        if a[:2] == ["network", "create"]:
            return self.create(a)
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
        if a[0] == "stop":
            for ref in plain[1:]:
                ctr = self.find_ctr(ref)
                if ctr is None:
                    return "", 1, "No such container"
                ctr["State"] = {"Running": False, "Status": "exited"}
                for net in self.networks.values():
                    net["Containers"].pop(ctr["Id"], None)
            return "", 0, ""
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
        return [" ".join(c[1:4]) for c in self.calls if tuple(c[1:3]) in MUTATING or tuple(c[1:2]) in MUTATING]

    def removed(self) -> list[str]:
        """IDs named by network removals."""
        return [c[-1] for c in self.calls if c[1:3] == ["network", "rm"]]


def is_mutation(cmd: list[str]) -> bool:
    """A command that changes a container or network (stop, rm, disconnect, connect, create, kill)."""
    return tuple(cmd[1:3]) in MUTATING or tuple(cmd[1:2]) in MUTATING or cmd[1] in ("kill", "restart")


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
    """One installation (home, config, a release) and a Docker double."""

    def __init__(
        self, ctl: Any, root: Path, name: str, ipv6: bool = False, project: str = "aegis", edge: bool = True
    ) -> None:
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
        if edge:
            shutil.copy(EDGE_PY, bundle / "aegis_edge.py")
        (bundle / "compose.yaml").write_text("services: {}\n")
        self.inst = ctl.Install(self.home)
        self.docker = Docker()
        self.docker.own_labels = lambda svc: self.labels(service=svc)
        ctl.run = self.docker
        ctl.Install.host_routes = staticmethod(lambda: [])
        self.ctx = ("fedge", "sha256:" + "a" * 64, "aegis")
        self.cfg = self.inst.config()
        self.edge = self.inst.edge_settings(bundle, self.cfg)
        self.new = hasattr(self.inst, "ensure_networks")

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

    def state(self) -> dict[str, Any]:
        path = self.home / "state" / "networks.json"
        return json.loads(path.read_text()) if path.is_file() else {}

    def recorded_ids(self) -> set[str]:
        st = self.state()
        if st.get("format") == 2:
            return {str(r.get("id")) for r in st.get("networks", {}).values()}
        return {str(r.get("id")) for r in st.values() if isinstance(r, dict)}

    def start(self) -> tuple[str, Any]:
        """Start the release: the installer's network step, then Compose up (app and proxy)."""

        def go() -> Any:
            if self.new:
                return self.inst.compose(*self.ctx, "up", "-d", "app", "proxy", edge_transition=True)
            self.inst.settle_edge_network(self.ctx)
            return self.inst.compose(*self.ctx, "up", "-d", "app", "proxy")

        return attempt(go)

    def preflight(self) -> tuple[str, Any]:
        if self.new:
            return attempt(lambda: self.inst.network_preflight(self.ctx, "probe"))
        return attempt(lambda: self.inst.check_networks(self.cfg, "probe"))

    def effective(self) -> dict[str, Any]:
        """A rendered Compose model with the projection (as `docker compose config` gives it)."""
        plan, env = self.edge["plan"], self.edge["env"]
        return {
            "networks": {k: {"name": f"aegis_{k}", "external": True, "ipam": {}} for k in KEYS},
            "services": {
                "app": {"environment": dict(plan.env()), "networks": {"backend": None, "edge": None}},
                "proxy": {
                    "environment": {k: env[k] for k in ("AEGIS_CLIENT_TRUST", "AEGIS_RELAY_TRUSTED_CIDRS")},
                    "networks": {"edge": dict(plan.addresses()), "ingress": None},
                },
                "proxy-init": {"network_mode": "none"},
            },
        }


def attempt(fn: Any) -> tuple[str, Any]:
    try:
        return "ok", fn()
    except Interrupt as exc:
        return "Interrupted", str(exc)
    except Exception as exc:  # the verdict is the exception's type and text
        return type(exc).__name__, str(exc)


def cases(ctl: Any, root: Path) -> list[tuple[str, str, bool, str]]:
    out: list[tuple[str, str, bool, str]] = []
    real_fault = ctl.fault

    def record(cid: str, title: str, ok: bool, detail: str) -> None:
        out.append((cid, title, ok, detail.replace(str(root), "<tmp>")[:600]))

    def competitor(name: str, offset: float, project: str = "aegis", key: str = "edge") -> Callable[[Docker], None]:
        """Another owner creates an empty network of the name with this project's Compose labels."""

        def act(d: Docker) -> None:
            if d.named(name) and not d.duplicates:
                d.calls.append(["docker", "network", "create", name, "(competitor: name taken, refused)"])
                return
            labels = {"com.docker.compose.project": project, "com.docker.compose.network": key}
            d.foreign = d.network(name, [("172.31.0.0/16", "", "172.31.0.1")], labels, created=time.time() + offset)  # type: ignore[attr-defined]

        return act

    # PN-1..3 (F-091, PO-010's reproduction and PO-013 item 3): a competitor creates an empty
    # aegis_edge with this project's Compose labels while one of the installer's Compose commands
    # runs, created 3 s before, 1 s before or at the command (DEV-091's lower bound). The command
    # fails (PN-1), succeeds (PN-2) or fails and is retried (PN-3); then the installation starts
    # again. The competitor's network must never be recorded, attached, exempted or removed.
    for cid, outcome in (("PN-1", "failure"), ("PN-2", "success"), ("PN-3", "retry")):
        verdicts = []
        for offset in (-3.0, -1.0, 0.0):
            w = World(ctl, root, f"{cid}-{offset}")
            w.docker.compose_rc = 1 if outcome in ("failure", "retry") else 0
            w.docker.during_compose = competitor("aegis_edge", offset)
            first = w.start()
            if outcome == "retry":
                w.docker.compose_rc = 0
                w.start()
            w.docker.compose_rc = 0
            again = w.start()
            foreign = getattr(w.docker, "foreign", None)
            bad = []
            if foreign is not None:
                if foreign in w.recorded_ids():
                    bad.append("recorded")
                if foreign in w.docker.removed():
                    bad.append("removed")
                if foreign not in w.docker.networks:
                    bad.append("gone")
                if any(
                    foreign in [e["NetworkID"] for e in c["NetworkSettings"]["Networks"].values()]
                    for c in w.docker.containers.values()
                ):
                    bad.append("attached")
            verdicts.append(
                f"{offset:+.0f}s: first={first[0]} again={again[0]} foreign={'yes' if foreign else 'no'} {bad}"
            )
            ok_case = not bad
            if not ok_case:
                break
        ok = all(not v.endswith("]") or v.endswith("[]") for v in verdicts) and len(verdicts) == 3
        record(
            cid,
            f"competing labelled edge during a Compose command ({outcome}): never recorded or removed",
            ok,
            "; ".join(verdicts),
        )

    # PN-4: the competitor takes the name between the installer's lookup and its own creation:
    # the creation fails, nothing is recorded, the competitor is untouched, the intent dropped.
    w = World(ctl, root, "pn4")
    if w.new:
        w.docker.before_create = competitor("aegis_backend", 0, key="backend")
    first = w.start()
    foreign = getattr(w.docker, "foreign", None)
    st = w.state()
    ok = w.new and first[0] == "Refused" and foreign in w.docker.networks and foreign not in w.recorded_ids()
    ok = ok and not st.get("pending") and foreign not in w.docker.removed()
    record(
        "PN-4",
        "competitor between lookup and creation: creation refused, nothing recorded or removed",
        ok,
        f"start={first} pending={st.get('pending')}",
    )

    # PN-5: duplicate names (a daemon without name-conflict detection): a second aegis_edge
    # appears during the command; the command's result is refused, later use is refused, and
    # neither network is removed; the competitor is never recorded.
    w = World(ctl, root, "pn5")
    w.docker.duplicates = True
    w.docker.during_compose = competitor("aegis_edge", 0)
    first = w.start()
    again = w.start()
    pre = w.preflight()
    foreign = getattr(w.docker, "foreign", None)
    ok = first[0] == "Refused" and again[0] == "Refused" and pre[0] == "Refused" and foreign is not None
    ok = ok and len(w.docker.named("aegis_edge")) == 2 and not w.docker.removed() and foreign not in w.recorded_ids()
    record(
        "PN-5",
        "duplicate network names: refused before and after use, nothing removed",
        ok,
        f"first={first[0]} again={again[0]} preflight={pre[0]} {str(again[1])[:160]}",
    )

    # PN-6: copied labels: a foreign aegis_edge carries this installation's ID and role labels
    # (public) and an invented intent; no record: refused, not adopted, not removed. Also with the
    # recorded intent copied onto a replacement (another ID): refused.
    w = World(ctl, root, "pn6")
    first = w.start() if w.new else ("skip", None)
    st = w.state()
    rec = (st.get("networks") or {}).get("edge") or {}
    ident = st.get("installation", "")
    results = []
    if w.new and rec:
        # replacement with every label copied, including the intent
        labels = {"org.aegis.installation": ident, "org.aegis.network": "edge", "org.aegis.intent": rec["intent"]}
        for c in list(w.docker.containers):
            w.docker(["docker", "stop", c])
            w.docker(["docker", "rm", c])
        w.docker(["docker", "network", "rm", rec["id"]])
        copy_id = w.docker.network("aegis_edge", w.planned(), labels)
        results.append(("replacement-with-copied-intent", w.start()[0], copy_id in w.docker.networks))
        # no record at all, copied installation and role labels
        state_file = w.home / "state" / "networks.json"
        data = json.loads(state_file.read_text())
        data["networks"].pop("edge")
        state_file.write_text(json.dumps(data))
        results.append(("copied-labels-no-record", w.start()[0], copy_id in w.docker.networks))
        ok = all(v == "Refused" and kept for _, v, kept in results) and copy_id not in w.recorded_ids()
    else:
        ok = False
    record(
        "PN-6",
        "copied installation, role and intent labels: refused, never adopted or removed",
        ok,
        f"first={first[0]} {results}",
    )

    # PN-7: the recorded edge network replaced by one with the same name, Compose labels and
    # IPAM (another ID): refused before use or removal.
    w = World(ctl, root, "pn7")
    w.start()
    old = w.docker.named("aegis_edge")
    for c in list(w.docker.containers):
        w.docker(["docker", "stop", c])
    for nid in old:
        w.docker.networks[nid]["Containers"] = {}
        del w.docker.networks[nid]
    impostor = w.docker.network(
        "aegis_edge", w.planned(), {"com.docker.compose.project": "aegis", "com.docker.compose.network": "edge"}
    )
    again = w.start()
    ok = bool(old) and again[0] == "Refused" and impostor in w.docker.networks and impostor not in w.docker.removed()
    record("PN-7", "recorded network replaced under its name: refused, impostor untouched", ok, f"again={again}")

    # PN-8: interrupted creation. (a) killed after Docker created the network, before the record:
    # the next start confirms it (one network, origin recovered), no second creation. (b) killed
    # before the creation: the intent is dropped and the network created. (c) killed after the
    # creation, then the network is replaced by a foreign one without the intent: the intent is
    # dropped and the foreign network refused, not adopted, not removed.
    results = []
    for tag, point in (("a", "network-create-after"), ("b", "network-create-before"), ("c", "network-create-after")):
        w = World(ctl, root, f"pn8{tag}")

        def fault(p: str, point: str = point) -> None:
            if p == point:
                raise Interrupt(p)

        ctl.fault = fault
        first = w.start()
        ctl.fault = real_fault
        pending = dict(w.state().get("pending") or {})
        if tag == "c":
            for nid in w.docker.named("aegis_backend"):
                del w.docker.networks[nid]
            w.docker.foreign = w.docker.network(
                "aegis_backend",
                [("172.28.0.0/16", "", "172.28.0.1")],
                {"com.docker.compose.project": "aegis", "com.docker.compose.network": "backend"},
            )
        creates = sum(1 for c in w.docker.calls if c[1:3] == ["network", "create"])
        again = w.start()
        creates_after = sum(1 for c in w.docker.calls if c[1:3] == ["network", "create"]) - creates
        st = w.state()
        origin = ((st.get("networks") or {}).get("backend") or {}).get("origin")
        if tag == "a":
            good = (
                again[0] == "ok"
                and origin == "recovered"
                and creates_after == 2
                and len(w.docker.named("aegis_backend")) == 1
            )
        elif tag == "b":
            good = again[0] == "ok" and origin == "created" and len(w.docker.named("aegis_backend")) == 1
        else:
            good = again[0] == "Refused" and w.docker.foreign in w.docker.networks and not st.get("pending")
            good = good and w.docker.foreign not in w.recorded_ids()
        results.append((tag, first[0], bool(pending), again[0], origin, creates_after, good))
    ok = all(r[1] == "Interrupted" and r[2] and r[-1] for r in results)
    record(
        "PN-8",
        "interrupted creation: confirmed by its intent, else dropped; never a foreign adoption",
        ok,
        str(results),
    )

    # PN-9: stale format 1 state (DEV-091/092). (a) an entry naming the competitor's network that
    # appeared during a Compose command: refused, never used or removed. (b) an entry naming this
    # installation's Compose-created network, used by its containers: kept as legacy (use only).
    # (c) an entry naming a network nobody of this installation uses: refused.
    results = []
    for tag in ("a", "b", "c"):
        w = World(ctl, root, f"pn9{tag}")
        labels = {"com.docker.compose.project": "aegis", "com.docker.compose.network": "edge"}
        nid = w.docker.network("aegis_edge", w.planned(), labels)
        for key in ("backend", "ingress"):
            w.docker.network(
                f"aegis_{key}",
                [("172.27.0.0/16", "", "172.27.0.1")],
                {"com.docker.compose.project": "aegis", "com.docker.compose.network": key},
                internal=key == "backend",
            )
        if tag in ("a", "b"):
            app_nets = {nid: "10.174.91.130", w.docker.named("aegis_backend")[0]: "172.27.0.3"}
            w.docker.container("aegis-app-1", w.labels(), False, app_nets)
            w.docker.container(
                "aegis-proxy-1",
                w.labels(service="proxy"),
                False,
                {nid: "10.174.91.2", w.docker.named("aegis_ingress")[0]: "172.27.0.4"},
            )
        rec_id = nid if tag in ("b", "c") else "f" * 64
        fmt1 = {
            f"aegis_{k}": {
                "key": k,
                "id": (rec_id if k == "edge" else w.docker.named(f"aegis_{k}")[0]),
                "how": "created by this installation's Compose command",
                "at": "2026-12-24T10:00:00Z",
            }
            for k in KEYS
        }
        (w.home / "state" / "networks.json").write_text(json.dumps(fmt1))
        got = w.start()
        st = w.state()
        origin = ((st.get("networks") or {}).get("edge") or {}).get("origin")
        if tag == "b":
            good = got[0] == "ok" and origin == "legacy-attributed" and nid in w.docker.networks
        else:
            good = got[0] == "Refused" and nid in w.docker.networks and nid not in w.docker.removed()
        results.append((tag, got[0], origin, good))
    ok = all(r[-1] for r in results)
    record("PN-9", "format 1 records are not provenance: re-evaluated as legacy, never removed", ok, str(results))

    # PN-10: missing state. (a) networks.json removed while aegisctl's own networks exist: they
    # carry installation labels but no record: refused, not adopted or removed. (b) installation
    # identity removed while format 2 records exist: refused.
    w = World(ctl, root, "pn10")
    w.start()
    (w.home / "state" / "networks.json").unlink(missing_ok=True)
    a = w.start()
    w2 = World(ctl, root, "pn10b")
    w2.start()
    (w2.home / "state" / "installation.json").unlink(missing_ok=True)
    b = w2.start()
    ok = w.new and a[0] == "Refused" and b[0] == "Refused" and not w.docker.removed() and not w2.docker.removed()
    record(
        "PN-10",
        "lost network records or identity: refused, nothing adopted or removed",
        ok,
        f"records={a} identity={b}",
    )

    # PN-11: stopped neighbours. A stopped container of another owner on the edge network refuses
    # use and removal; a stopped neighbour on another network is untouched; a stopped container
    # of this installation that references a removed network is removed by ID.
    w = World(ctl, root, "pn11")
    w.start()
    other = w.docker.network("other_default", [("172.26.0.0/16", "", "172.26.0.1")])
    n_other = w.docker.container("neighbour", {"com.docker.compose.project": "other"}, False, {other: "172.26.0.2"})
    edge = w.docker.named("aegis_edge")[0]
    n_edge = w.docker.container("stranger", {}, False, {edge: "10.174.91.140"})
    a = w.start()
    w.docker(["docker", "rm", n_edge])
    orphan_net = w.docker.network("gone", [("172.25.0.0/16", "", "172.25.0.1")])
    orphan = w.docker.container("aegis-old-1", w.labels(), False, {orphan_net: "172.25.0.2"})
    w.docker.containers[orphan]["NetworkSettings"]["Networks"] = {
        "aegis_backend": {"NetworkID": orphan_net, "IPAddress": "", "GlobalIPv6Address": ""}
    }
    b = w.start()
    ok = a[0] == "Refused" and b[0] == "ok" and n_other in w.docker.containers and orphan not in w.docker.containers
    ok = ok and edge in w.docker.networks
    record(
        "PN-11",
        "stopped foreign container on edge refuses; neighbours untouched; own orphan removed",
        ok,
        f"with-stranger={a[0]} after={b[0]}",
    )

    # PN-12: legacy transitions. (a) Compose-created networks of an earlier aegisctl with the
    # planned edge, used by this installation's containers: attributed and used, nothing removed
    # or created. (b) a legacy edge with Docker's own layout (bundle from before the integration)
    # and a release with the edge plan: refused before any change, not removed (DEC-071). (c) the
    # operator removed it (reconciliation): start creates the planned network.
    results = []
    for tag in ("a", "b"):
        w = World(ctl, root, f"pn12{tag}")
        ids = {}
        for key in KEYS:
            sub = (
                w.planned()
                if (key == "edge" and tag == "a")
                else [(f"172.{24 + KEYS.index(key)}.0.0/16", "", f"172.{24 + KEYS.index(key)}.0.1")]
            )
            ids[key] = w.docker.network(
                f"aegis_{key}",
                sub,
                {"com.docker.compose.project": "aegis", "com.docker.compose.network": key},
                internal=key != "ingress",
            )
        w.docker.container("aegis-app-1", w.labels(), True, {ids["backend"]: "", ids["edge"]: ""})
        w.docker.container("aegis-proxy-1", w.labels(service="proxy"), True, {ids["edge"]: "", ids["ingress"]: ""})
        pre = w.preflight()
        got = w.start()
        creates = sum(1 for c in w.docker.calls if c[1:3] == ["network", "create"])
        if tag == "a":
            good = pre[0] == "ok" and got[0] == "ok" and not w.docker.removed() and creates == 0
            results.append(("a", pre[0], got[0], creates, good))
        else:
            good = (
                pre[0] == "Refused"
                and got[0] == "Refused"
                and not w.docker.removed()
                and ids["edge"] in w.docker.networks
            )
            # operator reconciliation: stop, remove the verified legacy edge network, start
            for c in list(w.docker.containers):
                w.docker(["docker", "stop", c])
            w.docker.networks[ids["edge"]]["Containers"] = {}
            del w.docker.networks[ids["edge"]]
            after = w.start()
            origin = ((w.state().get("networks") or {}).get("edge") or {}).get("origin")
            good = good and after[0] == "ok" and origin == "created"
            results.append(("b", pre[0], got[0], after[0], origin, good))
    ok = all(r[-1] for r in results)
    record(
        "PN-12",
        "legacy networks: used when planned; another layout refused until the operator removes it",
        ok,
        str(results),
    )

    # PN-13: isolation and topology. (a) this installation's backend network found not internal:
    # refused, not removed. (b) ingress with IPv6 against an IPv4 plan: refused. (c) its own edge
    # network with another layout than the release's plan (origin created): replaced by ID, the
    # new one planned and recorded.
    results = []
    for tag in ("a", "b", "c"):
        w = World(ctl, root, f"pn13{tag}")
        w.start()
        key = {"a": "backend", "b": "ingress", "c": "edge"}[tag]
        nid = w.docker.named(f"aegis_{key}")[0]
        if tag == "a":
            w.docker.networks[nid]["Internal"] = False
        elif tag == "b":
            w.docker.networks[nid]["EnableIPv6"] = True
        else:
            w.docker.networks[nid]["IPAM"]["Config"] = [
                {"Subnet": "172.23.0.0/16", "IPRange": "", "Gateway": "172.23.0.1"}
            ]
        got = w.start()
        if tag == "c":
            new_id = (w.docker.named("aegis_edge") or [""])[0]
            good = got[0] == "ok" and nid in w.docker.removed() and new_id != nid and new_id in w.recorded_ids()
        else:
            good = got[0] == "Refused" and nid in w.docker.networks and not w.docker.removed()
        results.append((tag, got[0], good))
    ok = all(r[-1] for r in results)
    record(
        "PN-13",
        "isolation, IPv6 and IPAM checked against the plan; only aegisctl's own edge is replaced",
        ok,
        str(results),
    )

    # PN-14: state copied to another home: refused before anything else.
    w = World(ctl, root, "pn14")
    w.start()
    clone = root / "pn14-clone"
    shutil.copytree(w.home, clone)
    w.inst = ctl.Install(clone) if w.new else w.inst
    got = w.start()
    ok = w.new and got[0] == "Refused" and "copied, moved or restored" in str(got[1])
    record("PN-14", "state copied to another home: refused", ok, f"start={got[0]}")

    # PN-15: the rendered model may attach only the three external installation networks.
    w = World(ctl, root, "pn15")
    if w.new:
        valid = w.inst.projection_problems(w.effective(), w.cfg)
        managed = w.effective()
        managed["networks"]["edge"] = {"internal": True, "ipam": {"config": [{"subnet": "10.174.91.0/24"}]}}
        extra = w.effective()
        extra["networks"]["sidecar"] = {"external": True, "name": "sidecar"}
        extra["services"]["app"]["networks"]["sidecar"] = None
        host = w.effective()
        host["services"]["app"]["network_mode"] = "host"
        got = [w.inst.projection_problems(m, w.cfg) for m in (managed, extra, host)]
        ok = valid == [] and all(got)
    else:
        valid, got, ok = None, None, False
    record(
        "PN-15",
        "projection: only the external installation networks, no managed or extra network, no host mode",
        ok,
        f"valid={valid} refused={got}",
    )

    # PN-16: creation request and record: exactly the plan (internal, IPAM, IPv6), this
    # installation's labels and a fresh intent stored before the request; the record holds the
    # returned ID. Dual stack.
    w = World(ctl, root, "pn16", ipv6=True)
    seen: list[dict[str, Any]] = []
    if w.new:
        w.docker.before_create = None

        def watch(d: Docker) -> None:
            seen.append(copy.deepcopy(w.state().get("pending") or {}))

        orig_create = w.docker.create

        def create(a: list[str]) -> tuple[str, int, str]:
            watch(w.docker)
            return orig_create(a)

        w.docker.create = create  # type: ignore[method-assign]
    got = w.start()
    calls = [c for c in w.docker.calls if c[1:3] == ["network", "create"]]
    edge_call = next((c for c in calls if c[-1] == "aegis_edge"), [])
    st = w.state()
    ok = got[0] == "ok" and len(calls) == 3 and all(s for s in seen)
    ok = ok and "--internal" in edge_call and "--ipv6" in edge_call and edge_call.count("--subnet") == 2
    ok = ok and {r["id"] for r in st.get("networks", {}).values()} == {w.docker.named(f"aegis_{k}")[0] for k in KEYS}
    ingress_call = next((c for c in calls if c[-1] == "aegis_ingress"), [])
    ok = ok and "--internal" not in ingress_call and "fd00:ae91:5:3::/64" in ingress_call
    record(
        "PN-16",
        "creation: planned options, labels, intent stored first, returned ID recorded (dual stack)",
        ok,
        f"start={got[0]} creates={len(calls)} pending-before-each={[bool(s) for s in seen]}",
    )

    # PN-17: a recorded network replaced during a Compose command: refused after the command.
    w = World(ctl, root, "pn17")
    w.start()

    def swap(d: Docker) -> None:
        for nid in d.named("aegis_ingress"):
            d.networks[nid]["Containers"] = {}
            del d.networks[nid]
        d.foreign = d.network("aegis_ingress", [("172.22.0.0/16", "", "172.22.0.1")], {}, internal=False)

    w.docker.during_compose = swap
    got = w.start()
    ok = got[0] == "Refused" and w.docker.foreign in w.docker.networks and w.docker.foreign not in w.recorded_ids()
    record(
        "PN-17", "network replaced during a Compose command: refused afterwards, impostor untouched", ok, f"start={got}"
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

    # F-092 live: proxy and app running on the installation's edge network; the app attached to
    # another network under the edge name, or not attached at all, is reported.
    for variant in ("wrong-network", "detached", "valid"):
        w = World(ctl, root, f"el-{variant}")
        w.start()
        nid = w.docker.named("aegis_edge")[0]
        app = w.docker.find_ctr("aegis-app-1")
        if app is not None and variant == "wrong-network":
            stray = w.docker.network("stray", [("10.99.0.0/24", "", "10.99.0.1")])
            app["NetworkSettings"]["Networks"]["aegis_edge"] = {
                "NetworkID": stray,
                "IPAddress": "10.99.0.5",
                "GlobalIPv6Address": "",
            }
            w.docker.networks[nid]["Containers"].pop(app["Id"], None)
        elif app is not None and variant == "detached":
            app["NetworkSettings"]["Networks"].pop("aegis_edge", None)
            w.docker.networks[nid]["Containers"].pop(app["Id"], None)
        proxy = w.docker.find_ctr("aegis-proxy-1")
        if proxy is not None:
            proxy["NetworkSettings"]["Networks"]["aegis_edge"]["IPAddress"] = w.edge["plan"].addresses()["ipv4_address"]
        live = attempt(lambda w=w: w.inst.edge_running_problems(w.edge, w.cfg))
        bad = live[0] == "ok" and any("app" in p for p in live[1])
        ok = live == ("ok", []) if variant == "valid" else bad
        record(f"EL-{variant}", f"F-092 live app membership ({variant})", ok, f"live={live}")
    # PN-18 (F-091, DEC-072, COORD-20261225-PO-002): edge replacement with a container of another
    # owner joining late. The installation's own edge network (origin created) no longer matches
    # the release's plan, so start replaces it. An unlabelled container joins the old edge network,
    # running or stopped, at one of six moments: right after the ownership check returned (the
    # PO-001 timing), just before the stop, between stop and container removal (before and after
    # the second check), just before the container removal, and just before the network removal.
    # Each must refuse (or, at the last moment, be refused by Docker or reported) without any stop,
    # removal or disconnect naming the newcomer, whose state, labels and networks stay identical.
    results = []
    timings = (
        ("po001", None),
        ("before-stop", ("before", "stop")),
        ("after-stop", ("after", "stop")),
        ("before-rm", ("before", "rm")),
        ("after-rm", ("after", "rm")),
        ("before-network-rm", ("before", "network rm")),
    )
    for running in (True, False):
        for timing, hook_at in timings:
            w = World(ctl, root, f"pn18{timing}{int(running)}")
            w.start()
            nid = w.docker.named("aegis_edge")[0]
            w.docker.networks[nid]["IPAM"]["Config"] = [
                {"Subnet": "172.23.0.0/16", "IPRange": "", "Gateway": "172.23.0.1"}
            ]
            joined: dict[str, Any] = {}

            def join(d: Docker, nid: str = nid, running: bool = running, joined: dict[str, Any] = joined) -> None:
                if not joined and nid in d.networks:
                    cid = d.container("other-1", {"org.example.owner": "someone-else"}, running, {nid: "172.23.0.132"})
                    joined["id"] = cid
                    joined["before"] = copy.deepcopy(d.containers[cid])

            if hook_at is None:
                orig = w.inst.owned_network

                def owned(cfg: Any, key: str, *a: Any, orig: Any = orig, w: World = w, **kw: Any) -> Any:
                    got = orig(cfg, key, *a, **kw)
                    if key == "edge" and kw.get("record") is False:
                        join(w.docker)
                    return got

                w.inst.owned_network = owned
            else:
                w.docker.hooks[hook_at] = join
            got = w.start()
            cid = joined.get("id", "")
            touched = [c for c in w.docker.calls if cid and is_mutation(c) and any(cid[:12] in x for x in c[1:])]
            intact = bool(cid) and w.docker.containers.get(cid) == joined.get("before")
            if timing == "before-network-rm" and not running:
                # Docker removes a network that only a stopped container references; nothing can
                # make that call conditional. The newcomer must be untouched and the removal reported.
                verdict = got[0] == "Refused" and "still reference" in got[1]
            else:
                verdict = got[0] == "Refused" and (nid in w.docker.networks or timing == "before-network-rm")
                if timing == "before-network-rm":
                    verdict = got[0] == "Refused" and nid in w.docker.networks
            good = verdict and not touched and intact
            results.append((timing, "running" if running else "stopped", got[0], len(touched), intact, good))
    ok = all(r[-1] for r in results)
    record(
        "PN-18",
        "late container on the edge network during replacement: never stopped, removed or disconnected",
        ok,
        str(results),
    )

    # PN-19 (DEC-072): changed IDs during the replacement. (a) the edge network is replaced under
    # its name just before the stop; (b) a new container of this installation (another ID) joins
    # just before the container removal; (c) one of the verified containers is removed by someone
    # else between stop and removal. All refuse; nothing outside the verified set is targeted.
    results = []
    for tag in ("a", "b", "c"):
        w = World(ctl, root, f"pn19{tag}")
        w.start()
        nid = w.docker.named("aegis_edge")[0]
        w.docker.networks[nid]["IPAM"]["Config"] = [{"Subnet": "172.23.0.0/16", "IPRange": "", "Gateway": "172.23.0.1"}]
        verified = {c for c in w.docker.containers}
        seen: dict[str, str] = {}

        def act(d: Docker, tag: str = tag, nid: str = nid, w: World = w, seen: dict[str, str] = seen) -> None:
            if tag == "a":
                d.networks[nid]["Containers"] = {}
                del d.networks[nid]
                seen["new"] = d.network("aegis_edge", [("172.23.0.0/16", "", "172.23.0.1")], {})
            elif tag == "b":
                seen["new"] = d.container("aegis-app-run-1", w.labels(), False, {nid: ""})
            else:
                app = d.find_ctr("aegis-app-1")
                if app is not None:
                    seen["gone"] = app["Id"]
                    del d.containers[app["Id"]]

        w.docker.hooks[{"a": ("before", "stop"), "b": ("before", "rm"), "c": ("after", "stop")}[tag]] = act
        got = w.start()
        new = seen.get("new", "")
        touched = [c for c in w.docker.calls if new and is_mutation(c) and any(new[:12] in x for x in c[1:])]
        stray = [
            x
            for c in w.docker.calls
            if c[1] in ("stop", "rm")
            for x in c[2:]
            if not x.startswith("-") and not any(v.startswith(x) for v in verified)
        ]
        good = got[0] == "Refused" and not touched and not stray
        if tag == "a":
            good = good and new in w.docker.networks
        results.append((tag, got[0], len(touched), len(stray), good))
    ok = all(r[-1] for r in results)
    record(
        "PN-19",
        "changed network or member IDs during the replacement: refused, nothing else targeted",
        ok,
        str(results),
    )

    # PN-20 (DEC-072): valid transitions and retry. (a) no other container: replaced, the new edge
    # network recorded; (b) a stopped one-off container of this installation on the old network is
    # verified and removed with the services; (c) after a refusal caused by a late running
    # container, its owner removes it and start is run again: the replacement completes.
    results = []
    for tag in ("a", "b", "c"):
        w = World(ctl, root, f"pn20{tag}")
        w.start()
        nid = w.docker.named("aegis_edge")[0]
        w.docker.networks[nid]["IPAM"]["Config"] = [{"Subnet": "172.23.0.0/16", "IPRange": "", "Gateway": "172.23.0.1"}]
        extra = ""
        if tag == "b":
            extra = w.docker.container("aegis-app-run-1", w.labels(), False, {nid: ""})
        late: dict[str, str] = {}
        if tag == "c":

            def late_join(d: Docker, nid: str = nid, late: dict[str, str] = late) -> None:
                late["id"] = d.container("other-1", {}, True, {nid: "172.23.0.132"})

            w.docker.hooks[("before", "stop")] = late_join
        first = w.start()
        second = first
        if tag == "c":
            cid = late.get("id", "")
            if cid in w.docker.containers:
                w.docker.containers[cid]["State"] = {"Running": False, "Status": "exited"}
                w.docker.networks[nid]["Containers"].pop(cid, None)
                del w.docker.containers[cid]
            second = w.start()
        new_id = (w.docker.named("aegis_edge") or [""])[0]
        good = second[0] == "ok" and nid in w.docker.removed() and new_id != nid and new_id in w.recorded_ids()
        if tag == "b":
            good = good and extra not in w.docker.containers
        if tag == "c":
            good = good and first[0] == "Refused"
        results.append((tag, first[0], second[0], good))
    ok = all(r[-1] for r in results)
    record("PN-20", "valid edge transitions, and a retry after the late container is gone", ok, str(results))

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
    print(f"network ownership probe: {passed}/{len(results)} {'PASS' if passed == len(results) else 'FAIL'}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
