import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from aegis import sync  # noqa: E402
from aegis.store import Store  # noqa: E402


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data", tmp_path / "secrets")


def connect_mailbox(store, read=None, address="dmarc@example.com", number=1):
    """A connected and trusted mailbox that was read just now, or at the given time."""
    read = read or int(time.time())
    with store.db() as db:
        db.execute("INSERT INTO mailboxes (id, name, kind, config, secret, enabled, trusted, last_ok, full_scan_at) VALUES (?,'m','ews',?,'',1,1,?,?)",
                   (number, json.dumps({"mailbox": address}), read, read))


def trusted_report(db, domain, report):
    """Store a report that counts for findings and advice, without a mailbox."""
    sync.save_report(db, None, domain, report)
    db.execute("UPDATE reports SET vouched=1 WHERE mailbox_id IS NULL")
