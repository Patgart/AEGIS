"""Looks at one domain and says what is wrong. No storage here: facts in, findings out."""

import base64
import json
import re
import time
from dataclasses import dataclass, field

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_der_public_key

from . import dnssec, incoming, spf, watch
from .dnsclient import ALL_SUFFIXES, Answer, is_name, registrable, within
from .web_fetch import FetchError, fetch

AREAS = ("forgery", "mail", "names", "dns")
SEVERITIES = ("critical", "high", "medium")
UNTRUSTED = "AEGIS has reports about your mail, but none from a reporter that an administrator trusts. Anybody can forge a report, so it does not judge your mail yet."
MIN_MAILS = 20  # fewer mails than this from one sender never raise an alarm
MAX_NAMES = 800
PROBE = "aegis-check-7f3k9q"  # a name that nobody uses
MAX_SELECTORS = 50
COMMON_NAMES = tuple("""www mail autodiscover mta-sts webmail smtp imap owa remote vpn ftp portal shop store blog news newsletter info support help
    helpdesk status docs wiki cdn static assets media images img api app apps login sso auth dev test staging stage demo beta old new intranet
    extranet cloud files download events jobs careers booking tickets sip lyncdiscover enterpriseregistration enterpriseenrollment email click links
    go marketing""".split())
# Names here can usually be registered by anyone once the previous owner gives them up.
SHARED = ("cloudapp.net", "cloudapp.azure.com", "trafficmanager.net", "azureedge.net", "azure-api.net",
          "azurecontainer.io", "blob.core.windows.net", "elasticbeanstalk.com")


@dataclass
class Sender:
    ip: str
    mails: int
    last: int
    dkim_aligned: bool
    spf_domains: tuple  # aligned domains for which SPF passed


@dataclass
class Selector:
    name: str  # selector._domainkey.domain
    mails: int
    last: int


@dataclass
class Reports:
    """What the trusted reports say about the last 30 days."""

    senders: list = field(default_factory=list)
    selectors: list = field(default_factory=list)
    names: list = field(default_factory=list)  # names seen in mail that passed DMARC
    logged: list = field(default_factory=list)  # names from certificate logs, if somebody switched that on
    froms: list = field(default_factory=list)  # (name, mails, failed) for each subdomain in a From line in the last 90 days, trusted or not
    latest: int = 0
    days: int = 0  # number of days with reports in the 30 days before the latest one
    mailbox_ok: bool = False
    address: str = ""  # a connected mailbox, for the proposed record
    addresses: tuple = ()  # all connected mailboxes
    complete: bool = False  # every mailbox was read completely since this domain was added
    received: bool = False  # any report was stored, trusted or not
    sends: bool = False  # any report shows mail that passes DMARC
    use: str = ""  # what the domain is used for, see senders.USES
    untrusted: str = ""  # set when there are reports, but no trusted one
    tls: dict | None = None  # encrypted delivery in the last 14 days, see incoming.recent
    stale: str = ""  # why the results about mail are out of date


@dataclass
class Result:
    findings: list = field(default_factory=list)
    unknown: dict = field(default_factory=dict)  # area -> reasons
    records: list = field(default_factory=list)  # (kind, name, Answer or list) to compare with the last pass
    labels: dict = field(default_factory=dict)  # area -> short text when nothing is wrong
    facts: dict = field(default_factory=dict)
    internal: bool = False

    def add(self, key, area, severity, title, text, fix, record="", about=()):
        """about: what exactly has this problem, if the key does not say it. A new name in it ends an acknowledgement."""
        self.findings.append({"key": key, "area": area, "severity": severity, "title": title, "text": text,
                              "fix": fix, "record": record, "about": json.dumps(sorted(set(about)))})

    def doubt(self, area, reason):
        self.unknown.setdefault(area, [])
        if reason not in self.unknown[area]:
            self.unknown[area].append(reason)


def tags(record: str) -> dict:
    pairs = (p.partition("=") for p in record.split(";") if "=" in p)
    return {k.strip().lower(): v.strip() for k, _, v in pairs}


def key_bits(record: str) -> int:
    """Length of an RSA key, 0 for other or unreadable keys."""
    try:
        key = load_der_public_key(base64.b64decode("".join(tags(record).get("p", "").split())))
    except (ValueError, UnsupportedAlgorithm):
        return 0
    return key.key_size if isinstance(key, RSAPublicKey) else 0


def dmarc_records(dns, name):
    answer = dns.get(f"_dmarc.{name}", "TXT")
    return answer, [v for v in answer.values if re.match(r"v\s*=\s*DMARC1\s*(;|$)", v)]


def examine(dns, domain: str, reports: Reports, extra_names=(), rdap=lambda _: "unknown", get=fetch, now=0) -> Result:
    r = Result()
    ns = dns.get(domain, "NS")
    if ns.status == "nxdomain":
        r.add("no-domain", "dns", "critical", "This domain does not exist in public DNS",
              "The DNS server answers that the name does not exist.",
              "Check the spelling and whether the registration has expired.")
        for area in ("forgery", "mail", "names"):
            r.doubt(area, "The domain does not exist.")
        return r
    if ns.status == "ok" and all(_is_internal(dns, host) for host in ns.values):
        r.internal = True
        for area in AREAS:
            r.doubt(area, "The DNS server in use shows an internal version of this domain.")
        return r
    _dmarc(r, dns, domain, reports)
    _mail(r, dns, domain, reports, get)
    _senders(r, dns, domain, reports, now)
    _names(r, dns, domain, reports, extra_names, rdap)
    _zone(r, dns, domain, ns, rdap, now)
    return r


def _is_internal(dns, host):
    """A name server that the internet cannot reach, as in a company's internal copy of its zone."""
    if registrable(host) is None:
        return True
    addresses, certain = dns.addresses(host)
    return bool(addresses) and certain and not dns.global_addresses(host)


# --- can others send mail as us? ---------------------------------------------------------------

def _dmarc(r, dns, domain, reports):
    answer, found = dmarc_records(dns, domain)
    r.records.append(("DMARC", f"_dmarc.{domain}", found if answer.known else answer))
    address = reports.address or f"dmarc@{domain}"
    if not answer.known:
        return r.doubt("forgery", f"The DMARC record could not be read ({answer.error}).")
    if len(found) > 1:
        return r.add("dmarc-multiple", "forgery", "high", f"There are {len(found)} DMARC records",
                     "Receivers ignore all of them when there is more than one.", "Keep one record and delete the others.")
    source, record = domain, found[0] if found else ""
    if not record:
        source, record, certain = _inherited(dns, domain)
        if not certain:
            return r.doubt("forgery", "A DMARC record above this domain could not be read.")
        if record:  # a change there also changes the protection of this domain
            r.records.append(("DMARC", f"_dmarc.{source}", [record]))
    if not record:
        lookalike = [v for v in answer.values if "dmarc" in v.lower()]
        text = "Nothing asks receivers to stop forged mail, and no reports are sent."
        if lookalike:
            text = f"There is a record, but it does not begin with v=DMARC1: {lookalike[0][:200]}"
        if reports.use == "none" and not reports.sends:
            return r.add("dmarc-missing", "forgery", "high", "There is no valid DMARC record", text,
                         "Publish this record. The domain never sends mail, so receivers can refuse everything in its name. If a subdomain sends mail, "
                         "give that subdomain a record of its own first." + (extra := _second(dns, domain, address))[0],
                         f'_dmarc.{domain}. TXT "v=DMARC1; p=reject; rua=mailto:{address}"{extra[1]}')
        return r.add("dmarc-missing", "forgery", "high", "There is no valid DMARC record", text,
                     "Publish this record. It changes no delivery and only requests reports." + (extra := _second(dns, domain, address))[0],
                     f'_dmarc.{domain}. TXT "v=DMARC1; p=none; rua=mailto:{address}"{extra[1]}')
    t = tags(record)
    inherited = source != domain
    policy = (t.get("sp") or t.get("p") if inherited else t.get("p", "")) or ""
    policy = policy.lower()
    r.facts["dmarc"] = {"record": record, "from": source, "policy": policy}
    if policy not in ("none", "quarantine", "reject"):
        if not t.get("rua"):
            return r.add("dmarc-invalid", "forgery", "high", "The DMARC record has no valid policy",
                         f"Receivers ignore this record: {record[:300]}", "Set p to none, quarantine or reject.")
        policy = "none"
    if policy == "none":
        r.add("dmarc-none", "forgery", "medium", "Forged mail is only reported, not stopped",
              f"The policy {'inherited from ' + source if inherited else 'of this domain'} is none.",
              "Keep it until every sender of yours passes DMARC. Then move to quarantine.")
    elif t.get("t", "").lower() == "y":
        r.add("dmarc-testing", "forgery", "medium", "The DMARC policy is in test mode",
              f"The record says {policy}, but t=y asks receivers not to apply it fully.",
              "Remove t=y once the reports show no problem.")
    share = t.get("pct", "100")
    if policy != "none" and share.isdigit() and int(share) < 100:
        r.add("dmarc-pct", "forgery", "medium", f"Some receivers apply the policy to only {int(share)} % of forged mail",
              f"The record says pct={int(share)}. The current standard no longer knows pct, but receivers that follow the older one still obey it.",
              "Remove pct from the record once the reports show no problem.")
    if not inherited and policy != "none" and (t.get("np") or "").lower() == "none":
        r.add("dmarc-np", "forgery", "medium", "Invented subdomains are not protected",
              f"The domain has p={policy}, but np=none leaves subdomains that do not exist open to forgery.",
              "Remove np=none. No real mail comes from names that do not exist.")
    sub = (t.get("sp") or "").lower()
    if not inherited and policy in ("quarantine", "reject") and sub == "none":
        r.add("dmarc-subdomains", "forgery", "medium", "Subdomains are not protected",
              f"The domain has p={policy}, but sp=none leaves every subdomain open to forgery.",
              "Remove sp=none once the subdomains that send mail pass DMARC.")
    r.labels["forgery"] = {"reject": "Forged mail rejected", "quarantine": "Forged mail to spam"}.get(policy, "")
    _report_addresses(r, dns, source, t.get("rua", ""), reports)
    if not inherited and registrable(domain) == domain:
        _invented(r, dns, domain, t, reports)


def _invented(r, dns, domain, t, reports):
    """What np covers: names that do not exist (RFC 9989). Mail that passes DMARC is never affected, so only failing mail counts."""
    now = (t.get("np") or t.get("sp") or t.get("p") or "none").lower()
    fact = r.facts["np"] = {"now": now, "state": "done", "names": []}
    if now == "reject":
        return
    probe = dns.get(f"{PROBE}.{domain}", "A")
    if not probe.known or probe.status != "nxdomain":
        # With a wildcard, or a DNS server that never says "does not exist", every name exists and np has no effect.
        fact["state"] = "wildcard" if probe.known else "unknown"
        return
    silent = 0
    for name, mails, failed in reports.froms:
        if silent >= 3:
            fact["state"] = "unknown"
            return
        if not failed or not is_name(name) or not within(name, domain):
            continue
        answer = dns.get(name, "A")
        silent = 0 if answer.known else silent + 1
        if answer.status == "nxdomain" and answer.target == name:
            fact["names"].append({"name": name, "mails": mails, "failed": failed})
    fact["state"] = "look" if fact["names"] else "ready" if reports.days >= 15 or reports.use == "none" else "wait"


def _inherited(dns, domain):
    """The record of the organisational domain: (where, record, certain)."""
    top, name = registrable(domain), domain
    found = ("", "")
    while top and name != top and "." in name:
        name = name.partition(".")[2]
        answer, records = dmarc_records(dns, name)
        if not answer.known:
            return "", "", False
        if len(records) == 1:
            found = (name, records[0])
            if tags(records[0]).get("psd", "").lower() == "n":
                break
    return *found, True


def _targets(rua) -> list[str]:
    return re.findall(r"mailto:([^,!\s]+)", rua, re.I)


def permissions(dns, domain, targets) -> list[dict]:
    """The entries that other domains need before receivers send them the reports of this domain (RFC 9990). state: ok, missing or unknown."""
    result = []
    for host in sorted({t.rpartition("@")[2].lower().rstrip(".") for t in targets}):
        if not is_name(host) or registrable(host) == registrable(domain):
            continue
        name = f"{domain}._report._dmarc.{host}"
        answer = dns.get(name, "TXT")
        agreed = any(re.match(r"v\s*=\s*DMARC1", v) for v in answer.values)
        result.append({"host": host, "record": f'{name}. TXT "v=DMARC1"', "error": answer.error or "no answer",
                       "state": "unknown" if not answer.known else "ok" if agreed else "missing"})
    return result


def _second(dns, domain, address) -> tuple[str, str]:
    """(sentence, line) for the entry that belongs to a recommended report address."""
    for p in permissions(dns, domain, [address]):
        if p["state"] == "ok":
            return f" The entry that {p['host']} needs for these reports is already published.", ""
        return (f" The reports go to another domain, so the second record is needed too. It belongs into the DNS of {p['host']}. Without it, "
                "receivers send no reports there."), "\n" + p["record"]
    return "", ""


def _report_addresses(r, dns, domain, rua, reports):
    targets, ours = _targets(rua), reports.address
    second, permission = _second(dns, domain, ours) if ours else ("", "")
    if targets and ours and reports.complete and not reports.received and not {t.lower() for t in targets} & {a.lower() for a in reports.addresses}:
        longer = re.sub(r"(rua\s*=\s*[^;]*[^;\s])", lambda m: f"{m[1]},mailto:{ours}", r.facts["dmarc"]["record"], count=1, flags=re.I)
        r.add("rua-elsewhere", "forgery", "medium", "AEGIS receives no reports for this domain",
              f"The DMARC record sends them to {', '.join(targets[:3])}, but AEGIS reads {ours}.",
              "Add the mailbox that AEGIS reads, or connect the mailbox that receives the reports." + second,
              f'_dmarc.{domain}. TXT "{longer}"{permission}')
    if not targets:
        return r.add("rua-missing", "forgery", "medium", "Nobody receives DMARC reports",
                     "The DMARC record names no address for reports (rua).",
                     "Add the address of a mailbox that AEGIS reads." + second,
                     f"rua=mailto:{reports.address or 'dmarc@' + domain}{permission}")
    r.facts["dmarc"]["permissions"] = permissions(dns, domain, targets)
    for p in r.facts["dmarc"]["permissions"]:
        if p["state"] == "missing":
            r.add(f"rua-permission:{p['host']}", "forgery", "medium", f"{p['host']} has not agreed to receive the reports",
                  "Receivers send no reports to another domain without its permission.",
                  f"Publish this record in the DNS of {p['host']}. If the domain is not yours, its owner must do it.", p["record"])
        elif p["state"] == "unknown":
            r.doubt("forgery", f"The entry that allows reports to {p['host']} could not be read ({p['error']}).")


# --- does our own mail pass? -------------------------------------------------------------------

def _mail(r, dns, domain, reports, get):
    mx = dns.get(domain, "MX")
    r.records.append(("MX", domain, mx))
    if not mx.known:
        r.doubt("mail", f"The mail servers could not be read ({mx.error}).")
    hosts = [v.split()[1] for v in mx.values if v.split()[1] != "."]
    for host in hosts:
        addresses, certain = dns.addresses(host)
        if not certain:
            r.doubt("mail", f"The mail server {host} could not be checked.")
        elif not addresses and dns.get(host, "A").status != "nxdomain":
            r.add(f"mx-dead:{host}", "mail", "high", f"The mail server {host} has no address",
                  "The MX record names a server that cannot be reached. Mail may be delayed or lost.",
                  "Correct or remove this MX record.")
    if mx.known:
        _dane(r, dns, mx, hosts)
    _spf(r, dns, domain, reports)
    if reports.tls:
        r.facts["tls"] = {k: reports.tls[k] for k in ("ok", "failed")}
        _delivery(r, reports.tls)
    for kind, name, start in (("MTA-STS", f"_mta-sts.{domain}", "v=STSv1"), ("TLS-RPT", f"_smtp._tls.{domain}", "v=TLSRPTv1")):
        answer = dns.get(name, "TXT")
        found = [v for v in answer.values if re.match(rf"{start}\s*(;|$)", v)]
        r.records.append((kind, name, found if answer.known else answer))
        if found and kind == "MTA-STS":
            _mta_sts(r, dns, domain, hosts, found, get)
        elif found:
            _tls_rpt(r, domain, found, reports)


def _usable(tlsa) -> bool:
    """Senders use only these TLSA records for mail (RFC 7672)."""
    size = {1: 32, 2: 64}.get(tlsa.mtype)
    return tlsa.usage in (2, 3) and tlsa.selector in (0, 1) and (len(tlsa.cert) == size if size else tlsa.mtype == 0 and len(tlsa.cert) > 0)


def _dane(r, dns, mx, hosts):
    """DANE works only if the MX records and the TLSA records are signed. AEGIS does not connect to the servers to compare certificates."""
    signed, servers = dnssec.signed(dns, mx) if hosts else "unsigned", []
    r.facts["incoming"] = {"hosts": hosts, "signed": signed, "dane": servers}
    for host in dict.fromkeys(hosts) if signed == "ok" else ():
        answer = dns.get(f"_25._tcp.{host}", "TLSA")
        state = "none" if answer.known and not answer.values else dnssec.signed(dns, answer)
        if state == "ok" and not any(_usable(t) for t in answer.rrset):
            state = "invalid"
        servers.append({"host": host, "state": state, "records": answer.values[:10]})
        if state == "invalid":
            r.add(f"dane-invalid:{host}", "mail", "medium", f"No TLSA record of {host} can be used", "Senders accept only records that begin with 2 or 3 and "
                  "have the right length.", "Publish a record of the form 3 1 1 with the SHA-256 hash of the server's public key, or remove these.")
        elif state == "broken":
            r.add(f"dane-invalid:{host}", "mail", "high", f"The signature of the TLSA record of {host} is not valid", "Senders that check it cannot deliver "
                  "to this server.", "Whoever runs the DNS zone of this server must repair the signatures.")


def _delivery(r, tls):
    total = tls["ok"] + tls["failed"]
    if tls["failed"] < 5 or tls["failed"] < total * 0.01:
        return
    short, fix = incoming.FAILURES.get(tls["kind"], incoming.OTHER)
    r.add("tls-failing", "mail", "high" if tls["lost"] else "medium", "Others have trouble delivering encrypted mail to you",
          f"In the TLS reports of the last 14 days, {tls['failed']:,} of {total:,} connections failed. The most frequent reason"
          f"{' at ' + tls['host'] if tls['host'] else ''}: {short[0].lower() + short[1:]}.", fix + " The page Incoming mail shows all reasons.")


def _spf(r, dns, domain, reports):
    text, problem = spf.lookup(dns, domain)
    answer = dns.get(domain, "TXT")
    found = [v for v in answer.values if v.lower().startswith("v=spf1")]
    r.records.append(("SPF", domain, found if answer.known else answer))
    if problem == "unknown":
        return r.doubt("mail", f"The SPF record could not be read ({answer.error}).")
    if problem == "multiple":
        return r.add("spf-multiple", "mail", "high", f"There are {len(found)} SPF records",
                     "SPF fails for all mail when there is more than one.", "Merge them into one record.")
    if problem:
        if registrable(domain) == domain:
            text, fix, record = "Receivers cannot tell which servers may send for this domain.", "", ""
            if reports.sends:
                text += " The reports show mail that passes DMARC, so the domain does send mail."
                fix = "Publish a record that lists the servers and services that send for you. Each service tells you which entry it needs."
            elif reports.use == "none":
                fix, record = "Publish this record. It says that no server may send for this domain.", f'{domain}. TXT "v=spf1 -all"'
            elif reports.use:
                fix = "Publish a record that lists the servers and services that send for you. Each service tells you which entry it needs."
            else:
                fix = ("If the domain sends mail, publish a record that lists the servers and services that send for you. If it never does, say so "
                       "on the page of the domain. AEGIS then shows the record to publish.")
            r.add("spf-missing", "mail", "medium", "There is no SPF record", text, fix, record)
        return None
    tree = spf.tree(dns, domain, text)
    r.facts["spf"] = {"lookups": tree.lookups, "void": len(tree.void), "entries": tree.entries, "certain": not tree.unknown,
                      "size": spf.size(domain, answer.values)}
    if tree.unknown:
        r.doubt("mail", "A part of the SPF record could not be read.")
    if tree.bad:
        where, word, reason = tree.bad[0]
        r.add("spf-syntax", "mail", "high", "The SPF record contains an error",
              f"{where} contains '{word[:100]}'. {reason + ' ' if reason else ''}SPF fails for all mail.", "Correct or remove this entry.", about=[word])
    if tree.lookups > spf.MAX_LOOKUPS:
        r.add("spf-lookups", "mail", "high", f"SPF needs {tree.lookups} DNS lookups, but only 10 are allowed",
              "Many receivers stop at the tenth lookup and treat SPF as failed.",
              "Remove entries for services you no longer use, or move a service to a subdomain. The DNS page shows how many lookups each entry needs.")
    if len(tree.void) > spf.MAX_VOID:
        r.add("spf-void", "mail", "high", f"{len(tree.void)} SPF entries find nothing, but only 2 may",
              f"No DNS record answers for {', '.join(tree.void[:5])}. Receivers that follow the standard then treat SPF as failed.",
              "Remove these entries or correct the names.", about=tree.void)
    for name, count in tree.crowded:
        r.add(f"spf-mx:{name}", "mail", "high", f"The mx entry for {name} leads to {count} mail servers, but only 10 are allowed",
              "Receivers that follow the standard then treat SPF as failed.", "Replace the mx entry with the addresses of the servers that send mail.")
    own = spf.parse(text)
    kinds = [m for _, m, _, _ in own.terms]
    if "ptr" in kinds:
        r.add("spf-ptr", "mail", "medium", "SPF uses the outdated ptr entry",
              "The standard says that ptr should no longer be published.", "Replace it with the addresses or names of your servers.")
    if "all" in kinds and (kinds[-1] != "all" or own.redirect):
        r.add("spf-ignored", "mail", "medium", "Receivers ignore a part of the SPF record",
              "They stop at 'all'. Entries after it and a redirect have no effect.",
              "Move the entries you need in front of 'all' and delete the rest.")
    for name, trouble in tree.names:
        if trouble in ("none", "multiple"):
            r.add(f"spf-include:{name}", "mail", "high", f"SPF refers to {name}, which has no valid SPF record",
                  "SPF fails for mail that is checked against this entry.", "Correct or remove this entry.")
    if "all" in kinds and own.terms[kinds.index("all")][0] in ("", "+"):
        r.add("spf-all", "forgery", "high", "SPF allows every server in the world to send as you",
              "The record contains +all.", "Replace it with ~all.")
    if tree.wide:
        r.add("spf-wide", "forgery", "high", "SPF allows a large part of the internet to send as you",
              _listed([f"{entry}{'' if where == domain else f' in the record of {where}'}" for where, entry in tree.wide]) + " covers far more servers than any mail service has.",
              "Replace such an entry with the addresses of your own servers. If it is in the record of a service, remove the include and tell the service.",
              about=[entry for _, entry in tree.wide])
    return None


def _listed(items) -> str:
    return ", ".join(items[:3]) + (f" and {len(items) - 3} more" if len(items) > 3 else "")


def report_targets(record) -> list[str]:
    """The addresses in a TLS-RPT record that senders can use."""
    uris = (u.strip() for u in tags(record).get("rua", "").split(","))
    return [u for u in uris if re.fullmatch(r"mailto:[^@\s]+@[^@\s]+|https://[^/\s]+\S*", u, re.I)]


def _tls_rpt(r, domain, found, reports):
    if len(found) == 1 and report_targets(found[0]):
        r.facts["tls-rpt"] = report_targets(found[0])
        return
    r.add("tls-rpt-invalid", "mail", "medium", "The TLS-RPT record does not work",
          f"There are {len(found)} records, but only one is allowed." if len(found) > 1 else "The record names no valid address for the reports (rua).",
          "Publish exactly one record with an address that receives the reports.",
          f'_smtp._tls.{domain}. TXT "v=TLSRPTv1; rua=mailto:{reports.address or "tls-reports@" + domain}"')


def _mta_sts(r, dns, domain, hosts, found, get):
    if len(found) > 1 or not re.fullmatch(r"[A-Za-z0-9]{1,32}", tags(found[0]).get("id", "")):
        return r.add("mta-sts-record", "mail", "medium", "The MTA-STS record does not work",
                     f"There are {len(found)} records, but only one is allowed." if len(found) > 1 else
                     "The record needs an id of 1 to 32 letters and digits.",
                     "Publish exactly one record, for example with the present date and time as the id.",
                     f'_mta-sts.{domain}. TXT "v=STSv1; id={time.strftime("%Y%m%d%H%M%S", time.gmtime())}"')
    try:
        status, body = get(dns, f"https://mta-sts.{domain}/.well-known/mta-sts.txt", 65536)
    except FetchError as e:
        status, body = 0, str(e).encode()
    if status != 200:
        return r.add("mta-sts-policy", "mail", "medium", "The MTA-STS policy cannot be read",
                     f"DNS announces a policy, but https://mta-sts.{domain} does not deliver it "
                     f"({f'HTTP {status}' if status else body.decode()[:150]}).",
                     "Publish the policy file or remove the _mta-sts record.")
    fields = [line.partition(":") for line in body.decode("utf-8", "replace").splitlines()]
    fields = [(k.strip().lower(), v.strip().lower()) for k, _, v in fields]
    mode, patterns = dict(fields).get("mode", ""), [v for k, v in fields if k == "mx"]
    r.facts["mta-sts"] = mode if mode in ("enforce", "testing", "none") else ""
    age = dict(fields).get("max_age", "")
    if dict(fields).get("version") != "stsv1" or not r.facts["mta-sts"] or mode != "none" and not patterns or not age.isdigit():
        r.facts["mta-sts"] = ""
        return r.add("mta-sts-policy", "mail", "medium", "The MTA-STS policy is not valid",
                     "The policy file needs the lines version: STSv1, mode, max_age and at least one mx.", "Correct the policy file, then change the "
                     "id in the _mta-sts record. The page Incoming mail shows a complete file.")
    if mode == "none":
        return r.add("mta-sts-off", "mail", "medium", "MTA-STS is announced but switched off",
                     "The policy file says mode: none, so senders treat the domain as if it had no policy.",
                     "Set the mode to testing to begin. If you want to end MTA-STS, delete the _mta-sts record and the file once the former max_age is over.")
    missed = [h for h in hosts if not any(
        h == p or p.startswith("*.") and h.partition(".")[2] == p[2:] for p in patterns)]
    if missed and mode in ("enforce", "testing"):
        r.add("mta-sts-mx", "mail", "high" if mode == "enforce" else "medium",
              "The MTA-STS policy does not name all mail servers",
              f"Missing: {', '.join(missed[:5])}." + (" Senders that follow the policy refuse to deliver to them."
                                                       if mode == "enforce" else " The policy is in test mode."),
              "Add these servers to the policy file, then change the id in the _mta-sts record.", about=missed)
    return None


# --- today's DNS against the mail that was really sent -----------------------------------------

def _senders(r, dns, domain, reports, now):
    r.facts["reports"] = {"days": reports.days, "senders": len(reports.senders), "untrusted": bool(reports.untrusted)}
    if reports.stale:
        r.doubt("mail", reports.stale)
    if reports.untrusted:
        r.doubt("mail", reports.untrusted)
    missed, unsure = [], 0
    for s in sorted(reports.senders, key=lambda s: -s.mails)[:300]:
        if s.mails < MIN_MAILS or not s.spf_domains:
            continue
        results = {spf.check(dns, s.ip, d) for d in s.spf_domains}
        if results <= {"unknown"}:
            unsure += 1
        elif "pass" not in results and "unknown" not in results:
            missed.append(s)
    if unsure:
        r.doubt("mail", f"SPF could not be compared for {unsure} senders.")
    if missed:
        alone = [s for s in missed if not s.dkim_aligned]
        listed = ", ".join(f"{s.ip} ({s.mails:,} mails)" for s in missed[:5])
        more = f" and {len(missed) - 5} more" if len(missed) > 5 else ""
        r.add("spf-misses-sender", "mail", "critical" if alone else "high",
              "Today's SPF no longer covers " + ("a sender" if len(missed) == 1 else f"{len(missed)} senders") +
              " that passed in the last 30 days",
              f"{listed}{more}. " + ("Some of this mail has no DKIM signature of your domain and now fails DMARC."
                                     if alone else "The mail still passes DMARC through DKIM."),
              "Add it to SPF again only if you know this server and it sends for you. Whoever runs a server in your SPF record can send as you. "
              "If you removed it on purpose, no action is needed.", about=[watch.network(s.ip) for s in missed])
    r.facts["dkim"] = {}
    for s in reports.selectors[:MAX_SELECTORS]:
        answer = dns.get(s.name, "TXT")
        keys = [v for v in answer.values if "p=" in v.replace(" ", "")]
        r.records.append(("DKIM", s.name, keys if answer.known else answer))
        if not answer.known:
            r.doubt("mail", f"The DKIM key {s.name} could not be read.")
        elif not any(tags(k).get("p") for k in keys) and s.mails >= MIN_MAILS and s.last >= reports.latest - 3 * 86400:
            r.add(f"dkim-missing:{s.name}", "mail", "critical", "A DKIM key in use is missing from DNS",
                  f"Until the latest reports, mail was signed with the key {s.name} ({s.mails:,} mails in 30 days). "
                  "The key is no longer there, so these signatures fail.",
                  "Publish the key again, or check that the sender now signs with another key.")
        elif any(tags(k).get("p") for k in keys):
            bits = r.facts["dkim"][s.name] = max(key_bits(k) for k in keys)
            if 0 < bits < 1024:
                r.add(f"dkim-weak:{s.name}", "mail", "high", "A DKIM key is too short",
                      f"The key {s.name} has {bits} bits. At least 1024 are required, 2048 are recommended.",
                      "Create a new key with 2048 bits in the system that signs this mail and publish it.")
    if reports.latest and reports.mailbox_ok and reports.days >= 15 and now - reports.latest > 5 * 86400:
        r.add("reports-stopped", "mail", "high", "DMARC reports have stopped",
              f"The latest report ended {(now - reports.latest) // 86400} days ago. Before, reports came almost daily.",
              "Check the rua address in the DMARC record and whether the mailbox still receives mail.")


# --- do all known names lead somewhere safe? ---------------------------------------------------

def dead_end(dns, target, rdap):
    """What it means that this name does not exist: (severity, explanation) or None if unclear."""
    base = registrable(target)
    if base is None:
        return "medium", f"{target} does not exist."
    own = ALL_SUFFIXES.privatesuffix(target)
    if any(within(target, s) and target != s for s in SHARED) or (own and own != base):
        return "high", (f"{target} no longer exists. At this provider another customer can usually claim a name "
                        "that was given up, and then controls yours.")
    answer = dns.get(base, "NS")
    if not answer.known:
        return None
    if answer.status != "nxdomain":
        return "medium", f"{target} does not exist, but its domain {base} is registered."
    registered = rdap(base)
    if registered == "no":
        return "critical", f"{base} is not registered. Anyone can register it and then controls this name."
    if registered == "yes":
        return "high", f"{base} is registered but switched off. It may become available to anyone soon."
    return "high", f"{base} does not exist in DNS and is probably not registered. The registry gave no confirmation."


def _leads_to(dns, name):
    """(last target, status, addresses) of a name that exists, None otherwise."""
    if dns.get(name, "CNAME").status in ("nxdomain", "error"):
        return None
    answer = dns.get(name, "A")
    if not answer.known:
        return None
    return (answer.target if answer.target != name else ""), answer.status, tuple(answer.values)


def _names(r, dns, domain, reports, extra_names, rdap):
    common = {f"{n}.{domain}" for n in COMMON_NAMES[4:]}  # earlier versions always listed the first four
    # A wildcard answers for every name, so a guessed name with the same answer says nothing.
    wild = _leads_to(dns, f"{PROBE}.{domain}")
    if wild and wild[1] == "nxdomain":
        _dead(r, dns, rdap, f"alias:*.{domain}", "names", f"*.{domain}", wild[0], "Delete this alias if it is no longer needed.")
    names = [domain, *extra_names, *(v.split()[1] for v in dns.get(domain, "MX").values), *(s.name for s in reports.selectors[:MAX_SELECTORS]),
             *(f"{n}.{domain}" for n in COMMON_NAMES), *reports.names, *reports.logged]
    names = [n for n in dict.fromkeys(names) if within(n, domain) and is_name(n)][:MAX_NAMES]
    unclear = silent = 0
    r.facts["names"] = []
    for name in names:
        guessed = name in common and name not in extra_names
        if silent >= (3 if guessed else 10):  # do not wait for a dead DNS server hundreds of times, but say that this name was not checked
            r.records.append(("CNAME", name, Answer("error", error="not asked")))
            unclear += 1
            continue
        silent = 0 if dns.get(name, "CNAME").known else silent + 1
        if guessed:
            if wild and _leads_to(dns, name) == wild:
                continue
        alias = dns.get(name, "CNAME")
        answer = alias if alias.status == "nxdomain" else dns.get(name, "A")
        if alias.values or not alias.known:
            r.records.append(("CNAME", name, alias))
        if not answer.known:
            unclear += 1
            continue
        exists = answer.status != "nxdomain" or answer.target != name
        own = bool(answer.values or answer.status != "nxdomain" and dns.get(name, "AAAA").values)
        r.facts["names"].append({"name": name, "exists": exists, "to": answer.target if answer.target != name else "", "address": own})
        if answer.status == "nxdomain" and answer.target != name:
            _dead(r, dns, rdap, f"alias:{name}", "names", name, answer.target, "Delete this alias if it is no longer needed.")
    if unclear:
        r.doubt("names", f"{unclear} of {len(names)} names could not be checked.")
    r.labels["names"] = f"{sum(n['exists'] for n in r.facts['names'])} known name" + ("" if sum(n["exists"] for n in r.facts["names"]) == 1 else "s")
    text, _ = spf.lookup(dns, domain)
    targets = [("SPF", n) for n, p in (spf.tree(dns, domain, text).names if text else []) if p == "nxdomain"]
    targets += [("MX", h) for v in dns.get(domain, "MX").values if (h := v.split()[1]) != "."
                and dns.get(h, "A").status == "nxdomain"]
    for kind, target in dict.fromkeys(targets):
        extra = {"SPF": " Mail sent through it would pass SPF and DMARC as yours.",
                 "MX": " Whoever controls it can receive your mail."}[kind]
        _dead(r, dns, rdap, f"{kind.lower()}:{target}", "mail" if kind == "MX" else "names", f"The {kind} record", target,
              f"Remove {target} from the {kind} record.", extra)


def _dead(r, dns, rdap, key, area, subject, target, fix, extra=""):
    verdict = dead_end(dns, target, rdap)
    if verdict is None:
        return r.doubt(area, f"{target} could not be checked.")
    severity, text = verdict
    title = {"critical": f"{subject} leads to a domain nobody owns",
             "high": f"{subject} leads to a name others may be able to take over",
             "medium": f"{subject} leads nowhere"}[severity]
    return r.add(f"dead:{key}", area, severity, title, text + (extra if severity != "medium" else ""), fix, about=[target])


# --- is the zone healthy? ----------------------------------------------------------------------

def _zone(r, dns, domain, ns, rdap, now):
    if not ns.known:
        r.doubt("dns", f"The name servers could not be read ({ns.error}).")
    r.records.append(("NS", domain, ns))
    if ns.status == "ok":
        for host in ns.values:
            if dns.get(host, "A").status == "nxdomain":
                _dead(r, dns, rdap, f"ns:{host}", "dns", f"The name server {host}", host,
                      f"Remove {host} from the name servers at your registrar and in the zone.",
                      " Whoever controls it can answer for your whole domain.")
        if len(ns.values) == 1:
            r.add("ns-single", "dns", "medium", "The domain has only one name server",
                  "If it fails, mail and web of this domain fail too.", "Add a second name server.")
        ds = dns.get(domain, "DS")
        r.records.append(("DS", domain, ds))
        state = dnssec.check(dns, domain, now or None)
        r.facts["dnssec"] = state
        if state["state"] == "broken":
            r.add("dnssec-broken", "dns", "critical", "DNSSEC is broken",
                  state["text"] + " Many receivers and visitors cannot find this domain.",
                  "Ask your DNS provider to repair the signatures, or remove the DS record at the registrar.")
        elif state["state"] == "expiring":
            r.add("dnssec-expiring", "dns", "critical", "The DNSSEC signature is about to expire", state["text"],
                  "Check why your DNS server or provider no longer renews the signatures.")
        elif state["state"] == "unknown":
            r.doubt("dns", "DNSSEC: " + state["text"])
        r.labels["dns"] = {"ok": "DNSSEC on", "unsigned": "No DNSSEC"}.get(state["state"], "")
    else:
        r.labels["dns"] = "In the zone above"
    name = domain
    while name:  # CAA applies from the nearest name upwards
        caa = dns.get(name, "CAA")
        if caa.values or not caa.known or name == registrable(domain):
            r.records.append(("CAA", name, caa))
            break
        name = name.partition(".")[2]


def as_values(answer) -> tuple[list | None, str]:
    """(values, error) for storage. None means that the lookup failed."""
    if isinstance(answer, list):
        return sorted(answer), ""
    return (answer.values, "") if answer.known else (None, answer.error)


def spf_passes(spf_json, domain):
    """Domains in one report row for which SPF passed and which belong to the same organisation."""
    own = registrable(domain)
    return tuple(sorted({e["domain"].lower().rstrip(".") for e in json.loads(spf_json or "[]")
                         if e.get("result") == "pass" and e.get("domain") and is_name(e["domain"].lower().rstrip("."))
                         and registrable(e["domain"].lower()) == own}))


def dkim_passes(dkim_json, domain):
    own = registrable(domain)
    for e in json.loads(dkim_json or "[]"):
        # The report parser writes "none" where a report does not name the key.
        if e.get("result") == "pass" and e.get("domain") and e.get("selector") not in (None, "", "none"):
            name = f"{e['selector']}._domainkey.{e['domain']}".lower().rstrip(".")
            if is_name(name) and registrable(e["domain"].lower()) == own:
                yield name
