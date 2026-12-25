# SPDX-License-Identifier: AGPL-3.0-only
"""F-098 (PO-010): the table-shape fingerprint is stable across pg_dump and pg_restore.

PostgreSQL stores a Django ``IN`` check on a varchar column in a form whose deparsed text differs
after a dump and restore. The deployment suite (deploy/tests, section 88 W) shows the refusal on a
real restore and its correction; these tests pin the rewrite without a database: the forms seen
before and after a real PostgreSQL 18 restore map to the same item, the restored form is a fixed
point, and every other difference still changes the item.
"""

import pytest

from aegis.ops.state import canonical_shape_item

STORED = (
    "con CHECK (((kind)::text = ANY ((ARRAY['account'::character varying, "
    "'address'::character varying])::text[])))"
)
RESTORED = (
    "con CHECK (((kind)::text = ANY (ARRAY[('account'::character varying)::text, "
    "('address'::character varying)::text])))"
)


def test_stored_and_restored_forms_are_the_same_item() -> None:
    assert canonical_shape_item(STORED) == RESTORED
    assert canonical_shape_item(RESTORED) == RESTORED


def test_single_element_and_quoted_literal() -> None:
    stored = "con CHECK (((s)::text = ANY ((ARRAY['it''s'::character varying])::text[])))"
    assert (
        canonical_shape_item(stored)
        == "con CHECK (((s)::text = ANY (ARRAY[('it''s'::character varying)::text])))"
    )


@pytest.mark.parametrize(
    "other",
    [
        STORED.replace("'address'", "'addresses'"),  # another allowed value
        STORED.replace("(kind)", "(state)"),  # another column
        STORED.replace("= ANY", "<> ALL"),  # another operator
        STORED.replace("character varying", "text"),  # not the varchar form: left as it is
    ],
)
def test_real_differences_still_differ(other: str) -> None:
    assert canonical_shape_item(other) != canonical_shape_item(STORED)


@pytest.mark.parametrize(
    "item",
    [
        "col kind character varying(16) not null",
        "idx btree (kind)",
        "con UNIQUE (kind, window_start)",
        "con CHECK ((attempts >= 0))",
    ],
)
def test_other_items_are_unchanged(item: str) -> None:
    assert canonical_shape_item(item) == item
