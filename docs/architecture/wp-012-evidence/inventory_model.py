# SPDX-License-Identifier: AGPL-3.0-only
"""WP-012 reference model: domain import (AST-002) and scoped inventory views (AST-015).

Offline design aid for COORD-20261223-PO-006 (DEV-080), standard library only. It is not product
code: no schema, API, dependency, network or real data. It builds on the WP-011 reference model
(../wp-011-evidence/asset_model.py): identity, normalisation, registration, visibility and the
single lookup are reused unchanged, so every rule of WP-011 and DEC-061 also holds here.

Rules (numbered as in WP-012-import-and-inventory-design.md section 4):
- F1 file limits, checked before any row: at most MAX_BYTES bytes, strict UTF-8 without NUL,
  at most MAX_ROWS data rows; CSV: RFC 4180, optional BOM, a header with known, unique,
  lower-case columns including "name"; JSON: one object {"format": FORMAT, "domains": [...]},
  no duplicate keys at any level, nesting depth at most 4. A file-level violation refuses the
  whole import with one error and no row result.
- R1 per-row validation: every row gets exactly one outcome with its row number, field and code;
  the report never echoes the submitted value (no reflected content in the report or its export).
- R2 a row's name goes through the WP-011 registration (normalisation, namespace v0.2 = public,
  mixed-script confirmation, duplicate and name-unavailable rules); group, tags and criticality
  are validated before anything is written.
- R3 groups: a group that does not exist and a group the importer cannot see are the same
  "unknown-group"; a visible group the importer cannot manage is "permission-denied".
- R4 duplicates: an existing managed asset the importer can see is "duplicate" (no change, no
  attribute update); a later row with the same identity as an earlier row is "duplicate-in-file"
  when its attributes are identical and "conflicting-duplicate" (an error) otherwise.
- R5 batch semantics: "preview" validates and changes nothing; "atomic" (default) applies all
  rows or, if any row is an error, none; "valid-only" applies the rows without error and reports
  the others. Informational outcomes (duplicate, duplicate-in-file) are not errors.
- R6 import registers managed assets only and never sets assessment authorisation (AST-014,
  SEC-013): no active scope is ever expanded by import, search or export.
- V1 search, filter, count and facets are computed over the actor's visible assets only (WP-005
  R8); archived and excluded only with the explicit state filter (DEC-061 W-9). A filter value
  naming an absent or an invisible group, tag or name gives the same empty result as one that
  matches nothing.
- V2 export needs "reports.export" in addition to visibility, both covering the asset (all-of);
  the group column lists only groups visible to the actor; at most MAX_EXPORT rows, otherwise
  refused as a whole.
- V3 spreadsheet-safe output: every CSV cell that begins with = + - @ TAB or CR is prefixed with
  an apostrophe; cells are quoted per RFC 4180.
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
FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r")
MODES = ("preview", "atomic", "valid-only")
ERRORS_INFO = ("ok", "duplicate", "duplicate-in-file")  # outcomes that are not errors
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
    status: str  # "refused" (file), "applied", "not-applied", "preview"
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
    if isinstance(value, dict):
        return max([level, *(_depth(v, level + 1) for v in value.values())])
    if isinstance(value, list):
        return max([level, *(_depth(v, level + 1) for v in value)])
    return level - 1


def parse_json(data: bytes, w: dict | None = None) -> list[Row]:
    w = w or {}
    text = _decode(data, w, allow_bom=False)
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
    if _depth(doc) > MAX_DEPTH:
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
        flat: dict[str, str] = {}
        for k, v in item.items():
            if k == "tags" and isinstance(v, list) and all(isinstance(t, str) for t in v):
                flat[k] = " ".join(v)
            elif isinstance(v, str):
                flat[k] = v
            else:
                flat = {"__error__": "invalid-type"}
                break
        rows.append(Row(i, flat))
    return rows


# ---- import -------------------------------------------------------------------------------
class Inventory:
    """A WP-011 model plus import, search and export. Weakening flags exist only for the
    mutation check (check_cases.py)."""

    def __init__(self, **weaken: bool) -> None:
        self.w = weaken
        self.m = am.Model("v0.2")
        self.events: list[str] = []
        self.max_export = MAX_EXPORT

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
            return f["__error__"], None
        if am.ACTORS[actor].get("domains.manage") is None:
            return "permission-denied", None
        for k, v in f.items():
            if len(v) > MAX_CELL:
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
        tags = f.get("tags", "").split()
        if len(tags) > MAX_TAGS:
            return "too-many-tags", "tags"
        for t in tags:
            if not re.fullmatch(r"[a-z0-9][a-z0-9:_-]{0,62}", t):
                return "invalid-tag", "tags"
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
        if existing is not None:
            if not self.m.visible(actor, existing.ident) and not self.w.get("leak_hidden_name"):
                return "name-unavailable", "name"
            if existing.state == "managed":
                return "duplicate", "name"
            return f"asset-{existing.state}", "name"
        return "ok", None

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
            tuple(sorted(f.get("tags", "").split())),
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
        for t in f.get("tags", "").split():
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
        if self.w.get("export_without_permission"):
            return True
        scope = EXPORT.get(actor)
        if scope is None:
            return False
        return scope == am.ORG or bool(a.groups & scope)  # type: ignore[operator]

    def export_rows(self, actor: str, **filters: str | None) -> list[dict[str, str]]:
        if EXPORT.get(actor) is None and not self.w.get("export_without_permission"):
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
        rows = self.export_rows(actor, **filters)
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


def safe_cell(value: str, w: dict | None = None) -> str:
    if w and w.get("no_formula_escape"):
        return value
    return "'" + value if value.startswith(FORMULA_PREFIX) else value
