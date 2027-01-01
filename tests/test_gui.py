"""Drives the real windows, hidden, through the workflow a user follows."""

import shutil
import time
import tkinter as tk
import tkinter.font
from pathlib import Path
from tkinter import ttk

import openpyxl
import pytest

from catalog_intel.demo import NEXT_CATALOG, TIPS
from catalog_intel.gui import app as app_module
from catalog_intel.gui.app import App
from catalog_intel.gui.dialogs import Dialog
from catalog_intel.gui.table import money, visible_rows
from catalog_intel.model import CatalogError
from catalog_intel.store import Store, UnusableHistory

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
        self.questions, self.answer = [], True
        monkeypatch.setattr(
            app_module.messagebox,
            "askyesno",
            lambda _t, text, **_: self.questions.append(text) or self.answer,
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
    assert app.guide.buttons[0].cget("text") == "Add your first supplier"
    gui.add_supplier()
    assert app.supplier.code == "northwind-home"
    assert app.guide.title == "Import the first catalog from Northwind Home"
    assert app.guide.winfo_manager() and not app.results_view.winfo_manager()

    # The first file has no saved mapping, so nothing is chosen yet.
    dialog = gui.open_import(JANUARY)
    assert dialog.columns["sku"].get() == "(choose a column)"
    dialog.columns["sku"].set("Item No.")
    dialog._show_samples()
    assert dialog.samples["sku"].get() == "e.g. 00101"
    dialog.columns["sku"].set("(choose a column)")
    dialog.continue_button.invoke()
    assert "Choose the column for 'SKU / item number'" in dialog.message.get()
    gui.map_columns()
    gui.accept()
    assert len(gui.shown()) == 10 and app.results.comparison.old is None
    assert app.results_view.winfo_manager() and not app.guide.winfo_manager()

    # The second goes straight to the review, and nothing is saved before it is accepted.
    review = gui.open_import(FEBRUARY)
    assert len(review.issues.view.get_children()) == 4
    assert len(app.store.snapshots(app.supplier)) == 1
    gui.accept()
    assert len(app.store.snapshots(app.supplier)) == 2
    assert gui.filter("cost_increase") == ["00101", "TX-400"]
    assert "Choose your retail prices" in app.hint.get()

    gui.choose_retail()
    assert gui.filter("margin:below_target") == ["CN-310", "00101", "00103"]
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
    assert app.sort == ("attention", False)
    assert gui.shown()[:3] == ["CN-310", "00101", "00103"]  # the most urgent first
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


def test_choosing_the_row_with_the_column_names(gui, write_xlsx, monkeypatch):
    """As in real price lists: titles first, a case price, and the names further down."""
    title = [["Gross price list"], [None], ["Valid from January"], [None]]
    rows = [["Code", "Text", "Case price", "Case size"], ["007", "Soap", 12, 6], ["8", "Brush", 9]]
    path = write_xlsx(title + rows)
    gui.add_supplier()
    dialog = gui.open_import(path)
    shown = dialog.grid_view
    assert [shown.set(i, "row") for i in shown.get_children()] == [str(n) for n in range(1, 8)]
    monkeypatch.setattr("catalog_intel.workflow.read_file", None)  # the file is not read again
    shown.selection_set("2")
    gui.settle()
    assert "Click the row that holds the column names" in dialog.message.get()
    shown.selection_set("5")
    gui.settle()
    assert dialog.header_row.get() == "5" and dialog.message.get() == ""
    assert dialog.preview.table.headers == ("Code", "Text", "Case price", "Case size")
    gui.map_columns({"sku": "Code", "cost": "Case price", "units": "Case size"})
    gui.accept()
    costs = {r.cells["sku"]: r.cells["new_cost"] for r in gui.app.rows}
    assert costs == {"007": "2.00", "8": ""}
    assert gui.app.hint.get().endswith("divided by the units per case.")


def test_a_renamed_sheet_is_chosen_again(gui, write_xlsx):
    rows = [["Item No.", "Wholesale"], ["007", 2]]
    info = {"Info": [["Legend"]]}
    gui.add_supplier()
    dialog = gui.open_import(write_xlsx(rows, "a.xlsx", extra_sheets=info))
    dialog.sheet.set("Products")
    dialog.read_file()
    gui.settle()
    gui.map_columns({"sku": "Item No.", "cost": "Wholesale"})
    gui.accept()
    path = write_xlsx([*rows, ["008", 3]], "b.xlsx", extra_sheets=info)
    book = openpyxl.load_workbook(path)
    book["Products"].title = "Prices 2027"
    book.save(path)
    dialog = gui.open_import(path)
    assert "Sheet 'Products' was not found" in dialog.message.get()
    dialog.sheet.set("Prices 2027")
    dialog.read_file()
    gui.settle()
    assert dialog.columns["cost"].get() == "Wholesale"  # the saved columns are kept
    dialog.continue_button.invoke()
    gui.settle()
    gui.accept()
    assert sorted(gui.shown()) == ["007", "008"]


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
    assert "already imported as catalog 1" in gui.messages.pop()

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
    assert "was not found. It may have been moved" in gui.app.hint.get()
    assert len(gui.shown()) == 11


def test_suppliers_are_kept_apart(gui):
    gui.import_both()
    gui.add_supplier("Other Co")
    assert gui.shown() == [] and gui.app.results is None
    gui.app.choose_supplier(gui.app.store.supplier("northwind-home"))
    gui.settle()
    assert len(gui.shown()) == 11


def test_export_writes_what_the_table_shows(gui, tmp_path, monkeypatch):
    path, opened = tmp_path / "report.xlsx", []
    monkeypatch.setattr(app_module.filedialog, "asksaveasfilename", lambda **_: str(path))
    monkeypatch.setattr(app_module.os, "startfile", opened.append, raising=False)
    assert gui.app.export_button.instate(["disabled"])
    gui.import_both()
    gui.choose_retail()
    gui.filter("margin:below_target")
    gui.app.sort_by("new_margin")
    gui.app.search.set("s")  # export must not wait for the delayed search
    gui.app.export_button.invoke()
    gui.settle()
    assert "2 products" in gui.questions[0] and opened == [path]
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


def test_highlights_and_reasons(gui):
    gui.import_both()
    app = gui.app
    assert [c.key for c in app.cards][:2] == ["attention", "cost_increase"]
    gui.choose_retail()
    figures = {c.label.cget("text"): c.number.cget("text") for c in app.cards}
    assert figures == {
        "Needs attention": "7",
        "Newly below target": "1",
        "Sold below cost": "1",
        "Cost up": "2",
        "New": "1",
        "Not in latest file": "2",
    }
    app.choose_filter("margin:newly_below_target")
    gui.root.update()
    assert gui.shown() == ["00101"] and app.table_title.get() == "Newly below target"
    app.table.selection_set(app.table.get_children()[0])
    gui.root.update()
    assert "raise your price by 0.25, from 8.00 to 8.25" in app.detail.get()
    app.choose_filter("margin:newly_below_target")  # again: back to everything
    gui.root.update()
    assert len(gui.shown()) == 11 and app.clear_button.instate(["disabled"])
    assert "which has 10 of these 11 products" in app.hint.get()


def test_archiving_a_mistaken_import(gui, write_csv):
    app = gui.app
    gui.add_supplier("Other Co")
    other = write_csv("Item No.,Wholesale\n" + "".join(f"X{i},1\n" for i in range(9)), "other.csv")
    gui.open_import(other)
    gui.map_columns({"sku": "Item No.", "cost": "Wholesale"})
    assert app.dialog.warnings == []
    gui.accept()
    gui.import_both()

    gui.open_import(other)  # chosen while Northwind is selected
    gui.map_columns(
        {"sku": "Item No.", "cost": "Wholesale"}
        | dict.fromkeys(("name", "barcode", "category", "msrp"), "(not used)")
    )
    assert len(app.dialog.warnings) == 3 and "Other Co" in app.dialog.warnings[0]
    assert app.dialog.accept_button.cget("text") == "Import anyway"
    gui.accept()
    assert app.results.comparison.new.source_name == "other.csv"

    app.history_button.invoke()
    history = app.dialog
    assert history.change_button.instate(["disabled"])
    history.view.selection_set("4")
    gui.root.update()
    gui.answer = False
    history.change_button.invoke()
    assert "Nothing is deleted" in gui.questions.pop()
    assert len(app.snapshots) == 3
    gui.answer = True
    history.change_button.invoke()
    gui.settle()
    assert app.results.comparison.new.source_name == "northwind_2026-02.xlsx"
    assert len(gui.shown()) == 11
    assert history.view.set("4", "status") == "Archived"
    assert history.change_button.cget("text") == "Bring back"
    history.change_button.invoke()
    gui.settle()
    assert app.results.comparison.new.source_name == "other.csv"


def test_catalogs_in_another_currency_do_not_block_the_results(gui, write_csv):
    gui.add_supplier()
    for name, currency in (("a.csv", "USD"), ("b.csv", "CAD")):
        gui.open_import(write_csv(f"S,C\nA,1\nB,{len(name)}\n{name},1\n", name))
        if currency == "CAD":
            gui.app.dialog.change_button.invoke()
            gui.settle()
        gui.map_columns({"sku": "S", "cost": "C"}, currency)
        gui.accept()
    assert gui.messages == []
    assert gui.app.results.comparison.old is None
    assert gui.app.results.comparison.new.currency == "CAD"


def test_shopify_prices(gui):
    demo = EXAMPLES / "demo"
    gui.add_supplier("Harbor & Pine")
    gui.open_import(demo / "harbor-pine_2026-12.xlsx")
    gui.map_columns({"sku": "Item Number", "cost": "Your Cost"})
    gui.accept()
    gui.pick(demo / "juniper-lane_shopify_products.csv")
    gui.app.retail_button.invoke()
    gui.settle()
    dialog = gui.app.dialog
    assert dialog.columns["sku"].get() == "(choose a column)"  # offered, not assumed
    dialog.preset_button.invoke()
    assert (dialog.columns["sku"].get(), dialog.columns["retail_price"].get()) == ("SKU", "Price")
    assert "does not say the currency" in dialog.message.get()
    dialog.currency.set("USD")
    dialog.continue_button.invoke()
    assert "Choose the vendor that is Harbor & Pine, or all" in dialog.message.get()
    assert dialog.vendors == ("Harbor & Pine", "Juniper Lane")
    dialog.vendor.set("(all vendors)")
    dialog.continue_button.invoke()
    gui.settle()
    assert gui.messages == []
    report = gui.app.results.report
    assert report.retail.picture_rows == 1
    assert report.unmatched_retail_skus == ("00440", "HM-530", "JL-CARD-01")
    assert dialog.winfo_exists() == 0

    # The choice is offered again, and can be narrowed to the supplier.
    gui.app.retail_button.invoke()
    gui.settle()
    assert gui.app.dialog.vendor.get() == "(all vendors)"
    gui.app.dialog.vendor.set("Harbor & Pine")
    gui.app.dialog.continue_button.invoke()
    gui.settle()
    assert "Only the vendor Harbor & Pine is used" in gui.app.hint.get()
    assert "JL-CARD-01" not in gui.app.results.report.unmatched_retail_skus


def test_partial_deliveries_and_wrong_order_are_pointed_out(gui, write_csv):
    def goods(count, cost):
        return "Item No.,Wholesale\n" + "".join(f"P{i},{cost}\n" for i in range(count))

    gui.add_supplier()
    gui.open_import(write_csv(goods(40, 12), "december.csv"))
    gui.map_columns({"sku": "Item No.", "cost": "Wholesale"})
    gui.accept()
    assert not gui.app.caution.winfo_manager()
    dialog = gui.open_import(write_csv(goods(10, 10), "september.csv"))
    assert "30 of the 40 products in the last catalog" in dialog.warnings[0]
    gui.accept()
    assert "30 of 40 earlier products are not in it" in gui.app.caution.cget("text")
    assert gui.app.caution.winfo_manager()

    # September was the older one after all.
    gui.app.history_button.invoke()
    history = gui.app.dialog
    history.view.selection_set("2")
    gui.root.update()
    assert history.newer_button.instate(["disabled"])
    history.older_button.invoke()
    gui.settle()
    assert history.view.get_children() == ("1", "2")
    assert history.older_button.instate(["disabled"])
    assert "september" in gui.app.old_label.get() and "december" in gui.app.new_label.get()
    assert len(gui.filter("cost_increase")) == 10
    assert "The earlier file may be incomplete" in gui.app.caution.cget("text")


def test_wide_files_do_not_widen_the_window(gui, write_csv):
    gui.add_supplier()
    dialog = gui.open_import(write_csv(",".join(f"Column {i}" for i in range(80)) + "\n1,2\n"))
    dialog.update_idletasks()
    assert dialog.winfo_reqwidth() < dialog.px(1100)
    dialog.destroy()


def test_restoring_a_backup(gui, tmp_path, monkeypatch):
    app = gui.app
    gui.import_both()
    backup = tmp_path / "backup.db"
    with Store(gui.db) as store:
        store.backup(backup)
    gui.add_supplier("Added later")

    gui.pick(JANUARY)
    app.restore()
    gui.settle()
    assert "not a catalog history backup" in gui.messages.pop() and gui.questions == []

    gui.pick(backup)
    gui.answer = False
    app.restore()
    gui.settle()
    assert "In the backup: 2 catalogs from Northwind Home" in gui.questions.pop()
    assert len(app.suppliers) == 2
    gui.answer = True
    app.restore()
    gui.settle()
    assert [s.name for s in app.suppliers] == ["Northwind Home"] and len(gui.shown()) == 11
    assert "gui-before-restore-" in gui.messages.pop()
    with Store(next(tmp_path.glob("gui-before-restore-*.db"))) as kept:
        assert len(kept.suppliers()) == 2


def test_demonstration_is_separate_from_the_merchants_history(gui):
    app = gui.app
    app.guide.buttons[1].invoke()
    gui.settle()
    assert len(gui.shown()) == 37 and app.results.report is not None
    assert app.results.retail_problem is None
    app.close_demo()
    gui.settle()
    assert app.db_path == gui.db and app.suppliers == []
    assert app.guide.title == "See what changed in your supplier's price list"
    app.open_demo()  # opening it again starts afresh
    gui.settle()
    assert len(app.suppliers) == 1


def test_demonstration_steps(gui):
    app = gui.app
    app.open_demo()
    gui.settle()
    assert "step 1 of 6" in app.tip_title.get() and app.last_tip_button.instate(["disabled"])
    font = tk.font.nametofont("TkDefaultFont", root=gui.root)
    for tip in TIPS:
        assert app.tip_text.get() == tip
        assert font.measure(tip) < 2 * 0.9 * app.px(700)  # two lines in the smallest window
        app.next_tip_button.invoke()
    assert "step 6 of 6" in app.tip_title.get() and app.next_tip_button.instate(["disabled"])
    # The live part: the saved columns are used, so the review comes at once.
    dialog = gui.open_import(EXAMPLES / "demo" / NEXT_CATALOG)
    assert dialog.warnings == [] and dialog.accept_button.cget("text") == "Import"
    gui.accept()
    assert len(app.snapshots) == 3 and gui.messages == []
    app.close_demo()
    gui.settle()
    app.open_demo()
    gui.settle()
    assert "step 1 of 6" in app.tip_title.get() and len(app.snapshots) == 2


def test_margins_stay_in_view_when_the_window_is_narrow(gui):
    table = gui.app.table
    total = {}
    for width in (900, 990, 1300):
        gui.app._fit_columns(gui.app.px(width))
        total[width] = sum(table.column(c, "width") for c in table.cget("columns"))
    assert total[990] <= gui.app.px(990) and total[1300] <= gui.app.px(1300)
    assert total[900] < total[990]  # at the narrowest, the table scrolls


def test_supplier_names(gui):
    app = gui.app
    gui.add_supplier("Café Ñ")
    gui.add_supplier("日本")
    gui.add_supplier("日本 2")
    assert {s.code for s in app.suppliers} == {"caf", "supplier", "2"}
    app.rename_supplier()
    app.dialog.name.set("Café Ñ")
    app.dialog.submit()
    assert "already exists" in app.dialog.message.get()
    app.dialog.name.set("Nihon")
    app.dialog.submit()
    gui.settle()
    assert app.supplier.name == "Nihon" and app.supplier_name.get() == "Nihon"


def test_enter_presses_the_focused_button_or_the_default(gui):
    dialog = Dialog(gui.root, "Test")
    dialog.transient("")  # shown by itself: keys only reach a visible window
    dialog.deiconify()
    pressed = []
    main, cancel = dialog.buttons(
        ("Import", lambda: pressed.append("main")), ("Cancel", lambda: pressed.append("cancel"))
    )
    entry = ttk.Entry(dialog.body)
    entry.pack()
    assert str(main.cget("default")) == "active"

    def press(widget):
        dialog.update()
        widget.focus_force()
        widget.event_generate("<Return>")
        dialog.update()

    press(entry)
    press(cancel)
    dialog.set_default(None)
    press(entry)
    press(main)
    assert pressed == ["main", "cancel", "main"]


def test_damaged_history_is_kept_when_a_backup_replaces_it(tmp_path):
    good, damaged = tmp_path / "good.db", tmp_path / "live.db"
    with Store(good) as store:
        store.add_supplier("acme", "Acme")
    damaged.write_bytes(b"SQLite format 3\0" + b"broken" * 400)
    with pytest.raises(UnusableHistory):
        Store(damaged)
    aside = app_module.replace_damaged(damaged, good)
    assert b"broken" in aside.read_bytes()
    with Store(damaged) as store:
        assert store.supplier("acme").name == "Acme"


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
