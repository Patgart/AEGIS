from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.identity.capabilities import Capability, capabilities_for
from app.identity.credentials import (
    CredentialPolicyError,
    PasswordService,
    check_password_policy,
    normalize_login,
)
from app.identity.tokens import csrf_matches, csrf_token_for, new_session_token, session_token_hash


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Alice", "alice"), ("  bob@Example.ORG ", "bob@example.org"), ("ＡＢ", "ab")],
)
def test_login_normalization(raw: str, expected: str) -> None:
    assert normalize_login(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "a b", "a\u0000b", "a​b", "x" * 255])
def test_login_rejects_invalid(raw: str) -> None:
    with pytest.raises(CredentialPolicyError):
        normalize_login(raw)


def test_password_policy_bounds() -> None:
    with pytest.raises(CredentialPolicyError):
        check_password_policy("short")
    with pytest.raises(CredentialPolicyError):
        check_password_policy("x" * 1025)
    check_password_policy("twelve-chars")


def test_argon2id_hash_and_verify() -> None:
    svc = PasswordService(
        Settings(
            environment="test",
            password_hash_time_cost=1,
            password_hash_memory_kib=1024,
            password_hash_parallelism=1,
        )
    )
    hashed = svc.hash("correct horse battery")
    assert hashed.startswith("$argon2id$")
    assert svc.verify(hashed, "correct horse battery")
    assert not svc.verify(hashed, "wrong horse battery")
    assert not svc.verify(None, "anything at all")  # unknown account path
    assert not svc.verify("not-a-hash", "anything at all")


def test_default_argon2_parameters_follow_rfc9106_second_option() -> None:
    s = Settings()
    assert (s.password_hash_time_cost, s.password_hash_memory_kib, s.password_hash_parallelism) == (
        3,
        65_536,
        4,
    )


def test_production_rejects_insecure_session_settings() -> None:
    with pytest.raises(ValidationError, match="not allowed in production"):
        Settings(session_cookie_secure=False)
    with pytest.raises(ValidationError, match="production minimum"):
        Settings(password_hash_memory_kib=1024)
    Settings(environment="development", session_cookie_secure=False)


@pytest.mark.parametrize("origin", ["http://x/path", "javascript:alert(1)", "https://a b"])
def test_public_origin_must_be_bare_origin(origin: str) -> None:
    with pytest.raises(ValidationError):
        Settings(public_origin=origin)


def test_tokens() -> None:
    token = new_session_token()
    assert len(token) >= 43 and token != new_session_token()
    assert len(session_token_hash(token)) == 32
    csrf = csrf_token_for(token)
    assert csrf != token and csrf_matches(token, csrf)
    assert not csrf_matches(token, None)
    assert not csrf_matches(token, csrf_token_for(new_session_token()))


def test_viewer_capabilities_are_read_only() -> None:
    assert capabilities_for("viewer") == [Capability.DOMAINS_READ, Capability.MEMBERSHIPS_READ]
    assert Capability.MEMBERSHIPS_MANAGE in capabilities_for("tenant_admin")


def test_password_hashing_concurrency_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Parallel sign-ins must not each hold Argon2 memory at once (OOM under load)."""
    import threading
    import time

    svc = PasswordService(
        Settings(
            environment="test",
            password_hash_time_cost=1,
            password_hash_memory_kib=1024,
            password_hash_parallelism=1,
            password_hash_max_concurrency=2,
        )
    )
    hashed = svc.hash("correct horse battery")
    lock = threading.Lock()
    running = peak = 0
    real = svc._hasher

    class SlowHasher:
        def verify(self, h: str, p: str) -> bool:
            nonlocal running, peak
            with lock:
                running += 1
                peak = max(peak, running)
            time.sleep(0.05)
            with lock:
                running -= 1
            return real.verify(h, p)

    monkeypatch.setattr(svc, "_hasher", SlowHasher())
    results: list[bool] = []
    threads = [
        threading.Thread(target=lambda: results.append(svc.verify(hashed, "correct horse battery")))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [True] * 8
    assert peak == 2


def test_password_hash_concurrency_default_fits_the_compose_memory_limit() -> None:
    s = Settings()
    # Compose limits the API to 512 MiB; keep Argon2 well under half of it.
    assert s.password_hash_max_concurrency * s.password_hash_memory_kib <= 256 * 1024
