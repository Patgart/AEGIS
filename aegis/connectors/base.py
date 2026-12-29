"""What every mailbox connector offers. All connectors only read."""

from dataclasses import dataclass
from datetime import datetime

MAX_MESSAGE = 30 * 1024 * 1024


class StepError(Exception):
    """A failure with the step it happened in and advice the administrator can follow."""

    def __init__(self, step: str, advice: str, detail: str = "", busy: bool = False):
        super().__init__(advice)
        self.busy = busy  # the server asked to wait, so trying another message is no use
        self.step, self.advice, self.detail = step, advice, detail[:500]


class MessageError(Exception):
    """One message could not be read; the connection itself works."""


@dataclass
class Ref:
    id: str
    subject: str
    received: datetime
    has_attachments: bool


@dataclass
class Check:
    step: str
    ok: bool | None  # None: note, does not block the connection
    text: str
    detail: str = ""


class Connector:
    """Usage: `with connector: ...`. Subclasses implement the methods below."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        pass

    def checks(self):
        """Yield a Check per step. Raise StepError at the first step that fails."""
        raise NotImplementedError

    def messages(self, since: datetime):
        """Yield Ref objects, newest first."""
        raise NotImplementedError

    def attachment_names(self, ref: Ref) -> list[str]:
        raise NotImplementedError

    def fetch(self, ref: Ref) -> bytes:
        """Return the whole message as MIME bytes."""
        raise NotImplementedError


NAME_NOTE = Check("tls", None, "The server name in the certificate is not checked, as set in this connection.")


def split_folder(path: str) -> tuple[bool, list[str]]:
    """'' is the inbox, 'A/B' is below the inbox, '/A/B' starts at the top of the mailbox."""
    path = (path or "").strip()
    from_top = path.startswith("/")
    parts = [p.strip() for p in path.split("/") if p.strip()]
    if not from_top and parts and parts[0].lower() == "inbox":
        parts = parts[1:]
    return from_top, parts
