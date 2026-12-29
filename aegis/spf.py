"""SPF (RFC 7208): reading a record, counting its lookups and checking an address against it."""

import functools
import ipaddress
import re
from dataclasses import dataclass, field

TERM = re.compile(r"([+?~-]?)(all|include|a|mx|ptr|ip4|ip6|exists)(?::([^/]*(?:/[^/]*[^/\d][^/]*)*))?((?:/\d+)?(?://\d+)?)", re.I)
MODIFIER = re.compile(r"([a-z][a-z0-9_.-]*)=(.*)", re.I)
RESULT = {"+": "pass", "": "pass", "-": "fail", "~": "softfail", "?": "neutral"}
MAX_LOOKUPS = 10
WIDE = {4: 8, 6: 16}  # shorter prefixes cover more than any mail service needs
MAX_VOID = 2  # lookups that find nothing
MAX_STEPS = 50  # AEGIS follows this many entries of one check. Receivers stop at ten, so a longer record is broken anyway


@dataclass
class Record:
    terms: list = field(default_factory=list)  # (qualifier, mechanism, value, prefix)
    redirect: str = ""
    bad: list = field(default_factory=list)


@functools.lru_cache(maxsize=500)
def parse(text: str) -> Record:
    """The result is shared, so callers must not change it."""
    record, once = Record(), set()
    for word in text.split()[1:]:
        if m := re.fullmatch(MODIFIER, word):
            if (kind := m[1].lower()) in ("redirect", "exp"):
                if kind in once or not m[2]:  # each may appear only once
                    record.bad.append(word)
                once.add(kind)
            if kind == "redirect":
                record.redirect = m[2].lower().rstrip(".")
            continue
        if m := re.match(r"([+?~-]?)(ip4|ip6):(.+)", word, re.I):
            try:
                network = ipaddress.ip_network(m[3], strict=False)
                if network.version != int(m[2][2]):
                    raise ValueError
                record.terms.append((m[1], m[2].lower(), network, ""))
            except ValueError:
                record.bad.append(word)
            continue
        m = re.fullmatch(TERM, word)
        name = m and m[2].lower()
        if not m or name in ("ip4", "ip6") or (name in ("include", "exists")) != bool(m[3]) and name not in ("a", "mx", "ptr"):
            record.bad.append(word)
            continue
        v4, _, v6 = m[4].partition("//")
        if int(v4.lstrip("/") or 0) > 32 or int(v6 or 0) > 128 or m[4] and name not in ("a", "mx"):
            record.bad.append(word)
            continue
        record.terms.append((m[1], name, (m[3] or "").lower().rstrip("."), m[4]))
    return record


def lookup(dns, name):
    """(record text, problem). Problem: '', 'none', 'nxdomain', 'multiple' or 'unknown'."""
    answer = dns.get(name, "TXT")
    if not answer.known:
        return "", "unknown"
    found = [v for v in answer.values if re.match(r"v=spf1( |$)", v, re.I)]
    if len(found) == 1:
        return found[0], ""
    return ("", "multiple") if found else ("", "nxdomain" if answer.status == "nxdomain" else "none")


def size(name, texts) -> int:
    """Bytes of the DNS answer that holds all TXT records of this name."""
    return 12 + len(name) + 6 + sum(12 + (n := len(t.encode())) + -(-n // 255) for t in texts)


@dataclass
class Tree:
    lookups: int = 0
    entries: list = field(default_factory=list)  # every entry that needs a lookup: depth, text, lookups (with those inside it), note
    names: list = field(default_factory=list)  # every name another party could control, with its problem
    bad: list = field(default_factory=list)  # (where, entry, reason)
    void: list = field(default_factory=list)  # entries whose lookup finds nothing
    crowded: list = field(default_factory=list)  # (name, number of mail servers) of mx entries above the limit
    wide: list = field(default_factory=list)  # (where, entry) that let a large part of the internet pass
    unknown: bool = False


def _wide(term) -> str:
    """The entry as text if it lets too many addresses pass."""
    qualifier, mechanism, value, prefix = term
    if RESULT[qualifier] != "pass":
        return ""
    if mechanism in ("ip4", "ip6"):
        return f"{mechanism}:{value}" if value.prefixlen < WIDE[value.version] else ""
    v4, _, v6 = prefix.partition("//")
    v4 = v4.lstrip("/")
    return f"{mechanism}{':' + value if value else ''}{prefix}" if v4 and int(v4) < WIDE[4] or v6 and int(v6) < WIDE[6] else ""


def tree(dns, name, record_text) -> Tree:
    """Follow includes and redirects of one record. The count is the most a receiver can need, for a server that matches nothing."""
    result = Tree()

    def walk(at, text, path, passes=True):
        record = parse(text)
        result.bad += [(at, w, "") for w in record.bad]
        end = next((i for i, (_, m, _, _) in enumerate(record.terms) if m == "all"), None)
        if passes:
            result.wide += [(at, w) for w in map(_wide, record.terms[:end]) if w]
            if end is not None and len(path) > 1 and RESULT[record.terms[end][0]] == "pass":
                result.wide.append((at, "+all"))
        links = [(m, v or at, prefix, RESULT[q] == "pass") for q, m, v, prefix in record.terms[:end] if m in ("include", "a", "mx", "ptr", "exists")]
        if record.redirect and end is None:
            links.append(("redirect", record.redirect, "", True))
        for mechanism, target, prefix, good in links:
            result.lookups += 1
            if result.lookups > 50:
                return
            shown = mechanism + ("" if target == at else ("=" if mechanism == "redirect" else ":") + target) + prefix
            entry = {"depth": len(path) - 1, "text": shown, "lookups": 1, "note": ""}
            result.entries.append(entry)
            before = result.lookups
            if "%" in target or mechanism == "ptr":
                continue
            if mechanism in ("include", "redirect"):
                inner, problem = lookup(dns, target)
                result.names.append((target, problem))
                found = problem not in ("none", "nxdomain")
                if target in path:
                    result.bad.append((at, shown, "It leads back to itself."))
                elif inner:
                    walk(target, inner, path | {target}, passes and good)
            elif mechanism == "mx":
                answer = dns.get(target, "MX")
                found, problem = bool(answer.values) or not answer.known, "" if answer.known else "unknown"
                if len(answer.values) > MAX_LOOKUPS:
                    result.crowded.append((target, len(answer.values)))
                    entry["note"] = f"{len(answer.values)} mail servers, 10 allowed"
                if target != at:
                    result.names.append((target, "nxdomain" if answer.status == "nxdomain" else ""))
            else:
                addresses, certain = dns.addresses(target)
                found, problem = bool(addresses) or not certain, "" if addresses or certain else "unknown"
                if target != at and mechanism == "a":
                    result.names.append((target, "nxdomain" if dns.get(target, "A").status == "nxdomain" else ""))
            if problem == "unknown":
                result.unknown, entry["note"] = True, "could not be read"
            elif not found:
                result.void.append(shown)
                entry["note"] = "finds nothing"
            entry["lookups"] += result.lookups - before

    walk(name, record_text, {name})
    return result


def check(dns, ip: str, name: str, depth: int = 0, steps=None) -> str:
    """pass, fail, softfail, neutral, none, permerror or unknown for one sending address today. All levels share the steps, so that a
    hostile record, which includes others many times on each level, cannot keep AEGIS busy."""
    steps = [0] if steps is None else steps
    text, problem = lookup(dns, name)
    if problem:
        return {"unknown": "unknown", "multiple": "permerror"}.get(problem, "none")
    if depth > 10:
        return "permerror"
    record, address, unsure = parse(text), ipaddress.ip_address(ip), False
    if record.bad:
        return "permerror"
    for qualifier, mechanism, value, prefix in record.terms:
        hit = False
        if mechanism in ("include", "a", "mx"):
            steps[0] += 1
            if steps[0] > MAX_STEPS:
                return "permerror"
        if mechanism == "all":
            hit = True
        elif mechanism in ("ip4", "ip6"):
            hit = address in value
        elif mechanism in ("ptr", "exists") or "%" in str(value):
            unsure = True
        elif mechanism == "include":
            inner = check(dns, ip, value, depth + 1, steps)
            if inner in ("none", "permerror"):
                return "unknown" if unsure else "permerror"
            unsure |= inner == "unknown"
            hit = inner == "pass"
        else:
            hosts = [value or name]
            if mechanism == "mx":
                answer = dns.get(hosts[0], "MX")
                unsure |= not answer.known
                hosts = [v.split()[1] for v in answer.values][:MAX_STEPS]
            for host in hosts:
                addresses, certain = dns.addresses(host)
                unsure |= not certain
                hit |= any(address in network for network in _networks(addresses, prefix))
        if hit:
            # An earlier part that could not be evaluated might have matched first.
            return "unknown" if unsure and RESULT[qualifier] != "pass" else RESULT[qualifier]
    if record.redirect and "%" not in record.redirect:
        steps[0] += 1
        inner = check(dns, ip, record.redirect, depth + 1, steps) if steps[0] <= MAX_STEPS else "permerror"
        return "unknown" if unsure and inner != "pass" else ("permerror" if inner == "none" else inner)
    return "unknown" if unsure or record.redirect else "neutral"


def _networks(addresses, prefix):
    v4, _, v6 = prefix.partition("//")
    v4 = v4.lstrip("/")
    for a in addresses:
        length = v6 if ":" in a else v4
        try:
            yield ipaddress.ip_network(f"{a}/{length}" if length else a, strict=False)
        except ValueError:
            pass
