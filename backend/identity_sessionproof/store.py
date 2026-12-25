# SPDX-License-Identifier: AGPL-3.0-only
"""Django session engine storing only ``sha256(session_key)`` (F-095 proof, not adopted).

Reuses Django's database backend (``django.contrib.sessions.backends.db``) unchanged except
for the lookup column: key generation, encoding, signing of the data, ``cycle_key``,
``flush``, ``must_create`` and the ``UpdateError`` on a concurrently deleted row (Django's
``SessionInterrupted``) behave as in Django. The cookie still carries Django's random key
(32 characters from ``[a-z0-9]``, about 165 bits); the digest is unkeyed SHA-256 like the
registry's, so no key ring is needed and no key loss can make sessions unreadable.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from django.contrib.sessions.backends.db import SessionStore as DbSessionStore
from django.core.exceptions import SuspiciousOperation
from django.utils import timezone


def key_digest(session_key: str) -> str:
    """Same digest as ``identity.signin.key_digest``."""
    return hashlib.sha256(session_key.encode("ascii")).hexdigest()


class SessionStore(DbSessionStore):
    @classmethod
    def get_model_class(cls) -> Any:
        from identity_sessionproof.models import DigestSession

        return DigestSession

    def _get_session_from_db(self) -> Any:
        if not self.session_key:
            return None
        try:
            return self.model.objects.get(
                key_sha256=key_digest(self.session_key), expire_date__gt=timezone.now()
            )
        except (self.model.DoesNotExist, SuspiciousOperation) as e:
            if isinstance(e, SuspiciousOperation):
                logging.getLogger(f"django.security.{e.__class__.__name__}").warning(str(e))
            self._session_key = None
            return None

    def exists(self, session_key: str) -> bool:
        return bool(self.model.objects.filter(key_sha256=key_digest(session_key)).exists())

    def create_model_instance(self, data: dict[str, Any]) -> Any:
        # as Django's own create_model_instance; the private helper is missing from the stubs
        key = self._get_or_create_session_key()  # type: ignore[attr-defined]
        return self.model(
            key_sha256=key_digest(key),
            session_data=self.encode(data),
            expire_date=self.get_expiry_date(),
        )

    def delete(self, session_key: str | None = None) -> None:
        if session_key is None:
            if self.session_key is None:
                return
            session_key = self.session_key
        self.model.objects.filter(key_sha256=key_digest(session_key)).delete()

    # The identity views are synchronous; the asynchronous variants are not offered so that no
    # path can reach the inherited raw-key queries.
    async def _aget_session_from_db(self) -> Any:  # pragma: no cover
        raise NotImplementedError("synchronous only (F-095 proof)")

    async def aexists(self, session_key: str) -> bool:  # pragma: no cover
        raise NotImplementedError("synchronous only (F-095 proof)")

    async def acreate_model_instance(self, data: dict[str, Any]) -> Any:  # pragma: no cover
        raise NotImplementedError("synchronous only (F-095 proof)")

    async def adelete(self, session_key: str | None = None) -> None:  # pragma: no cover
        raise NotImplementedError("synchronous only (F-095 proof)")
