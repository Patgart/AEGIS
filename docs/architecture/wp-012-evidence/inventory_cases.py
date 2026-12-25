# SPDX-License-Identifier: AGPL-3.0-only
"""WP-012 hand-written synthetic cases (PO-006, DEV-080). Every value is synthetic.

Each case names the requirements it traces to, an action on the base world (base()) and the
expected outcome written by hand. check_cases.py compares them with the reference model.

Base world (built by the platform administrator through the WP-011 model):
  A1 a.example       managed  GA     tag mail
  A2 b.example       managed  GB     tag mail, criticality high
  A3 shared.example  managed  GA GB  tag mail
  A4 org.example     managed  (no group: organisation scope only)
  A5 old.example     archived GA
  A6 found.example   discovered (no group)
"""

from __future__ import annotations

import json

import inventory_model as im
from inventory_model import am

AST2, AST15, SEC6, AST14, SEC13 = "AST-002", "AST-015", "SEC-006", "AST-014", "SEC-013"


def _ok(result: object) -> None:
    if getattr(result, "result", None) != "ok":
        raise RuntimeError(f"base world: {result}")


def base(**weaken: bool) -> im.Inventory:
    inv = im.Inventory(**weaken)
    m = inv.m
    for name, group in (
        ("a.example", "GA"),
        ("b.example", "GB"),
        ("shared.example", "GA"),
        ("org.example", None),
        ("old.example", "GA"),
    ):
        _ok(m.op_register(name, "public", "admin", group))
    _ok(m.op_group_add("A3", "GB", "admin"))
    _ok(m.op_transition("A5", "archived", "admin"))
    _ok(m.op_discover("found.example", "public", "ct-log"))
    for ident in ("A1", "A2", "A3"):
        m.op_tag(ident, "mail", "admin")
    m.op_criticality("A2", "high", "admin")
    return inv


def csvb(*lines: str) -> bytes:
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def jsonb(domains: object, fmt: str = im.FORMAT) -> bytes:
    return json.dumps({"format": fmt, "domains": domains}).encode("utf-8")


MIXED = csvb(
    "name,group,tags,criticality",
    "new1.example,GA,web,low",  # 1 ok
    "bad..example,GA,,",  # 2 empty label
    "new2.example,GA,Bad Tag,",  # 3 invalid tag (upper case)
    "new3.example,GA,,urgent",  # 4 invalid criticality
    "new4.example,GZ,,",  # 5 absent group
    "new5.example,GB,,",  # 6 group invisible to mgr_a
    "new6.example,,,",  # 7 no group for a group manager
    "new7.example,GA,mail,medium",  # 8 ok
)
# DEC-064 I-3b/I-3c: a scoped importer is refused before parsing and lookup, in every mode
SCOPED_REFUSAL = dict(
    status="refused", error="permission-denied", rows=[], applied=0, changed=False, events=[]
)
MIXED_ORG_ROWS = [
    (1, "ok", None),
    (2, "empty-label", "name"),
    (3, "invalid-tag", "tags"),
    (4, "invalid-criticality", "criticality"),
    (5, "unknown-group", "group"),  # absent group
    (6, "ok", None),  # GB is visible and manageable at organisation scope
    (7, "ok", None),  # no group is allowed at organisation scope
    (8, "ok", None),
]
DEEP_600 = b'{"format": "aegis.domains.v1", "domains": ' + b"[" * 600 + b"]" * 600 + b"}"
DEEP_DECODER = (
    b'{"format": "aegis.domains.v1", "domains": ' + b"[" * 100_000 + b"]" * 100_000 + b"}"
)
TAGS16 = [f"t{i}" for i in range(16)]
TAG_MIX = jsonb(
    [
        {"name": "x1.example", "tags": "blue"},
        {"name": "v1.example", "tags": ["web"]},
        {"name": "x2.example", "tags": [""]},
        {"name": "v2.example", "tags": ["web", "mail"]},
        {"name": "x3.example", "tags": ["blue green"]},
    ]
)
TAG_MIX_ROWS = [
    (1, "invalid-type", "tags"),
    (2, "ok", None),
    (3, "invalid-tag", "tags"),
    (4, "ok", None),
    (5, "invalid-tag", "tags"),
]
# I-6: (raw value, expected cell after escaping); values a hostile or careless source could hold
HOSTILE_PAIRS = [
    ("=cmd", "'=cmd"),
    ("+1", "'+1"),
    ("-1", "'-1"),
    ("@sum", "'@sum"),
    ("\tx", "'\tx"),
    ("\rx", "'\rx"),
    ("\nline", "'\nline"),
    (" =1+1", "' =1+1"),
    ("\u3000=1", "'\u3000=1"),
    ("\uff1d1+1", "'\uff1d1+1"),
    ("\uff0b1", "'\uff0b1"),
    ("\uff0d1", "'\uff0d1"),
    ("\uff20sum", "'\uff20sum"),
    ("a,b;c", "a,b;c"),
    ('say "hi"', 'say "hi"'),
    ("plain", "plain"),
]
HOSTILE_VALUES = [raw for raw, _safe in HOSTILE_PAIRS]
HOSTILE_EXPECT = {raw: safe for raw, safe in HOSTILE_PAIRS}
BIG_ROWS = csvb("name", *(f"n{i}.example" for i in range(im.MAX_ROWS)))
TOO_MANY = csvb("name", *(f"n{i}.example" for i in range(im.MAX_ROWS + 1)))
TOO_LARGE = b"name\r\n" + b"x" * (im.MAX_BYTES - 5)  # MAX_BYTES + 1 bytes
AT_LIMIT = b"name\r\n" + b"x" * (im.MAX_BYTES - 6)  # exactly MAX_BYTES bytes
MIXED_SCRIPT = "p\u0430ypal.example"  # Latin p, Cyrillic a: look-alike, needs confirmation

# action forms:
#   ("import", fmt, data, actor, mode, confirm) -> expect {"status", "error"?, "rows"?, "applied"?,
#                                                         "changed"}
#   ("search", actor, filters) -> expect list of ids;  ("count", actor, filters) -> int
#   ("facets", actor, filters) -> dict;  ("detail", actor, ident) -> outcome
#   ("export", actor, filters) -> list of (id, groups) or a refusal string
#   ("export_csv", actor, filters) -> list of substrings that must occur
CASES: list[dict] = [
    # ---- F1 file level (AST-002) -------------------------------------------------------
    dict(
        id="IM-01",
        req=(AST2,),
        desc=(
            "CSV with BOM, CRLF and a quoted multi-tag cell is accepted (organisation-wide "
            "importer, DEC-063 I-3)"
        ),
        action=(
            "import",
            "csv",
            b"\xef\xbb\xbf" + csvb("name,group,tags", 'n1.example,GA,"web mail"'),
            "org_manager",
            "atomic",
            (),
        ),
        expect=dict(status="applied", applied=1, rows=[(1, "ok", None)], changed=True),
    ),
    dict(
        id="IM-02",
        req=(AST2,),
        desc="header of known columns without a name column: whole file refused",
        action=("import", "csv", csvb("group", "GA"), "admin", "atomic", ()),
        expect=dict(status="refused", error="missing-name-column", changed=False),
    ),
    dict(
        id="IM-03",
        req=(AST2,),
        desc="unknown column refuses the file (no silent drop of data)",
        action=("import", "csv", csvb("name,owner", "n1.example,alice"), "admin", "atomic", ()),
        expect=dict(status="refused", error="unknown-column", changed=False),
    ),
    dict(
        id="IM-04",
        req=(AST2,),
        desc="duplicate column refuses the file",
        action=("import", "csv", csvb("name,name", "n1.example,n2.example"), "admin", "atomic", ()),
        expect=dict(status="refused", error="duplicate-column", changed=False),
    ),
    dict(
        id="IM-05",
        req=(AST2,),
        desc="unterminated quote: malformed CSV",
        action=("import", "csv", b'name\r\n"n1.example\r\n', "admin", "atomic", ()),
        expect=dict(status="refused", error="malformed-csv", changed=False),
    ),
    dict(
        id="IM-06",
        req=(AST2,),
        desc="invalid UTF-8 refused",
        action=("import", "csv", b"name\r\nn\xff.example\r\n", "admin", "atomic", ()),
        expect=dict(status="refused", error="encoding", changed=False),
    ),
    dict(
        id="IM-07",
        req=(AST2,),
        desc="NUL character refused",
        action=("import", "csv", b"name\r\nn1.example\x00\r\n", "admin", "atomic", ()),
        expect=dict(status="refused", error="encoding", changed=False),
    ),
    dict(
        id="IM-08",
        req=(AST2,),
        desc="file one byte over the size limit refused before parsing",
        action=("import", "csv", TOO_LARGE, "admin", "atomic", ()),
        expect=dict(status="refused", error="file-too-large", changed=False),
    ),
    dict(
        id="IM-09",
        req=(AST2,),
        desc="exactly the size limit passes the file check; the cell limit then applies",
        action=("import", "csv", AT_LIMIT, "admin", "atomic", ()),
        expect=dict(status="not-applied", rows=[(1, "value-too-long", "name")], changed=False),
    ),
    dict(
        id="IM-10",
        req=(AST2,),
        desc="exactly the row limit is accepted (preview)",
        action=("import", "csv", BIG_ROWS, "admin", "preview", ()),
        expect=dict(status="preview", applied=0, nrows=im.MAX_ROWS, changed=False),
    ),
    dict(
        id="IM-11",
        req=(AST2,),
        desc="one row over the limit refuses the file",
        action=("import", "csv", TOO_MANY, "admin", "preview", ()),
        expect=dict(status="refused", error="too-many-rows", changed=False),
    ),
    dict(
        id="IM-12",
        req=(AST2,),
        desc="empty file: no header",
        action=("import", "csv", b"", "admin", "atomic", ()),
        expect=dict(status="refused", error="missing-header", changed=False),
    ),
    dict(
        id="IM-13",
        req=(AST2,),
        desc="header only: nothing to do, applied with 0 rows",
        action=("import", "csv", csvb("name"), "admin", "atomic", ()),
        expect=dict(status="applied", applied=0, rows=[], changed=False),
    ),
    dict(
        id="IM-14",
        req=(AST2,),
        desc="a row with a missing cell is a row error, not a file error",
        action=(
            "import",
            "csv",
            csvb("name,group", "n1.example,GA", "n2.example"),
            "admin",
            "valid-only",
            (),
        ),
        expect=dict(
            status="applied",
            applied=1,
            rows=[(1, "ok", None), (2, "column-count", None)],
            changed=True,
        ),
    ),
    dict(
        id="IJ-01",
        req=(AST2,),
        desc="JSON with a tags array is accepted",
        action=(
            "import",
            "json",
            jsonb([{"name": "n1.example", "group": "GA", "tags": ["web", "mail"]}]),
            "org_manager",
            "atomic",
            (),
        ),
        expect=dict(status="applied", applied=1, rows=[(1, "ok", None)], changed=True),
    ),
    dict(
        id="IJ-02",
        req=(AST2,),
        desc="duplicate key inside a row refuses the file",
        action=(
            "import",
            "json",
            b'{"format": "aegis.domains.v1", "domains": [{"name": "a.test", "name": "b.test"}]}',
            "admin",
            "atomic",
            (),
        ),
        expect=dict(status="refused", error="duplicate-key", changed=False),
    ),
    dict(
        id="IJ-03",
        req=(AST2,),
        desc="unknown format version refused",
        action=("import", "json", jsonb([], fmt="aegis.domains.v2"), "admin", "atomic", ()),
        expect=dict(status="refused", error="unsupported-format", changed=False),
    ),
    dict(
        id="IJ-04",
        req=(AST2,),
        desc="unknown field in a row is a row error",
        action=(
            "import",
            "json",
            jsonb([{"name": "n1.example", "owner": "x"}, {"name": "n2.example"}]),
            "admin",
            "valid-only",
            (),
        ),
        expect=dict(
            status="applied",
            applied=1,
            rows=[(1, "unknown-field", None), (2, "ok", None)],
            changed=True,
        ),
    ),
    dict(
        id="IJ-05",
        req=(AST2,),
        desc="non-string value is a row error",
        action=("import", "json", jsonb([{"name": 42}]), "admin", "atomic", ()),
        expect=dict(status="not-applied", rows=[(1, "invalid-type", "name")], changed=False),
    ),
    dict(
        id="IJ-06",
        req=(AST2,),
        desc="nesting deeper than a tags array refused",
        action=(
            "import",
            "json",
            jsonb([{"name": "n1.example", "tags": [["web"]]}]),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(status="refused", error="too-deep", changed=False),
    ),
    dict(
        id="IJ-07",
        req=(AST2,),
        desc="JSON with a byte order mark is malformed (RFC 8259)",
        action=("import", "json", b"\xef\xbb\xbf" + jsonb([]), "admin", "atomic", ()),
        expect=dict(status="refused", error="malformed-json", changed=False),
    ),
    dict(
        id="IJ-08",
        req=(AST2,),
        desc="top-level array instead of the format object",
        action=("import", "json", b'[{"name": "n1.example"}]', "admin", "atomic", ()),
        expect=dict(status="refused", error="malformed-json", changed=False),
    ),
    # ---- R1-R6 rows and batches (AST-002, SEC-006, AST-014, SEC-013) ---------------------
    dict(
        id="IR-01",
        req=(AST2, SEC6),
        desc=(
            "mixed batch by a group manager, atomic: refused as a whole before parsing or "
            "lookup (DEC-064 I-3b)"
        ),
        action=("import", "csv", MIXED, "mgr_a", "atomic", ()),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-02",
        req=(AST2, SEC6),
        desc="same batch, valid-only: same refusal, nothing held or written",
        action=("import", "csv", MIXED, "mgr_a", "valid-only", ()),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-03",
        req=(AST2, SEC6),
        desc="same batch, preview: same refusal (preview is a lookup too, DEC-064 I-3c)",
        action=("import", "csv", MIXED, "mgr_a", "preview", ()),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-04",
        req=(AST2, SEC6),
        desc="views GA and GB, manages GA only: refused as a whole (no organisation scope)",
        action=("import", "csv", csvb("name,group", "n1.example,GB"), "mgr_a_view_b", "atomic", ()),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-05",
        req=(AST2, SEC6),
        desc="view-only actor: refused as a whole, no per-row answer",
        action=(
            "import",
            "csv",
            csvb("name,group", "n1.example,GA", "n2.example,GA"),
            "view_a",
            "valid-only",
            (),
        ),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-06",
        req=(AST2,),
        desc=(
            "a group manager's own visible name beside a new one: refused as a whole, so even "
            "the visible duplicate gets no answer (scoped management stays in WP-011)"
        ),
        action=(
            "import",
            "csv",
            csvb("name,group,criticality", "a.example,GA,critical", "n1.example,GA,"),
            "mgr_a",
            "atomic",
            (),
        ),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-07",
        req=(AST2, SEC6),
        desc=(
            "name of an asset the importer cannot see: refused exactly as an absent name (IR-20)"
        ),
        action=("import", "csv", csvb("name,group", "b.example,GA"), "mgr_a", "atomic", ()),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-08",
        req=(AST2, AST14),
        desc="existing discovered name needs explicit adoption, import does not adopt",
        action=("import", "csv", csvb("name", "found.example"), "admin", "atomic", ()),
        expect=dict(status="not-applied", rows=[(1, "asset-discovered", "name")], changed=False),
    ),
    dict(
        id="IR-09",
        req=(AST2,),
        desc="same identity twice: identical attributes informational, different ones an error",
        action=(
            "import",
            "csv",
            csvb(
                "name,group,tags", "n1.example,GA,web", "N1.EXAMPLE.,GA,web", "n1.example,GA,mail"
            ),
            "org_manager",
            "valid-only",
            (),
        ),
        expect=dict(
            status="applied",
            applied=1,
            rows=[
                (1, "ok", None),
                (2, "duplicate-in-file", None),
                (3, "conflicting-duplicate", "name"),
            ],
            changed=True,
        ),
    ),
    dict(
        id="IR-10",
        req=(AST2,),
        desc="U-label and A-label of one name are one identity in the file",
        action=(
            "import",
            "csv",
            csvb("name", "b\u00fccher.example", "xn--bcher-kva.example"),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(
            status="applied",
            applied=1,
            rows=[(1, "ok", None), (2, "duplicate-in-file", None)],
            changed=True,
        ),
    ),
    dict(
        id="IR-11",
        req=(AST2, AST14),
        desc="mixed-script row needs confirmation (DEC-061 W-3)",
        action=("import", "csv", csvb("name", MIXED_SCRIPT), "admin", "atomic", ()),
        expect=dict(
            status="not-applied", rows=[(1, "confirmation-required", "name")], changed=False
        ),
    ),
    dict(
        id="IR-12",
        req=(AST2, AST14),
        desc="the same row with its A-label confirmed is registered",
        action=(
            "import",
            "csv",
            csvb("name", MIXED_SCRIPT),
            "admin",
            "atomic",
            ("xn--pypal-4ve.example",),
        ),
        expect=dict(status="applied", applied=1, rows=[(1, "ok", None)], changed=True),
    ),
    dict(
        id="IR-13",
        req=(AST2,),
        desc="internal namespace not supported in v0.2, unknown namespace refused",
        action=(
            "import",
            "csv",
            csvb("name,namespace", "n1.example,internal:corp", "n2.example,foo"),
            "admin",
            "valid-only",
            (),
        ),
        expect=dict(
            status="applied",
            applied=0,
            rows=[(1, "namespace-unsupported", "namespace"), (2, "unknown-namespace", "namespace")],
            changed=False,
        ),
    ),
    dict(
        id="IR-14",
        req=(AST2,),
        desc="cell longer than the limit, too many tags",
        action=(
            "import",
            "csv",
            csvb(
                "name,tags",
                "n1.example," + "t" * (im.MAX_CELL + 1),
                "n2.example," + " ".join(f"t{i}" for i in range(im.MAX_TAGS + 1)),
            ),
            "admin",
            "valid-only",
            (),
        ),
        expect=dict(
            status="applied",
            applied=0,
            rows=[(1, "value-too-long", "tags"), (2, "too-many-tags", "tags")],
            changed=False,
        ),
    ),
    dict(
        id="IR-15",
        req=(AST2, SEC13),
        desc="imported assets are managed and never authorised",
        action=(
            "import",
            "csv",
            csvb("name,group", "n1.example,GA", "n2.example,GA"),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(
            status="applied",
            applied=2,
            rows=[(1, "ok", None), (2, "ok", None)],
            changed=True,
            authorised=0,
            states={"managed"},
        ),
    ),
    dict(
        id="IR-16",
        req=(AST2,),
        desc="the report never echoes submitted values (formula text in a name)",
        action=(
            "import",
            "csv",
            csvb("name", '=HYPERLINK("http://x.test")'),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(
            status="not-applied",
            rows=[(1, "invalid-label", "name")],
            changed=False,
            report_excludes=("HYPERLINK", "x.test"),
        ),
    ),
    # ---- V1 search, filter, count, facets (AST-015, SEC-006) -----------------------------
    dict(
        id="VS-01",
        req=(AST15, SEC6),
        desc="group manager sees own group only; archived hidden by default (W-9)",
        action=("search", "mgr_a", {}),
        expect=["A1", "A3"],
    ),
    dict(
        id="VS-02",
        req=(AST15,),
        desc="explicit archived filter shows the archived asset, visibility unchanged",
        action=("search", "mgr_a", {"state": "archived"}),
        expect=["A5"],
    ),
    dict(
        id="VS-03",
        req=(AST15, SEC6),
        desc="other group manager",
        action=("search", "mgr_b", {}),
        expect=["A2", "A3"],
    ),
    dict(
        id="VS-04",
        req=(AST15,),
        desc="organisation scope sees managed and discovered",
        action=("search", "admin", {}),
        expect=["A1", "A2", "A6", "A4", "A3"],
    ),
    dict(
        id="VS-05",
        req=(AST15, SEC6),
        desc="exact name of a hidden asset: empty, like an absent name",
        action=("search", "mgr_a", {"q": "b.example"}),
        expect=[],
    ),
    dict(
        id="VS-06",
        req=(AST15, SEC6),
        desc="filter by an invisible group: empty, does not reveal membership",
        action=("search", "mgr_a", {"group": "GB"}),
        expect=[],
    ),
    dict(
        id="VS-07",
        req=(AST15, SEC6),
        desc="filter by an absent group: same empty result",
        action=("search", "mgr_a", {"group": "GZ"}),
        expect=[],
    ),
    dict(
        id="VS-08",
        req=(AST15, SEC6),
        desc="tag filter within visible assets only",
        action=("search", "mgr_a", {"tag": "mail"}),
        expect=["A1", "A3"],
    ),
    dict(
        id="VS-09",
        req=(AST15, SEC6),
        desc="count equals the visible result",
        action=("count", "mgr_a", {}),
        expect=2,
    ),
    dict(
        id="VS-10",
        req=(AST15, SEC6),
        desc="count for a criticality held only by a hidden asset is 0",
        action=("count", "mgr_a", {"criticality": "high"}),
        expect=0,
    ),
    dict(
        id="VS-11",
        req=(AST15, SEC6),
        desc="facets list only visible groups",
        action=("facets", "mgr_a", {}),
        expect={"GA": 2},
    ),
    dict(
        id="VS-12",
        req=(AST15, SEC6),
        desc="facets of an actor seeing two groups",
        action=("facets", "mgr_a_view_b", {}),
        expect={"GA": 2, "GB": 2},
    ),
    dict(
        id="VS-13",
        req=(SEC6,),
        desc="detail of a hidden asset: not-found",
        action=("detail", "mgr_a", "A2"),
        expect="not-found",
    ),
    dict(
        id="VS-14",
        req=(SEC6,),
        desc="detail of a missing id: the same not-found",
        action=("detail", "mgr_a", "A99"),
        expect="not-found",
    ),
    dict(
        id="VS-15",
        req=(AST15,),
        desc="view-only actor can search",
        action=("search", "view_a", {}),
        expect=["A1", "A3"],
    ),
    # ---- V2/V3 export (AST-015, SEC-006) --------------------------------------------------
    dict(
        id="EX-01",
        req=(AST15, SEC6),
        desc="export of the visible result; shared asset lists visible groups only",
        action=("export", "mgr_a", {}),
        expect=[("A1", "GA"), ("A3", "GA")],
    ),
    dict(
        id="EX-02",
        req=(AST15, SEC6),
        desc="view without export permission: refused",
        action=("export", "view_a", {}),
        expect="permission-denied",
    ),
    dict(
        id="EX-03",
        req=(AST15, SEC6),
        desc="export permission narrower than view: all-of, GB-only asset excluded",
        action=("export", "mgr_ab", {}),
        expect=[("A1", "GA"), ("A3", "GA GB")],
    ),
    dict(
        id="EX-04",
        req=(AST15,),
        desc="archived export with the explicit filter",
        action=("export", "admin", {"state": "archived"}),
        expect=[("A5", "GA")],
    ),
    dict(
        id="EX-05",
        req=(AST15,),
        desc="export over the row limit refused as a whole (limit set to 1)",
        action=("export", "admin", {}),
        setup="limit1",
        expect="export-too-large",
    ),
    dict(
        id="EX-06",
        req=(AST15, SEC6),
        desc="cells starting with = + - @ TAB are neutralised (defence in depth)",
        action=("export_csv", "admin", {}),
        setup="formula_tags",
        expect=['"\'=cmd"', '"\'+1"', '"\'-1"', '"\'@sum"', '"\'\tx"'],
    ),
    dict(
        id="EX-07",
        req=(AST15, SEC6),
        desc="export of a filter on an invisible group: header only",
        action=("export_csv", "mgr_a", {"group": "GB"}),
        expect=['"id","name","display","state","groups","tags","criticality"\r\n'],
    ),
    # ---- F-079 (PO-008): depth enforced before decoding -------------------------------------
    dict(
        id="IJ-09",
        req=(AST2,),
        desc="nesting depth exactly 4 (row inside an array) is parsed; the row is not an object",
        action=("import", "json", jsonb([[[]]]), "org_manager", "atomic", ()),
        expect=dict(
            status="not-applied", rows=[(1, "row-not-object", None)], changed=False, events=[]
        ),
    ),
    dict(
        id="IJ-10",
        req=(AST2,),
        desc="depth 5 refused as too-deep",
        action=("import", "json", jsonb([[[[]]]]), "org_manager", "atomic", ()),
        expect=dict(status="refused", error="too-deep", changed=False, events=[]),
    ),
    dict(
        id="IJ-11",
        req=(AST2,),
        desc="F-079: domains as 600 nested empty arrays: controlled refusal, no RecursionError",
        action=("import", "json", DEEP_600, "org_manager", "valid-only", ()),
        expect=dict(status="refused", error="too-deep", changed=False, events=[]),
    ),
    dict(
        id="IJ-12",
        req=(AST2,),
        desc="nesting far beyond the decoder's recursion limit (100,000): too-deep",
        action=("import", "json", DEEP_DECODER, "org_manager", "valid-only", ()),
        expect=dict(status="refused", error="too-deep", changed=False, events=[]),
    ),
    dict(
        id="IJ-13",
        req=(AST2,),
        desc="malformed and deep (unterminated): too-deep before any decoding",
        action=(
            "import",
            "json",
            b'{"format": "aegis.domains.v1", "domains": ' + b"[" * 600,
            "org_manager",
            "atomic",
            (),
        ),
        expect=dict(status="refused", error="too-deep", changed=False, events=[]),
    ),
    dict(
        id="IJ-14",
        req=(AST2,),
        desc="brackets inside a string do not count as nesting",
        action=(
            "import",
            "json",
            jsonb([{"name": "[[[[[[x.example"}]),
            "org_manager",
            "atomic",
            (),
        ),
        expect=dict(
            status="not-applied", rows=[(1, "invalid-label", "name")], changed=False, events=[]
        ),
    ),
    # ---- F-080 (PO-008): tags are a JSON array of independently valid strings ---------------
    dict(
        id="IJ-15",
        req=(AST2,),
        desc="F-080: scalar string tags refused (not split into a set)",
        action=(
            "import",
            "json",
            jsonb([{"name": "a.example", "tags": "blue"}]),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(
            status="not-applied", rows=[(1, "invalid-type", "tags")], changed=False, events=[]
        ),
    ),
    dict(
        id="IJ-16",
        req=(AST2,),
        desc="F-080: an empty member is refused, not dropped",
        action=(
            "import",
            "json",
            jsonb([{"name": "n1.example", "tags": [""]}]),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(
            status="not-applied", rows=[(1, "invalid-tag", "tags")], changed=False, events=[]
        ),
    ),
    dict(
        id="IJ-17",
        req=(AST2,),
        desc="F-080: a member with a space is refused, not split into two tags",
        action=(
            "import",
            "json",
            jsonb([{"name": "n1.example", "tags": ["blue green"]}]),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(
            status="not-applied", rows=[(1, "invalid-tag", "tags")], changed=False, events=[]
        ),
    ),
    dict(
        id="IJ-18",
        req=(AST2,),
        desc="mixed member types refused",
        action=(
            "import",
            "json",
            jsonb([{"name": "n1.example", "tags": ["web", 1]}]),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(status="not-applied", rows=[(1, "invalid-type", "tags")], changed=False),
    ),
    dict(
        id="IJ-19",
        req=(AST2,),
        desc="a repeated member is refused (lossless), not merged",
        action=(
            "import",
            "json",
            jsonb([{"name": "n1.example", "tags": ["web", "web"]}]),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(status="not-applied", rows=[(1, "duplicate-tag", "tags")], changed=False),
    ),
    dict(
        id="IJ-20",
        req=(AST2,),
        desc="16 tags stored exactly, 17 refused",
        action=(
            "import",
            "json",
            jsonb(
                [
                    {"name": "n1.example", "tags": TAGS16},
                    {"name": "n2.example", "tags": [*TAGS16, "t16"]},
                ]
            ),
            "admin",
            "valid-only",
            (),
        ),
        expect=dict(
            status="applied",
            applied=1,
            rows=[(1, "ok", None), (2, "too-many-tags", "tags")],
            changed=True,
            stored={"n1.example": sorted(TAGS16)},
            absent=["n2.example"],
        ),
    ),
    dict(
        id="IJ-21",
        req=(AST2,),
        desc="valid array stored exactly; an empty array means no tags",
        action=(
            "import",
            "json",
            jsonb(
                [
                    {"name": "n1.example", "tags": ["web", "mail"]},
                    {"name": "n2.example", "tags": []},
                ]
            ),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(
            status="applied",
            applied=2,
            rows=[(1, "ok", None), (2, "ok", None)],
            changed=True,
            stored={"n1.example": ["mail", "web"], "n2.example": []},
            events=["asset.registered", "asset.registered", "import.completed:2"],
        ),
    ),
    dict(
        id="IJ-22",
        req=(AST2,),
        desc=(
            "invalid tags beside valid neighbours, valid-only: neighbours stored, rejected "
            "rows leave nothing"
        ),
        action=("import", "json", TAG_MIX, "admin", "valid-only", ()),
        expect=dict(
            status="applied",
            applied=2,
            rows=TAG_MIX_ROWS,
            changed=True,
            stored={"v1.example": ["web"], "v2.example": ["mail", "web"]},
            absent=["x1.example", "x2.example", "x3.example"],
        ),
    ),
    dict(
        id="IJ-23",
        req=(AST2,),
        desc="same batch, atomic: nothing stored",
        action=("import", "json", TAG_MIX, "admin", "atomic", ()),
        expect=dict(status="not-applied", applied=0, rows=TAG_MIX_ROWS, changed=False, events=[]),
    ),
    dict(
        id="IJ-24",
        req=(AST2,),
        desc="same batch, preview: nothing stored",
        action=("import", "json", TAG_MIX, "admin", "preview", ()),
        expect=dict(status="preview", applied=0, rows=TAG_MIX_ROWS, changed=False, events=[]),
    ),
    dict(
        id="IM-15",
        req=(AST2,),
        desc="CSV semantics kept: a cell is a space-separated set",
        action=(
            "import",
            "csv",
            csvb("name,tags", 'n1.example,"blue green"', "n2.example,web web"),
            "admin",
            "atomic",
            (),
        ),
        expect=dict(
            status="applied",
            applied=2,
            rows=[(1, "ok", None), (2, "ok", None)],
            changed=True,
            stored={"n1.example": ["blue", "green"], "n2.example": ["web"]},
        ),
    ),
    # ---- DEC-063 I-1, DEC-064 I-3b/I-3c: organisation-wide creation, scoped refusal -------
    dict(
        id="IR-17",
        req=(AST2,),
        desc="organisation-wide importer, mixed batch, atomic: nothing applied",
        action=("import", "csv", MIXED, "org_manager", "atomic", ()),
        expect=dict(status="not-applied", applied=0, rows=MIXED_ORG_ROWS, changed=False, events=[]),
    ),
    dict(
        id="IR-18",
        req=(AST2,),
        desc="same batch, valid-only: exactly the four valid rows applied",
        action=("import", "csv", MIXED, "org_manager", "valid-only", ()),
        expect=dict(
            status="applied",
            applied=4,
            rows=MIXED_ORG_ROWS,
            changed=True,
            stored={
                "new1.example": ["web"],
                "new5.example": [],
                "new6.example": [],
                "new7.example": ["mail"],
            },
            absent=["new2.example", "new3.example", "new4.example"],
        ),
    ),
    dict(
        id="IR-19",
        req=(AST2,),
        desc="same batch, preview: report only",
        action=("import", "csv", MIXED, "org_manager", "preview", ()),
        expect=dict(status="preview", applied=0, rows=MIXED_ORG_ROWS, changed=False, events=[]),
    ),
    dict(
        id="IR-20",
        req=(AST2, SEC6),
        desc="I-3b: an absent name answers exactly like the hidden one of IR-07",
        action=("import", "csv", csvb("name,group", "zz9.example,GA"), "mgr_a", "atomic", ()),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-21",
        req=(AST2, SEC6),
        desc="I-3c preview: hidden and absent alike, refused",
        action=(
            "import",
            "csv",
            csvb("name,group", "b.example,GA", "zz9.example,GA"),
            "mgr_a",
            "preview",
            (),
        ),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-22",
        req=(AST2, SEC6),
        desc=(
            "I-3b: a malformed file from a scoped importer gets the same refusal (permission "
            "is checked before the file is parsed)"
        ),
        action=("import", "json", b"{not json", "mgr_a", "atomic", ()),
        expect=SCOPED_REFUSAL,
    ),
    dict(
        id="IR-23",
        req=(AST2, SEC6),
        desc="I-3b: the same malformed file from an organisation-wide importer: file refused",
        action=("import", "json", b"{not json", "org_manager", "atomic", ()),
        expect=dict(status="refused", error="malformed-json", changed=False, events=[]),
    ),
    dict(
        id="IR-24",
        req=(AST2, SEC6),
        desc=(
            "DEC-064 I-8: WP-011 single registration of a hidden name by a group manager is "
            "refused before lookup"
        ),
        action=("register", "mgr_a", "b.example", "GA"),
        expect="permission-denied",
    ),
    dict(
        id="IR-25",
        req=(AST2,),
        desc="the same registration of an absent name answers identically (IR-24)",
        action=("register", "mgr_a", "zz9.example", "GA"),
        expect="permission-denied",
    ),
    # ---- DEC-063 I-5 (PO-008): stored exports, all-of re-check, audit without content -------
    dict(
        id="EX-08",
        req=(AST15, SEC6),
        desc="stored export retrieved by its owner; audit holds counts and filter keys only",
        action=("export_store", "mgr_a", {"tag": "mail"}, None, "mgr_a"),
        expect=dict(
            result="ok", rows=["A1", "A3"], events=["export.created:2:tag", "export.retrieved:2"]
        ),
    ),
    dict(
        id="EX-09",
        req=(AST15, SEC6),
        desc="an anchor leaves the owner's groups after creation: retrieval refused as a whole",
        action=("export_store", "mgr_a", {}, "remove_A1_GA", "mgr_a"),
        expect=dict(result="not-found", rows=["A1", "A3"], events=["export.created:2:"]),
    ),
    dict(
        id="EX-10",
        req=(AST15, SEC6),
        desc="export permission withdrawn after creation (owner now view-only): refused",
        action=("export_store", "mgr_a", {}, "revoke_export_mgr_a", "mgr_a"),
        expect=dict(result="not-found", rows=["A1", "A3"], events=["export.created:2:"]),
    ),
    dict(
        id="EX-11",
        req=(AST15, SEC6),
        desc="another actor cannot retrieve the stored export",
        action=("export_store", "mgr_a", {}, None, "mgr_ab"),
        expect=dict(result="not-found", rows=["A1", "A3"], events=["export.created:2:"]),
    ),
    dict(
        id="EX-12",
        req=(AST15, SEC6),
        desc="a shared asset leaves its other group: still viewable and exportable, retrieved",
        action=("export_store", "mgr_ab", {}, "remove_A3_GB", "mgr_ab"),
        expect=dict(
            result="ok", rows=["A1", "A3"], events=["export.created:2:", "export.retrieved:2"]
        ),
    ),
    dict(
        id="EX-15",
        req=(AST15, SEC6),
        desc=(
            "all-of over both permissions: the asset stays viewable (GB) but export covers "
            "only GA: refused"
        ),
        action=("export_store", "mgr_ab", {}, "remove_A3_GA", "mgr_ab"),
        expect=dict(result="not-found", rows=["A1", "A3"], events=["export.created:2:"]),
    ),
    # ---- F-082 / DEC-064 (PO-013): one authorised snapshot, re-checked field by field -------
    dict(
        id="EX-16",
        req=(AST15, SEC6),
        desc=(
            "PO-013 case: A1 in GA and GB exported by mgr_ab (GB released in its row), then "
            "mgr_ab's view limited to GA: the stored GB value is refused with the whole export"
        ),
        action=("export_store", "mgr_ab", {}, "view_mgr_ab_GA", "mgr_ab"),
        setup="add_A1_GB",
        expect=dict(result="not-found", rows=["A1", "A3"], events=["export.created:2:"]),
    ),
    dict(
        id="EX-17",
        req=(AST15, SEC6),
        desc="complete loss: the owner's view permission is withdrawn: refused",
        action=("export_store", "mgr_ab", {}, "view_mgr_ab_none", "mgr_ab"),
        setup="add_A1_GB",
        expect=dict(result="not-found", rows=["A1", "A3"], events=["export.created:2:"]),
    ),
    dict(
        id="EX-18",
        req=(AST15, SEC6),
        desc="unchanged access (same setup, nothing withdrawn): retrieved with the same text",
        action=("export_store", "mgr_ab", {}, None, "mgr_ab"),
        setup="add_A1_GB",
        expect=dict(
            result="ok", rows=["A1", "A3"], events=["export.created:2:", "export.retrieved:2"]
        ),
    ),
    dict(
        id="EX-19",
        req=(AST15, SEC6),
        desc="empty export with access unchanged: retrieved",
        action=("export_store", "mgr_a", {"tag": "zz"}, None, "mgr_a"),
        expect=dict(result="ok", rows=[], events=["export.created:0:tag", "export.retrieved:0"]),
    ),
    dict(
        id="EX-20",
        req=(AST15, SEC6),
        desc="empty export after the export permission is withdrawn: refused (no anchor needed)",
        action=("export_store", "mgr_a", {"tag": "zz"}, "revoke_export_mgr_a", "mgr_a"),
        expect=dict(result="not-found", rows=[], events=["export.created:0:tag"]),
    ),
    dict(
        id="EX-21",
        req=(AST15, SEC6),
        desc="empty export after the view permission is withdrawn: refused",
        action=("export_store", "mgr_a", {"tag": "zz"}, "view_mgr_a_none", "mgr_a"),
        expect=dict(result="not-found", rows=[], events=["export.created:0:tag"]),
    ),
    dict(
        id="EX-22",
        req=(AST15, SEC6),
        desc=(
            "hidden versus missing: an identifier that was never issued answers exactly like "
            "the stale export of EX-16"
        ),
        action=("export_store", "mgr_ab", {}, None, "mgr_ab", "X99"),
        setup="add_A1_GB",
        expect=dict(result="not-found", rows=["A1", "A3"], events=["export.created:2:"]),
    ),
    # ---- DEC-063 I-6 (PO-008): both CSV writers, OWASP prefixes --------------------------
    dict(
        id="EX-13",
        req=(AST15, SEC6),
        desc=(
            "export writer: LF, leading space, full-width, separators and quotes round-trip safely"
        ),
        action=("export_parsed", "admin", {}),
        setup="hostile_cells",
        expect=HOSTILE_EXPECT,
    ),
    dict(
        id="EX-14",
        req=(AST2, SEC6),
        desc="report writer applies the same escaping to every cell",
        action=("report_writer", "admin", HOSTILE_VALUES),
        expect=[safe for _raw, safe in HOSTILE_PAIRS],
    ),
]


def _hostile(inv: im.Inventory) -> None:
    """Writes each hostile value as the display of a new synthetic asset (organisation scope);
    import cannot produce these values, so the state is written directly (defence in depth)."""
    m = inv.m
    for k, raw in enumerate(HOSTILE_VALUES):
        res = m.op_register(f"h{k}.example", "public", "admin", None)
        m.assets[res.asset].display = raw


SETUPS = {
    "hostile_cells": _hostile,
    "remove_A1_GA": lambda inv: inv.m.op_group_remove("A1", "GA", "admin"),
    "remove_A3_GA": lambda inv: inv.m.op_group_remove("A3", "GA", "admin"),
    "remove_A3_GB": lambda inv: inv.m.op_group_remove("A3", "GB", "admin"),
    "revoke_export_mgr_a": lambda inv: inv.export.__setitem__("mgr_a", None),
    "add_A1_GB": lambda inv: inv.m.op_group_add("A1", "GB", "admin"),
    # permission changes: the harness restores am.ACTORS after every case
    "view_mgr_ab_GA": lambda inv: am.ACTORS["mgr_ab"].__setitem__("domains.view", {"GA"}),
    "view_mgr_ab_none": lambda inv: am.ACTORS["mgr_ab"].__setitem__("domains.view", None),
    "view_mgr_a_none": lambda inv: am.ACTORS["mgr_a"].__setitem__("domains.view", None),
    "limit1": lambda inv: setattr(inv, "max_export", 1),
    # tags that the import cannot produce (tag syntax forbids them), written directly into the
    # state to stand for data from another path: the export must still neutralise them
    "formula_tags": lambda inv: [
        setattr(inv.m.assets[i], "tags", {t})
        for i, t in (("A1", "=cmd"), ("A2", "+1"), ("A3", "-1"), ("A4", "@sum"), ("A6", "\tx"))
    ],
}
