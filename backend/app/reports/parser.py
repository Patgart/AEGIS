"""Bounded, fail-closed parsing of DMARC aggregate reports (WP-008-02).

Accepts RFC 9990 reports (namespace ``urn:ietf:params:xml:ns:dmarc-2.0``) and legacy
RFC 7489 reports (no namespace), as raw XML, gzip or a zip archive with exactly one
XML member. Every step is bounded:

* decompression stops at ``Limits.max_expanded_bytes`` (``oversize_expansion``);
  nested archives, concatenated gzip members, encrypted or multi-member zips and
  truncated archives are rejected;
* XML goes through expat with no DTD: any DOCTYPE, entity declaration or external
  entity is rejected (``unsafe_xml``), so entity expansion cannot happen; element
  depth, element count and record count are capped;
* records are interpreted as they close, so memory is bounded by the normalized
  output, not by the XML tree.

Required fields, value types and the enumerations of both RFCs are checked; a
report that fails them is rejected with a stable reason code. Unknown optional
elements are ignored (legacy generators add them), and ``<extension>`` content is
never interpreted. Failure reports (RFC 6591 feedback reports) are recognised and
classified, never parsed: their intake is disabled (AEGIS-DATA-001).
"""

from __future__ import annotations

import io
import ipaddress
import zipfile
import zlib
from dataclasses import dataclass, field
from xml.parsers import expat

NS_9990 = "urn:ietf:params:xml:ns:dmarc-2.0"
_SEP = "\x1f"  # expat namespace separator; cannot occur in names

DISPOSITIONS = frozenset({"none", "pass", "quarantine", "reject"})
ALIGNMENT_RESULTS = frozenset({"pass", "fail"})
POLICIES = frozenset({"none", "quarantine", "reject"})
ALIGNMENT_MODES = frozenset({"r", "s"})
OVERRIDE_REASONS = frozenset(
    {
        "local_policy",
        "mailing_list",
        "other",
        "policy_test_mode",
        "trusted_forwarder",
        # RFC 7489 only
        "forwarded",
        "sampled_out",
    }
)
DKIM_RESULTS = frozenset({"none", "pass", "fail", "policy", "neutral", "temperror", "permerror"})
SPF_RESULTS = frozenset(
    {"none", "pass", "fail", "softfail", "policy", "neutral", "temperror", "permerror"}
)
SPF_SCOPES = frozenset({"mfrom", "helo"})  # helo: RFC 7489 only
MAX_COUNT = 2**53 - 1
MAX_TOTAL = 2**63 - 1  # bigint, the storage type of report and record totals
# 9999-12-31T23:59:59Z: the last second Python datetimes (and so storage) represent.
MAX_EPOCH = 253_402_300_799
MAX_TEXT = 1024


@dataclass(frozen=True)
class Limits:
    max_expanded_bytes: int = 50 * 1024 * 1024
    max_depth: int = 16
    max_elements: int = 5_000_000
    max_records: int = 100_000
    max_auth_results_per_record: int = 100


class Rejected(Exception):
    """The input is unsafe or not a valid aggregate report; ``code`` is stable."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class FailureReport(Exception):
    """The input is a failure (forensic) report; failure-report intake is disabled."""


@dataclass(frozen=True)
class AuthResult:
    domain: str
    result: str
    selector: str | None = None  # DKIM
    scope: str | None = None  # SPF


@dataclass(frozen=True)
class Record:
    source_ip: str
    count: int
    disposition: str
    dkim: str
    spf: str
    reasons: tuple[str, ...]
    header_from: str
    envelope_from: str | None
    envelope_to: str | None
    dkim_results: tuple[AuthResult, ...]
    spf_results: tuple[AuthResult, ...]


@dataclass
class ParsedReport:
    format: str  # "rfc9990" | "rfc7489"
    org_name: str = ""
    email: str = ""
    report_id: str = ""
    begin: int = 0
    end: int = 0
    policy: dict[str, str] = field(default_factory=dict)
    records: list[Record] = field(default_factory=list)

    @property
    def policy_domain(self) -> str:
        return self.policy["domain"]

    @property
    def message_count(self) -> int:
        return sum(r.count for r in self.records)


# -- archives -------------------------------------------------------------------------


def _is_gzip(data: bytes) -> bool:
    return data[:2] == b"\x1f\x8b"


def _is_zip(data: bytes) -> bool:
    return data[:4] in (b"PK\x03\x04", b"PK\x05\x06")


def _gunzip(data: bytes, cap: int) -> bytes:
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = bytearray()
    try:
        chunk = d.decompress(data, cap + 1 - len(out))
        out += chunk
        while d.unconsumed_tail and len(out) <= cap:
            out += d.decompress(d.unconsumed_tail, cap + 1 - len(out))
    except zlib.error:
        raise Rejected("malformed_archive", "invalid gzip data") from None
    if len(out) > cap:
        raise Rejected("oversize_expansion", f"more than {cap} bytes after decompression")
    if not d.eof:
        raise Rejected("malformed_archive", "truncated gzip data")
    if d.unused_data:
        raise Rejected("malformed_archive", "trailing data or several gzip members")
    return bytes(out)


def _unzip(data: bytes, cap: int) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            members = zf.infolist()
            if len(members) != 1 or members[0].is_dir():
                raise Rejected("malformed_archive", "a zip must hold exactly one file")
            info = members[0]
            if info.flag_bits & 0x1:
                raise Rejected("malformed_archive", "encrypted zip member")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise Rejected("malformed_archive", "unsupported zip compression")
            if not info.filename.lower().endswith(".xml"):
                raise Rejected("malformed_archive", "the zip member is not an .xml file")
            if info.file_size > cap:
                raise Rejected("oversize_expansion", f"more than {cap} bytes after decompression")
            with zf.open(info) as member:
                out = member.read(cap + 1)
    except Rejected:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, ValueError):
        raise Rejected("malformed_archive", "invalid zip data") from None
    if len(out) > cap:
        raise Rejected("oversize_expansion", f"more than {cap} bytes after decompression")
    return out


def unpack(data: bytes, limits: Limits) -> bytes:
    """The report document inside ``data`` (raw, gzip or single-member zip)."""
    if _is_gzip(data):
        out = _gunzip(data, limits.max_expanded_bytes)
    elif _is_zip(data):
        out = _unzip(data, limits.max_expanded_bytes)
    else:
        if len(data) > limits.max_expanded_bytes:
            raise Rejected("oversize_expansion", "document too large")
        out = data
    if _is_gzip(out) or _is_zip(out):
        raise Rejected("nested_archive", "archives inside archives are not accepted")
    return out


def screen(data: bytes, limits: Limits) -> None:
    """Admission check made before submitted bytes are stored (PO-026, PO-027).

    Fail closed: only a complete, valid aggregate report passes. The container is
    unpacked with all archive bounds and the document is parsed and validated in
    full, exactly as processing will; failure reports in any wrapper and every
    other kind of content are refused, so nothing but aggregate report XML
    reaches durable storage. Processing parses again as a second line.
    """
    parse(data, limits)


def _looks_like_failure_report(doc: bytes) -> bool:
    head = doc[:8192].lower()
    if head.lstrip()[:1] == b"<":
        return False
    return b"feedback-type:" in head or b"message/feedback-report" in head


# -- XML --------------------------------------------------------------------------


class _Node:
    __slots__ = ("children", "ns", "tag", "text")

    def __init__(self, ns: str, tag: str) -> None:
        self.ns = ns
        self.tag = tag
        self.children: list[_Node] = []
        self.text: list[str] = []

    def value(self) -> str:
        v = "".join(self.text).strip()
        if len(v) > MAX_TEXT:
            raise Rejected("invalid_report", f"<{self.tag}> value too long")
        return v

    def all(self, tag: str) -> list[_Node]:
        return [c for c in self.children if c.tag == tag]

    def opt(self, tag: str) -> _Node | None:
        found = self.all(tag)
        if len(found) > 1:
            raise Rejected("invalid_report", f"<{self.tag}> has more than one <{tag}>")
        return found[0] if found else None

    def req(self, tag: str) -> _Node:
        node = self.opt(tag)
        if node is None:
            raise Rejected("invalid_report", f"<{self.tag}> lacks <{tag}>")
        return node

    def text_of(self, tag: str, required: bool = True) -> str | None:
        node = self.req(tag) if required else self.opt(tag)
        if node is None:
            return None
        v = node.value()
        if required and not v:
            raise Rejected("invalid_report", f"<{tag}> is empty")
        return v or None


def _enum(value: str | None, allowed: frozenset[str], what: str) -> str:
    v = (value or "").lower()
    if v not in allowed:
        raise Rejected("invalid_report", f"invalid {what}")
    return v


def _int(value: str | None, what: str, lo: int = 0, hi: int = MAX_COUNT) -> int:
    try:
        n = int(value or "")
    except ValueError:
        raise Rejected("invalid_report", f"{what} is not an integer") from None
    if not lo <= n <= hi:
        raise Rejected("invalid_report", f"{what} out of range")
    return n


def _domain(value: str | None, what: str) -> str:
    v = (value or "").strip().lower().removesuffix(".")
    if not v or len(v) > 253 or any(c.isspace() for c in v) or "/" in v:
        raise Rejected("invalid_report", f"invalid {what}")
    return v


class _Reader:
    def __init__(self, limits: Limits) -> None:
        self.limits = limits
        self.stack: list[_Node] = []
        self.elements = 0
        self.root: _Node | None = None
        self.report: ParsedReport | None = None
        self.seen: set[str] = set()

    # expat handlers
    def start(self, name: str, _attrs: dict[str, str]) -> None:
        ns, _, tag = name.rpartition(_SEP)
        self.elements += 1
        if self.elements > self.limits.max_elements:
            raise Rejected("oversize_expansion", "too many XML elements")
        if len(self.stack) >= self.limits.max_depth:
            raise Rejected("invalid_report", "XML nested too deeply")
        node = _Node(ns, tag)
        if not self.stack:
            if tag != "feedback":
                raise Rejected("not_aggregate_report", f"root element <{tag}>")
            if ns not in ("", NS_9990):
                raise Rejected("invalid_report", "unknown XML namespace")
            self.root = node
            self.report = ParsedReport(format="rfc9990" if ns == NS_9990 else "rfc7489")
        else:
            parent = self.stack[-1]
            in_extension = len(self.stack) >= 2 and self.stack[1].tag == "extension"
            if not in_extension and ns != self.stack[0].ns:
                raise Rejected("invalid_report", "element outside the report namespace")
            parent.children.append(node)
        self.stack.append(node)

    def end(self, _name: str) -> None:
        node = self.stack.pop()
        if len(self.stack) == 1:  # a child of <feedback> is complete
            self.stack[0].children.remove(node)
            self.section(node)

    def chars(self, data: str) -> None:
        if self.stack:
            self.stack[-1].text.append(data)

    def reject_dtd(self, *_args: object) -> None:
        raise Rejected("unsafe_xml", "DTDs and entities are not accepted")

    def reject_entity(self, *_args: object) -> int:
        raise Rejected("unsafe_xml", "external entities are not accepted")

    # sections
    def section(self, node: _Node) -> None:
        report = self.report
        if report is None:  # pragma: no cover - start() sets it with the root
            raise Rejected("not_aggregate_report")
        if node.tag in ("report_metadata", "policy_published", "version"):
            if node.tag in self.seen:
                raise Rejected("invalid_report", f"more than one <{node.tag}>")
            self.seen.add(node.tag)
        if node.tag == "version":
            if report.format == "rfc9990" and node.value() != "1.0":
                raise Rejected("invalid_report", "unsupported version")
        elif node.tag == "report_metadata":
            self.metadata(node, report)
        elif node.tag == "policy_published":
            self.policy(node, report)
        elif node.tag == "record":
            if len(report.records) >= self.limits.max_records:
                raise Rejected("oversize_expansion", "too many records")
            report.records.append(self.record(node))
        # <extension> and unknown optional sections are not interpreted.

    def metadata(self, node: _Node, report: ParsedReport) -> None:
        report.org_name = node.text_of("org_name") or ""
        report.email = node.text_of("email", required=False) or ""
        report.report_id = node.text_of("report_id") or ""
        dates = node.req("date_range")
        report.begin = _int(dates.text_of("begin"), "date_range begin", hi=MAX_EPOCH)
        report.end = _int(dates.text_of("end"), "date_range end", hi=MAX_EPOCH)
        if report.end < report.begin:
            raise Rejected("invalid_report", "date_range ends before it begins")

    def policy(self, node: _Node, report: ParsedReport) -> None:
        policy = {
            "domain": _domain(node.text_of("domain"), "policy domain"),
            "p": _enum(node.text_of("p"), POLICIES, "p"),
        }
        for tag, allowed in (("sp", POLICIES), ("np", POLICIES)):
            v = node.text_of(tag, required=False)
            if v is not None:
                policy[tag] = _enum(v, allowed, tag)
        for tag in ("adkim", "aspf"):
            v = node.text_of(tag, required=False)
            if v is not None:
                policy[tag] = _enum(v, ALIGNMENT_MODES, tag)
        pct = node.text_of("pct", required=False)
        if pct is not None:
            policy["pct"] = str(_int(pct, "pct", hi=100))
        testing = node.text_of("testing", required=False)
        if testing is not None:
            policy["testing"] = _enum(testing, frozenset({"y", "n"}), "testing")
        method = node.text_of("discovery_method", required=False)
        if method is not None:
            policy["discovery_method"] = _enum(method, frozenset({"psl", "treewalk"}), "method")
        fo = node.text_of("fo", required=False)
        if fo is not None:
            policy["fo"] = fo[:32]
        report.policy = policy

    def record(self, node: _Node) -> Record:
        row = node.req("row")
        source = row.text_of("source_ip") or ""
        try:
            source_ip = str(ipaddress.ip_address(source))
        except ValueError:
            raise Rejected("invalid_report", "invalid source_ip") from None
        evaluated = row.req("policy_evaluated")
        reasons = tuple(
            _enum(r.text_of("type"), OVERRIDE_REASONS, "override reason")
            for r in evaluated.all("reason")
        )
        identifiers = node.req("identifiers")
        auth = node.opt("auth_results")
        dkim_nodes = auth.all("dkim") if auth else []
        spf_nodes = auth.all("spf") if auth else []
        if len(dkim_nodes) + len(spf_nodes) > self.limits.max_auth_results_per_record:
            raise Rejected("invalid_report", "too many authentication results in a record")
        return Record(
            source_ip=source_ip,
            count=_int(row.text_of("count"), "count"),
            disposition=_enum(evaluated.text_of("disposition"), DISPOSITIONS, "disposition"),
            dkim=_enum(evaluated.text_of("dkim"), ALIGNMENT_RESULTS, "dkim alignment"),
            spf=_enum(evaluated.text_of("spf"), ALIGNMENT_RESULTS, "spf alignment"),
            reasons=reasons,
            header_from=_domain(identifiers.text_of("header_from"), "header_from"),
            envelope_from=identifiers.text_of("envelope_from", required=False),
            envelope_to=identifiers.text_of("envelope_to", required=False),
            dkim_results=tuple(
                AuthResult(
                    domain=_domain(d.text_of("domain"), "dkim domain"),
                    result=_enum(d.text_of("result"), DKIM_RESULTS, "dkim result"),
                    selector=d.text_of("selector", required=False),
                )
                for d in dkim_nodes
            ),
            spf_results=tuple(
                AuthResult(
                    domain=_domain(s.text_of("domain"), "spf domain"),
                    result=_enum(s.text_of("result"), SPF_RESULTS, "spf result"),
                    scope=_enum(s.text_of("scope"), SPF_SCOPES, "spf scope")
                    if s.opt("scope") is not None
                    else None,
                )
                for s in spf_nodes
            ),
        )


def parse_document(doc: bytes, limits: Limits) -> ParsedReport:
    reader = _Reader(limits)
    parser = expat.ParserCreate(namespace_separator=_SEP)
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = reader.reject_dtd
    parser.EntityDeclHandler = reader.reject_dtd
    parser.UnparsedEntityDeclHandler = reader.reject_dtd
    parser.ExternalEntityRefHandler = reader.reject_entity
    parser.StartElementHandler = reader.start
    parser.EndElementHandler = reader.end
    parser.CharacterDataHandler = reader.chars
    parser.buffer_text = True
    try:
        parser.Parse(doc, True)
    except expat.ExpatError as exc:
        raise Rejected("malformed_xml", expat.errors.messages.get(exc.code, "")) from None
    report = reader.report
    if report is None:
        raise Rejected("not_aggregate_report", "no <feedback> element")
    if "report_metadata" not in reader.seen or "policy_published" not in reader.seen:
        raise Rejected("invalid_report", "report_metadata and policy_published are required")
    if not report.records:
        raise Rejected("invalid_report", "a report needs at least one <record>")
    if report.message_count > MAX_TOTAL:
        raise Rejected("invalid_report", "message total exceeds the supported range")
    return report


def parse(data: bytes, limits: Limits | None = None) -> ParsedReport:
    """Parse submitted bytes. Raises Rejected or FailureReport."""
    limits = limits or Limits()
    doc = unpack(data, limits)
    if _looks_like_failure_report(doc):
        raise FailureReport
    return parse_document(doc, limits)


__all__ = [
    "NS_9990",
    "AuthResult",
    "FailureReport",
    "Limits",
    "ParsedReport",
    "Record",
    "Rejected",
    "parse",
    "parse_document",
    "screen",
    "unpack",
]
