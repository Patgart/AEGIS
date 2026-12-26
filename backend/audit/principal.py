# SPDX-License-Identifier: AGPL-3.0-only
"""Principal format (WP-006 P1-P3)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

KINDS = ("user", "service_account", "host", "anonymous", "system")
UID_UNKNOWN = "uid:unknown"
_UID_RE = re.compile(r"^uid:(0|[1-9][0-9]{0,9})$")
_INSTALLATION_RE = re.compile(
    r"^installer:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
UNSET_LOGINUID = 4294967295


class PrincipalError(ValueError):
    """Raised for an actor that the format does not allow. Message has no input bytes."""


@dataclass(frozen=True)
class Principal:
    kind: str
    actor_id: str  # "" only for anonymous

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise PrincipalError("unknown actor kind")
        if self.kind == "anonymous":
            if self.actor_id != "":
                raise PrincipalError("anonymous actor carries no id")
            return
        if self.kind in ("user", "service_account"):
            try:
                uuid.UUID(self.actor_id)
            except ValueError, TypeError, AttributeError:
                raise PrincipalError("account principal needs a UUID") from None
            return
        if self.kind == "host":
            if self.actor_id == UID_UNKNOWN or _INSTALLATION_RE.match(self.actor_id):
                return
            match = _UID_RE.match(self.actor_id)
            if match and int(match.group(1)) != UNSET_LOGINUID:
                return
            raise PrincipalError("host principal must be uid:<n>, uid:unknown or installer:<uuid>")
        if self.kind == "system":
            if self.actor_id in ("retention", "readiness", "migration"):
                return
            raise PrincipalError("unknown system principal")


def uid_from_loginuid(raw: str | None) -> str:
    """Map a kernel audit login uid to an actor id. Unset or unreadable is recorded explicitly.

    Environment variables are never consulted (P1): they are self-asserted.
    """
    if raw is None:
        return UID_UNKNOWN
    text = raw.strip()
    if not text.isdigit() or len(text) > 10:
        return UID_UNKNOWN
    value = int(text)
    if value == UNSET_LOGINUID:
        return UID_UNKNOWN
    return f"uid:{value}"


def host_principal_from_loginuid(raw: str | None) -> Principal:
    return Principal("host", uid_from_loginuid(raw))
