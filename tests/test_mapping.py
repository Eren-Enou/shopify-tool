import json

import pytest

from catalog_intel.mapping import Mapping, load_mapping
from catalog_intel.model import CatalogError


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"fields": {"sku": "SKU"}}, "must include: cost"),
        ({"fields": {"sku": "A", "cost": "B", "colour": "C"}}, "Unknown field.*colour"),
        ({"fields": {"sku": "A", "cost": "A"}}, "more than one field"),
        ({"fields": {"sku": "A", "cost": None}}, "column name"),
        ({"currency": "dollars"}, "three-letter"),
        ({"decimal_separator": "x"}, "decimal_separator"),
        ({"header_row": 0}, "header_row"),
        ({"delimiter": "::"}, "single character"),
        ({"typo": 1}, "Unknown mapping option.*typo"),
    ],
)
def test_invalid_mapping_is_explained(change, message):
    data = {"fields": {"sku": "SKU", "cost": "Cost"}, "currency": "USD"} | change
    with pytest.raises(CatalogError, match=message):
        Mapping.from_dict(data)


def test_missing_column_lists_what_was_found(mapping):
    with pytest.raises(CatalogError, match=r"did you mean 'sku'.*Columns found: sku, Cost, Name"):
        mapping.resolve(("sku", "Cost", "Name"))


def test_repeated_header_is_ambiguous(mapping):
    with pytest.raises(CatalogError, match="'Cost'.*appears 2 times"):
        mapping.resolve(("SKU", "Cost", "Name", "Cost"))


def test_repeated_unmapped_header_is_fine(mapping):
    assert mapping.resolve(("SKU", "X", "X", "Name", "Cost")) == {"sku": 0, "cost": 4, "name": 3}


def test_load_mapping_round_trip(tmp_path, mapping):
    path = tmp_path / "m.json"
    path.write_text(mapping.to_json(), encoding="utf-8")
    assert load_mapping(path) == mapping


def test_mapping_file_with_repeated_key_is_rejected(tmp_path):
    path = tmp_path / "m.json"
    path.write_text('{"currency":"USD","fields":{"sku":"A","cost":"B","cost":"C"}}')
    with pytest.raises(CatalogError, match="'cost' more than once"):
        load_mapping(path)


def test_bad_mapping_files(tmp_path):
    with pytest.raises(CatalogError, match="Could not read"):
        load_mapping(tmp_path / "none.json")
    path = tmp_path / "m.json"
    path.write_text("{oops")
    with pytest.raises(CatalogError, match="not valid JSON"):
        load_mapping(path)
    path.write_text(json.dumps([1]))
    with pytest.raises(CatalogError, match="JSON object"):
        load_mapping(path)
