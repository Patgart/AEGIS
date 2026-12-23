# SPDX-License-Identifier: AGPL-3.0-only
"""WP-012 reference model: domain import (AST-002) and scoped inventory views (AST-015).

Offline design aid for COORD-20261223-PO-006 (DEV-080), standard library only. It is not product
code: no schema, API, dependency, network or real data. It builds on the WP-011 reference model
(../wp-011-evidence/asset_model.py): identity, normalisation, registration, visibility and the
single lookup are reused unchanged, so every rule of WP-011 and DEC-061 also holds here.

Rules (numbered as in WP-012-import-and-inventory-design.md section 4; revision 2 for
COORD-20261223-PO-008 applies F-079, F-080 and DEC-063; revision 3 for COORD-20261223-PO-013
applies F-082 and DEC-064):
- F1 file limits, checked before any row: at most MAX_BYTES bytes, strict UTF-8 without NUL,
  at most MAX_ROWS data rows; CSV: RFC 4180, optional BOM, a header with known, unique,
  lower-case columns including "name"; JSON: one object {"format": FORMAT, "domains": [...]},
  no duplicate keys at any level, nesting depth at most 4, checked by one iterative scan of the
  raw text before decoding (F-079). A file-level violation refuses the whole import with one
  error, no row result, no write and no event.
- R1 per-row validation: every row gets exactly one outcome with its row number, field and code;
  the report never echoes the submitted value (no reflected content in the report or its export).
- R2 a row's name goes through the WP-011 rules (normalisation, namespace v0.2 = public,
  mixed-script confirmation); group, tags and criticality are validated before anything is
  written. JSON tags are an array whose members are validated one by one: no splitting,
  joining, dropping or merging (F-080); a CSV tags cell stays a space-separated set.
- R3 groups: a group that does not exist and a group the importer cannot see are the same
  "unknown-group"; a visible group the importer cannot manage is "permission-denied".
- R4 duplicates: an existing asset the importer can see is "duplicate" or "asset-<state>" (no
  change); a later row with the same identity as an earlier row is "duplicate-in-file" when its
  attributes are identical and "conflicting-duplicate" (an error) otherwise.
- R5 batch semantics (DEC-063 I-1): "preview" validates and changes nothing; "atomic" (default)
  applies all rows or, if any row is an error, none; "valid-only" applies the rows without error
  and reports the others. Informational outcomes are not errors.
- R6 (DEC-064 I-3b/I-3c, replacing the DEC-063 review option) import, in every mode including
  preview, needs organisation-wide view and manage. Any other actor is refused as a whole
  ("permission-denied") before the file is parsed and before any lookup: the answer is the same
  for every file, nothing is held or written and no event is recorded. Scoped management of
  visible existing assets (WP-011 operations) is unchanged.
- R7 import registers managed assets only and never sets assessment authorisation (AST-014,
  SEC-013): no active scope is ever expanded by import, search or export. Audit events carry
  the action and counts only, never a name or value.
- V1 search, filter, count and facets are computed over the actor's visible assets only (WP-005
  R8); archived and excluded only with the explicit state filter (DEC-061 W-9). A filter value
  naming an absent or an invisible group, tag or name gives the same empty result as one that
  matches nothing.
- V2 (DEC-063 I-5) export needs "reports.export" and "domains.view", both covering every domain
  in it (all-of); the group column lists only groups visible to the actor; at most MAX_EXPORT
  rows, otherwise refused as a whole. A stored export is bound to one authorised snapshot: its
  anchors and every released field value (the group column). Retrieval re-checks the export
  permission, view and export over every anchor, and visibility of every released group; any
  difference refuses the whole export with the same "not-found" as a missing or foreign id
  (DEC-064, F-082).
- V3 (DEC-063 I-6) both CSV writers quote every cell and prefix an apostrophe to a cell whose
  first character, after leading spaces, is = + - @ (ASCII or full-width), TAB, CR or LF.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "wp-011-evidence"))

import asset_model as am

MAX_BYTES = 1024 * 1024
MAX_ROWS = 5000
MAX_CELL = 1024
MAX_TAGS = 16
MAX_EXPORT = 10000
MAX_DEPTH = 4  # document object, "domains" array, row object, "tags" array
FORMAT = "aegis.domains.v1"
COLUMNS = ("name", "namespace", "group", "tags", "criticality")
# V3 (DEC-063 I-6): formula-introducing first characters, ASCII and full-width forms, plus the
# control characters TAB, CR and LF; leading spaces are skipped before the test.
FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")
LEGACY_PREFIX = ("=", "+", "-", "@", "\t", "\r")  # DEV-080 set (mutation no_lf_escape)
LEADING_SPACE = " \u00a0\u3000"
MODES = ("preview", "atomic", "valid-only")
# outcomes that are not errors
ERRORS_INFO = ("ok", "duplicate", "duplicate-in-file")
TAG_RE = re.compile(r"[a-z0-9][a-z0-9:_-]{0,62}")
# V2: export permission per actor (WP-005 "reports.export", simplified like asset_model.ACTORS)
EXPORT: dict[str, object] = {
    "admin": am.ORG,
    "org_manager": am.ORG,
    "mgr_a": {"GA"},
    "mgr_b": {"GB"},
    "mgr_ab": {"GA"},  # may view and manage GA and GB but export GA only
    "view_a": None,  # view only, no export
    "mgr_a_view_b": {"GA", "GB"},
}
# One actor the WP-011 model does not have: sees GA and GB, manages GA only (R3, V1).
EXTRA_ACTORS = {"mgr_a_view_b": {"domains.view": {"GA", "GB"}, "domains.manage": {"GA"}}}
am.ACTORS.update(EXTRA_ACTORS)


JSON_ERRORS = (ValueError, RecursionError)  # a tuple constant: stays valid on Python < 3.14


class FileRefusedError(Exception):
    pass


@dataclass
class Export:
    """I-5/F-082: a stored export bound to one authorised snapshot: its anchors (every domain it
    contains, WP-005 all-of) and the released value of every access-filtered field (the group
    column) per anchor."""

    ident: str
    owner: str
    anchors: tuple[str, ...]
    released: tuple[tuple[str, tuple[str, ...]], ...]  # (anchor, groups released in its row)
    text: str


@dataclass(frozen=True)
class Row:
    number: int
    fields: dict[str, str]


@dataclass
class RowResult:
    number: int
    outcome: str
    field: str | None = None
    asset: str | None = None


@dataclass
class ImportReport:
    mode: str
    status: str  # "refused" (permission or file), "applied", "not-applied", "preview"
    error: str | None = None
    rows: list[RowResult] = field(default_factory=list)
    applied: int = 0


# ---- F1 parsing ---------------------------------------------------------------------------
def _decode(data: bytes, w: dict, allow_bom: bool) -> str:
    if len(data) > MAX_BYTES and not w.get("no_size_limit"):
        raise FileRefusedError("file-too-large")
    if allow_bom and data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise FileRefusedError("encoding") from None
    if "\x00" in text:
        raise FileRefusedError("encoding")
    return text


def parse_csv(data: bytes, w: dict | None = None) -> list[Row]:
    w = w or {}
    csv.field_size_limit(MAX_BYTES + 1)  # the file limit bounds a cell; MAX_CELL is a row error
    text = _decode(data, w, allow_bom=True)
    try:
        records = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error:
        raise FileRefusedError("malformed-csv") from None
    if not records or not any(c.strip() for c in records[0]):
        raise FileRefusedError("missing-header")
    header = records[0]
    if len(set(header)) != len(header):
        raise FileRefusedError("duplicate-column")
    unknown = [c for c in header if c not in COLUMNS]
    if unknown and not w.get("ignore_unknown_column"):
        raise FileRefusedError("unknown-column")
    if "name" not in header:
        raise FileRefusedError("missing-name-column")
    body = [r for r in records[1:] if r != []]  # a trailing empty line is not a row
    if len(body) > MAX_ROWS and not w.get("no_row_limit"):
        raise FileRefusedError("too-many-rows")
    rows = []
    for i, rec in enumerate(body, start=1):
        if len(rec) != len(header):
            rows.append(Row(i, {"__error__": "column-count"}))
            continue
        rows.append(Row(i, {h: v for h, v in zip(header, rec, strict=True) if h in COLUMNS}))
    return rows


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise FileRefusedError("duplicate-key")
    return dict(pairs)


def _depth(value: object, level: int = 1) -> int:
    """DEV-080 recursive depth after decoding: kept only for the mutation recursive_depth."""
    if isinstance(value, dict):
        return max([level, *(_depth(v, level + 1) for v in value.values())])
    if isinstance(value, list):
        return max([level, *(_depth(v, level + 1) for v in value)])
    return level - 1


def _scan_depth(text: str, limit: int) -> None:
    """F-079: one iterative pass over the raw text before any decoding. Brackets inside strings
    (with backslash escapes) do not count. Refuses as soon as nesting exceeds the limit, so a
    deep, a very deep or a malformed deep document never reaches the recursive decoder."""
    depth = 0
    in_string = escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                raise FileRefusedError("too-deep")
        elif ch in "]}":
            depth -= 1


def parse_json(data: bytes, w: dict | None = None) -> list[Row]:
    w = w or {}
    text = _decode(data, w, allow_bom=False)
    if not w.get("recursive_depth"):
        _scan_depth(text, MAX_DEPTH)
    try:
        doc = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except FileRefusedError:
        raise
    except JSON_ERRORS:
        raise FileRefusedError("malformed-json") from None
    if not isinstance(doc, dict) or set(doc) != {"format", "domains"}:
        raise FileRefusedError("malformed-json")
    if doc["format"] != FORMAT:
        raise FileRefusedError("unsupported-format")
    if not isinstance(doc["domains"], list):
        raise FileRefusedError("malformed-json")
    if w.get("recursive_depth") and _depth(doc) > MAX_DEPTH:
        raise FileRefusedError("too-deep")
    if len(doc["domains"]) > MAX_ROWS and not w.get("no_row_limit"):
        raise FileRefusedError("too-many-rows")
    rows = []
    for i, item in enumerate(doc["domains"], start=1):
        if not isinstance(item, dict):
            rows.append(Row(i, {"__error__": "row-not-object"}))
            continue
        unknown = [k for k in item if k not in COLUMNS]
        if unknown and not w.get("ignore_unknown_column"):
            rows.append(Row(i, {"__error__": "unknown-field"}))
            continue
        flat: dict = {}
        for k, v in item.items():
            flat_list = isinstance(v, list) and all(isinstance(t, str) for t in v)
            if k == "tags" and w.get("flatten_tags") and flat_list:  # DEV-080 (mutation)
                flat[k] = " ".join(v)
                continue
            if k == "tags":
                # F-080: a JSON array whose members are validated one by one (in _validate);
                # never split, joined or flattened
                if isinstance(v, list) and all(isinstance(t, str) for t in v):
                    flat[k] = list(v)
                    continue
                flat = {"__error__": "invalid-type", "__field__": "tags"}
                break
            if isinstance(v, str):
                flat[k] = v
            else:
                flat = {"__error__": "invalid-type", "__field__": k}
                break
        rows.append(Row(i, flat))
    return rows


# ---- import -------------------------------------------------------------------------------
class Inventory:
    """A WP-011 model plus import, search and export. Weakening flags exist only for the
    mutation check (check_cases.py)."""

    def __init__(self, **weaken: bool) -> None:
        self.w = weaken
        # the DEV-080/DEV-081 path (mutation scoped_lookup) also needs WP-011's scoped direct
        # registration, which DEC-064 refuses
        self.m = am.Model("v0.2", scoped_registration=bool(weaken.get("scoped_lookup")))
        self.events: list[str] = []  # audit: action and counts only, never a name or value
        self.max_export = MAX_EXPORT
        self.exports: dict[str, Export] = {}
        self.export = dict(EXPORT)  # per instance, so a case can withdraw a permission

    # groups the actor can see (WP-005: a group is visible with any binding on it)
    def visible_groups(self, actor: str) -> set[str]:
        scope = am.ACTORS[actor].get("domains.view")
        if scope == am.ORG:
            return set(am.GROUPS)
        return set(scope) if isinstance(scope, set) else set()

    def _validate(self, row: Row, actor: str, confirm: frozenset[str]) -> tuple[str, str | None]:
        """-> (outcome, field). Writes nothing."""
        f = row.fields
        if "__error__" in f:
            return f["__error__"], f.get("__field__")
        if am.ACTORS[actor].get("domains.manage") is None:
            return "permission-denied", None
        for k, v in f.items():
            if len(v if isinstance(v, str) else " ".join(v)) > MAX_CELL:
                return "value-too-long", k
        group = f.get("group", "").strip() or None
        if group is not None:
            if group not in self.visible_groups(actor):
                # R3: absent and invisible groups answer alike
                leak = self.w.get("leak_group") and group in am.GROUPS
                return ("permission-denied" if leak else "unknown-group"), "group"
            if not self.m.covers(actor, "domains.manage", None, group):
                return "permission-denied", "group"
        elif am.ACTORS[actor]["domains.manage"] != am.ORG:
            return "group-required", "group"
        tags = _tags(f)
        if len(tags) > MAX_TAGS:
            return "too-many-tags", "tags"
        for t in tags:
            if not TAG_RE.fullmatch(t):  # an empty member or one with a space never matches
                return "invalid-tag", "tags"
        if isinstance(f.get("tags"), list) and len(set(tags)) != len(tags):
            return "duplicate-tag", "tags"  # JSON is lossless; a CSV cell stays a set (R2)
        crit = f.get("criticality", "").strip() or None
        if crit is not None and crit not in am.CRITICALITY:
            return "invalid-criticality", "criticality"
        namespace = f.get("namespace", "").strip() or "public"
        try:
            name, _display, warnings = self.m.normalise(f.get("name", ""))
        except am.RefusalError as exc:
            return str(exc), "name"
        if namespace not in am.NAMESPACES:
            return "unknown-namespace", "namespace"
        if namespace not in self.m.namespaces:
            return "namespace-unsupported", "namespace"
        if warnings and name not in confirm and not self.w.get("no_mixed_confirmation"):
            return "confirmation-required", "name"
        existing = self.m._find(namespace, name)
        hidden = existing is not None and not self.m.visible(actor, existing.ident)
        if hidden and not self.w.get("leak_hidden_name"):
            existing = None  # only what the actor can already see is looked up
        if existing is not None:
            if existing.state == "managed":
                return "duplicate", "name"
            return f"asset-{existing.state}", "name"
        if hidden:  # reachable only under the mutation scoped_lookup (DEV-080 behaviour)
            return "name-unavailable", "name"
        return "ok", None  # organisation-wide view: nothing is hidden

    def org_wide(self, actor: str) -> bool:
        """DEC-064 I-3b: direct creation only with organisation-wide view and manage."""
        a = am.ACTORS[actor]
        return a.get("domains.view") == am.ORG and a.get("domains.manage") == am.ORG

    def may_import(self, actor: str) -> bool:
        """R6: checked before parsing and before any lookup (mutation scoped_lookup: DEV-080)."""
        return self.org_wide(actor) or bool(self.w.get("scoped_lookup"))

    def import_file(
        self, fmt: str, data: bytes, actor: str, mode: str = "atomic", confirm=frozenset()
    ) -> ImportReport:
        """The whole request: permission first (R6), then the file (F1), then the rows."""
        if mode not in MODES:
            raise ValueError(mode)
        if not self.may_import(actor):
            return ImportReport(mode, "refused", "permission-denied")
        try:
            rows = parse_csv(data, self.w) if fmt == "csv" else parse_json(data, self.w)
        except FileRefusedError as exc:
            return ImportReport(mode, "refused", str(exc))
        return self.import_rows(rows, actor, mode, frozenset(confirm))

    def _key(self, row: Row) -> tuple[str, str] | None:
        try:
            name = self.m.normalise(row.fields.get("name", ""))[0]
        except am.RefusalError:
            return None
        return (row.fields.get("namespace", "").strip() or "public", name)

    def _attrs(self, row: Row) -> tuple:
        f = row.fields
        return (
            f.get("group", "").strip(),
            tuple(sorted(set(_tags(f)))),
            f.get("criticality", "").strip(),
        )

    def _apply(self, row: Row, actor: str, confirm: frozenset[str]) -> str:
        f = row.fields
        group = f.get("group", "").strip() or None
        name = self.m.normalise(f["name"])[0]
        res = self.m.op_register(f["name"], "public", actor, group, name in confirm)
        if res.result != "ok":  # validated before: only duplicate can reach here
            return res.result
        self.events.append("asset.registered")
        for t in _tags(f):
            self.m.op_tag(res.asset, t, actor)
        crit = f.get("criticality", "").strip() or None
        if crit is not None:
            self.m.op_criticality(res.asset, crit, actor)
        if self.w.get("import_authorises"):
            self.m.assets[res.asset].authorised = True
        return res.asset

    def import_rows(
        self,
        rows: list[Row],
        actor: str,
        mode: str = "atomic",
        confirm: frozenset[str] = frozenset(),
    ) -> ImportReport:
        if mode not in MODES:
            raise ValueError(mode)
        if not self.may_import(actor):
            return ImportReport(mode, "refused", "permission-denied")
        results: list[RowResult] = []
        first: dict[tuple[str, str], Row] = {}
        for row in rows:
            outcome, fld = self._validate(row, actor, confirm)
            key = self._key(row) if "__error__" not in row.fields else None
            if key is not None and outcome in ("ok", "duplicate"):
                if key in first and not self.w.get("no_in_file_check"):
                    same = self._attrs(first[key]) == self._attrs(row)
                    outcome = "duplicate-in-file" if same else "conflicting-duplicate"
                    fld = None if same else "name"
                else:
                    first.setdefault(key, row)
            if self.w.get("echo_value"):
                fld = row.fields.get("name")
            results.append(RowResult(row.number, outcome, fld))
        errors = [r for r in results if r.outcome not in ERRORS_INFO]
        report = ImportReport(mode, "preview", rows=results)
        if mode == "preview" and not self.w.get("preview_writes"):
            return report
        if mode == "atomic" and errors and not self.w.get("atomic_partial"):
            report.status = "not-applied"
            return report
        by_number = {r.number: r for r in rows}
        for r in results:
            if r.outcome == "ok":
                r.asset = self._apply(by_number[r.number], actor, confirm)
                report.applied += 1
        report.status = "applied"
        self.events.append(f"import.completed:{report.applied}")
        if self.w.get("audit_content"):
            self.events.append("import.names:" + ",".join(str(r.fields.get("name")) for r in rows))
        return report

    # ---- V1 search, filter, count, facets ----------------------------------------------
    def search(
        self,
        actor: str,
        q: str | None = None,
        group: str | None = None,
        tag: str | None = None,
        state: str | None = None,
        criticality: str | None = None,
    ) -> list[str]:
        if am.ACTORS[actor].get("domains.view") is None:
            return []
        hidden_group = group is not None and group not in self.visible_groups(actor)
        if hidden_group and not self.w.get("group_filter_any"):
            return []  # V1: an invisible group filters like an absent one
        out = []
        for ident, a in self.m.assets.items():
            if not self.m.visible(actor, ident) and not self.w.get("search_hidden"):
                continue
            if state is None:
                if a.state in am.FROZEN and not self.w.get("list_frozen"):
                    continue
            elif a.state != state:
                continue
            if q is not None and q.lower() not in a.name and q.lower() not in a.display:
                continue
            if group is not None and group not in a.groups:
                continue
            if tag is not None and tag not in a.tags:
                continue
            if criticality is not None and a.criticality != criticality:
                continue
            out.append(ident)
        return sorted(out, key=lambda i: self.m.assets[i].name)

    def count(self, actor: str, **filters: str | None) -> int:
        if self.w.get("count_all"):
            return sum(
                1
                for a in self.m.assets.values()
                if (filters.get("state") or "managed") == a.state or filters.get("state") is None
            )
        return len(self.search(actor, **filters))

    def facets(self, actor: str, **filters: str | None) -> dict[str, int]:
        """Assets per group within the result; only groups the actor can see."""
        shown = am.GROUPS if self.w.get("facet_all_groups") else self.visible_groups(actor)
        hits = self.search(actor, **filters)
        return {g: sum(1 for i in hits if g in self.m.assets[i].groups) for g in sorted(shown)}

    def detail(self, actor: str, ident: str) -> str:
        try:
            self.m._lookup(ident, actor, "domains.view")
        except am.RefusalError as exc:
            return str(exc)
        return "ok"

    # ---- V2/V3 export ------------------------------------------------------------------
    def _export_covers(self, actor: str, a: am.Asset) -> bool:
        """reports.export covers the domain (a domain is covered through any of its groups,
        WP-005 R6); together with visibility this is the all-of rule over both permissions."""
        if self.w.get("export_without_permission"):
            return True
        scope = self.export.get(actor)
        if scope is None:
            return False
        return scope == am.ORG or bool(a.groups & scope)  # type: ignore[operator]

    def _anchors_covered(self, actor: str, anchors: tuple[str, ...]) -> bool:
        """I-5 all-of: the actor needs view and export over every domain anchor now."""
        return all(
            i in self.m.assets
            and self.m.visible(actor, i)
            and self._export_covers(actor, self.m.assets[i])
            for i in anchors
        )

    def _snapshot_authorised(self, actor: str, x: Export) -> bool:
        """F-082 / DEC-064: the whole stored snapshot must still be releasable to the actor:
        the export and view permissions themselves (also for an empty export), every anchor
        (all-of), and every released group value."""
        if self.export.get(actor) is None or am.ACTORS[actor].get("domains.view") is None:
            return False
        if not self._anchors_covered(actor, x.anchors):
            return False
        if self.w.get("no_field_recheck"):  # DEC-063 behaviour (mutation): anchors only
            return True
        seen = self.visible_groups(actor)
        return all(set(groups) <= seen for _anchor, groups in x.released)

    def create_export(self, actor: str, **filters: str | None) -> str:
        """I-5: execution re-checks (export_rows) and stores the anchors; the audit event holds
        the filter keys and the row count, never content."""
        rows = self.export_rows(actor, **filters)  # one evaluation: text and binding agree
        text = self.render_csv(rows)
        anchors = tuple(r["id"] for r in rows)
        released = tuple((r["id"], tuple(r["groups"].split())) for r in rows)
        ident = f"X{len(self.exports) + 1}"
        self.exports[ident] = Export(ident, actor, anchors, released, text)
        keys = ",".join(sorted(k for k, v in filters.items() if v is not None))
        self.events.append(f"export.created:{len(anchors)}:{keys}")
        if self.w.get("audit_content"):
            self.events.append("export.names:" + ",".join(self.m.assets[i].name for i in anchors))
        return ident

    def retrieve_export(self, ident: str, actor: str) -> str:
        """I-5/F-082: retrieval re-checks the whole snapshot (_snapshot_authorised); a stale
        export answers exactly like a missing or a foreign one, and nothing is recorded."""
        x = self.exports.get(ident)
        if x is None or x.owner != actor:
            raise am.RefusalError("not-found")
        if not self.w.get("no_retrieval_recheck") and not self._snapshot_authorised(actor, x):
            raise am.RefusalError("not-found")
        self.events.append(f"export.retrieved:{len(x.anchors)}")
        return x.text

    def export_rows(self, actor: str, **filters: str | None) -> list[dict[str, str]]:
        if self.export.get(actor) is None and not self.w.get("export_without_permission"):
            raise am.RefusalError("permission-denied")
        hits = [
            i for i in self.search(actor, **filters) if self._export_covers(actor, self.m.assets[i])
        ]
        if len(hits) > self.max_export:
            raise am.RefusalError("export-too-large")
        seen = am.GROUPS if self.w.get("export_all_groups") else self.visible_groups(actor)
        rows = []
        for i in hits:
            a = self.m.assets[i]
            rows.append(
                {
                    "id": i,
                    "name": a.name,
                    "display": a.display,
                    "state": a.state,
                    "groups": " ".join(sorted(a.groups & set(seen))),
                    "tags": " ".join(sorted(a.tags)),
                    "criticality": a.criticality or "",
                }
            )
        return rows

    def export_csv(self, actor: str, **filters: str | None) -> str:
        return self.render_csv(self.export_rows(actor, **filters))

    def render_csv(self, rows: list[dict[str, str]]) -> str:
        buf = io.StringIO(newline="")
        cols = ("id", "name", "display", "state", "groups", "tags", "criticality")
        wr = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        wr.writerow(cols)
        for r in rows:
            wr.writerow([safe_cell(r[c], self.w) for c in cols])
        return buf.getvalue()

    def report_csv(self, report: ImportReport) -> str:
        """The per-row import report as CSV: row number, outcome, field, asset id only."""
        buf = io.StringIO(newline="")
        wr = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        wr.writerow(("row", "outcome", "field", "asset"))
        for r in report.rows:
            wr.writerow(
                [safe_cell(str(x or ""), self.w) for x in (r.number, r.outcome, r.field, r.asset)]
            )
        return buf.getvalue()


def _tags(fields: dict) -> list[str]:
    v = fields.get("tags", "")
    return list(v) if isinstance(v, list) else v.split()


def unsafe(value: str, prefixes: tuple[str, ...] = FORMULA_PREFIX) -> bool:
    """A cell a spreadsheet may evaluate: a formula or control first character, also after
    leading spaces (OWASP CSV injection guidance; full-width forms for locale-sensitive input)."""
    return value.lstrip(LEADING_SPACE).startswith(prefixes) or value.startswith(prefixes)


def safe_cell(value: str, w: dict | None = None) -> str:
    """V3: prefix an apostrophe; the CSV writers quote every cell (embedded quotes doubled,
    separators and line breaks kept inside the quotes)."""
    w = w or {}
    if w.get("no_formula_escape"):
        return value
    prefixes = LEGACY_PREFIX if w.get("no_lf_escape") else FORMULA_PREFIX
    if w.get("no_lf_escape"):
        return "'" + value if value.startswith(prefixes) else value
    return "'" + value if unsafe(value, prefixes) else value
