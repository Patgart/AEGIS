"""A small DNS server for tests. Names end in real public suffixes, because AEGIS looks at those."""

import socket
import threading
import time

import dns.dnssec
import dns.flags
import dns.message
import dns.name
import dns.rcode
import dns.rdataclass
import dns.rdatatype
import dns.rrset
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from aegis.dnsclient import Dns


class DnsServer:
    def __init__(self, records=None):
        """records: {(name, kind): [texts]}. Kind 'FAIL' makes the name answer SERVFAIL."""
        self.records, self.signatures = dict(records or {}), {}
        self.asked = []
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def client(self):
        return Dns(["127.0.0.1"], self.port, 1.0)

    def close(self):
        self.socket.close()

    def rrset(self, name, kind):
        values = self.records.get((name, kind))
        return dns.rrset.from_text_list(name + ".", 300, "IN", kind, values) if values else None

    def _serve(self):
        while True:
            try:
                data, address = self.socket.recvfrom(4096)
            except OSError:
                return
            try:
                self.socket.sendto(self.answer(dns.message.from_wire(data)).to_wire(max_size=65000), address)
            except OSError:
                return

    def answer(self, query):
        response = dns.message.make_response(query, our_payload=4096)
        name, kind = query.question[0].name.to_text(True).lower(), dns.rdatatype.to_text(query.question[0].rdtype)
        self.asked.append((name, kind))
        for _ in range(5):
            if (name, "FAIL") in self.records:
                response.set_rcode(dns.rcode.SERVFAIL)
                return response
            alias = self.rrset(name, "CNAME")
            above = self.records.get(("*." + name.partition(".")[2], "CNAME"))
            if above and not any(n == name or n.endswith("." + name) for n, _ in self.records):
                alias = dns.rrset.from_text_list(name + ".", 300, "IN", "CNAME", above)
            if alias is None or kind == "CNAME":
                break
            response.answer.append(alias)
            name = alias[0].target.to_text(True).lower()
        found = alias if kind == "CNAME" else self.rrset(name, kind)
        if found:
            response.answer.append(found)
            if (name, kind) in self.signatures:
                response.answer.append(self.signatures[name, kind])
        elif not any(n == name or n.endswith("." + name) for n, _ in self.records):
            response.set_rcode(dns.rcode.NXDOMAIN)
        return response

    def sign(self, zone, inception=-86400, expiration=20 * 86400, wrong_ds=False, also=()):
        """also: further (name, kind) to sign, which must be set before"""
        key = Ed25519PrivateKey.generate()
        dnskey = dns.dnssec.make_dnskey(key.public_key(), dns.dnssec.Algorithm.ED25519, flags=257)
        owner = dns.name.from_text(zone)
        self.records[zone, "DNSKEY"] = [dnskey.to_text()]
        self.records.setdefault((zone, "SOA"), ["ns1.example.net. root.example.net. 1 3600 600 86400 300"])
        ds = dns.dnssec.make_ds(owner, dnskey, "SHA256").to_text()
        if wrong_ds:
            ds = ds[:-1] + ("0" if ds[-1] != "0" else "1")
        self.records[zone, "DS"] = [ds]
        now = int(time.time())
        for name, kind in ((zone, "DNSKEY"), (zone, "SOA"), *also):
            rrset = self.rrset(name, kind)
            sig = dns.dnssec.sign(rrset, key, owner, dnskey, inception=now + inception, expiration=now + expiration)
            self.signatures[name, kind] = dns.rrset.from_rdata(rrset.name, 300, sig)


def healthy(domain="example.com"):
    """A domain without any problem. Addresses must be public ones."""
    return {
        (domain, "NS"): ["ns1.example.net.", "ns2.example.net."],
        ("ns1.example.net", "A"): ["8.8.8.1"], ("ns2.example.net", "A"): ["8.8.8.2"],
        ("example.net", "NS"): ["ns1.example.net."],
        (domain, "A"): ["8.8.4.4"], ("www." + domain, "A"): ["8.8.4.4"],
        (domain, "MX"): [f"10 mail.{domain}."], ("mail." + domain, "A"): ["8.8.4.5"],
        (domain, "TXT"): ['"v=spf1 mx ip4:9.9.9.0/24 -all"', '"unrelated=1"'],
        ("_dmarc." + domain, "TXT"): [f'"v=DMARC1; p=reject; rua=mailto:dmarc@{domain}"'],
        ("s1._domainkey." + domain, "TXT"): ['"v=DKIM1; k=rsa; " "p=MIGfMA0"'],
    }
