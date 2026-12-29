"""Drives the real windows, hidden, through the workflow a user follows."""

import shutil
import time
import tkinter as tk
from pathlib import Path

import openpyxl
import pytest

from catalog_intel.gui import app as app_module
from catalog_intel.gui.app import App
from catalog_intel.gui.table import money, visible_rows
from catalog_intel.model import CatalogError
from catalog_intel.store import Store

EXAMPLES = Path(__file__).parent.parent / "examples"
JANUARY = EXAMPLES / "northwind_2026-01.csv"
FEBRUARY = EXAMPLES / "northwind_2026-02.xlsx"
RETAIL = EXAMPLES / "retail_prices.csv"
COLUMNS = {
    "sku": "Item No.",
    "cost": "Wholesale",
    "name": "Product",
    "barcode": "UPC",
    "category": "Dept",
    "msrp": "List Price",
}


class Driver:
    def __init__(self, root, db, monkeypatch):
        self.root, self.db, self.messages = root, db, []
        self._patch = monkeypatch
        for kind in ("showerror", "showinfo"):
            monkeypatch.setattr(
                app_module.messagebox, kind, lambda _t, text, **_: self.messages.append(text)
            )
        self.app = App(root, db)
        self.settle()

    def settle(self):
        deadline = time.monotonic() + 20
        self.root.update()
        while self.app.pending:
            assert time.monotonic() < deadline, "background work did not finish"
            self.root.update()
            time.sleep(0.005)
        self.root.update()

    def pick(self, path):
        self._patch.setattr(app_module.filedialog, "askopenfilename", lambda **_: str(path))

    def add_supplier(self, name="Northwind Home"):
        self.app.add_button.invoke()
        self.app.dialog.name.set(name)
        self.app.dialog.submit()
        self.settle()

    def open_import(self, path):
        self.pick(path)
        self.app.import_button.invoke()
        self.settle()
        return self.app.dialog

    def map_columns(self, columns=COLUMNS, currency="USD"):
        dialog = self.app.dialog
        for field, column in columns.items():
            dialog.columns[field].set(column)
        dialog.currency.set(currency)
        dialog.continue_button.invoke()
        self.settle()
        return dialog

    def accept(self):
        self.app.dialog.accept_button.invoke()
        self.settle()

    def import_both(self):
        self.add_supplier()
        self.open_import(JANUARY)
        self.map_columns()
        self.accept()
        self.open_import(FEBRUARY)
        self.accept()

    def choose_retail(self, path=RETAIL, currency="USD"):
        self.pick(path)
        self.app.retail_button.invoke()
        self.settle()
        self.map_columns({"sku": "SKU", "retail_price": "Price"}, currency)

    def shown(self):
        table = self.app.table
        return [table.set(item, "sku") for item in table.get_children()]

    def filter(self, key):
        self.app.filter_view.selection_set(key)
        self.root.update()
        return self.shown()


@pytest.fixture(scope="module")
def tk_root():
    # One interpreter for the module: creating many in a process is unreliable on Windows.
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display: {exc}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def gui(tk_root, tmp_path, monkeypatch):
    monkeypatch.setattr(tk_root, "destroy", lambda: None)
    driver = Driver(tk_root, tmp_path / "gui.db", monkeypatch)
    yield driver
    driver.app.close()
    for child in tk_root.winfo_children():
        child.destroy()


def test_full_workflow(gui):
    app = gui.app
    assert "adding a supplier" in app.hint.get()
    gui.add_supplier()
    assert app.supplier.code == "northwind-home"
    assert "Import a catalog" in app.hint.get()

    # The first file has no saved mapping, so nothing is chosen yet.
    dialog = gui.open_import(JANUARY)
    assert dialog.columns["sku"].get() == "(choose a column)"
    dialog.continue_button.invoke()
    assert "Choose the column for 'SKU / item number'" in dialog.message.get()
    gui.map_columns()
    gui.accept()
    assert len(gui.shown()) == 10 and app.results.comparison.old is None

    # The second goes straight to the review, and nothing is saved before it is accepted.
    review = gui.open_import(FEBRUARY)
    assert len(review.issues.view.get_children()) == 4
    assert len(app.store.snapshots(app.supplier)) == 1
    gui.accept()
    assert len(app.store.snapshots(app.supplier)) == 2
    assert gui.filter("cost_increase") == ["00101", "TX-400"]
    assert "Choose your retail prices" in app.hint.get()

    gui.choose_retail()
    assert gui.filter("margin:below_target") == ["00101", "00103", "CN-310"]
    app.target.set("35")
    app.target_button.invoke()
    gui.settle()
    assert gui.shown() == ["CN-310"]  # the filter stays selected
    assert gui.messages == []


def test_settings_are_remembered_after_restart(gui, tk_root, monkeypatch):
    gui.import_both()
    gui.choose_retail()
    gui.app.target.set("37.5")
    gui.app.target_button.invoke()
    gui.settle()
    gui.app.close()
    for child in tk_root.winfo_children():
        child.destroy()
    gui.app = App(tk_root, gui.db)
    gui.settle()
    assert gui.app.target.get() == "37.5"
    assert gui.app.results.report is not None


def test_search_sort_and_details(gui):
    gui.import_both()
    gui.choose_retail()
    app = gui.app
    app.search.set("glass 200")
    app.show_rows()
    assert gui.shown() == ["GL-200"]
    app.table.selection_set(app.table.get_children()[0])
    gui.root.update()
    assert "Product name: Glass Carafe to Glass Carafe 1L" in app.detail.get()

    app.search.set("")
    app.sort_by("new_margin")
    assert gui.shown()[:3] == ["CN-310", "00103", "00101"]
    app.sort_by("new_margin")
    assert gui.shown()[0] == "GL-200"
    duplicated = next(r for r in app.rows if r.cells["sku"] == "GL-201")
    assert duplicated.details.count("appears 2 times") == 1


def test_unknown_values_sort_last_both_ways(gui):
    gui.import_both()
    for descending in (False, True):
        rows = visible_rows(gui.app.rows, "all", "", "cost_change", descending)
        values = [r.sort["cost_change"] for r in rows]
        known = [v for v in values if v is not None]
        assert values[: len(known)] == known and 0 < len(known) < len(values)


def test_changed_layout_reopens_the_mapping(gui, write_csv):
    gui.import_both()
    path = write_csv("Price list,,\nItem No.,Product,Net\n00101,Mug,5\n", "march.csv")
    dialog = gui.open_import(path)
    assert dialog.preview.table.headers == ("Price list",)
    dialog.header_row.set("2")
    dialog.read_button.invoke()
    gui.settle()
    # Columns that still exist are filled in from the saved mapping; the lost one is not guessed.
    assert dialog.columns["sku"].get() == "Item No."
    assert dialog.columns["cost"].get() == "(choose a column)"
    assert "'Wholesale' (Wholesale cost)" in dialog.message.get()
    dialog.columns["cost"].set("Net")
    dialog.continue_button.invoke()
    gui.settle()
    gui.accept()
    saved = gui.app.store.profile(gui.app.supplier)
    assert (saved.fields["cost"], saved.header_row) == ("Net", 2)
    assert gui.app.store.snapshot(1).mapped_fields[0] == "barcode"  # history keeps its own


def test_workbook_with_several_sheets(gui, write_xlsx):
    rows = [["Item No.", "Wholesale"], ["007", 2]]
    path = write_xlsx(rows, extra_sheets={"Old": rows})
    gui.add_supplier()
    dialog = gui.open_import(path)
    assert "several sheets" in dialog.message.get()
    dialog.sheet.set("Old")
    dialog.read_file()
    gui.settle()
    gui.map_columns({"sku": "Item No.", "cost": "Wholesale"})
    gui.accept()
    assert gui.shown() == ["007"]


def test_problems_are_explained_and_nothing_is_saved(gui, write_csv):
    app = gui.app
    gui.add_supplier()
    gui.open_import(JANUARY)
    gui.map_columns(COLUMNS | {"cost": "Product", "name": "(not used)"})
    assert "No row has a usable cost" in gui.messages.pop()
    assert app.store.snapshots(app.supplier) == []

    gui.open_import(JANUARY)
    gui.map_columns()
    gui.accept()
    gui.open_import(JANUARY)
    gui.accept()
    assert "already imported as snapshot 1" in gui.messages.pop()

    gui.choose_retail(currency="CAD")
    assert "in CAD but the catalog is in USD" in gui.messages.pop()
    assert app.store.retail_settings(app.supplier) is None

    app.add_button.invoke()
    app.dialog.name.set("Northwind Home")
    app.dialog.submit()
    assert "already exists" in app.dialog.message.get()


def test_moved_retail_file_is_reported_without_losing_the_comparison(gui, tmp_path):
    gui.import_both()
    prices = tmp_path / "prices.csv"
    shutil.copy(RETAIL, prices)
    gui.choose_retail(prices)
    prices.unlink()
    gui.app.load()
    gui.settle()
    assert "Margins are not shown. Could not read" in gui.app.hint.get()
    assert len(gui.shown()) == 11


def test_suppliers_are_kept_apart(gui):
    gui.import_both()
    gui.add_supplier("Other Co")
    assert gui.shown() == [] and gui.app.results is None
    gui.app.choose_supplier(gui.app.store.supplier("northwind-home"))
    gui.settle()
    assert len(gui.shown()) == 11


def test_export_writes_what_the_table_shows(gui, tmp_path, monkeypatch):
    path, questions, opened = tmp_path / "report.xlsx", [], []
    monkeypatch.setattr(app_module.filedialog, "asksaveasfilename", lambda **_: str(path))
    monkeypatch.setattr(
        app_module.messagebox, "askyesno", lambda _t, text, **_: questions.append(text) or True
    )
    monkeypatch.setattr(app_module.os, "startfile", opened.append, raising=False)
    assert gui.app.export_button.instate(["disabled"])
    gui.import_both()
    gui.choose_retail()
    gui.filter("margin:below_target")
    gui.app.sort_by("new_margin")
    gui.app.search.set("s")  # export must not wait for the delayed search
    gui.app.export_button.invoke()
    gui.settle()
    assert "2 products" in questions[0] and opened == [path]
    book = openpyxl.load_workbook(path)
    assert [r[0] for r in book["Products"].values] == ["SKU", "CN-310", "00101"]
    summary = {r[0]: r[1] for r in book["Summary"].values}
    assert summary["Products in this report"].endswith('Showing: All below target, search "s"')

    gui.app.search.set("nothing like this")
    gui.app.export_button.invoke()
    assert "no products to export" in gui.messages.pop()


def test_backup_and_unexpected_errors(gui, tmp_path, monkeypatch):
    gui.import_both()
    copy = tmp_path / "copy.db"
    monkeypatch.setattr(app_module.filedialog, "asksaveasfilename", lambda **_: str(copy))
    gui.app.back_up()
    gui.settle()
    assert "Backup saved" in gui.messages.pop()
    with Store(copy) as store:
        assert len(store.snapshots(store.supplier("northwind-home"))) == 2

    gui.app.run("", lambda: 1 / 0, lambda _: None)
    gui.settle()
    assert "unexpected" in gui.messages.pop()
    assert "ZeroDivisionError" in (tmp_path / "error-log.txt").read_text()
    gui.app.report(CatalogError("plain"))
    assert gui.messages.pop() == "plain"


def test_money_shows_usual_decimals_without_hiding_any():
    from decimal import Decimal as D

    assert [money(D(v), "USD") for v in ("5", "6.8", "1075.5", "0.1234", "2.5000")] == [
        "5.00",
        "6.80",
        "1,075.50",
        "0.1234",
        "2.50",
    ]
    assert money(D("1200"), "JPY") == "1,200" and money(None, "USD") == ""
