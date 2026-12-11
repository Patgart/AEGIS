"""WP-008-02: bounded, fail-closed report parsing (AC-06, AC-07). Synthetic inputs only."""

from __future__ import annotations

import gzip
import io
import zipfile
from pathlib import Path

import pytest

from app.reports.parser import FailureReport, Limits, Rejected, parse, screen

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "reports"
RFC9990 = (FIXTURES / "rfc9990-example.com.xml").read_bytes()
RFC7489 = (FIXTURES / "rfc7489-example.com.xml").read_bytes()


def zipped(*members: tuple[str, bytes], **kw: object) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, **kw) as zf:  # type: ignore[arg-type]
        for name, data in members:
            zf.writestr(name, data)
    return buf.getvalue()


def rejected(data: bytes, limits: Limits | None = None) -> str:
    with pytest.raises(Rejected) as exc:
        parse(data, limits)
    return exc.value.code


# -- valid fixtures --------------------------------------------------------------


def test_rfc9990_fixture_counts_exactly() -> None:
    r = parse(RFC9990)
    assert r.format == "rfc9990"
    assert (r.org_name, r.report_id, r.begin, r.end) == (
        "receiver.example",
        "synthetic-9990-0001",
        1796947200,
        1797033599,
    )
    assert r.policy == {
        "domain": "example.com",
        "p": "quarantine",
        "sp": "reject",
        "np": "reject",
        "adkim": "r",
        "aspf": "s",
        "testing": "n",
        "discovery_method": "treewalk",
    }
    assert [(x.source_ip, x.count, x.disposition, x.dkim, x.spf) for x in r.records] == [
        ("192.0.2.10", 120, "pass", "pass", "pass"),
        ("2001:db8::25", 7, "quarantine", "fail", "fail"),
        ("198.51.100.77", 3, "reject", "fail", "fail"),
    ]
    assert r.message_count == 130
    second = r.records[1]
    assert second.header_from == "example.com"  # normalized case
    assert second.reasons == ("mailing_list",)
    assert second.envelope_to == "example.net"
    assert [(d.domain, d.selector, d.result) for d in second.dkim_results] == [
        ("lists.example.org", "list", "pass")
    ]
    assert [(s.domain, s.scope, s.result) for s in second.spf_results] == [
        ("lists.example.org", None, "softfail")
    ]


def test_rfc7489_fixture_counts_exactly() -> None:
    r = parse(RFC7489)
    assert r.format == "rfc7489"
    assert r.policy["pct"] == "100" and r.policy["p"] == "none"
    assert [(x.count, x.reasons) for x in r.records] == [(40, ()), (2, ("sampled_out",))]
    assert r.records[0].spf_results[0].scope == "helo"
    assert r.message_count == 42


@pytest.mark.parametrize(
    "wrap",
    [
        lambda b: b,
        gzip.compress,
        lambda b: zipped(("receiver.example!example.com!1!2.xml", b)),
    ],
    ids=["xml", "gzip", "zip"],
)
def test_containers_yield_the_same_report(wrap) -> None:  # type: ignore[no-untyped-def]
    assert parse(wrap(RFC9990)) == parse(RFC9990)


def test_failure_reports_are_recognised_not_parsed() -> None:
    eml = (FIXTURES / "failure-report.eml").read_bytes()
    for data in (eml, gzip.compress(eml)):
        with pytest.raises(FailureReport):
            parse(data)


# -- unsafe XML (AC-07) ------------------------------------------------------------

BILLION_LAUGHS = b"""<?xml version="1.0"?>
<!DOCTYPE feedback [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">
<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]>
<feedback><report_metadata><org_name>&c;</org_name></report_metadata></feedback>"""

XXE = b"""<?xml version="1.0"?>
<!DOCTYPE feedback [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<feedback><report_metadata><org_name>&x;</org_name></report_metadata></feedback>"""

PARAM_ENTITY = b"""<?xml version="1.0"?>
<!DOCTYPE feedback [<!ENTITY % p SYSTEM "http://192.0.2.1/x.dtd"> %p;]><feedback/>"""

EXTERNAL_DTD = b"""<?xml version="1.0"?>
<!DOCTYPE feedback SYSTEM "http://192.0.2.1/feedback.dtd"><feedback/>"""


@pytest.mark.parametrize(
    "doc", [BILLION_LAUGHS, XXE, PARAM_ENTITY, EXTERNAL_DTD], ids=["laughs", "xxe", "pe", "dtd"]
)
def test_dtds_and_entities_are_rejected(doc: bytes) -> None:
    assert rejected(doc) == "unsafe_xml"
    assert rejected(gzip.compress(doc)) == "unsafe_xml"


def test_undeclared_entity_and_malformed_xml() -> None:
    assert rejected(RFC9990.replace(b"receiver.example</org", b"&x;</org")) == "malformed_xml"
    assert rejected(RFC9990[:-40]) == "malformed_xml"
    assert rejected(b"\x00\x01binary") == "malformed_xml"


def test_depth_and_element_caps() -> None:
    deep = b"<feedback>" + b"<a>" * 50 + b"</a>" * 50 + b"</feedback>"
    assert rejected(deep) == "invalid_report"
    assert rejected(RFC9990, Limits(max_elements=20)) == "oversize_expansion"
    assert rejected(RFC9990, Limits(max_records=2)) == "oversize_expansion"


# -- archives (AC-07) ----------------------------------------------------------------


def test_gzip_bomb_is_cut_off_at_the_expansion_limit() -> None:
    bomb = gzip.compress(b"<feedback>" + b" " * (20 * 1024 * 1024) + b"</feedback>")
    assert len(bomb) < 100_000
    assert rejected(bomb, Limits(max_expanded_bytes=1024 * 1024)) == "oversize_expansion"


def test_zip_bomb_is_cut_off_at_the_expansion_limit() -> None:
    bomb = zipped(("r.xml", b"<feedback>" + b" " * (20 * 1024 * 1024) + b"</feedback>"))
    assert rejected(bomb, Limits(max_expanded_bytes=1024 * 1024)) == "oversize_expansion"


def test_zip_lying_about_its_size_is_still_cut_off() -> None:
    data = bytearray(zipped(("r.xml", b" " * 4096)))
    # Patch the declared uncompressed size in the central directory to 10 bytes.
    cd = data.rfind(b"PK\x01\x02")
    data[cd + 24 : cd + 28] = (10).to_bytes(4, "little")
    assert rejected(bytes(data), Limits(max_expanded_bytes=1024)) in {
        "oversize_expansion",
        "malformed_archive",
    }


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (gzip.compress(RFC9990)[:-20], "malformed_archive"),
        (gzip.compress(RFC9990) + gzip.compress(RFC9990), "malformed_archive"),
        (b"\x1f\x8bnot really gzip", "malformed_archive"),
        (zipped(("a.xml", RFC9990), ("b.xml", RFC9990)), "malformed_archive"),
        (zipped(("report.txt", RFC9990)), "malformed_archive"),
        (zipped(("report.xml", gzip.compress(RFC9990))), "nested_archive"),
        (gzip.compress(gzip.compress(RFC9990)), "nested_archive"),
        (gzip.compress(zipped(("r.xml", RFC9990))), "nested_archive"),
        (b"PK\x03\x04garbage", "malformed_archive"),
    ],
    ids=[
        "truncated-gzip",
        "two-gzip-members",
        "bad-gzip",
        "two-zip-members",
        "non-xml-member",
        "gzip-in-zip",
        "gzip-in-gzip",
        "zip-in-gzip",
        "bad-zip",
    ],
)
def test_malformed_and_nested_archives(data: bytes, code: str) -> None:
    assert rejected(data) == code


def test_encrypted_zip_member_is_rejected() -> None:
    data = bytearray(zipped(("r.xml", RFC9990)))
    for sig, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = data.find(sig)
        flags = int.from_bytes(data[at + offset : at + offset + 2], "little") | 0x1
        data[at + offset : at + offset + 2] = flags.to_bytes(2, "little")
    assert rejected(bytes(data)) == "malformed_archive"


# -- report structure (fail closed) ---------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new", "code"),
    [
        (b"<feedback xmlns", b"<other xmlns", "not_aggregate_report"),
        (b"dmarc-2.0", b"dmarc-9.9", "invalid_report"),
        (b"<version>1.0</version>", b"<version>2.0</version>", "invalid_report"),
        (b"<report_id>synthetic-9990-0001</report_id>", b"", "invalid_report"),
        (b"<begin>1796947200</begin>", b"<begin>1797033600</begin>", "invalid_report"),
        (b"<begin>1796947200</begin>", b"<begin>yesterday</begin>", "invalid_report"),
        (b"<p>quarantine</p>", b"<p>maybe</p>", "invalid_report"),
        (b"<count>120</count>", b"<count>-1</count>", "invalid_report"),
        (b"<count>120</count>", b"<count>1e3</count>", "invalid_report"),
        (b"192.0.2.10", b"192.0.2.300", "invalid_report"),
        (b"<disposition>pass</disposition>", b"<disposition>x</disposition>", "invalid_report"),
        (b"<type>mailing_list</type>", b"<type>because</type>", "invalid_report"),
        (b"<result>softfail</result>", b"<result>great</result>", "invalid_report"),
        (b"<header_from>example.com</header_from>", b"", "invalid_report"),
        (b"<domain>example.com</domain>\n    <p>", b"<p>", "invalid_report"),
        (b"ignored</anything>", b"ignored</other>", "malformed_xml"),
    ],
)
def test_invalid_reports_are_rejected(old: bytes, new: bytes, code: str) -> None:
    assert old in RFC9990
    assert rejected(RFC9990.replace(old, new, 1)) == code


def test_report_without_records_or_metadata_is_rejected() -> None:
    start, end = RFC7489.index(b"<record>"), RFC7489.rindex(b"</record>") + len(b"</record>")
    assert rejected(RFC7489[:start] + RFC7489[end:]) == "invalid_report"
    meta_end = RFC7489.index(b"</report_metadata>") + len(b"</report_metadata>")
    assert rejected(RFC7489[: RFC7489.index(b"<report_metadata>")] + RFC7489[meta_end:]) == (
        "invalid_report"
    )


def test_element_outside_the_namespace_is_rejected() -> None:
    doc = RFC9990.replace(b"<count>120</count>", b'<count xmlns="urn:x">120</count>')
    assert rejected(doc) == "invalid_report"


def test_too_many_auth_results_per_record() -> None:
    many = b"<dkim><domain>example.com</domain><result>pass</result></dkim>" * 101
    doc = RFC7489.replace(b"<auth_results>", b"<auth_results>" + many, 1)
    assert rejected(doc) == "invalid_report"


def test_bounds_match_storage() -> None:
    assert rejected(RFC9990.replace(b"1797033599", b"253402300800")) == "invalid_report"
    assert parse(RFC9990.replace(b"1797033599", b"253402300799")).end == 253402300799
    start = RFC7489.index(b"<record>")
    end = RFC7489.index(b"</record>") + len(b"</record>")
    big = RFC7489[start:end].replace(b"<count>40</count>", b"<count>9007199254740991</count>")
    head, tail = RFC7489[:start], RFC7489[RFC7489.rindex(b"</feedback>") :]
    assert parse(head + big * 1024 + tail).message_count == 1024 * (2**53 - 1)
    assert rejected(head + big * 1025 + tail) == "invalid_report"


@pytest.mark.parametrize(
    "wrap",
    [
        lambda b: b,
        gzip.compress,
        lambda b: zipped(("report.xml", b)),
        lambda b: zipped(("r.eml", b)),
    ],
    ids=["raw", "gzip", "zip", "zip-eml"],
)
def test_screen_refuses_failure_reports_in_every_wrapper(wrap) -> None:  # type: ignore[no-untyped-def]
    eml = (FIXTURES / "failure-report.eml").read_bytes()
    data = wrap(eml)
    if data[:2] == b"PK" and b"r.eml" in data:
        assert rejected(data) == "malformed_archive"  # only .xml members are unpacked
        with pytest.raises(Rejected):
            screen(data, Limits())
        return
    with pytest.raises(FailureReport):
        screen(data, Limits())


def test_screen_passes_aggregate_reports_untouched() -> None:
    for data in (RFC9990, gzip.compress(RFC7489), zipped(("r.xml", RFC9990))):
        screen(data, Limits())
