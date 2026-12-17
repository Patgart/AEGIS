# SPDX-License-Identifier: AGPL-3.0-only
"""Live keyset pagination with signed cursors (ADR-014, F-026). Not registered.

Shipped in the image but used by no registered operation: the collections that need it
(``listJobs``) are gated (WP-008/015). The executable reference model in
``tests/reference_models.py`` is the oracle of the tests.

Rules (contract ``x-aegis-pagination`` and the ``cursor`` parameter):

- Order: the sort value, then ``id`` in the same direction, so the order is total.
- A cursor holds the (sort value, id) of the last item of its page (``next_cursor``) or the
  first item (``previous_cursor``). A page is read from the *current* data, under the
  current filters and visibility, strictly after (or before) that position. The position
  item need not still exist.
- The cursor is opaque base64url (``[A-Za-z0-9_-]``, at most 512 characters), signed with
  HMAC-SHA-256 under a key derived from ``SECRET_KEY`` (``SECRET_KEY_FALLBACKS`` are
  accepted when reading, so a key rotation does not break paging), and bound to the
  operation, the principal, the sort and the filters. The cursor does not reveal the
  principal or the filters: it carries only a keyed digest of them.
- A malformed, altered or foreign-bound cursor is 400 ``invalid-cursor``; one issued more
  than 24 hours ago is 400 ``cursor-expired``. Both point at ``#/query/cursor``.
- The answer is ``{data, page: {limit, next_cursor, previous_cursor}}`` with an RFC 8288
  ``Link`` header carrying ``rel="next"`` and ``rel="prev"`` when those pages exist.

The data access is a ``KeysetSource``: given a position and a direction it returns the
nearest items strictly beyond it, already restricted to the caller's current visibility
and filters. ``SequenceSource`` does that over a list (tests and small fixed sets); the
database source belongs to the jobs data model (WP-008/015), where the same query is
``WHERE (sort, id) > (%s, %s) ORDER BY sort, id LIMIT n`` (or ``<`` and descending).
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import time
import urllib.parse
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from django.conf import settings
from django.utils.crypto import salted_hmac

from aegis.api.problems import FieldError, ProblemError
from aegis.api.query import query_pointer

CURSOR_TTL_SECONDS = 24 * 3600
CURSOR_MAX_LENGTH = 512
CURSOR_VERSION = 1
CURSOR_PARAMETER = "cursor"
_MAC_SALT = "aegis.api.pagination.cursor.v1"
_BINDING_SALT = "aegis.api.pagination.binding.v1"
_MAC_BYTES = 32
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

SortValue = int | str | datetime
Key = tuple[SortValue, str]
Direction = Literal["next", "prev"]


@dataclass(frozen=True)
class SortSpec:
    """One allowed ``sort`` value: the field and its direction (``-`` for descending)."""

    field: str
    descending: bool

    @classmethod
    def parse(cls, sort: str) -> SortSpec:
        return cls(sort.lstrip("-"), sort.startswith("-"))

    @property
    def name(self) -> str:
        return ("-" if self.descending else "") + self.field


class KeysetSource[T_co](Protocol):
    """Read access for one request: items visible to the caller under its filters."""

    def window(
        self, sort: SortSpec, position: Key | None, forward: bool, limit: int
    ) -> Sequence[T_co]:
        """At most ``limit`` items strictly after ``position`` in sort order (``forward``)
        or strictly before it (not ``forward``), nearest first. ``None`` is the start
        (``forward``) or the end of the order."""
        ...


@dataclass(frozen=True)
class Page[T]:
    items: list[T]
    limit: int
    next_cursor: str | None
    previous_cursor: str | None

    def page_object(self) -> dict[str, Any]:
        return {
            "limit": self.limit,
            "next_cursor": self.next_cursor,
            "previous_cursor": self.previous_cursor,
        }


def cursor_problem(code: Literal["invalid-cursor", "cursor-expired"]) -> ProblemError:
    pointer = query_pointer(CURSOR_PARAMETER)
    return ProblemError(
        400, code, errors=[FieldError(pointer, code, "Request the first page again.")]
    )


# --- cursor encoding --------------------------------------------------------------------


def _encode_value(value: SortValue) -> list[Any]:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("sort values must be aware datetimes")
        delta = value - _EPOCH
        micros = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
        return ["t", micros]
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise TypeError(f"unsupported sort value type: {type(value).__name__}")
    return ["i" if isinstance(value, int) else "s", value]


def _decode_value(raw: Any) -> SortValue:
    match raw:
        case ["t", int(micros)] if not isinstance(micros, bool):
            return _EPOCH + timedelta(microseconds=micros)
        case ["i", int(number)] if not isinstance(number, bool):
            return number
        case ["s", str(text)]:
            return text
    raise ValueError("malformed sort value")


def _canonical(value: Any) -> Any:
    """A JSON form of filter values in which equal filters are equal text."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("filter datetimes must be aware")
        return ["t", _encode_value(value)[1]]
    if isinstance(value, Mapping):
        return {str(k): _canonical(v) for k, v in value.items()}
    if isinstance(value, set | frozenset | tuple | list):
        items = [_canonical(v) for v in value]
        if isinstance(value, set | frozenset):
            items.sort(key=lambda v: json.dumps(v, sort_keys=True))
        return items
    if value is None or isinstance(value, bool | int | str):
        return value
    raise TypeError(f"unsupported filter value type: {type(value).__name__}")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    if not text or len(text) > CURSOR_MAX_LENGTH or len(text) % 4 == 1:
        raise ValueError("bad length")
    if text.strip("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"):
        raise ValueError("bad alphabet")
    data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if _b64(data) != text:
        raise ValueError("non-canonical encoding")  # e.g. stray bits in the last character
    return data


class CursorCodec:
    """Signs and opens cursors. The secrets default to ``SECRET_KEY`` and its fallbacks."""

    def __init__(
        self,
        *,
        secret: str | None = None,
        fallbacks: Sequence[str] | None = None,
        clock: Callable[[], float] = time.time,
        ttl_seconds: int = CURSOR_TTL_SECONDS,
    ) -> None:
        self._secret = secret
        self._fallbacks = fallbacks
        self._clock = clock
        self._ttl = ttl_seconds

    def _secrets(self) -> list[str]:
        primary = self._secret if self._secret is not None else settings.SECRET_KEY
        fallbacks = (
            self._fallbacks
            if self._fallbacks is not None
            else getattr(settings, "SECRET_KEY_FALLBACKS", [])
        )
        return [primary, *fallbacks]

    @staticmethod
    def _mac(secret: str, body: bytes) -> bytes:
        return salted_hmac(_MAC_SALT, body, secret, algorithm="sha256").digest()

    def binding(
        self, operation: str, principal: str, sort: SortSpec, filters: Mapping[str, Any]
    ) -> str:
        """Keyed digest of what the cursor is bound to. Uses the primary secret only; a
        cursor signed before a key rotation is re-bound when it is opened (``open``)."""
        return self._binding(self._secrets()[0], operation, principal, sort, filters)

    @staticmethod
    def _binding(
        secret: str, operation: str, principal: str, sort: SortSpec, filters: Mapping[str, Any]
    ) -> str:
        material = json.dumps(
            {"o": operation, "p": principal, "s": sort.name, "f": _canonical(dict(filters))},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return _b64(salted_hmac(_BINDING_SALT, material, secret, algorithm="sha256").digest()[:16])

    def now(self) -> int:
        return int(self._clock())

    def sign(self, binding: str, key: Key, direction: Direction) -> str:
        payload = {
            "v": CURSOR_VERSION,
            "b": binding,
            "k": [_encode_value(key[0]), key[1]],
            "d": "n" if direction == "next" else "p",
            "t": self.now(),
        }
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        cursor = _b64(self._mac(self._secrets()[0], body) + body)
        if len(cursor) > CURSOR_MAX_LENGTH:
            raise ValueError("cursor too long: sort values and ids must be bounded")
        return cursor

    def open(
        self,
        cursor: str,
        operation: str,
        principal: str,
        sort: SortSpec,
        filters: Mapping[str, Any],
    ) -> tuple[Key, Direction]:
        """The position and direction of a valid cursor for this request, or a 400 problem.

        Order: integrity (``invalid-cursor``), binding (``invalid-cursor``), then age
        (``cursor-expired``), so an expired cursor never reveals whether it was bound to
        this request unless it was."""
        try:
            raw = _unb64(cursor)
        except ValueError, binascii.Error:
            raise cursor_problem("invalid-cursor") from None
        mac, body = raw[:_MAC_BYTES], raw[_MAC_BYTES:]
        secret = next(
            (s for s in self._secrets() if hmac.compare_digest(mac, self._mac(s, body))), None
        )
        if secret is None:
            raise cursor_problem("invalid-cursor")
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict) or payload.get("v") != CURSOR_VERSION:
                raise ValueError("version")
            raw_key, direction, issued = payload["k"], payload["d"], payload["t"]
            if not (isinstance(raw_key, list) and len(raw_key) == 2):
                raise ValueError("key")
            key: Key = (_decode_value(raw_key[0]), raw_key[1])
            if not isinstance(key[1], str) or direction not in ("n", "p"):
                raise ValueError("key")
            if isinstance(issued, bool) or not isinstance(issued, int):
                raise ValueError("time")
        except ValueError, KeyError, TypeError:
            # Signed by this server but not a cursor of this version: never expected.
            raise cursor_problem("invalid-cursor") from None
        expected = self._binding(secret, operation, principal, sort, filters)
        if not hmac.compare_digest(str(payload.get("b")), expected):
            raise cursor_problem("invalid-cursor")
        age = self.now() - issued
        if age > self._ttl:
            raise cursor_problem("cursor-expired")
        if age < -300:  # issued in the future beyond clock skew: not one of ours
            raise cursor_problem("invalid-cursor")
        return key, "next" if direction == "n" else "prev"


# --- paging -----------------------------------------------------------------------------


class KeysetPaginator[T]:
    """Pages one collection. ``key_of`` gives the (sort value, id) of an item for a sort."""

    def __init__(
        self,
        operation: str,
        key_of: Callable[[T, SortSpec], Key],
        codec: CursorCodec | None = None,
    ) -> None:
        self.operation = operation
        self.key_of = key_of
        self.codec = codec or CursorCodec()

    def paginate(
        self,
        source: KeysetSource[T],
        *,
        principal: str,
        sort: str,
        filters: Mapping[str, Any],
        limit: int,
        cursor: str | None,
    ) -> Page[T]:
        spec = SortSpec.parse(sort)
        position: Key | None = None
        backwards = False
        if cursor is not None:
            position, direction = self.codec.open(cursor, self.operation, principal, spec, filters)
            backwards = direction == "prev"
        # One extra item tells whether more follow in the reading direction; one probe on
        # the other side tells whether anything precedes the page now (the position item
        # itself may have gone or left the filters). The first page has nothing before it.
        window = list(source.window(spec, position, not backwards, limit + 1))
        chunk = window[:limit]
        more_beyond = len(window) > limit
        if backwards:
            chunk.reverse()
            more_before = more_beyond
            more_after = bool(chunk) and bool(
                source.window(spec, self.key_of(chunk[-1], spec), True, 1)
            )
        else:
            more_after = more_beyond
            more_before = (
                bool(chunk)
                and position is not None
                and bool(source.window(spec, self.key_of(chunk[0], spec), False, 1))
            )
        binding = self.codec.binding(self.operation, principal, spec, filters)
        next_cursor = (
            self.codec.sign(binding, self.key_of(chunk[-1], spec), "next")
            if chunk and more_after
            else None
        )
        previous_cursor = (
            self.codec.sign(binding, self.key_of(chunk[0], spec), "prev")
            if chunk and more_before
            else None
        )
        return Page(chunk, limit, next_cursor, previous_cursor)


class SequenceSource[T]:
    """A ``KeysetSource`` over an in-memory sequence that is already restricted to the
    caller's visibility and filters for this request."""

    def __init__(self, items: Iterable[T], key_of: Callable[[T, SortSpec], Key]) -> None:
        self._items = list(items)
        self._key_of = key_of

    def window(self, sort: SortSpec, position: Key | None, forward: bool, limit: int) -> list[T]:
        ascending = forward != sort.descending  # direction of the raw key order
        ordered = sorted(self._items, key=lambda i: _sortable(self._key_of(i, sort)))
        if not ascending:
            ordered.reverse()
        if position is not None:
            pos = _sortable(position)
            ordered = [
                i
                for i in ordered
                if (k := _sortable(self._key_of(i, sort))) != pos and (k > pos) == ascending
            ]
        return ordered[:limit]


def _sortable(key: Key) -> tuple[Any, ...]:
    value, ident = key
    if isinstance(value, datetime):
        return (0, value, ident)
    return (1, value, ident) if isinstance(value, int) else (2, value, ident)


# --- response ---------------------------------------------------------------------------


def link_header(path: str, query: Sequence[tuple[str, str]], page: Page[Any]) -> str | None:
    """RFC 8288 ``Link`` value with ``next`` and ``prev`` targets, or None if neither.

    Targets are relative references: the request path and its query with ``cursor``
    replaced (other parameters keep their order and values)."""
    kept = [(k, v) for k, v in query if k != CURSOR_PARAMETER]
    links = []
    for rel, cursor in (("next", page.next_cursor), ("prev", page.previous_cursor)):
        if cursor is not None:
            target = path + "?" + urllib.parse.urlencode([*kept, (CURSOR_PARAMETER, cursor)])
            links.append(f'<{target}>; rel="{rel}"')
    return ", ".join(links) or None
