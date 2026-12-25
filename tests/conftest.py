import openpyxl
import pytest

from catalog_intel.mapping import Mapping


@pytest.fixture
def mapping():
    return Mapping(fields={"sku": "SKU", "cost": "Cost", "name": "Name"}, currency="USD")


@pytest.fixture
def write_csv(tmp_path):
    def write(text, name="catalog.csv", encoding="utf-8"):
        path = tmp_path / name
        path.write_bytes(text.encode(encoding))
        return path

    return write


@pytest.fixture
def write_xlsx(tmp_path):
    def write(rows, name="catalog.xlsx", formats=None, extra_sheets=None):
        book = openpyxl.Workbook()
        book.active.title = "Products"
        for row in rows:
            book.active.append(row)
        for ref, number_format in (formats or {}).items():
            book.active[ref].number_format = number_format
        for title, sheet_rows in (extra_sheets or {}).items():
            sheet = book.create_sheet(title)
            for row in sheet_rows:
                sheet.append(row)
        path = tmp_path / name
        book.save(path)
        return path

    return write
