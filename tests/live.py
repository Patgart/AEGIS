"""Checks a few well-known public domains over the internet. Run by hand or in CI: python tests/live.py"""

import sys
import time

from aegis import checks, dnssec, spf
from aegis.dnsclient import Dns
from aegis.monitor import Rdap

SERVERS = ["1.1.1.1", "9.9.9.9"]


def main():
    client, failures = Dns(SERVERS), []
    for domain in ("ietf.org", "cloudflare.com", "microsoft.com", "gmail.com", "bund.de"):
        start = time.time()
        r = checks.examine(client, domain, checks.Reports(), rdap=lambda d: Rdap().ask(client, d), now=int(time.time()))
        print(f"\n{domain}: {time.time() - start:.1f} s, {r.labels}, SPF {r.facts.get('spf')}, "
              f"DNSSEC {r.facts.get('dnssec')}, not checked {r.unknown}")
        for kind in ("TXT", "A", "AAAA"):
            name = ("_mta-sts." if kind == "TXT" else "mta-sts.") + domain
            answer = client.get(name, kind)
            print(f"  {name} {kind}: {answer.status} {answer.target} {answer.values}")
        for f in r.findings:
            print(f"  {f['severity']}: {f['title']}: {f['text']}")
        if r.internal or "no-domain" in {f["key"] for f in r.findings}:
            failures.append(f"{domain} was not found")

    def expect(what, got, wanted):
        print(f"{what}: {got}")
        if got != wanted:
            failures.append(f"{what}: {got}, expected {wanted}")

    print()
    expect("ietf.org DNSSEC", dnssec.check(client, "ietf.org")["state"], "ok")
    expect("dnssec-failed.org DNSSEC", dnssec.check(client, "dnssec-failed.org")["state"], "broken")
    expect("google.com DNSSEC", dnssec.check(client, "google.com")["state"], "unsigned")
    expect("SPF of gmail.com for 192.0.2.1", spf.check(client, "192.0.2.1", "gmail.com"), "softfail")
    rdap = Rdap()
    expect("registry: ietf.org", rdap.ask(client, "ietf.org"), "yes")
    expect("registry: unused name", rdap.ask(client, "aegis-test-7f3k9q2x8w.org"), "no")
    sys.exit("\n".join(failures) or 0)


if __name__ == "__main__":
    main()
