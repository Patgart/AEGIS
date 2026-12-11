"""Controlled DNS responder for scripts/restore-rehearsal.sh (synthetic data only).

Answers UDP queries on port 5353 from a JSON file ``{"record.name": ["txt value", ...]}``
that is re-read for every query, so the rehearsal can publish a challenge value after
issuing it. Names in the file get TXT answers; other names get NXDOMAIN. It runs in the
backend image (which ships dnspython) on the Compose ``data`` network and is reached
only by the API's ``servers`` resolver adapter.
"""

from __future__ import annotations

import json
import socket
import sys

import dns.message
import dns.rcode
import dns.rdatatype
import dns.rrset


def main(path: str, port: int = 5353) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", port))  # noqa: S104 - internal Compose network only
    print(f"dns_responder: serving {path} on udp/{port}", flush=True)
    while True:
        data, peer = sock.recvfrom(4096)
        try:
            query = dns.message.from_wire(data)
            question = query.question[0]
        except Exception:  # noqa: BLE001, S112 - ignore malformed packets
            continue
        response = dns.message.make_response(query)
        try:
            with open(path, encoding="utf-8") as handle:
                records: dict[str, list[str]] = json.load(handle)
        except FileNotFoundError:
            records = {}
        values = records.get(question.name.to_text(omit_final_dot=True).lower())
        if values is None:
            response.set_rcode(dns.rcode.NXDOMAIN)
        elif question.rdtype == dns.rdatatype.TXT:
            response.answer.append(
                dns.rrset.from_text_list(
                    question.name, 60, "IN", "TXT", [json.dumps(v) for v in values]
                )
            )
        print(
            f"dns_responder: {dns.rdatatype.to_text(question.rdtype)} "
            f"{question.name} -> {dns.rcode.to_text(response.rcode())}",
            flush=True,
        )
        sock.sendto(response.to_wire(), peer)


if __name__ == "__main__":
    main(sys.argv[1])
