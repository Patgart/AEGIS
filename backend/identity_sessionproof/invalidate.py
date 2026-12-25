# SPDX-License-Identifier: AGPL-3.0-only
"""Invalidate every server-side session (transition and restore; DEC-074 D-3).

``python -m identity_sessionproof.invalidate`` with ``DJANGO_SETTINGS_MODULE`` set: in one
transaction, delete every registry row, every pending second-factor context, every digest
session row and every legacy ``django_session`` row. Run once at the transition to the
digest store (legacy raw-key rows are never converted) and after every database restore
(a restored backup must not bring live sessions back). Prints counts only, never keys.
Exit 0 on success.
"""

from __future__ import annotations

import sys


def invalidate_all() -> dict[str, int]:
    from django.contrib.sessions.models import Session
    from django.db import transaction

    from identity.models import PendingSecondFactor, SessionRecord
    from identity_sessionproof.models import DigestSession

    with transaction.atomic():
        # Counted first: deleting registry rows also deletes their session rows (signals).
        registry = SessionRecord.objects.count()
        digest = DigestSession.objects.count()
        legacy = Session.objects.count()
        SessionRecord.objects.all().delete()
        pending = PendingSecondFactor.objects.all().delete()[0]
        DigestSession.objects.all().delete()
        Session.objects.all().delete()
    return {"registry": registry, "pending": pending, "digest": digest, "legacy": legacy}


def main() -> int:
    import django

    django.setup()
    counts = invalidate_all()
    print("sessions invalidated: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
