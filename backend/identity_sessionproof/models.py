# SPDX-License-Identifier: AGPL-3.0-only
"""Server-side session rows indexed by the SHA-256 of the session key (F-095 proof).

The session key is the bearer secret in ``__Host-aegis_session``. Only its digest is stored:
the same digest the identity registry (``identity.SessionRecord.session_key_sha256``) uses.
A database or dump reader learns neither the key nor a value that a client could present.
"""

from typing import Any, ClassVar

from django.db import models

DIGEST_PATTERN = r"^[0-9a-f]{64}$"


class DigestSession(models.Model):
    key_sha256 = models.CharField(max_length=64, primary_key=True)
    session_data = models.TextField()
    expire_date = models.DateTimeField(db_index=True)

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.CheckConstraint(
                condition=models.Q(key_sha256__regex=DIGEST_PATTERN),
                name="identity_sessionproof_key_digest",
            ),
        ]

    def __str__(self) -> str:
        return "digest session"
