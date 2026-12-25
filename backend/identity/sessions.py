# SPDX-License-Identifier: AGPL-3.0-only
"""Server-side session storage operations for identity (ADR-034 D5/D9, DEC-075 P-2 to P-4).

Engine-aware, explicit and transactional; nothing relies on signals:

- :func:`mode` names the configured storage. ``identity.sessionstore`` (digest rows) is the
  only mode for an identity deployment. Django's raw-key database engine is accepted only
  where a settings module declares itself the legacy control
  (``IDENTITY_LEGACY_SESSION_CONTROL = True``, ``apidev.identity_settings`` for the F-095
  expected-failure baseline); any other engine, or the raw engine without that declaration,
  is refused, so a rollback can never silently select the raw store (DEC-075 P-2).
- :func:`delete_by_digests` deletes the session rows of given registry digests; callers run it
  in the transaction that deletes the registry rows (revocation, D9).
- :func:`delete_all` deletes every session row of both stores, pre-authentication rows
  (setup context, pending second factor) included (key ring reset).
- :func:`invalidate_all` is the transition and restore step (DEC-075 P-2/P-3): one
  transaction that first takes ``ACCESS EXCLUSIVE`` locks on every session table (bounded by
  ``lock_timeout``), so no request can read or write a session while it runs, then deletes the
  registry, pending second-factor contexts and both session stores. On any error nothing is
  deleted and the step can be retried. ``python -m identity.sessions invalidate`` prints
  counts only and exits 0 on success, 1 on failure.
"""

from __future__ import annotations

import sys

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection, transaction

DIGEST_ENGINE = "identity.sessionstore"
LEGACY_ENGINE = "django.contrib.sessions.backends.db"
LOCK_TIMEOUT = "5s"
TABLES = (
    "identity_sessionrecord",
    "identity_pendingsecondfactor",
    "identity_digestsession",
    "django_session",
)


def mode() -> str:
    engine = getattr(settings, "SESSION_ENGINE", "")
    if engine == DIGEST_ENGINE:
        return "digest"
    if (
        engine == LEGACY_ENGINE
        and getattr(settings, "IDENTITY_LEGACY_SESSION_CONTROL", False) is True
    ):
        return "legacy-control"
    raise ImproperlyConfigured(
        f"identity needs SESSION_ENGINE = {DIGEST_ENGINE!r} (raw-key session storage is refused)"
    )


def delete_by_digests(digests: list[str]) -> int:
    """Delete the session rows of these registry digests; run inside the caller's transaction."""
    if not digests:
        return 0
    if mode() == "digest":
        from identity.models import DigestSession

        return int(DigestSession.objects.filter(key_sha256__in=digests).delete()[0])
    with connection.cursor() as cursor:  # legacy control only (F-095 baseline)
        cursor.execute(
            "DELETE FROM django_session WHERE "
            "encode(sha256(convert_to(session_key, 'UTF8')), 'hex') = ANY(%s)",
            [digests],
        )
        return int(cursor.rowcount)


def delete_all() -> int:
    """Delete every session row of both stores; run inside the caller's transaction."""
    from django.contrib.sessions.models import Session

    from identity.models import DigestSession

    mode()
    return int(DigestSession.objects.all().delete()[0]) + int(Session.objects.all().delete()[0])


def invalidate_all() -> dict[str, int]:
    """Transition and restore invalidation (one transaction, exclusive locks, retry-safe)."""
    from django.contrib.sessions.models import Session

    from identity.models import DigestSession, PendingSecondFactor, SessionRecord

    mode()
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
            cursor.execute(f"LOCK TABLE {', '.join(TABLES)} IN ACCESS EXCLUSIVE MODE")
        counts = {
            "registry": SessionRecord.objects.count(),
            "pending": PendingSecondFactor.objects.count(),
            "digest": DigestSession.objects.count(),
            "legacy": Session.objects.count(),
        }
        SessionRecord.objects.all().delete()
        PendingSecondFactor.objects.all().delete()
        DigestSession.objects.all().delete()
        Session.objects.all().delete()
    return counts


def main(argv: list[str]) -> int:
    import django

    if argv != ["invalidate"]:
        print("usage: python -m identity.sessions invalidate", file=sys.stderr)
        return 2
    django.setup()
    try:
        counts = invalidate_all()
    except Exception as exc:  # report the class only: no data, no key
        print(
            f"sessions not invalidated: {type(exc).__name__}; nothing was changed, retry",
            file=sys.stderr,
        )
        return 1
    print("sessions invalidated: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
