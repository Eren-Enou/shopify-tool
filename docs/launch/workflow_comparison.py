"""Compares the application with the same work done by formulas in a spreadsheet.

    python docs/launch/workflow_comparison.py [path of LibreOffice's soffice.exe]

Everything is made up and comes from a fixed random seed. Both sides get the same three files. The
right answers are worked out separately, from the changes that were put into the files. Results and
the limits of this method are described in workflow-comparison.md.
"""

import csv
import random
import subprocess
import sys
import tempfile
import time
from decimal import ROUND_CEILING, Decimal
from fractions import Fraction
from pathlib import Path

import openpyxl

from catalog_intel.export_report import write_report
from catalog_intel.ingest import read_table
from catalog_intel.mapping import Mapping, RetailMapping
from catalog_intel.normalize import normalize
from catalog_intel.store import RetailSettings, Store
from catalog_intel.workflow import import_warnings, load_results

TARGET = Decimal("0.4")
PRODUCTS, SOLD = 2000, 400
HEADER = ["Code", "Product", "Case price", "Case size"]
TITLE = [["Alder Trading price list"], ["Prices per case"], []]


def make_files(folder: Path):
    """A price list in two versions, the shop's prices, and the right answers."""
    random.seed(20261231)
    before, after, prices = [], [], []
    truth = {"newly": {}, "gone": set(), "check": set()}
    sold = set(random.sample(range(PRODUCTS), SOLD))
    for n in range(PRODUCTS):
        sku, units = f"AT-{n:04}", random.choice((1, 4, 6, 12))
        old = Decimal(random.randint(200, 3000)) / 100 * units
        event = random.choices(
            ("same", "up", "down", "gone", "text", "twice", "no size"),
            (800, 130, 20, 15, 10, 15, 10),
        )[0]
        factor = {"up": random.choice(("1.05", "1.12", "1.25")), "down": "0.95"}.get(event, "1")
        new = (old * Decimal(factor)).quantize(Decimal("0.01"))
        before.append([sku, f"Product {n}", float(old), units])
        row = [sku, f"Product {n}", float(new), units]
        if event == "text":
            row[2] = "on request"
        if event == "no size":
            row[3] = None
        if event != "gone":
            after.append(row)
        if event == "twice":  # listed again with another price
            after.append([sku, f"Product {n}", float(new + units), units])
        if n not in sold:
            continue
        price = (old / units * Decimal(random.choice(("1.5", "1.7", "1.8", "2.2")))).quantize(
            Decimal("0.01")
        )
        prices.append([sku, float(price)])
        if event == "gone":
            truth["gone"].add(sku)
        elif event in ("text", "twice", "no size"):
            truth["check"].add(sku)
        else:
            was, now = Fraction(old) / units, Fraction(new) / units
            floor = Fraction(price) * (1 - Fraction(TARGET))
            if now > floor >= was:
                lowest = now / (1 - Fraction(TARGET)) * 100
                truth["newly"][sku] = Decimal(-(-lowest.numerator // lowest.denominator)) / 100
    random.shuffle(after)
    for name, rows in (("before", before), ("after", after)):
        book = openpyxl.Workbook(write_only=True)
        sheet = book.create_sheet("Prices")
        for row in [*TITLE, HEADER, *rows]:
            sheet.append(row)
        book.save(folder / f"{name}.xlsx")
    with open(folder / "prices.csv", "w", newline="") as file:
        csv.writer(file).writerows([["SKU", "Price"], *prices])
    return before, after, prices, truth


def with_the_application(folder: Path):
    mapping = Mapping(
        {"sku": "Code", "name": "Product", "cost": "Case price", "units": "Case size"},
        "USD",
        header_row=4,
    )
    with Store(folder / "history.db") as store:
        supplier = store.add_supplier("alder", "Alder Trading")
        for name in ("before", "after"):
            start = time.perf_counter()
            table = read_table(folder / f"{name}.xlsx", mapping)
            catalog = normalize(table, mapping)
            import_warnings(store, supplier, table.sha256, mapping, catalog)
            store.add_snapshot(supplier, name, table.sha256, mapping, catalog)
            settings = RetailMapping({"sku": "SKU", "retail_price": "Price"}, "USD")
            path = str(folder / "prices.csv")
            store.save_retail_settings(supplier, RetailSettings(settings, path, TARGET))
            results = load_results(store, supplier)
            shown = time.perf_counter() - start
    start = time.perf_counter()
    skus = [p.product.sku for p in results.report.products if p.in_retail_file]
    write_report(folder / "report.xlsx", results, skus, "Products you sell")
    exported = time.perf_counter() - start
    sold = [p for p in results.report.products if p.in_retail_file]
    return {
        "newly": {p.product.sku: p.minimum_retail_price for p in sold if p.newly_below_target},
        "gone": {p.product.sku for p in sold if p.product.change.value == "missing"},
        "check": {p.product.sku for p in sold if p.product.change.value == "needs_review"},
        "seconds": (shown, exported),
    }


def with_formulas(folder: Path, before, after, prices, office: Path):
    """Exact lookups on the unit cost, as someone who knows spreadsheets would write them."""
    book = openpyxl.Workbook()
    shop = book.active
    shop.title = "Shop"
    old, new = book.create_sheet("Old"), book.create_sheet("New")
    for sheet, rows in ((old, before), (new, after)):
        sheet.append([*HEADER, "Unit cost"])
        for number, row in enumerate(rows, start=2):
            sheet.append([*row, f"=C{number}/D{number}"])
    shop.append(["SKU", "Price", "Old cost", "New cost", "Old margin", "Margin", "Newly", "For"])
    for n, row in enumerate(prices, start=2):
        shop.append(
            [
                *row,
                f"=VLOOKUP(A{n},Old!$A:$E,5,FALSE)",
                f"=VLOOKUP(A{n},New!$A:$E,5,FALSE)",
                f"=(B{n}-C{n})/B{n}",
                f"=(B{n}-D{n})/B{n}",
                f"=AND(F{n}<0.4,E{n}>=0.4)",
                f"=ROUNDUP(D{n}/0.6,2)",
            ]
        )
    book.save(folder / "manual.xlsx")
    out = folder / "calculated"
    subprocess.run(
        [
            *(str(office), f"-env:UserInstallation={(folder / 'profile').as_uri()}", "--headless"),
            *("--convert-to", "xlsx", "--outdir", str(out), str(folder / "manual.xlsx")),
        ],
        check=True,
        capture_output=True,
        timeout=120,
    )
    sheet = openpyxl.load_workbook(out / "manual.xlsx", data_only=True)["Shop"]
    found = {"newly": {}, "gone": set(), "check": set()}
    for sku, _, _, cost, _, _, newly, lowest in sheet.iter_rows(min_row=2, values_only=True):
        if cost == "#N/A":
            found["gone"].add(sku)
        elif not isinstance(cost, int | float):
            found["check"].add(sku)
        elif newly:  # LibreOffice saves TRUE as 1
            found["newly"][sku] = Decimal(str(lowest)).quantize(Decimal("0.01"), ROUND_CEILING)
    return found


def main() -> None:
    default = r"C:\Program Files\LibreOffice\program\soffice.exe"
    office = Path(sys.argv[1] if len(sys.argv) > 1 else default)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name)
        before, after, prices, truth = make_files(folder)
        print(f"{len(before):,} products before, {len(after):,} rows after, {len(prices)} sold")
        answers = {"application": with_the_application(folder)}
        if office.exists():
            answers["formulas"] = with_formulas(folder, before, after, prices, office)
        else:
            print("LibreOffice was not found, so the formulas were not calculated.")
        for side, found in answers.items():
            print(f"\n{side}")
            for kind in ("newly", "gone", "check"):
                right, given = set(truth[kind]), set(found[kind])
                print(
                    f"  {kind:6} {len(right):3} to find: {len(right & given):3} found, "
                    f"{len(right - given)} missed, {len(given - right)} wrong"
                )
            both = truth["newly"].keys() & found["newly"].keys()
            same = sum(truth["newly"][s] == found["newly"][s] for s in both)
            print(f"  suggested prices: {same} of {len(both)} right")
            if "seconds" in found:
                shown, exported = found["seconds"]
                print(f"  computing time: {shown:.1f} s to results, {exported:.1f} s to the report")


if __name__ == "__main__":
    main()
