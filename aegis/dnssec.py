"""Checks the last link of the DNSSEC chain: parent, keys and signatures of the zone itself."""

import time

import dns.dnssec
import dns.exception
import dns.name
import dns.rrset


def check(client, zone: str, now=None) -> dict:
    """state: unsigned, ok, expiring, broken or unknown"""
    now = now or time.time()
    ds = client.get(zone, "DS")
    if not ds.known:
        return {"state": "unknown", "text": f"The parent zone could not be asked ({ds.error})."}
    if ds.status != "ok":
        return {"state": "unsigned", "text": "The parent zone has no DS record."}
    keys = client.get(zone, "DNSKEY")
    if not keys.known:
        return {"state": "unknown", "text": f"The zone's keys could not be read ({keys.error})."}
    if keys.status != "ok":
        return {"state": "broken", "text": "The parent zone has a DS record, but the zone has no keys."}
    soa = client.get(zone, "SOA")
    if keys.rrsig is None or soa.rrset is None or soa.rrsig is None:
        return {"state": "unknown", "text": "The DNS server in use does not pass on signatures."}
    owner = dns.name.from_text(zone)
    trusted = []
    for key in keys.rrset:
        for d in ds.rrset:
            try:
                if d.key_tag == dns.dnssec.key_id(key) and dns.dnssec.make_ds(
                        owner, key, d.digest_type, validating=True) == d:
                    trusted.append(key)
            except (dns.exception.DNSException, ValueError):
                return {"state": "unknown", "text": "The DS record uses a method AEGIS cannot check."}
    if not trusted:
        return {"state": "broken", "text": "The DS record at the parent does not match any key of the zone."}
    try:
        anchor = dns.rrset.from_rdata_list(owner, keys.rrset.ttl, trusted)
        dns.dnssec.validate(keys.rrset, keys.rrsig, {owner: anchor}, now=now)
        dns.dnssec.validate(soa.rrset, soa.rrsig, {owner: keys.rrset}, now=now)
    except (dns.dnssec.UnsupportedAlgorithm, ImportError):
        return {"state": "unknown", "text": "The zone uses an algorithm AEGIS cannot check."}
    except dns.dnssec.ValidationFailure:
        if any(s.expiration < now for s in [*keys.rrsig, *soa.rrsig]):
            return {"state": "broken", "text": "A signature has expired."}
        return {"state": "broken", "text": "A signature does not match the zone's keys."}
    # Providers that sign on demand use very short periods, so compare with the length of the period.
    signature = min([*keys.rrsig, *soa.rrsig], key=lambda s: s.expiration)
    left, period = signature.expiration - now, signature.expiration - signature.inception
    result = {"state": "ok", "text": "The signatures are valid.", "expires": signature.expiration}
    if left < 3 * 86400 and left < period * 0.2:
        result |= {"state": "expiring", "text": "The signatures were not renewed in time and expire soon."}
    return result


def signed(client, answer) -> str:
    """Whether the answer itself is signed by its zone: ok, unsigned, broken or unknown."""
    if not answer.known:
        return "unknown"
    if answer.rrset is None or answer.rrsig is None:
        return "unsigned"
    zone = answer.rrsig[0].signer
    if not answer.rrset.name.is_subdomain(zone):
        return "broken"
    state = check(client, zone.to_text(True).lower())["state"]
    if state not in ("ok", "expiring"):
        return state
    try:
        dns.dnssec.validate(answer.rrset, answer.rrsig, {zone: client.get(zone.to_text(True), "DNSKEY").rrset})
    except (dns.dnssec.UnsupportedAlgorithm, ImportError):
        return "unknown"
    except dns.dnssec.ValidationFailure:
        return "broken"
    return "ok"
