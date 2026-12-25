# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I2: TOTP against the RFC 4226/6238 vectors with the window and replay rule (AC-14),
recovery-code format, and the K1 key ring: validation, sealing and keyed digests (AC-15,
AC-41 storage part). Synthetic keys only."""

from __future__ import annotations

import base64
import hashlib
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from identity import keyring, totp
from identity_tests.support import make_ring, write_marker

K1 = b"12345678901234567890"


HOTP_VECTORS = ["755224", "287082", "359152", "969429", "338314"]
HOTP_VECTORS += ["254676", "287922", "162583", "399871", "520489"]


@pytest.mark.parametrize(("counter", "want"), list(enumerate(HOTP_VECTORS)))
def test_rfc4226_hotp_vectors(counter: int, want: str) -> None:
    assert totp.hotp(K1, counter) == want


RFC6238 = {
    "sha1": (K1, ["94287082", "07081804", "14050471", "89005924", "69279037", "65353130"]),
    "sha256": (
        b"12345678901234567890123456789012",
        ["46119246", "68084774", "67062674", "91819424", "90698825", "77737706"],
    ),
    "sha512": (
        b"1234567890" * 6 + b"1234",
        ["90693936", "25091201", "99943326", "93441116", "38618901", "47863826"],
    ),
}
TIMES = [59, 1111111109, 1111111111, 1234567890, 2000000000, 20000000000]


@pytest.mark.parametrize("algorithm", sorted(RFC6238))
def test_rfc6238_totp_vectors(algorithm: str) -> None:
    key, wants = RFC6238[algorithm]
    got = [totp.totp(key, datetime.fromtimestamp(t, tz=UTC), 8, algorithm) for t in TIMES]
    assert got == wants


T0 = datetime.fromtimestamp(1_800_000_000, tz=UTC)
STEP = 1_800_000_000 // 30
KEY = hashlib.sha256(b"synthetic test secret").digest()[:20]


def at(seconds: int) -> datetime:
    return datetime.fromtimestamp(1_800_000_000 + seconds, tz=UTC)


def test_window_is_one_step_either_side() -> None:
    assert totp.matching_step(KEY, totp.totp(KEY, T0), T0, None) == STEP
    assert totp.matching_step(KEY, totp.totp(KEY, at(-30)), T0, None) == STEP - 1
    assert totp.matching_step(KEY, totp.totp(KEY, at(30)), T0, None) == STEP + 1
    assert totp.matching_step(KEY, totp.totp(KEY, at(-60)), T0, None) is None
    assert totp.matching_step(KEY, totp.totp(KEY, at(60)), T0, None) is None


def test_replay_and_older_steps_are_refused() -> None:
    current = totp.totp(KEY, T0)
    assert totp.matching_step(KEY, current, at(5), STEP) is None  # same step again
    assert totp.matching_step(KEY, totp.totp(KEY, at(-30)), T0, STEP) is None  # older
    assert totp.matching_step(KEY, totp.totp(KEY, at(30)), at(30), STEP) == STEP + 1


@pytest.mark.parametrize("code", ["", "12345", "1234567", "12345a", "١٢٣٤٥٦", " 12345"])
def test_malformed_codes_never_match(code: str) -> None:
    assert totp.matching_step(KEY, code, T0, None) is None


def test_secret_and_uri_format() -> None:
    secret = totp.new_secret()
    assert len(secret) == 20
    text = totp.secret_text(secret)
    assert len(text) == 32 and set(text) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
    assert base64.b32decode(text) == secret
    uri = totp.provisioning_uri(secret, "admin")
    assert uri.startswith("otpauth://totp/AEGIS:admin?secret=" + text)
    assert "issuer=AEGIS" in uri and "digits=6" in uri and "period=30" in uri


def test_recovery_codes_are_ten_unique_80_bit_codes() -> None:
    codes = totp.new_recovery_codes()
    assert len(codes) == 10 == len(set(codes))
    for code in codes:
        assert len(code) == 19 and code.count("-") == 3
        plain = totp.normalise_recovery_code(code)
        assert plain is not None and len(plain) == 16  # 16 base32 characters = 80 bits
    assert totp.normalise_recovery_code(codes[0].lower().replace("-", " ")) == codes[0].replace(
        "-", ""
    )
    assert totp.normalise_recovery_code("ABCD-EFGH-IJKL-MNO1") is None  # 1 is not base32
    assert totp.normalise_recovery_code("ABCD-EFGH") is None


# --- key ring (K1) --------------------------------------------------------------------------


def test_valid_ring_loads_with_its_active_key(tmp_path: Path) -> None:
    (kid,) = make_ring(tmp_path / "ring")
    ring = keyring.load(tmp_path / "ring")
    assert ring.active_id == kid and len(ring.active) == 32


def test_several_keys_need_an_active_marker(tmp_path: Path) -> None:
    ids = make_ring(tmp_path / "ring", keys=2)
    with pytest.raises(keyring.KeyRingUnavailableError, match="no active key"):
        keyring.load(tmp_path / "ring")
    (tmp_path / "ring" / "active").write_text(ids[1] + "\n")
    assert keyring.load(tmp_path / "ring").active_id == ids[1]
    (tmp_path / "ring" / "active").write_text("0" * 16)
    with pytest.raises(keyring.KeyRingUnavailableError, match="not in the key ring"):
        keyring.load(tmp_path / "ring")


NON_ASCII_MARKERS = {
    "latin-1": b"\xe9" * 16,
    "utf-8": "\u00e9t\u00e9".encode() + b"0" * 12,
    "binary": bytes(range(0x80, 0x90)),
}


@pytest.mark.parametrize("marker", ["valid", "missing", "unknown", *NON_ASCII_MARKERS])
def test_active_marker_states(tmp_path: Path, marker: str) -> None:
    """F-051: every marker state ends in a ring or in ``KeyRingUnavailableError``."""
    ring_dir = tmp_path / "ring"
    ids = make_ring(ring_dir, keys=2)
    if marker == "valid":
        write_marker(ring_dir, ids[0].encode() + b"\n")
        assert keyring.load(ring_dir).active_id == ids[0]
        return
    if marker == "unknown":
        write_marker(ring_dir, b"f" * 16)
    elif marker != "missing":
        write_marker(ring_dir, NON_ASCII_MARKERS[marker])
    with pytest.raises(keyring.KeyRingUnavailableError) as refused:
        keyring.load(ring_dir)
    message = str(refused.value)
    if marker in NON_ASCII_MARKERS:
        assert refused.value.__cause__ is None and refused.value.__suppress_context__
        assert message == "active key marker is not ASCII"
        content = NON_ASCII_MARKERS[marker]
        assert content.hex() not in message and repr(content) not in message
        assert not any(chr(b) in message for b in content if b >= 0x80)


def test_non_ascii_marker_on_a_single_key_ring_is_refused(tmp_path: Path) -> None:
    """A marker present is always read: one key does not excuse a malformed marker."""
    ring_dir = tmp_path / "ring"
    make_ring(ring_dir)
    write_marker(ring_dir, b"\xff\xfe")
    with pytest.raises(keyring.KeyRingUnavailableError, match="not ASCII"):
        keyring.load(ring_dir)


@pytest.mark.parametrize(
    "damage",
    ["missing", "unconfigured", "empty", "dir-mode", "file-mode", "short", "wrong-id"],
)
def test_invalid_rings_are_refused(tmp_path: Path, damage: str) -> None:
    ring = tmp_path / "ring"
    (kid,) = make_ring(ring)
    key_file = ring / f"{kid}.key"
    target: Path | str | None = ring
    if damage == "missing":
        target = tmp_path / "absent"
    elif damage == "unconfigured":
        target = ""
    elif damage == "empty":
        key_file.unlink()
    elif damage == "dir-mode":
        ring.chmod(0o755)
    elif damage == "file-mode":
        key_file.chmod(0o640)
    elif damage == "short":
        key_file.write_bytes(b"short")
    elif damage == "wrong-id":
        key_file.rename(ring / ("f" * 16 + ".key"))
    with pytest.raises(keyring.KeyRingUnavailableError) as raised:
        keyring.load(target)
    assert key_file.name not in str(raised.value) or damage == "wrong-id"


def test_sealing_binds_purpose_owner_and_key(tmp_path: Path) -> None:
    make_ring(tmp_path / "ring")
    ring = keyring.load(tmp_path / "ring")
    secret = os.urandom(20)
    key_id, sealed = keyring.seal(ring, "totp", "account-1", secret)
    assert key_id == ring.active_id and secret.hex() not in sealed
    assert keyring.open_sealed(ring, "totp", "account-1", sealed) == secret
    assert keyring.seal(ring, "totp", "account-1", secret)[1] != sealed  # random nonce
    for purpose, owner in (("totp", "account-2"), ("setup-totp", "account-1")):
        with pytest.raises(keyring.KeyRingUnavailableError):
            keyring.open_sealed(ring, purpose, owner, sealed)
    version, kid, nonce, body = sealed.split(":")
    flipped = bytearray(base64.b64decode(body))
    flipped[0] ^= 1
    tampered = ":".join((version, kid, nonce, base64.b64encode(bytes(flipped)).decode()))
    with pytest.raises(keyring.KeyRingUnavailableError):
        keyring.open_sealed(ring, "totp", "account-1", tampered)
    other = tmp_path / "other"
    make_ring(other)
    with pytest.raises(keyring.KeyRingUnavailableError, match="not in the key ring"):
        keyring.open_sealed(keyring.load(other), "totp", "account-1", sealed)
    same_id = keyring.KeyRing({kid: os.urandom(32)}, kid)
    with pytest.raises(keyring.KeyRingUnavailableError, match="does not open"):
        keyring.open_sealed(same_id, "totp", "account-1", sealed)


def test_recovery_digest_is_keyed_and_bound_to_the_account(tmp_path: Path) -> None:
    make_ring(tmp_path / "ring")
    ring = keyring.load(tmp_path / "ring")
    code = "ABCDEFGHJKLMNPQR"
    digest = keyring.recovery_digest(ring, ring.active_id, "account-1", code)
    assert len(digest) == 64
    assert digest != hashlib.sha256(code.encode()).hexdigest()
    assert digest != keyring.recovery_digest(ring, ring.active_id, "account-2", code)
    other = tmp_path / "other"
    make_ring(other)
    other_ring = keyring.load(other)
    assert digest != keyring.recovery_digest(other_ring, other_ring.active_id, "account-1", code)
    with pytest.raises(keyring.KeyRingUnavailableError):
        keyring.recovery_digest(other_ring, ring.active_id, "account-1", code)
