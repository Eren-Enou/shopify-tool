import json
from dataclasses import replace
from decimal import Decimal

import pytest

from catalog_intel.compare import Change, compare
from catalog_intel.model import CatalogError, CatalogRecord, Snapshot, Supplier

ACME = Supplier(1, "acme", "Acme")


def snap(id, *rows, supplier=ACME, currency="USD", mapped=("sku", "cost", "name")):
    records = tuple(
        CatalogRecord(n, sku, None if cost is None else Decimal(cost), *rest)
        for n, (sku, cost, *rest) in enumerate(rows, start=2)
    )
    return Snapshot(id, supplier, "t", "f.csv", "h", currency, mapped, len(records), records)


def kinds(result):
    return {c.sku: c.change.value for c in result.changes}


def test_every_change_type():
    result = compare(
        snap(1, ("up", "1"), ("down", "2"), ("same", "3.0"), ("gone", "4"), ("info", "5", "Old")),
        snap(2, ("up", "1.1"), ("down", "1"), ("same", "3.00"), ("added", "4"), ("info", "5", "N")),
    )
    assert kinds(result) == {
        "up": "cost_increase",
        "down": "cost_decrease",
        "same": "unchanged",
        "gone": "missing",
        "added": "new",
        "info": "info_changed",
    }
    up = result.of(Change.COST_INCREASE)[0]
    assert up.cost_difference == Decimal("0.1")
    assert up.cost_change_percent == Decimal("10.00")


@pytest.mark.parametrize(("old", "new"), [("0", "5"), ("5", "0"), ("0", "0")])
def test_a_cost_of_zero_is_not_a_price_change(old, new):
    change = compare(snap(1, ("a", old)), snap(2, ("a", new))).changes[0]
    assert change.change is Change.NEEDS_REVIEW and "cost of zero" in change.notes[0]
    assert change.cost_difference is None and change.cost_change_percent is None


def test_files_with_gaps_are_recognized():
    def items(*numbers):
        return [(f"P{i}", "2") for i in numbers]

    full = snap(1, *items(*range(40)))
    for left, incomplete in ((40, False), (31, False), (30, True), (5, True)):
        result = compare(full, snap(2, *items(*range(left))))
        assert (result.latest_incomplete, result.earlier_incomplete) == (incomplete, False)
        missing = result.of(Change.MISSING)
        assert len(missing) == 40 - left and all(c.in_doubt == incomplete for c in missing)
        back = compare(snap(2, *items(*range(left))), snap(3, *items(*range(40))))
        assert (back.latest_incomplete, back.earlier_incomplete) == (False, incomplete)
    # A handful of products says nothing about a file.
    assert not compare(snap(1, *items(1, 2, 3, 4)), snap(2, *items(1))).latest_incomplete


def test_duplicates_are_never_compared():
    result = compare(
        snap(1, ("a", "1"), ("b", "1"), ("b", "2"), ("c", "1"), ("c", "1")),
        snap(2, ("a", "1"), ("a", "9"), ("b", "1"), ("d", "1"), ("d", "2")),
    )
    assert kinds(result) == {"a": "needs_review", "b": "needs_review", "c": "missing", "d": "new"}
    assert all(c.cost_difference is None and c.notes for c in result.changes)
    assert [(p.snapshot_id, p.sku, p.rows) for p in result.identifier_problems] == [
        (1, "b", (3, 4)),
        (1, "c", (5, 6)),
        (2, "a", (2, 3)),
        (2, "d", (5, 6)),
    ]


def test_unusable_cost_is_not_missing():
    result = compare(snap(1, ("a", "1")), snap(2, ("a", None)))
    assert kinds(result) == {"a": "needs_review"}


def test_invalid_identifiers_are_listed():
    result = compare(snap(1, ("a", "1")), snap(2, ("a", "1"), (None, "2")))
    assert kinds(result) == {"a": "unchanged"}
    problem = result.identifier_problems[0]
    assert (problem.snapshot_id, problem.kind, problem.rows) == (2, "invalid", (3,))


def test_lost_leading_zeros_are_pointed_out_but_not_merged():
    result = compare(snap(1, ("00123", "1")), snap(2, ("123", "1")))
    assert kinds(result) == {"00123": "missing", "123": "new"}
    assert all("may be the same product" in c.notes[0] for c in result.changes)


def test_newly_mapped_column_is_not_a_change():
    old = snap(1, ("a", "1"), mapped=("sku", "cost"))
    assert kinds(compare(old, snap(2, ("a", "1", "Named")))) == {"a": "unchanged"}


def test_incomparable_snapshots():
    old = snap(1, ("a", "1"))
    with pytest.raises(CatalogError, match="same supplier"):
        compare(old, snap(2, ("a", "1"), supplier=Supplier(2, "b", "B")))
    with pytest.raises(CatalogError, match="different currencies"):
        compare(old, snap(2, ("a", "1"), currency="CAD"))
    with pytest.raises(CatalogError, match="two different"):
        compare(old, replace(old))


def test_dict_form_is_json_and_exact():
    old, new = snap(1, ("a", "0.10", "Old")), snap(2, ("a", "0.30", "New"))
    data = json.loads(json.dumps(compare(old, new).to_dict()))
    change = data["changes"][0]
    assert change["cost_difference"] == "0.20"
    assert change["changed_fields"] == {"name": {"old": "Old", "new": "New"}}
    assert data["counts"]["cost_increase"] == 1
