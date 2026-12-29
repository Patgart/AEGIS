"""Other mail servers through IMAP over TLS. The folder is opened read-only (EXAMINE)."""

import base64
import email.header
import imaplib
import re
import ssl
from datetime import UTC, datetime

from .. import net
from .base import MAX_MESSAGE, NAME_NOTE, Check, Connector, MessageError, Ref, StepError

BATCH = 100
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class ImapConnector(Connector):
    def __init__(self, config, secret):
        self.c, self.password, self.imap = config, secret["password"], None

    def close(self):
        if self.imap:
            try:
                self.imap.logout()
            except (imaplib.IMAP4.error, OSError):
                pass
            self.imap = None

    def _open(self):
        if self.imap:
            return
        host = self.c["server"]
        net.check_host(host, 993)
        try:
            imap = imaplib.IMAP4_SSL(host, 993, timeout=60,
                                     ssl_context=net.tls_context(self.c.get("ca", ""), bool(self.c.get("any_name"))))
        except ssl.SSLError as e:
            raise net.tls_error(host, e) from e
        except (OSError, imaplib.IMAP4.error) as e:
            raise StepError("connect", f"{host} does not answer on port 993.", str(e)) from e
        self.imap = imap
        try:
            if self.c["username"].isascii() and self.password.isascii():
                imap.login(self.c["username"], self.password)
            else:
                plain = f"\0{self.c['username']}\0{self.password}".encode()
                imap.authenticate("PLAIN", lambda _: plain)
        except imaplib.IMAP4.error as e:
            raise StepError("sign-in", "The server refused user name or password.", str(e)) from e
        folder = (self.c.get("folder") or "").strip() or "INBOX"
        try:
            status, data = imap.select(_mailbox_name(folder), readonly=True)
        except imaplib.IMAP4.error as e:
            status, data = "NO", [str(e).encode()]
        if status != "OK":
            raise StepError("folder", f"The folder '{folder}' cannot be opened.", str(data))
        self.total = int(data[0] or 0)
        self.validity = (imap.response("UIDVALIDITY")[1] or [b"0"])[0].decode()

    def _uid(self, *args):
        self._open()
        try:
            status, data = self.imap.uid(*args)
        except (imaplib.IMAP4.error, OSError) as e:
            self.imap = None  # it is in an unknown state; the next request opens a new one
            raise StepError("read", "The IMAP connection failed. AEGIS will try again.", str(e)) from e
        if status != "OK":
            raise StepError("read", "The server refused to read the folder.", str(data))
        return data

    def checks(self):
        self._open()
        yield Check("connect", True, "The server answered over a trusted TLS connection.")
        if self.c.get("any_name"):
            yield NAME_NOTE
        yield Check("sign-in", True, "The server accepted the login.")
        yield Check("access", True, f"The report folder can be read: {self.total} messages.")
        yield Check("limit", None, "An IMAP login can normally change mail. AEGIS opens the folder read-only.")

    def messages(self, since):
        day = f"{since.day:02d}-{MONTHS[since.month - 1]}-{since.year}"
        uids = (self._uid("SEARCH", None, "SINCE", day)[0] or b"").split()
        uids.sort(key=int, reverse=True)
        for i in range(0, len(uids), BATCH):
            data = self._uid("FETCH", b",".join(uids[i:i + BATCH]).decode(),
                             "(UID INTERNALDATE BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
            refs = [r for r in map(self._ref, _responses(data)) if r]
            yield from sorted(refs, key=lambda r: r.received, reverse=True)

    def _ref(self, response):
        head, literal = response
        uid = re.search(rb"UID (\d+)", head)
        when = imaplib.Internaldate2tuple(head)
        if not uid:
            return None
        received = datetime(*when[:6]).astimezone() if when else datetime.now(UTC)
        # Structure text is enough to spot file names; no message content is loaded for this.
        ref = Ref(f"{self.validity}:{uid[1].decode()}", _subject(literal), received, b"NAME" in head.upper())
        ref.names = re.findall(r'"(?:FILE)?NAME" "([^"]*)"', head.decode("utf-8", "replace"), re.I)
        return ref

    def attachment_names(self, ref):
        return ref.names

    def fetch(self, ref):
        uid = ref.id.split(":")[1]
        size = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(
            r[0] for r in _responses(self._uid("FETCH", uid, "(UID RFC822.SIZE)"))))
        if not size:
            raise MessageError("The message is gone.")
        if int(size[1]) > MAX_MESSAGE:
            raise MessageError("The message is too large.")
        for _, literal in _responses(self._uid("FETCH", uid, "(UID BODY.PEEK[])")):
            if literal:
                return literal
        raise MessageError("The message is gone.")


def _responses(data):
    """Join the pieces imaplib returns into (all plain text, last literal) per message."""
    head, literal = b"", b""
    for part in data:
        if isinstance(part, tuple):
            head += part[0] + b" "
            # A file name can arrive as a literal inside BODYSTRUCTURE.
            if literal:
                head += b'"' + literal + b'" '
            literal = part[1]
        elif part is not None:
            yield head + part, literal
            head, literal = b"", b""


def _subject(raw: bytes) -> str:
    text = re.sub(r"\r?\n[ \t]+", " ", raw.decode("utf-8", "replace")).partition(":")[2].strip()
    try:
        return str(email.header.make_header(email.header.decode_header(text)))
    except (LookupError, UnicodeError, email.header.HeaderParseError):
        return text


def _mailbox_name(name: str) -> str:
    """Quote a folder name in IMAP's modified UTF-7."""
    def encode(match):
        return "&" + base64.b64encode(match[0].encode("utf-16-be")).decode().rstrip("=").replace("/", ",") + "-"

    name = re.sub(r"[^\x20-\x7e]+", encode, name.replace("&", "&-"))
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'
