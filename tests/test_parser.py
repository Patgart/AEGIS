import gzip
import io
import zipfile

import pytest
import reports

from aegis import parser as parser_module
from aegis.parser import Parser, ParserFailed


@pytest.fixture(scope="module")
def parser():
    with Parser() as p:
        yield p


@pytest.mark.parametrize("kind", ["gz", "zip", "xml"])
def test_reads_every_packing(parser, kind):
    result = parser.parse(reports.mail(reports.xml(), kind, auth="mx.example.com; dmarc=pass header.from=receiver.example"))
    assert result["errors"] == [] and result["auth"] == "pass"
    assert (result["reports"][0]["sent_by"], result["reports"][0]["auth"]) == ("receiver.example", "pass")
    [r] = result["reports"]
    assert (r["policy_domain"], r["org"], r["policy"]["p"]) == ("example.com", "receiver.example", "none")
    assert [(x["ip"], x["count"], x["dkim_aligned"], x["spf_aligned"]) for x in r["records"]] == [
        ("192.0.2.1", 10, True, True), ("198.51.100.7", 3, False, False)]
    assert r["records"][0]["dkim"] == [{"domain": "example.com", "selector": "s1", "result": "pass"}]


def test_period_is_kept_exactly(parser):
    [r] = parser.parse(reports.mail(reports.xml(begin=1_790_000_000)))["reports"]
    assert (r["begin"], r["end"]) == (1_790_000_000, 1_790_000_000 + 86399)


def test_entities_are_refused(parser):
    bomb = b'<?xml version="1.0"?><!DOCTYPE f [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>' + reports.xml()[21:]
    result = parser.parse(reports.mail(bomb))
    assert result["reports"] == [] and len(result["errors"]) == 1


def test_zip_and_gzip_bombs_are_refused(parser):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        with z.open("a.xml", "w", force_zip64=True) as f:
            for _ in range(400):
                f.write(b" " * 1024 * 1024)
    for data, kind in ((buffer.getvalue(), "zip"), (gzip.compress(b" " * 400 * 1024 * 1024, 1), "gz")):
        m = reports.mail(b"x", "xml")
        original = reports.packed
        reports.packed = lambda *_: data
        try:
            m = reports.mail(b"", kind)
        finally:
            reports.packed = original
        try:
            assert parser.parse(m)["reports"] == []
        except ParserFailed:
            pass


def test_garbage_and_other_attachments(parser):
    assert parser.parse(b"\x00\xff" * 1000)["reports"] == []
    assert parser.parse(reports.mail(b"<html>hello</html>"))["errors"] == []
    broken = reports.mail(reports.xml().replace(b"<count>10</count>", b"<count>-5</count>"))
    assert all(x["count"] >= 0 for r in parser.parse(broken)["reports"] for x in r["records"])


def test_recovers_after_a_crash_and_a_hang(monkeypatch):
    with Parser() as p:
        assert p.parse(reports.mail(reports.xml()))["reports"]
        p._process.kill()
        p._process.wait()
        assert p.parse(reports.mail(reports.xml()))["reports"]
        import os
        import signal
        os.kill(p._process.pid, signal.SIGSTOP)
        monkeypatch.setattr(parser_module, "TIMEOUT", 1)
        with pytest.raises(ParserFailed):
            p.parse(reports.mail(reports.xml()))
        monkeypatch.undo()
        assert p.parse(reports.mail(reports.xml()))["reports"]


def test_recipient_and_reason(parser):
    changed = reports.xml().replace(b"<header_from>", b"<envelope_to>Partner.Example.</envelope_to><header_from>", 1).replace(
        b"</policy_evaluated>", b"<reason><type>local_policy</type><comment>arc=pass as.1.x=pass</comment></reason></policy_evaluated>", 1)
    [r] = parser.parse(reports.mail(changed))["reports"]
    assert [(x["envelope_to"], x["override"]) for x in r["records"]] == [("partner.example", "arc"), (None, None)]
