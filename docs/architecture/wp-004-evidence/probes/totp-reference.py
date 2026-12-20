# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable WP-004 design probe: TOTP with the Python standard library (COORD-20261220-PO-008).

Not product code. Checks that RFC 4226 HOTP and RFC 6238 TOTP need no third-party package
(design option M1 in the draft ADR) by reproducing the RFCs' published test vectors, and
exercises the proposed verification rule: accept the current 30 s step and one step either side,
compare in constant time, and refuse any step at or below the last accepted one (replay).

Usage: python3 -I totp-reference.py
"""

from __future__ import annotations

import hashlib
import hmac
import struct
import sys


def hotp(key: bytes, counter: int, digits: int = 6, alg: str = "sha1") -> str:
    mac = hmac.new(key, struct.pack(">Q", counter), alg).digest()
    offset = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**digits
    return f"{code:0{digits}d}"


def totp(key: bytes, unix: int, digits: int = 6, alg: str = "sha1", step: int = 30) -> str:
    return hotp(key, unix // step, digits, alg)


def verify(key: bytes, code: str, unix: int, last_step: int | None) -> int | None:
    """The accepted step, or None. Every candidate is compared, so timing does not reveal which."""
    now = unix // 30
    accepted = None
    for s in (now - 1, now, now + 1):
        if hmac.compare_digest(hotp(key, s), code) and (last_step is None or s > last_step):
            accepted = s if accepted is None else accepted
    return accepted


def main() -> int:
    fails = 0

    def check(name: str, got: object, want: object) -> None:
        nonlocal fails
        ok = got == want
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'} {name}: got={got} want={want}")

    k1 = b"12345678901234567890"
    for c, want in enumerate(
        ["755224", "287082", "359152", "969429", "338314", "254676", "287922", "162583", "399871", "520489"]
    ):
        check(f"RFC 4226 HOTP counter {c}", hotp(k1, c), want)
    vectors = {
        "sha1": (k1, ["94287082", "07081804", "14050471", "89005924", "69279037", "65353130"]),
        "sha256": (
            b"12345678901234567890123456789012",
            ["46119246", "68084774", "67062674", "91819424", "90698825", "77737706"],
        ),
        "sha512": (
            b"1234567890" * 6 + b"1234",
            ["90693936", "25091201", "99943326", "93441116", "38618901", "47863826"],
        ),
    }
    times = [59, 1111111109, 1111111111, 1234567890, 2000000000, 20000000000]
    for alg, (key, wants) in vectors.items():
        for t, want in zip(times, wants, strict=True):
            check(f"RFC 6238 TOTP {alg} T={t}", totp(key, t, 8, alg), want)

    key = hashlib.sha256(b"synthetic probe secret").digest()[:20]
    t0 = 1_800_000_000
    cur = totp(key, t0)
    check("current step accepted", verify(key, cur, t0, None), t0 // 30)
    check("previous step accepted (clock skew)", verify(key, totp(key, t0 - 30), t0, None), t0 // 30 - 1)
    check("next step accepted (clock skew)", verify(key, totp(key, t0 + 30), t0, None), t0 // 30 + 1)
    check("two steps old refused", verify(key, totp(key, t0 - 60), t0, None), None)
    check("replay of accepted step refused", verify(key, cur, t0 + 5, t0 // 30), None)
    check("older step after newer accepted refused", verify(key, totp(key, t0 - 30), t0, t0 // 30), None)
    check("wrong code refused", verify(key, "000000" if cur != "000000" else "111111", t0, None), None)
    print("totp reference probe:", "PASS" if fails == 0 else f"FAIL ({fails})")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
