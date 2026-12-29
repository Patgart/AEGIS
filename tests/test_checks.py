import json
import time

import pytest
from dnsserver import DnsServer, healthy

from aegis import checks, dnssec, explain, spf
from aegis.checks import Reports, Selector, Sender
from aegis.monitor import areas
from aegis.web_fetch import FetchError, fetch

NOW = int(time.time())
D = "example.com"


@pytest.fixture
def server():
    s = DnsServer(healthy())
    yield s
    s.close()


def run(server, reports=None, domain=D, **kwargs):
    return checks.examine(server.client(), domain, reports or Reports(), now=NOW, **kwargs)


def found(result):
    return {f["key"]: f["severity"] for f in result.findings}


def test_healthy_domain_has_no_findings(server):
    r = run(server, Reports([Sender("9.9.9.7", 500, NOW, True, (D,))], [Selector(f"s1._domainkey.{D}", 500, NOW)], latest=NOW))
    assert found(r) == {} and r.unknown == {} and not r.internal
    assert r.labels == {"forgery": "Forged mail rejected", "names": "4 known names", "dns": "No DNSSEC"}


@pytest.mark.parametrize("record,expected", [
    (None, {"dmarc-missing": "high"}),
    (['"v=dmarc1; p=reject"'], {"dmarc-missing": "high"}),
    (['"v=DMARC1; p=none; rua=mailto:a@example.com"', '"v=DMARC1; p=none"'], {"dmarc-multiple": "high"}),
    (['"v=DMARC1; p=none; rua=mailto:a@example.com"'], {"dmarc-none": "medium"}),
    (['"v=DMARC1; p=rejct"'], {"dmarc-invalid": "high"}),
    (['"v=DMARC1; p=reject"'], {"rua-missing": "medium"}),
    (['"v=DMARC1; p=quarantine; t=y; sp=none; rua=mailto:a@example.com"'], {"dmarc-testing": "medium", "dmarc-subdomains": "medium"}),
    (['"v=DMARC1; p=reject; rua=mailto:a@reports.example.org!10m,mailto:b@mail.example.com"'],
     {"rua-permission:reports.example.org": "medium"}),
    (['"v=DMARC1; p=reject; pct=0; rua=mailto:a@example.com"'], {"dmarc-pct": "medium"}),
    (['"v=DMARC1; p=reject; np=none; rua=mailto:a@example.com"'], {"dmarc-np": "medium"}),
    (['"v=DMARC1; p=reject; pct=100; np=reject; rua=mailto:a@example.com"'], {}),
])
def test_dmarc(server, record, expected):
    server.records.pop((f"_dmarc.{D}", "TXT"))
    if record:
        server.records[f"_dmarc.{D}", "TXT"] = record
    assert found(run(server)) == expected


def test_report_address_in_another_domain(server):
    entry = f"{D}._report._dmarc.reports.net"
    server.records.pop((f"_dmarc.{D}", "TXT"))
    ours = Reports(address="dmarc@reports.net", addresses=("dmarc@reports.net",))

    def finding(record=None):
        if record:
            server.records[f"_dmarc.{D}", "TXT"] = [f'"{record}"']
        r = run(server, ours)
        return r, r.findings[0] if r.findings else None
    for record in (None, "v=DMARC1; p=reject"):
        f = finding(record)[1]
        assert f["record"].endswith(f'\n{entry}. TXT "v=DMARC1"') and "DNS of reports.net" in f["fix"]
    r, f = finding("v=DMARC1; p=reject; rua=mailto:dmarc@reports.net")
    assert f["key"] == "rua-permission:reports.net" and r.facts["dmarc"]["permissions"][0]["state"] == "missing"
    server.records[entry, "FAIL"] = [""]
    r, f = finding()
    assert f is None and "reports.net" in r.unknown["forgery"][0]
    del server.records[entry, "FAIL"]
    server.records[entry, "TXT"] = ['"v=DMARC1"']
    r, f = finding()
    assert f is None and not r.unknown.get("forgery") and r.facts["dmarc"]["permissions"][0]["state"] == "ok"
    server.records.pop((f"_dmarc.{D}", "TXT"))
    f = finding()[1]
    assert entry not in f["record"] and "already published" in f["fix"]


def test_dmarc_is_inherited(server):
    server.records[f"shop.{D}", "A"] = ["8.8.4.4"]
    r = run(server, domain=f"shop.{D}")
    assert r.facts["dmarc"]["from"] == D and "dmarc-missing" not in found(r)
    assert r.labels["dns"] == "In the zone above"


def test_failed_lookup_is_unknown_and_never_good(server):
    for name, area in ((f"_dmarc.{D}", "forgery"), (f"mail.{D}", "mail"), (f"www.{D}", "names")):
        server.records[name, "FAIL"] = [""]
        r = run(server)
        assert area in r.unknown, name
        assert not [k for k in found(r) if "missing" in k or "dead" in k]
        del server.records[name, "FAIL"]


def test_no_dns_server_at_all():
    s = DnsServer()
    s.close()
    client = s.client()
    client.timeout = 0.1
    r = checks.examine(client, D, Reports(), now=NOW)
    assert r.findings == [] and set(r.unknown) == set(checks.AREAS)


@pytest.mark.parametrize("ns,address,internal", [
    ("dc1.example.loc.", None, True), ("dc1.example.com.", "10.0.0.5", True), ("gone.example.org.", None, False)])
def test_internal_version_of_a_zone(server, ns, address, internal):
    server.records[D, "NS"] = [ns]
    if address:
        server.records[ns.rstrip("."), "A"] = [address]
    r = run(server)
    assert r.internal is internal and bool(r.findings) is not internal


# --- SPF ------------------------------------------------------------------------------------

def test_spf_check_against_addresses():
    s = DnsServer({
        (D, "TXT"): ['"v=spf1 a:h.example.com/30 include:p.example.net ?ip4:7.7.7.7 redirect=r.example.net"'],
        ("h.example.com", "A"): ["8.8.8.4"], ("h.example.com", "AAAA"): ["2001:4860::1"],
        ("p.example.net", "TXT"): ['"v=spf1 ip4:9.9.9.0/24 ip6:2620:fe::/48 -all"'],
        ("r.example.net", "TXT"): ['"v=spf1 ip4:6.6.6.6 ~all"'],
        ("m.example.com", "TXT"): ['"v=spf1 exists:%{i}.x.example.net -all"'],
        ("loop.example.com", "TXT"): ['"v=spf1 include:loop.example.com -all"'],
        ("bad.example.com", "TXT"): ['"v=spf1 include:nowhere.example.net -all"'],
    })
    c = s.client()
    for ip, result in (("8.8.8.7", "pass"), ("8.8.8.8", "softfail"), ("2001:4860::1", "pass"), ("9.9.9.1", "pass"),
                       ("2620:fe::9", "pass"), ("7.7.7.7", "neutral"), ("6.6.6.6", "pass"), ("1.1.1.1", "softfail")):
        assert spf.check(c, ip, D) == result, ip
    assert spf.check(c, "1.1.1.1", "m.example.com") == "unknown"
    assert spf.check(c, "1.1.1.1", "loop.example.com") == "permerror"
    assert spf.check(c, "1.1.1.1", "bad.example.com") == "permerror"
    assert spf.check(c, "1.1.1.1", "h.example.com") == "none"
    s.close()


@pytest.mark.parametrize("record,key", [
    ("v=spf1 ip4:300.1.1.1 -all", "spf-syntax"), ("v=spf1 inclde:x.example.net -all", "spf-syntax"),
    ("v=spf1 mx +all", "spf-all"), ("v=spf1 include:ns1.example.net -all", "spf-include:ns1.example.net")])
def test_spf_findings(server, record, key):
    server.records[D, "TXT"] = [f'"{record}"']
    assert key in found(run(server))


@pytest.mark.parametrize("record,inner,wide", [
    ("ip4:0.0.0.0/0 -all", "-all", True), ("ip4:0.0.0.0/1 ip4:128.0.0.0/1 -all", "-all", True), ("ip6:2000::/3 -all", "-all", True),
    (f"a:mail.{D}/4 -all", "-all", True), ("include:i.example.net -all", "+all", True), ("include:i.example.net -all", "ip4:0.0.0.0/2 -all", True),
    ("-ip4:0.0.0.0/0 -all", "-all", False), ("?include:i.example.net -all", "+all", False), ("include:i.example.net -all", "~all", False),
    ("ip4:20.0.0.0/8 -all", "-all", False), ("-all ip4:0.0.0.0/0", "-all", False)])
def test_spf_that_allows_nearly_everybody(server, record, inner, wide):
    server.records["i.example.net", "TXT"] = [f'"v=spf1 {inner}"']
    server.records[D, "TXT"] = [f'"v=spf1 {record}"']
    assert ("spf-wide" in found(run(server))) == wide


def test_missing_spf_record_is_harmful_only_for_a_domain_without_mail(server):
    server.records.pop((D, "TXT"))

    def finding(**facts):
        return next(f for f in run(server, Reports(**facts)).findings if f["key"] == "spf-missing")
    assert finding()["record"] == "" and finding(sends=True, use="none")["record"] == ""
    assert "does send mail" in finding(sends=True)["text"]
    assert finding(use="none")["record"].endswith('"v=spf1 -all"')
    assert "If it never does" in finding()["fix"] and "If it never does" not in finding(use="people")["fix"]


def test_first_dmarc_record_of_a_domain_without_mail(server):
    server.records.pop((f"_dmarc.{D}", "TXT"))

    def record(**facts):
        return next(f for f in run(server, Reports(**facts)).findings if f["key"] == "dmarc-missing")["record"]
    assert "p=reject" in record(use="none")
    assert "p=none" in record() and "p=none" in record(use="people") and "p=none" in record(use="none", sends=True)


def test_spf_lookup_limit(server):
    for i in range(6):
        server.records[f"i{i}.example.net", "TXT"] = [f'"v=spf1 a:mail.{D} -all"']
    server.records[D, "TXT"] = ['"v=spf1 ' + " ".join(f"include:i{i}.example.net" for i in range(5)) + ' -all"']
    assert found(run(server)) == {}  # exactly 10
    server.records[D, "TXT"] = ['"v=spf1 ' + " ".join(f"include:i{i}.example.net" for i in range(6)) + ' -all"']
    assert "spf-lookups" in found(run(server))


def test_spf_lookups_are_listed_with_their_entries(server):
    server.records["outer.example.net", "TXT"] = ['"v=spf1 include:inner.example.net a:mail.example.com -all"']
    server.records["inner.example.net", "TXT"] = ['"v=spf1 mx:example.com ip4:9.9.9.9 -all"']
    server.records[D, "TXT"] = ['"v=spf1 mx include:outer.example.net -all a:later.example.com"', ""]
    server.records[D, "TXT"][1] = '"' + "x" * 250 + '" "' + "y" * 250 + '"'
    r = run(server)
    spf_ = r.facts["spf"]
    assert [(e["depth"], e["text"], e["lookups"]) for e in spf_["entries"]] == [
        (0, "mx", 1), (0, "include:outer.example.net", 4), (1, "include:inner.example.net", 2), (2, "mx:example.com", 1), (1, "a:mail.example.com", 1)]
    assert spf_["lookups"] == 5 and spf_["void"] == 0 and spf_["certain"] and 550 < spf_["size"] < 700
    assert found(r) == {"spf-ignored": "medium"}, "an entry after all needs no lookup"
    server.records["inner.example.net", "FAIL"] = [""]
    r = run(server)
    assert not r.facts["spf"]["certain"] and r.unknown["mail"]


def test_other_spf_limits(server):
    def keys(record):
        server.records[D, "TXT"] = [f'"{record}"']
        return found(run(server))
    assert "spf-void" not in keys("v=spf1 a:no1.example.com a:no2.example.com -all")
    assert keys("v=spf1 a:no1.example.com a:no2.example.com mx:no3.example.com -all")["spf-void"] == "high"
    assert keys("v=spf1 mx ptr -all") == {"spf-ptr": "medium"}
    assert keys("v=spf1 mx include:example.com -all")["spf-syntax"] == "high"
    assert keys("v=spf1 redirect=example.net redirect=example.net")["spf-syntax"] == "high"
    assert keys("v=spf1 a/33 -all")["spf-syntax"] == "high" and "spf-syntax" not in keys("v=spf1 a/32//128 -all")
    assert keys("v=spf1 +all mx")["spf-all"] == "high"
    server.records["big.example.net", "MX"] = [f"10 m{i}.example.net." for i in range(11)]
    assert keys("v=spf1 mx:big.example.net -all")["spf-mx:big.example.net"] == "high"
    server.records["big.example.net", "MX"].pop()
    assert "spf-mx:big.example.net" not in keys("v=spf1 mx:big.example.net -all")


# --- reports against DNS --------------------------------------------------------------------

def test_sender_missing_from_todays_spf(server):
    covered, few = Sender("9.9.9.7", 500, NOW, False, (D,)), Sender("5.5.5.5", 19, NOW, False, (D,))
    signed, alone = Sender("5.5.5.6", 100, NOW, True, (D,)), Sender("5.5.5.7", 100, NOW, False, (D,))
    assert found(run(server, Reports([covered, few], latest=NOW))) == {}
    assert found(run(server, Reports([covered, signed], latest=NOW))) == {"spf-misses-sender": "high"}
    r = run(server, Reports([signed, alone], latest=NOW))
    assert found(r) == {"spf-misses-sender": "critical"} and "5.5.5.7" in r.findings[0]["text"]
    server.records[D, "FAIL"] = [""]
    assert "spf-misses-sender" not in found(run(server, Reports([alone], latest=NOW)))


def test_dkim_key_missing_only_when_still_in_use(server):
    gone = f"s2._domainkey.{D}"
    assert found(run(server, Reports(selectors=[Selector(gone, 100, NOW)], latest=NOW))) == {f"dkim-missing:{gone}": "critical"}
    server.records[gone, "TXT"] = ['"v=DKIM1; p="']
    assert f"dkim-missing:{gone}" in found(run(server, Reports(selectors=[Selector(gone, 100, NOW)], latest=NOW)))
    rotated = Selector(gone, 100, NOW - 10 * 86400)
    assert found(run(server, Reports(selectors=[rotated], latest=NOW))) == {}


def test_reports_stopped(server):
    r = Reports(latest=NOW - 6 * 86400, days=20, mailbox_ok=True)
    assert found(run(server, r)) == {"reports-stopped": "high"}
    r.mailbox_ok = False
    assert found(run(server, r)) == {}


# --- names ----------------------------------------------------------------------------------

@pytest.mark.parametrize("target,registry,severity", [
    ("x.gone-domain.org.", "no", "critical"), ("x.gone-domain.org.", "unknown", "high"), ("x.gone-domain.org.", "yes", "high"),
    ("old.example.net.", "no", "medium"), ("old-shop.azurewebsites.net.", "no", "high"),
    ("old.trafficmanager.net.", "no", "high"), ("srv.example.loc.", "no", "medium")])
def test_alias_to_nowhere(server, target, registry, severity):
    server.records[f"www.{D}", "CNAME"] = [target]
    assert found(run(server, rdap=lambda _: registry)) == {f"dead:alias:www.{D}": severity}


def test_unregistered_names_in_spf_mx_and_ns(server):
    server.records[D, "TXT"] = ['"v=spf1 ip4:9.9.9.9 include:gone1.org -all"']
    server.records[D, "MX"] = ["10 mx.gone2.org."]
    server.records[D, "NS"] = ["ns1.example.net.", "ns.gone3.org."]
    r = run(server, rdap=lambda _: "no")
    assert found(r) == {"dead:spf:gone1.org": "critical", "dead:mx:mx.gone2.org": "critical", "dead:ns:ns.gone3.org": "critical"}
    assert {f["area"] for f in r.findings} == {"names", "mail", "dns"}


def test_names_from_reports_and_by_hand(server):
    server.records[f"a.{D}", "CNAME"] = ["x.gone.org."]
    server.records[f"b.{D}", "CNAME"] = ["y.gone.org."]
    r = run(server, Reports(names=[f"a.{D}", "other.org", "bad name"]), extra_names=[f"b.{D}"])
    assert set(found(r)) == {f"dead:alias:a.{D}", f"dead:alias:b.{D}"}


def test_common_names_and_wildcards(server):
    server.records[f"shop.{D}", "CNAME"] = ["x.gone.org."]
    r = run(server)
    assert set(found(r)) == {f"dead:alias:shop.{D}"} and r.labels["names"] == "4 known names"
    server.records[f"*.{D}", "CNAME"] = ["y.gone.org."]
    # The wildcard is one problem, not sixty. The first four names are always listed.
    assert set(found(run(server))) == {f"dead:alias:{n}.{D}" for n in ("shop", "*", "autodiscover", "mta-sts")}


# --- DNSSEC and MTA-STS ---------------------------------------------------------------------

@pytest.mark.parametrize("options,state", [
    ({}, "ok"), ({"wrong_ds": True}, "broken"), ({"expiration": -60}, "broken"),
    ({"inception": -14 * 86400, "expiration": 86400}, "expiring"),
    ({"inception": -86400, "expiration": 86400}, "ok")])  # signed on demand with a short period
def test_dnssec(server, options, state):
    server.sign(D, **options)
    assert dnssec.check(server.client(), D)["state"] == state
    assert ("critical" in found(run(server)).values()) is (state != "ok")


def test_dnssec_signature_of_another_key_and_stripped_signatures(server):
    server.sign(D)
    good = server.signatures[D, "SOA"]
    server.records[D, "SOA"] = ["changed.example.net. root.example.net. 2 3600 600 86400 300"]
    assert dnssec.check(server.client(), D)["state"] == "broken"
    del server.signatures[D, "SOA"]
    assert good and dnssec.check(server.client(), D)["state"] == "unknown"


def test_mta_sts(server):
    server.records[f"_mta-sts.{D}", "TXT"] = ['"v=STSv1; id=1"']
    policy = "version: STSv1\r\nmode: enforce\r\nmx: {}\r\nmax_age: 86400\r\n"

    def deliver(text):
        return lambda *_: (200, text.encode())

    def fail(*_):
        raise FetchError("no")

    assert found(run(server, get=deliver(policy.format("*.example.com")))) == {}
    assert found(run(server, get=deliver(policy.format("other.example.com")))) == {"mta-sts-mx": "high"}
    assert found(run(server, get=fail)) == {"mta-sts-policy": "medium"}
    assert found(run(server, get=deliver("version: STSv1\nmode: none\nmax_age: 60\n"))) == {"mta-sts-off": "medium"}
    for broken in ("mode: enforce\nmx: *.example.com\nmax_age: 60\n", "version: STSv1\nmode: enforced\nmx: *.example.com\nmax_age: 60\n",
                   "version: STSv1\nmode: enforce\nmax_age: 60\n", "version: STSv1\nmode: enforce\nmx: *.example.com\n"):
        assert found(run(server, get=deliver(broken))) == {"mta-sts-policy": "medium"}, broken
    for records in (['"v=STSv1; id=1"', '"v=STSv1; id=2"'], ['"v=STSv1;"'], ['"v=STSv1; id=2026-12-29"']):
        server.records[f"_mta-sts.{D}", "TXT"] = records
        assert found(run(server, get=deliver(policy.format("*.example.com")))) == {"mta-sts-record": "medium"}, records


@pytest.mark.parametrize("records,fine", [
    (['"v=TLSRPTv1; rua=mailto:tls@example.com"'], True), (['"v=TLSRPTv1;rua=https://reports.example.net/a?b=c"'], True),
    (['"v=TLSRPTv1; rua=mailto:a@example.com, https://reports.example.net/a"'], True),
    (['"v=TLSRPTv1;"'], False), (['"v=TLSRPTv1; rua=tls@example.com"'], False),
    (['"v=TLSRPTv1; rua=mailto:a@example.com"', '"v=TLSRPTv1; rua=mailto:b@example.com"'], False)])
def test_tls_rpt(server, records, fine):
    server.records[f"_smtp._tls.{D}", "TXT"] = records
    r = run(server)
    assert found(r) == ({} if fine else {"tls-rpt-invalid": "medium"}) and ("tls-rpt" in r.facts) is fine


def test_weak_transport_records_are_not_called_ok(server):
    server.records[f"_mta-sts.{D}", "TXT"], server.records[f"_smtp._tls.{D}", "TXT"] = ['"v=STSv1; id=1"'], ['"v=TLSRPTv1;"']

    def shown(mode):
        r = run(server, get=lambda *_: (200, f"version: STSv1\nmode: {mode}\nmx: *.example.com\nmax_age: 60\n".encode()))
        records = [{"kind": k, "value": json.dumps(checks.as_values(a)[0]), "error": checks.as_values(a)[1]} for k, _, a in r.records]
        state = {"checked_at": 1, "facts": r.facts, "areas": areas(r), "internal": False}
        return {p["title"]: p["tag"] for p in explain.points(state, r.findings, records)}

    assert shown("none")["MTA-STS"] == shown("none")["TLS reports"] == "warn"
    assert (shown("testing")["MTA-STS"], shown("enforce")["MTA-STS"]) == ("info", "good")


def test_policy_download_never_contacts_internal_addresses(server):
    server.records[f"mta-sts.{D}", "A"] = ["10.0.0.1", "127.0.0.1", "169.254.169.254"]
    with pytest.raises(FetchError, match="no public address"):
        fetch(server.client(), f"https://mta-sts.{D}/x", 100)


def test_hostile_spf_ends_early(server):
    for level in range(9):
        for n in range(4):
            server.records[f"l{level}n{n}.{D}", "TXT"] = ['"v=spf1 ' + " ".join(f"include:l{level + 1}n{m}.{D}" for m in range(4)) + ' -all"']
    for n in range(4):
        server.records[f"l9n{n}.{D}", "TXT"] = ['"v=spf1 -all"']
    client, evaluations = server.client(), []
    get = client.get
    client.get = lambda *a: evaluations.append(a) or get(*a)
    assert spf.check(client, "192.0.2.1", f"l0n0.{D}") == "permerror" and len(evaluations) < 200


def test_length_of_keys():
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    der = rsa.generate_private_key(65537, 1024).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    assert checks.key_bits("v=DKIM1; p=" + base64.b64encode(der).decode()) == 1024
    assert checks.key_bits("v=DKIM1; p=MIGfMA0") == checks.key_bits("v=DKIM1; k=ed25519; p=" + "A" * 43 + "=") == 0
