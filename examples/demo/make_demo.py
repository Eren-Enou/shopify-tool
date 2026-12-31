"""Regenerate the demonstration files: python examples/demo/make_demo.py

Every company, product and price here is made up. The story: Juniper Lane, a small shop, gets a new
price list from its supplier Harbor & Pine. Candles quietly went up by about a quarter, linens by a
few percent, and two products the shop sells are gone. A third list, for January, is there to be
imported during the demonstration. It corrects December's mistakes and raises throws and rugs.
"""

import csv
from pathlib import Path

import openpyxl

HERE = Path(__file__).parent
COLUMNS = ["Item Number", "Description", "Department", "UPC", "Your Cost"]

# SKU, name, department, September cost, December cost, shop price (None: not sold by the shop).
# A cost of None means the product is not on that list.
PRODUCTS = [
    ("00412", "Stoneware Mug, Sand", "Kitchen", "6.20", "6.20", "14.00"),
    ("00413", "Stoneware Mug, Slate", "Kitchen", "6.20", "6.20", "14.00"),
    ("00418", "Stoneware Bowl, Small", "Kitchen", "7.80", "7.80", "18.00"),
    ("00419", "Stoneware Bowl, Large", "Kitchen", "13.50", "13.50", "32.00"),
    ("00427", "Oak Serving Board", "Kitchen", "19.75", "18.90", "44.00"),
    ("00431", "Walnut Salad Servers", "Kitchen", "11.40", "11.40", "26.00"),
    ("00440", "Enamel Kettle, Cream", "Kitchen", "27.00", None, "58.00"),
    ("00445", "Glass Storage Jar, 1 L", "Kitchen", "5.10", "5.35", "12.00"),
    ("00446", "Glass Storage Jar, 2 L", "Kitchen", "7.25", "7.60", "16.00"),
    ("00460", "Cast Iron Trivet", "Kitchen", "8.30", "8.30", None),
    ("CD-101", "Soy Candle, Cedar", "Candles", "7.90", "9.95", "16.00"),
    ("CD-102", "Soy Candle, Fig", "Candles", "7.90", "9.95", "16.00"),
    ("CD-103", "Soy Candle, Sea Salt", "Candles", "7.90", "9.95", "16.00"),
    ("CD-110", "Beeswax Tapers, Pair", "Candles", "5.60", "7.10", "11.00"),
    ("CD-115", "Tealights, Box of 24", "Candles", "4.40", "5.50", "5.25"),
    ("CD-120", "Pillar Candle, Ivory", "Candles", "9.20", "11.60", "24.00"),
    ("LN-200", "Linen Tea Towel, Natural", "Linens", "6.90", "7.25", "12.00"),
    ("LN-201", "Linen Tea Towel, Rust", "Linens", "6.90", "7.25", "12.00"),
    ("LN-210", "Linen Apron", "Linens", "18.40", "19.30", "38.00"),
    ("LN-215", "Linen Napkins, Set of 4", "Linens", "15.50", "16.25", "29.00"),
    ("LN-220", "Table Runner, Natural", "Linens", "14.20", "14.90", "34.00"),
    ("LN-230", "Waffle Hand Towel", "Linens", "6.10", "6.40", "14.00"),
    ("TX-300", "Wool Throw, Oat", "Textiles", "48.00", "48.00", "98.00"),
    ("TX-301", "Wool Throw, Moss", "Textiles", "48.00", "48.00", "98.00"),
    ("TX-310", "Cotton Cushion Cover", "Textiles", "11.90", "11.20", "26.00"),
    ("TX-320", "Jute Rug, 60 x 90", "Textiles", "21.00", "21.00", "39.00"),
    ("HM-500", "Brass Hook", "Home", "3.80", "3.80", "9.00"),
    ("HM-501", "Brass Hook, Double", "Home", "5.40", "5.40", "13.00"),
    ("HM-510", "Ceramic Bud Vase", "Home", "6.75", "6.75", "15.00"),
    ("HM-511", "Ceramic Vase, Tall", "Home", "16.80", "TBC", "38.00"),
    ("HM-520", "Seagrass Basket, Small", "Home", "9.60", "9.60", "22.00"),
    ("HM-521", "Seagrass Basket, Large", "Home", "17.30", "17.30", "39.00"),
    ("HM-530", "Wall Mirror, Round", "Home", "39.00", None, "85.00"),
    ("HM-540", "Match Bottle", "Home", "4.95", "4.95", None),
    ("CD-130", "Soy Candle, Winter Pine", "Candles", None, "9.95", None),
    ("HM-550", "Paper Star Lantern", "Home", None, "8.20", None),
    ("LN-240", "Linen Stocking", "Linens", None, "12.40", None),
]
# Listed twice at different costs in December, so the app must not pick one.
REPEATED = ("HM-520", "Seagrass Basket, Small (new weave)", "Home", "10.40")

# What the January list has instead of the December cost.
JANUARY = {
    "HM-511": "17.40",
    "HM-520": "10.40",
    "TX-300": "54.00",
    "TX-301": "54.00",
    "TX-320": "23.90",
}

SHOPIFY = (
    "Title,URL handle,Description,Vendor,Type,Published on online store,Status,SKU,Option1 name,"
    "Option1 value,Price,Compare-at price,Charge tax,Inventory quantity,Requires shipping,"
    "Product image URL,Image position"
).split(",")


def upc(number: int) -> str:
    digits = f"0{number:010d}"
    check = -(3 * sum(map(int, digits[::2])) + sum(map(int, digits[1::2]))) % 10
    return f"{digits}{check}"


def supplier_rows(column: int) -> list[list[str]]:
    rows = [COLUMNS]
    for number, product in enumerate(PRODUCTS, start=9910001):
        if product[column] is not None:
            rows.append([*product[:3], upc(number), product[column]])
            if column == 4 and product[0] == REPEATED[0]:
                rows.append([*REPEATED[:3], upc(number), REPEATED[3]])
    return rows


def january_rows() -> list[list[str]]:
    repeated = supplier_rows(4)
    rows = [row for row in repeated if row[1] != REPEATED[1]]
    return [[*row[:4], JANUARY.get(row[0], row[4])] for row in rows]


def write_csv(name: str, rows: list[list[str]]) -> None:
    with (HERE / name).open("w", encoding="utf-8", newline="") as file:
        csv.writer(file, lineterminator="\n").writerows(rows)


def shopify_rows() -> list[list[str]]:
    def row(**values: str) -> list[str]:
        names = {name.replace(" ", "_").replace("-", "_"): name for name in SHOPIFY}
        by_name = {names[key]: value for key, value in values.items()}
        return [by_name.get(name, "") for name in SHOPIFY]

    def product(title, sku, price, vendor="Harbor & Pine", kind="Home", **more):
        handle = "-".join("".join(c if c.isalnum() else " " for c in title.lower()).split())
        return row(
            Title=title,
            URL_handle=handle,
            Vendor=vendor,
            Type=kind,
            Published_on_online_store="TRUE",
            Status="active",
            SKU=sku,
            Option1_name="Title",
            Option1_value="Default Title",
            Price=price,
            Charge_tax="TRUE",
            Inventory_quantity="12",
            Requires_shipping="TRUE",
            **more,
        )

    rows = [SHOPIFY]
    for sku, name, kind, _, _, price in PRODUCTS:
        if price is not None:
            rows.append(product(name, sku, price, kind=kind))
            if sku == "TX-300":  # a second picture of the product above
                rows.append(row(URL_handle=rows[-1][1], Image_position="2"))
    rows.append(product("Gift Wrapping", "", "4.00", vendor="Juniper Lane"))
    rows.append(product("Letterpress Card, Fern", "JL-CARD-01", "5.50", vendor="Juniper Lane"))
    return rows


def main() -> None:
    write_csv("harbor-pine_2026-09.csv", supplier_rows(3))
    write_csv("harbor-pine_2027-01.csv", january_rows())
    write_csv("juniper-lane_shopify_products.csv", shopify_rows())

    book = openpyxl.Workbook()
    book.active.title = "Price List"
    for number, row in enumerate(supplier_rows(4)):
        cost = row[4] if number == 0 or not row[4][0].isdigit() else float(row[4])
        book.active.append([*row[:4], cost])
    for column, width in zip("ABCDE", (14, 36, 14, 16, 12), strict=True):
        book.active.column_dimensions[column].width = width
    for (cell,) in book.active["E2:E99"]:
        cell.number_format = "0.00"
    book.save(HERE / "harbor-pine_2026-12.xlsx")


if __name__ == "__main__":
    main()
