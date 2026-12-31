from dataclasses import replace

import openpyxl
import pytest

from catalog_intel.ingest import read_table
from catalog_intel.model import CatalogError


def texts(table):
    return [[c.text for c in row.cells] for row in table.rows]


def test_csv_preserves_text_and_source_file(write_csv, mapping):
    path = write_csv("SKU,Name,Cost\r\n00123,Mug,4.50\r\n")
    before = path.read_bytes()
    table = read_table(path, mapping)
    assert table.headers == ("SKU", "Name", "Cost")
    assert texts(table) == [["00123", "Mug", "4.50"]]
    assert path.read_bytes() == before


def test_csv_row_numbers_survive_blank_lines_and_multiline_cells(write_csv, mapping):
    table = read_table(write_csv('SKU,Name,Cost\nA,"two\nlines",1\n\nB,x,2\n'), mapping)
    assert [r.number for r in table.rows] == [2, 5]
    assert table.blank_rows == 1


@pytest.mark.parametrize("delimiter", [";", "\t", "|"])
def test_csv_delimiter_detected(write_csv, mapping, delimiter):
    text = "SKU,Name,Cost\nA,Mug,1\n".replace(",", delimiter)
    assert texts(read_table(write_csv(text), mapping)) == [["A", "Mug", "1"]]


def test_csv_unclear_delimiter_needs_a_choice(write_csv, mapping):
    path = write_csv("SKU;Name;Cost, net\nA;Mug;1\n")
    with pytest.raises(CatalogError, match="separator .* unclear"):
        read_table(path, mapping)
    assert read_table(path, replace(mapping, delimiter=";")).headers[2] == "Cost, net"


def test_csv_encodings(write_csv, mapping):
    text = "SKU,Name,Cost\nA,Café,1\n"
    for encoding in ("utf-8", "utf-8-sig", "utf-16"):
        table = read_table(write_csv(text, encoding=encoding), mapping)
        assert texts(table)[0][1] == "Café" and not table.issues
    table = read_table(write_csv(text, encoding="cp1252"), mapping)
    assert texts(table)[0][1] == "Café"
    assert [i.code for i in table.issues] == ["encoding"]


def test_csv_unclosed_quote_does_not_swallow_rows(write_csv, mapping):
    with pytest.raises(CatalogError, match="broken quoting in the row starting on line 3"):
        read_table(write_csv('SKU,Name,Cost\nA,x,1\nB,"oops,2\nC,x,3\n'), mapping)


def test_header_row_can_be_below_a_title(write_csv, mapping):
    path = write_csv("Acme price list\n\nSKU,Name,Cost\nA,Mug,1\n")
    table = read_table(path, replace(mapping, header_row=3))
    assert table.headers[0] == "SKU" and table.rows[0].number == 4


def test_xlsx_leading_zeros_and_float_noise(write_xlsx, mapping):
    path = write_xlsx(
        [["SKU", "Name", "Cost"], ["00123", "Text", 4.5], [123, "Formatted", 0.1 + 0.2]],
        formats={"A3": "00000"},
    )
    before = path.read_bytes()
    assert texts(read_table(path, mapping)) == [
        ["00123", "Text", "4.5"],
        ["00123", "Formatted", "0.3"],
    ]
    assert path.read_bytes() == before


def test_xlsx_formula_without_result_is_not_blank(write_xlsx, mapping):
    table = read_table(write_xlsx([["SKU", "Name", "Cost"], ["A", "x", "=1+1"]]), mapping)
    assert table.rows[0].cells[2].kind == "formula"


def test_xlsx_several_sheets_need_a_choice(write_xlsx, mapping):
    rows = [["SKU", "Name", "Cost"], ["A", "x", 1]]
    path = write_xlsx(rows, extra_sheets={"Old": rows, "Empty": []})
    with pytest.raises(CatalogError, match="several sheets with data: Products, Old"):
        read_table(path, mapping)
    assert len(read_table(path, replace(mapping, sheet="Old")).rows) == 1
    with pytest.raises(CatalogError, match="Sheet 'Nope' was not found"):
        read_table(path, replace(mapping, sheet="Nope"))


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("a.csv", "", "is empty"),
        ("a.csv", "SKU,Name,Cost\n", "no product rows"),
        ("a.csv", "\nSKU,Name,Cost\nA,b,1", "No column headers"),
        ("a.xls", "x", "not a supported file type"),
        ("a.xlsx", "not a zip", "could not be opened"),
    ],
)
def test_unusable_files(write_csv, mapping, name, content, message):
    with pytest.raises(CatalogError, match=message):
        read_table(write_csv(content, name), mapping)


def test_chart_sheets_and_long_cells_are_not_a_problem(tmp_path, write_csv, mapping):
    book = openpyxl.Workbook()
    for row in (["SKU", "Name", "Cost"], ["A", "x", 1]):
        book.active.append(row)
    book.create_chartsheet("Chart")
    book.save(tmp_path / "chart.xlsx")
    assert texts(read_table(tmp_path / "chart.xlsx", mapping)) == [["A", "x", "1"]]

    table = read_table(write_csv(f"SKU,Name,Cost\nA,{'x' * 200_000},1\nB,y,2\n"), mapping)
    assert [r.cells[0].text for r in table.rows] == ["A", "B"]


def test_missing_file(tmp_path, mapping):
    with pytest.raises(CatalogError, match="was not found. It may have been moved"):
        read_table(tmp_path / "none.csv", mapping)
