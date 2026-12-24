# SPDX-License-Identifier: AGPL-3.0-only
"""WP-014 reference model, part 2: active assessment scope and destination guard (CORE-008,
CORE-009, SEC-005, SEC-013). Offline design aid for COORD-20261223-PO-014 (DEV-086). Standard
library only.

Not product code. Nothing here opens a socket: the resolver, the connection and its reported
peer are fixtures, time is an integer clock, and targets are reserved example names. Address
classification reuses the WP-007 prototype rule (`forbidden()` in
wp-007-evidence/client/outbound.py, DEC-032 P3); the documentation ranges 203.0.113.0/24 and
2001:db8::/32 stand in for public addresses and are the only addresses the model treats as
public.

Rules (numbered as in WP-014-policy-and-scope-design.md section 4):
- S1 default denial: an active or discovery step runs only when every condition holds at the
  moment the step starts; anything not explicitly allowed is refused.
- S2 order of the central guard, first failing rule wins: kill switch; target known and managed
  (WP-011); authorisation present and not revoked; the step's kind (active, discovery) is
  authorised for this target; now inside an authorised window; active work enabled for the
  domain; the check enabled by the effective policy (part 1); destination rules (S4).
- S3 explicit authority: authorisation names one target, its kinds and windows; only an
  organisation-scope holder of scope.authorise with a fresh second factor grants or revokes it
  (DEC-061 W-6). Internal CIDRs are granted per target name by the same authority, at most /24
  (IPv4) or /64 (IPv6), never covering a metadata address (DEC-032). Discovery approval is a
  separate kind. Discovery results are recorded as discovered assets and never authorised.
- S4 destinations: one resolution per connection; every answer must be public or inside the
  target's own CIDR grant, otherwise the whole answer is refused; the connection is pinned to
  the validated address and the peer the connection reports must equal it ("destination-
  mismatch"); a redirect must stay https on the same target name and port and is resolved and
  validated again. Empty resolution is an execution error.
- S5 bounded stop: the guard runs at enqueue, at start and before every step; queued work is
  re-checked on every tick and dropped as soon as a condition fails; a running step is never
  cut short by policy but ends within STEP_BOUND (the WP-007 P8 deadline), so work stops at most
  STEP_BOUND after the condition fails. Stopped work produces no PASS or FAIL (WP-013: UNKNOWN
  "assessment-stopped"); execution errors are ERROR.
- S6 audit: grants, revocations, kill switch, enablement, every start, every refusal (rule and
  https://host:port only, P9) and every stop are recorded.
"""

from __future__ import annotations

import copy
import importlib.util
import ipaddress
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import policy_model as pm

_OUTBOUND = Path(__file__).resolve().parents[1] / "wp-007-evidence" / "client" / "outbound.py"
_spec = importlib.util.spec_from_file_location("wp007_outbound", _OUTBOUND)
if _spec is None or _spec.loader is None:
    raise ImportError(_OUTBOUND)
outbound = importlib.util.module_from_spec(_spec)
sys.modules["wp007_outbound"] = outbound
_spec.loader.exec_module(outbound)

STEP_BOUND = 10  # seconds; one step never runs longer (WP-007 P8 deadline per operation)
SIMULATED_PUBLIC = (
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("2001:db8::/32"),
)
METADATA = (ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("fd00:ec2::254"))
KINDS = ("active", "discovery")

MUTATIONS: dict[str, str] = {
    "check_at_enqueue_only": "S5: guard only at enqueue; queued and running work continues",
    "no_queue_sweep": "S5: queued work is only re-checked when a worker takes it",
    "kill_switch_new_only": "S2: the kill switch refuses new jobs but not further steps",
    "window_start_only": "S2: the window is checked when a job starts, not before every step",
    "discovery_authorises": "S3: a discovered name inherits its parent's authorisation",
    "kind_conflation": "S3: an active authorisation also permits discovery",
    "first_answer_only": "S4: only the first resolved address is validated",
    "no_pin": "S4: the connection resolves the name again instead of using the validated address",
    "peer_unchecked": "S4: the actual connection destination is not compared",
    "redirect_unchecked": "S4: redirects are followed without target and address checks",
    "cidr_any_name": "S3: an internal CIDR grant applies to every target",
    "broad_cidr": "S3: CIDR grants of any size, including metadata addresses",
    "revocation_ignored_running": "S5: revocation applies to new jobs only",
    "no_scope_refusal_audit": "S6: refusals are not recorded",
    "service_token_authorises": "S3: a service account can grant authorisation",
}


@dataclass(frozen=True)
class Authorisation:
    target: str
    kinds: frozenset[str]
    windows: tuple[tuple[int, int], ...]
    cidrs: tuple[str, ...] = ()


@dataclass
class Job:
    id: str
    target: str
    check: str
    steps: list[tuple[str, str, int]]  # (connect|redirect, host or URL, duration)
    status: str = "queued"
    reason: str = ""
    executed: list[tuple[int, int, str]] = field(default_factory=list)  # (start, end, step)
    next_at: int = 0
    step_index: int = 0
    pinned: list[str] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return pm.CHECKS[self.check]


def domain_of(name: str) -> str | None:
    for d in pm.DOMAINS:
        if name == d or name.endswith("." + d):
            return d
    return None


@dataclass
class World:
    weaken: dict[str, bool] = field(default_factory=dict)
    policy: pm.PolicyStore = field(default_factory=pm.PolicyStore)
    assets: dict[str, str] = field(
        default_factory=lambda: {
            "a.example": "managed",
            "b.example": "managed",
            "c.example": "managed",
            "www.a.example": "managed",
        }
    )
    auths: dict[str, Authorisation] = field(default_factory=dict)
    enabled: dict[str, bool] = field(default_factory=dict)
    kill: bool = False
    resolver: dict[str, list[list[str]]] = field(default_factory=dict)
    peers: dict[tuple[str, str], str] = field(default_factory=dict)
    resolutions: dict[str, int] = field(default_factory=dict)
    events: list[tuple] = field(default_factory=list)

    def clone(self) -> World:
        return copy.deepcopy(self)

    # -- authority (S3) ------------------------------------------------------------------------

    def _gate(self, actor: str, perm: str) -> str | None:
        a = pm.ACTORS[actor]
        if a["kind"] != "user" and not (
            self.weaken.get("service_token_authorises") and perm == "scope.authorise"
        ):
            return "permission-denied"
        if (perm, pm.ORG) not in a["grants"] and not (
            self.weaken.get("service_token_authorises") and a["kind"] == "service_account"
        ):
            return "permission-denied"
        if not a["fresh"] and a["kind"] == "user":
            return "reauthentication-required"
        return None

    def _cidr_ok(self, cidr: str) -> bool:
        try:
            net = ipaddress.ip_network(cidr, strict=True)
        except ValueError:
            return False
        if self.weaken.get("broad_cidr"):
            return True
        if net.prefixlen < (24 if net.version == 4 else 64):
            return False
        return not any(m in net for m in METADATA if m.version == net.version)

    def authorise(
        self,
        actor: str,
        target: str,
        kinds: tuple[str, ...],
        windows: tuple[tuple[int, int], ...],
        cidrs: tuple[str, ...] = (),
    ) -> str:
        g = self._gate(actor, "scope.authorise")
        if g:
            return g
        if target not in self.assets:
            return "not-found"
        if self.assets[target] != "managed":
            return "not-managed"
        if not kinds or any(k not in KINDS for k in kinds) or not windows:
            return "invalid-authorisation"
        if any(not (0 <= s < e) for s, e in windows):
            return "invalid-authorisation"
        if any(not self._cidr_ok(c) for c in cidrs):
            return "cidr-refused"
        self.auths[target] = Authorisation(target, frozenset(kinds), tuple(windows), tuple(cidrs))
        self.events.append(("scope.authorised", actor, target, tuple(sorted(kinds)), cidrs))
        return "ok"

    def revoke(self, actor: str, target: str) -> str:
        g = self._gate(actor, "scope.authorise")
        if g:
            return g
        if target not in self.auths:
            return "not-found"
        del self.auths[target]
        self.events.append(("scope.revoked", actor, target))
        return "ok"

    def set_kill(self, actor: str, on: bool) -> str:
        g = self._gate(actor, "settings.manage")
        if g:
            return g
        self.kill = on
        self.events.append(("assessment.kill_switch", actor, on))
        return "ok"

    def enable_domain(self, actor: str, domain: str, on: bool) -> str:
        """Turning active work on needs scope.authorise; turning it off needs only
        policies.manage over the domain (anyone who manages it can stop it)."""
        if on:
            g = self._gate(actor, "scope.authorise")
            if g:
                return g
        else:
            g = self.policy._gate(actor, "policies.manage")
            if g:
                return g
            if not self.policy.covers(actor, "policies.manage", domain):
                return "permission-denied"
        self.enabled[domain] = on
        self.events.append(("assessment.domain_enabled", actor, domain, on))
        return "ok"

    def discover(self, parent: str, names: list[str]) -> list[str]:
        """Discovery results: new names become discovered assets, never authorised."""
        added = []
        for n in sorted(names):
            if n not in self.assets:
                self.assets[n] = "discovered"
                added.append(n)
                self.events.append(("asset.discovered", parent, n))
                if self.weaken.get("discovery_authorises") and parent in self.auths:
                    a = self.auths[parent]
                    self.auths[n] = Authorisation(n, a.kinds, a.windows, a.cidrs)
        return added

    def asset_transition(self, name: str, state: str) -> None:
        """WP-011 lifecycle: leaving managed revokes authorisation (LC rules)."""
        self.assets[name] = state
        if state != "managed":
            self.auths.pop(name, None)

    # -- guard (S2, S4) ------------------------------------------------------------------------

    def conditions(self, job: Job, now: int, phase: str) -> str | None:
        """Every non-destination rule of S2 in order; None when all hold."""
        w = self.weaken
        if self.kill and not (w.get("kill_switch_new_only") and phase == "step"):
            return "kill-switch"
        if self.assets.get(job.target) is None:
            return "unknown-target"
        auth = self.auths.get(job.target)
        ignore_revocation = w.get("revocation_ignored_running") and phase == "step"
        if (self.assets[job.target] != "managed" or auth is None) and not ignore_revocation:
            return "not-authorised"
        if auth is not None:
            kinds = set(auth.kinds)
            if w.get("kind_conflation") and "active" in kinds:
                kinds.add("discovery")
            if job.kind not in kinds:
                return "kind-not-authorised"
            in_window = any(s <= now < e for s, e in auth.windows)
            if not in_window and not (w.get("window_start_only") and phase == "step"):
                return "outside-window"
        d = domain_of(job.target)
        if d is None or not self.enabled.get(d, False):
            return "domain-disabled"
        if d is not None and not self.policy.resolve(d)["checks"][job.check]["enabled"]["value"]:
            return "check-disabled"
        return None

    def _allowed_address(self, target: str, address: str) -> bool:
        """Public stand-ins are allowed. An address the WP-007 rule calls forbidden is allowed
        only inside the target's own CIDR grant. Any other address would be a real public
        address, which this offline model never treats as reachable: refused too."""
        a = ipaddress.ip_address(address)
        if any(a in n for n in SIMULATED_PUBLIC):
            return True
        if not outbound.forbidden(address):
            return False
        grants = (
            [c for au in self.auths.values() for c in au.cidrs]
            if self.weaken.get("cidr_any_name")
            else list(self.auths[target].cidrs if target in self.auths else ())
        )
        return any(a in ipaddress.ip_network(c) for c in grants)

    def _resolve(self, name: str) -> list[str]:
        i = self.resolutions.get(name, 0)
        answers = self.resolver.get(name, [[]])
        self.resolutions[name] = i + 1
        return list(answers[min(i, len(answers) - 1)])

    def destination(self, job: Job, step: tuple[str, str, int]) -> str | None:
        kind, arg, _ = step
        host = arg
        if kind == "redirect":
            u = urlsplit(arg)
            if not self.weaken.get("redirect_unchecked"):
                if u.scheme != "https":
                    return "redirect-scheme"
                if u.hostname != job.target or (u.port or 443) != 443:
                    return "redirect-out-of-scope"
            host = u.hostname or ""
        answers = self._resolve(host)
        if not answers:
            return "resolution-failed"
        checked = answers[:1] if self.weaken.get("first_answer_only") else answers
        if kind == "redirect" and self.weaken.get("redirect_unchecked"):
            checked = []
        if any(not self._allowed_address(job.target, a) for a in checked):
            return "sensitive-destination"
        pinned = sorted(answers, key=lambda a: (ipaddress.ip_address(a).version, a))[0]
        dialled = self._resolve(host)[0] if self.weaken.get("no_pin") else pinned
        peer = self.peers.get((host, dialled), dialled)
        job.pinned.append(peer)
        if peer != pinned and not self.weaken.get("peer_unchecked"):
            return "destination-mismatch"
        return None

    # -- scheduler (S5, S6) --------------------------------------------------------------------

    def _refuse(self, job: Job, rule: str, now: int, where: str) -> None:
        job.status, job.reason = "stopped", rule
        if not self.weaken.get("no_scope_refusal_audit"):
            self.events.append(("assessment.refused", job.id, rule, where, now))
        self.events.append(("assessment.stopped", job.id, rule, now))

    def enqueue(self, job: Job, now: int) -> Job:
        rule = self.conditions(job, now, "enqueue")
        if rule:
            self._refuse(job, rule, now, f"https://{job.target}:443")
        else:
            self.events.append(("assessment.queued", job.id, now))
        return job


def outcome(job: Job) -> str:
    """WP-013 mapping of a job's end (S5)."""
    if job.status == "done":
        return "result"
    if job.reason in ("resolution-failed", "deadline"):
        return "ERROR"
    if job.status == "stopped":
        return "UNKNOWN assessment-stopped"
    return job.status


def run(
    world: World,
    jobs: list[Job],
    events: list[tuple[int, str, tuple]],
    horizon: int = 120,
    workers: int = 1,
) -> list[tuple[int, str, tuple, str]]:
    """Discrete-time scheduler. `events` are (time, operation, args) applied at the start of
    that tick through the World's authorised operations. Returns the event outcomes."""
    log = []
    queue: list[Job] = []
    running: list[Job] = []
    pending = sorted(jobs, key=lambda j: (j.next_at, j.id))
    for t in range(horizon + 1):
        for when, op, args in events:
            if when == t:
                log.append((t, op, args, getattr(world, op)(*args)))
        for j in [j for j in pending if j.next_at == t]:
            pending.remove(j)
            world.enqueue(j, t)
            if j.status == "queued":
                queue.append(j)
        if not world.weaken.get("no_queue_sweep") and not world.weaken.get("check_at_enqueue_only"):
            for j in list(queue):
                rule = world.conditions(j, t, "queue")
                if rule:
                    queue.remove(j)
                    world._refuse(j, rule, t, f"https://{j.target}:443")
        for j in list(running):
            if j.next_at > t:
                continue
            if j.step_index == len(j.steps):
                j.status = "done"
                running.remove(j)
                world.events.append(("assessment.completed", j.id, t))
                continue
            _step(world, j, t, running)
        while queue and len(running) < workers:
            j = queue.pop(0)
            if not world.weaken.get("check_at_enqueue_only"):
                rule = world.conditions(j, t, "start")
                if rule:
                    world._refuse(j, rule, t, f"https://{j.target}:443")
                    continue
            j.status = "running"
            world.events.append(("assessment.started", j.id, t))
            running.append(j)
            _step(world, j, t, running)
    return log


def _step(world: World, j: Job, t: int, running: list[Job]) -> None:
    step = j.steps[j.step_index]
    if not world.weaken.get("check_at_enqueue_only"):
        rule = world.conditions(j, t, "step")
        if rule:
            running.remove(j)
            world._refuse(j, rule, t, f"https://{j.target}:443")
            return
    rule = world.destination(j, step)
    if rule:
        running.remove(j)
        host = urlsplit(step[1]).hostname if step[0] == "redirect" else step[1]
        world._refuse(j, rule, t, f"https://{host}:443")
        return
    duration = step[2]
    if duration > STEP_BOUND:
        j.executed.append((t, t + STEP_BOUND, step[1]))
        running.remove(j)
        world._refuse(j, "deadline", t + STEP_BOUND, f"https://{j.target}:443")
        return
    j.executed.append((t, t + duration, step[1]))
    j.step_index += 1
    j.next_at = t + duration
