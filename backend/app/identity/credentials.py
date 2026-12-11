"""Login normalization, password policy and Argon2id hashing."""

from __future__ import annotations

import threading
import unicodedata

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings

MIN_PASSWORD_LENGTH = 12
# Bounds hashing cost and request size; Argon2 itself accepts longer input.
MAX_PASSWORD_BYTES = 1024
MAX_LOGIN_LENGTH = 254


class CredentialPolicyError(ValueError):
    """Raised for a login or password that violates policy. Message is safe to show."""


def normalize_login(raw: str) -> str:
    login = unicodedata.normalize("NFKC", raw).strip().casefold()
    if not login or len(login) > MAX_LOGIN_LENGTH:
        raise CredentialPolicyError("login must be 1-254 characters")
    if any(unicodedata.category(ch).startswith(("C", "Z")) and ch != " " for ch in login):
        raise CredentialPolicyError("login contains control or separator characters")
    if " " in login:
        raise CredentialPolicyError("login must not contain spaces")
    return login


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise CredentialPolicyError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise CredentialPolicyError(f"password must be at most {MAX_PASSWORD_BYTES} bytes")


class PasswordService:
    def __init__(self, settings: Settings) -> None:
        self._hasher = PasswordHasher(
            time_cost=settings.password_hash_time_cost,
            memory_cost=settings.password_hash_memory_kib,
            parallelism=settings.password_hash_parallelism,
        )
        # Bounds the memory held by Argon2 at once (see Settings). Waiting is
        # preferred over failing: the request keeps its normal response and timing.
        self._slots = threading.BoundedSemaphore(settings.password_hash_max_concurrency)
        # Verified against when the login is unknown, so response time does not reveal
        # whether an account exists. Hashed inside a slot like every other hash.
        with self._slots:
            self._dummy_hash = self._hasher.hash("aegis-dummy-password-for-timing")

    def hash(self, password: str) -> str:
        check_password_policy(password)
        with self._slots:
            return self._hasher.hash(password)

    def verify(self, password_hash: str | None, password: str) -> bool:
        if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
            return False
        try:
            with self._slots:
                matched = self._hasher.verify(password_hash or self._dummy_hash, password)
            return matched and password_hash is not None
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def needs_rehash(self, password_hash: str) -> bool:
        return self._hasher.check_needs_rehash(password_hash)


_services: dict[Settings, PasswordService] = {}
_services_lock = threading.Lock()


def password_service(settings: Settings) -> PasswordService:
    """The one PasswordService per settings, so its hashing bound is process-wide.

    Creation happens under a lock: concurrent first calls must not each build a
    service with its own semaphore and run their own dummy hash (PO-019). The API
    creates it at startup, before it accepts requests.
    """
    service = _services.get(settings)
    if service is None:
        with _services_lock:
            service = _services.get(settings)
            if service is None:
                service = _services[settings] = PasswordService(settings)
    return service
