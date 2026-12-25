# SPDX-License-Identifier: AGPL-3.0-only
"""Revocation (D9): deleting a registry row deletes its session row in the same transaction.

``identity.signin.revoke`` deletes ``SessionRecord`` rows inside ``transaction.atomic`` and
then the matching ``django_session`` rows. With this engine the session row lives in
``DigestSession`` under the same digest; this receiver removes it in that transaction, so
the identity package itself needs no change for the proof. Adoption would replace the
receiver and the raw ``django_session`` statement with one engine call (proposal §5).
"""

from typing import Any

from django.db.models.signals import post_delete
from django.dispatch import receiver

from identity.models import SessionRecord
from identity_sessionproof.models import DigestSession


@receiver(post_delete, sender=SessionRecord, dispatch_uid="identity_sessionproof_revoke")
def delete_session_row(sender: Any, instance: SessionRecord, **kwargs: Any) -> None:
    DigestSession.objects.filter(key_sha256=instance.session_key_sha256).delete()
