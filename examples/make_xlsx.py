"""Regenerate the second synthetic catalog: python examples/make_xlsx.py"""

from pathlib import Path

import openpyxl

ROWS = [
    ["Item No.", "Product", "Wholesale", "UPC", "Dept", "List Price"],
    ["00101", "Stoneware Mug", 4.95, "000000001011", "Kitchen", 12],  # cost up
    ["00102", "Enamel Kettle", 16.5, "000000001028", "Kitchen", 42],  # cost down
    ["00103", "Linen Tea Towel", 3.25, "000000001035", "Kitchen", 9.5],  # unchanged
    # 00104 is missing
    ["GL-200", "Glass Carafe 1L", 9.1, "000000002001", "Glassware", 24],  # renamed
    ["GL-201", "Tumbler Set", 11.4, "000000002018", "Glassware", 29],  # duplicated
    ["GL-201", "Tumbler Set of 6", 12.9, "000000002018", "Glassware", 32],
    ["GL-202", "Bud Vase", "TBC", "000000002025", "Glassware", 8],  # unusable cost
    ["CN-310", "Soy Candle", 5.6, "000000003107", "Home", 16],  # unchanged
    [None, "Beeswax Tapers", 4.2, "000000003114", "Home", 13],  # SKU left empty
    ["TX-400", "Wool Throw", 1075.5, "000000004005", "Textiles", 2400],  # cost up
    ["00105", "Walnut Coaster Set", 6.8, "000000001059", "Kitchen", 19],  # new
]

book = openpyxl.Workbook()
book.active.title = "Price List"
for row in ROWS:
    book.active.append(row)
book.save(Path(__file__).parent / "northwind_2026-02.xlsx")
