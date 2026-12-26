# SPDX-License-Identifier: AGPL-3.0-only
"""Django session engine that stores only ``sha256(session key)`` (ADR-034 D5, DEC-075 P-1).

``SESSION_ENGINE = "identity.sessionstore"``. A subclass of Django's database backend
(``django.contrib.sessions.backends.db``): key generation, signing and encoding of the data,
expiry, ``cycle_key``, ``flush``, ``must_create`` and the ``UpdateError`` on a concurrently
deleted row (Django's ``SessionInterrupted``) are Django's. Only the row key differs: the
table ``identity_digestsession`` is keyed by ``identity.signin.key_digest(key)``, the same
representation the session registry uses. There is no raw-key row and no fallback to
``django_session``.

Session keys are Django-generated random values (32 characters from ``[a-z0-9]``, about 165
bits), so an unkeyed digest is sufficient (DEC-075 P-1); this design is not for passwords or
short codes. A cookie that is not of that shape is treated as no session (never hashed, never
looked up, never logged). Synchronous only: the identity views are synchronous, and the
asynchronous methods refuse so that no inherited raw-key query is reachable.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from django.contrib.sessions.backends.db import SessionStore as DbSessionStore
from django.core.exceptions import SuspiciousOperation
from django.utils import timezone

from identity.signin import key_digest

KEY_SHAPE = re.compile(r"[a-z0-9]{32}")


class SessionStore(DbSessionStore):
    @classmethod
    def get_model_class(cls) -> Any:
        from identity.models import DigestSession

        return DigestSession

    @property
    def _digest_model(self) -> Any:
        # ``self.model`` is typed as Django's AbstractBaseSession, which has no ``key_sha256``.
        return self.model

    def _validate_session_key(self, key: Any) -> bool:
        # Django accepts any key of 8 characters or more; here only its own generator's shape.
        return isinstance(key, str) and KEY_SHAPE.fullmatch(key) is not None

    def _get_session_from_db(self) -> Any:
        if self.session_key is None:  # absent or malformed cookie (rejected by the validator)
            return None
        try:
            return self._digest_model.objects.get(
                key_sha256=key_digest(self.session_key), expire_date__gt=timezone.now()
            )
        except (self.model.DoesNotExist, SuspiciousOperation) as e:
            if isinstance(e, SuspiciousOperation):
                logging.getLogger(f"django.security.{e.__class__.__name__}").warning(str(e))
            self._session_key = None
            return None

    def exists(self, session_key: str) -> bool:
        if not self._validate_session_key(session_key):
            return False
        return bool(self._digest_model.objects.filter(key_sha256=key_digest(session_key)).exists())

    def create_model_instance(self, data: dict[str, Any]) -> Any:
        # as Django's own create_model_instance; the private helper is missing from the stubs
        key = self._get_or_create_session_key()  # type: ignore[attr-defined]
        return self._digest_model(
            key_sha256=key_digest(key),
            session_data=self.encode(data),
            expire_date=self.get_expiry_date(),
        )

    def delete(self, session_key: str | None = None) -> None:
        if session_key is None:
            if self.session_key is None:
                return
            session_key = self.session_key
        if not self._validate_session_key(session_key):
            return
        self._digest_model.objects.filter(key_sha256=key_digest(session_key)).delete()

    async def _aget_session_from_db(self) -> Any:  # pragma: no cover
        raise NotImplementedError("identity sessions are synchronous")

    async def aexists(self, session_key: str) -> bool:  # pragma: no cover
        raise NotImplementedError("identity sessions are synchronous")

    async def acreate_model_instance(self, data: dict[str, Any]) -> Any:  # pragma: no cover
        raise NotImplementedError("identity sessions are synchronous")

    async def adelete(self, session_key: str | None = None) -> None:  # pragma: no cover
        raise NotImplementedError("identity sessions are synchronous")
