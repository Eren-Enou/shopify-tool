"""Main window."""

from __future__ import annotations

import argparse
import gc
import os
import queue
import sqlite3
import sys
import tkinter as tk
import tkinter.font
import traceback
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from ..export_report import write_report
from ..ingest import SourceTable, read_table
from ..mapping import Mapping, RetailMapping
from ..model import CatalogError, NormalizedCatalog, Snapshot, Supplier
from ..normalize import normalize
from ..pricing import parse_target_margin
from ..retail import read_retail_prices
from ..store import RetailSettings, Store
from ..workflow import Results, load_results
from .dialogs import MappingDialog, ProblemsDialog, ReviewDialog, SupplierDialog
from .table import ALL, COLUMNS, Row, build_filters, build_rows, visible_rows

APP_NAME = "Supplier Catalog Intelligence"
FILE_TYPES = [("Catalog files", "*.xlsx *.csv"), ("All files", "*.*")]
NO_EARLIER = "(none)"
DEFAULT_TARGET = "40"


class App:
    def __init__(self, root: tk.Tk, db_path: Path) -> None:
        self.root, self.db_path = root, db_path
        self.store = Store(db_path)
        # One worker thread: tasks run in order, each with its own database connection.
        self._worker = ThreadPoolExecutor(max_workers=1)
        self._finished: queue.SimpleQueue = queue.SimpleQueue()
        self._callbacks: deque[Callable[[object], None]] = deque()
        self.pending = 0
        self._filter = ALL
        self._load_number = 0
        self._search_timer: str | None = None

        self.suppliers: list[Supplier] = []
        self.supplier: Supplier | None = None
        self.snapshots: list[Snapshot] = []
        self.results: Results | None = None
        self.rows: list[Row] = []
        self.sort: tuple[str, bool] = ("sku", False)

        self.supplier_name, self.old_label, self.new_label = (tk.StringVar() for _ in range(3))
        self.target, self.search = tk.StringVar(value=DEFAULT_TARGET), tk.StringVar()
        self.hint, self.status, self.detail = (tk.StringVar() for _ in range(3))

        root.title(APP_NAME)
        root.report_callback_exception = lambda _type, exc, _tb: self.report(exc)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._styles()
        self._menu()
        self._toolbar()
        self._status_bar()
        self._results_area()
        self.search.trace_add("write", self._search_changed)
        self._poll()
        self.refresh_suppliers()

    # --- construction ---------------------------------------------------------------------

    def _styles(self) -> None:
        style = ttk.Style(self.root)
        style.configure("Heading.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("Error.TLabel", foreground="#a4262c")
        line = tk.font.nametofont("TkDefaultFont").metrics("linespace")
        style.configure("Treeview", rowheight=line + 8)

    def _menu(self) -> None:
        self.root.option_add("*tearOff", False)
        bar = tk.Menu(self.root)
        file = tk.Menu(bar)
        file.add_command(label="Add supplier...", command=self.add_supplier)
        file.add_command(label="Import catalog...", command=self.import_catalog)
        file.add_command(label="Your retail prices...", command=self.choose_retail)
        file.add_separator()
        file.add_command(label="Export to Excel...", command=self.export)
        file.add_command(label="Back up history...", command=self.back_up)
        file.add_separator()
        file.add_command(label="Exit", command=self.close)
        bar.add_cascade(label="File", menu=file)
        help_menu = tk.Menu(bar)
        help_menu.add_command(label="How margins are calculated", command=self.explain_margins)
        bar.add_cascade(label="Help", menu=help_menu)
        self.root.configure(menu=bar)

    def _toolbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(12, 10, 12, 4))
        bar.pack(fill="x")
        ttk.Label(bar, text="Supplier").pack(side="left")
        self.supplier_box = ttk.Combobox(
            bar, textvariable=self.supplier_name, state="readonly", width=28
        )
        self.supplier_box.bind("<<ComboboxSelected>>", lambda _: self._supplier_chosen())
        self.supplier_box.pack(side="left", padx=(6, 6))
        self.add_button = ttk.Button(bar, text="Add supplier...", command=self.add_supplier)
        self.add_button.pack(side="left")
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=12)
        self.import_button = ttk.Button(bar, text="Import catalog...", command=self.import_catalog)
        self.import_button.pack(side="left")
        self.retail_button = ttk.Button(
            bar, text="Your retail prices...", command=self.choose_retail
        )
        self.retail_button.pack(side="left", padx=6)
        ttk.Label(bar, text="Target gross margin").pack(side="left", padx=(12, 6))
        self.target_entry = ttk.Entry(bar, textvariable=self.target, width=6, justify="right")
        self.target_entry.bind("<Return>", lambda _: self.apply_target())
        self.target_entry.pack(side="left")
        ttk.Label(bar, text="%").pack(side="left", padx=(2, 6))
        self.target_button = ttk.Button(bar, text="Apply", command=self.apply_target, width=7)
        self.target_button.pack(side="left")

        second = ttk.Frame(self.root, padding=(12, 4, 12, 8))
        second.pack(fill="x")
        ttk.Label(second, text="Compare").pack(side="left")
        self.old_box = ttk.Combobox(second, textvariable=self.old_label, state="readonly", width=40)
        self.old_box.pack(side="left", padx=6)
        ttk.Label(second, text="with").pack(side="left")
        self.new_box = ttk.Combobox(second, textvariable=self.new_label, state="readonly", width=40)
        self.new_box.pack(side="left", padx=6)
        for box in (self.old_box, self.new_box):
            box.bind("<<ComboboxSelected>>", lambda _: self._snapshots_chosen())
        self.search_entry = ttk.Entry(second, textvariable=self.search, width=24)
        self.search_entry.pack(side="right")
        ttk.Label(second, text="Search SKU or product").pack(side="right", padx=6)

        ttk.Label(self.root, textvariable=self.hint, padding=(12, 0, 12, 8)).pack(fill="x")

    def _status_bar(self) -> None:
        bar = ttk.Frame(self.root, padding=(12, 6))
        bar.pack(side="bottom", fill="x")
        ttk.Label(bar, textvariable=self.status).pack(side="left")
        self.problems_button = ttk.Button(bar, text="Problems", command=self.show_problems)
        self.problems_button.pack(side="right")
        self.export_button = ttk.Button(bar, text="Export to Excel...", command=self.export)
        self.export_button.pack(side="right", padx=8)

    def _results_area(self) -> None:
        # A fixed height, so that the table does not move when another product is selected.
        below = ttk.Frame(self.root, padding=(12, 8, 12, 0))
        below.pack(side="bottom", fill="x")
        detail = tk.Text(
            below,
            height=6,
            wrap="word",
            relief="flat",
            font="TkDefaultFont",
            background=ttk.Style(self.root).lookup("TFrame", "background"),
            state="disabled",
        )
        detail_scroll = ttk.Scrollbar(below, command=detail.yview)
        detail.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side="right", fill="y")
        detail.pack(fill="x")

        def show_detail(*_: object) -> None:
            detail.configure(state="normal")
            detail.replace("1.0", "end", self.detail.get())
            detail.configure(state="disabled")

        self.detail.trace_add("write", show_detail)
        area = ttk.Frame(self.root, padding=(12, 0))
        area.pack(fill="both", expand=True)

        self.filter_view = ttk.Treeview(area, show="tree", selectmode="browse")
        self.filter_view.column("#0", width=185, stretch=False)
        self.filter_view.tag_configure("section", font=("Segoe UI", 9, "bold"))
        self.filter_view.bind("<<TreeviewSelect>>", lambda _: self._filter_chosen())
        self.filter_view.pack(side="left", fill="y", padx=(0, 10))

        frame = ttk.Frame(area)
        frame.pack(side="left", fill="both", expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.table = ttk.Treeview(
            frame, columns=[c.key for c in COLUMNS], show="headings", selectmode="browse"
        )
        vertical = ttk.Scrollbar(frame, command=self.table.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.table.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        for c in COLUMNS:
            anchor = "e" if c.numeric else "w"
            self.table.heading(
                c.key, text=c.heading, anchor=anchor, command=lambda key=c.key: self.sort_by(key)
            )
            self.table.column(
                c.key, width=c.width, minwidth=50, anchor=anchor, stretch=c.key == "name"
            )
        self.table.tag_configure("attention", foreground="#a4262c")
        self.table.bind("<<TreeviewSelect>>", lambda _: self._show_detail())

    # --- background work ------------------------------------------------------------------

    def run(self, label: str, work: Callable[[], object], done: Callable[[object], None]) -> None:
        """Run `work` off the interface thread, then `done` with its result on it.

        Tk objects must never be freed on the worker thread: Tk waits for the main thread there,
        which can freeze the application. So `work` must not refer to widgets, `done` stays on
        this thread, and garbage collection pauses while the worker is busy.
        """
        gc.disable()
        self.pending += 1
        self._callbacks.append(done)
        self.status.set(label)
        self._update_controls()

        def task() -> None:
            try:
                result, error = work(), None
            except BaseException as exc:
                result, error = None, exc
            self._finished.put((result, error))

        self._worker.submit(task)

    def _poll(self) -> None:
        try:
            while True:
                result, error = self._finished.get_nowait()
                done = self._callbacks.popleft()
                self.pending -= 1
                if not self.pending:
                    gc.enable()
                    self._show_status()
                self._update_controls()
                try:
                    if error is not None:
                        raise error
                    done(result)
                except Exception as exc:
                    self.report(exc)
        except queue.Empty:
            pass
        self._poll_timer = self.root.after(40, self._poll)

    def report(self, exc: BaseException) -> None:
        if isinstance(exc, CatalogError):
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        log = self.db_path.with_name("error-log.txt")
        try:
            with log.open("a", encoding="utf-8") as file:
                file.write(f"{datetime.now().isoformat(timespec='seconds')}\n")
                file.write("".join(traceback.format_exception(exc)) + "\n")
            where = f"Details were written to:\n{log}"
        except OSError:
            where = str(exc)
        what = (
            "The catalog history could not be read or written."
            if isinstance(exc, sqlite3.Error)
            else "Something unexpected went wrong."
        )
        messagebox.showerror(APP_NAME, f"{what}\n\n{where}", parent=self.root)

    def _update_controls(self) -> None:
        idle = not self.pending
        chosen = idle and self.supplier is not None

        def enable(widget, on: bool) -> None:
            widget.state(["!disabled" if on else "disabled"])

        enable(self.supplier_box, idle and bool(self.suppliers))
        enable(self.add_button, idle)
        enable(self.import_button, chosen)
        for widget in (self.retail_button, self.target_entry, self.target_button):
            enable(widget, chosen and bool(self.snapshots))
        for box in (self.old_box, self.new_box):
            enable(box, chosen and len(self.snapshots) > 1)
        enable(self.problems_button, self.results is not None)
        enable(self.export_button, idle and self.results is not None)

    # --- suppliers and snapshots ----------------------------------------------------------

    def refresh_suppliers(self, choose: Supplier | None = None) -> None:
        self.suppliers = sorted(self.store.suppliers(), key=lambda s: s.name.casefold())
        names = [s.name for s in self.suppliers]
        self.supplier_box.configure(
            values=[
                s.name if names.count(s.name) == 1 else f"{s.name} ({s.code})"
                for s in self.suppliers
            ]
        )
        if choose is None and self.suppliers:
            choose = self.suppliers[0]
        self.choose_supplier(choose)

    def _supplier_chosen(self) -> None:
        self.supplier_box.selection_clear()
        self.choose_supplier(self.suppliers[self.supplier_box.current()])

    def choose_supplier(self, supplier: Supplier | None) -> None:
        self.supplier = supplier
        if supplier:
            self.supplier_box.current(self.suppliers.index(supplier))
            settings = self.store.retail_settings(supplier)
            target = f"{settings.target_margin * 100:f}" if settings else DEFAULT_TARGET
            self.target.set(target.rstrip("0").rstrip(".") if "." in target else target)
        self.refresh_snapshots()

    def refresh_snapshots(self) -> None:
        self.snapshots = self.store.snapshots(self.supplier) if self.supplier else []
        labels = [_snapshot_label(s) for s in self.snapshots]
        self.new_box.configure(values=labels)
        self.old_box.configure(values=[NO_EARLIER, *labels])
        self.new_label.set(labels[-1] if labels else "")
        self.old_label.set(labels[-2] if len(labels) > 1 else NO_EARLIER if labels else "")
        self.load()

    def _snapshots_chosen(self) -> None:
        self.old_box.selection_clear()
        self.new_box.selection_clear()
        self.load()

    def load(self) -> None:
        """Show the chosen snapshots, with margins when retail prices are set up."""
        self._load_number += 1
        number = self._load_number
        supplier = self.supplier
        self._show_results(None)
        if not supplier or not self.snapshots:
            return
        labels = [_snapshot_label(s) for s in self.snapshots]
        new = self.snapshots[labels.index(self.new_label.get())].id
        old = None
        if self.old_label.get() != NO_EARLIER:
            old = self.snapshots[labels.index(self.old_label.get())].id

        def work() -> tuple[Results, list[Row]]:
            with Store(self.db_path) as store:
                results = load_results(store, supplier, old, new)
            return results, build_rows(results)

        def done(loaded: tuple[Results, list[Row]]) -> None:
            if number == self._load_number:  # otherwise another choice was made meanwhile
                self._show_results(*loaded)

        self.run("Comparing catalogs...", work, done)

    def add_supplier(self) -> None:
        def add(code: str, name: str) -> None:
            self.refresh_suppliers(self.store.add_supplier(code, name))

        self.dialog = SupplierDialog(self.root, add)

    # --- importing ------------------------------------------------------------------------

    def import_catalog(self) -> None:
        if not self.supplier:
            messagebox.showinfo(APP_NAME, "Add a supplier first.", parent=self.root)
            return
        path = self._ask_file(f"Choose a catalog from {self.supplier.name}")
        if not path:
            return
        supplier = self.supplier
        saved = self.store.profile(supplier)

        def review(mapping: Mapping, table: SourceTable) -> None:
            def done(catalog: NormalizedCatalog) -> None:
                self._review_import(supplier, path, mapping, table, catalog)

            self.run("Checking the catalog...", lambda: normalize(table, mapping), done)

        self._map_columns(path, saved, review)

    def _review_import(self, supplier, path, mapping, table, catalog) -> None:
        def save() -> None:
            def work() -> None:
                with Store(self.db_path) as store:
                    store.add_snapshot(supplier, table.source_name, table.sha256, mapping, catalog)
                    store.save_profile(supplier, mapping)

            def done(_: object) -> None:
                if self.supplier == supplier:
                    self.refresh_snapshots()

            self.run("Saving the catalog...", work, done)

        def change() -> None:
            self.dialog = MappingDialog(
                self.root,
                self.run,
                path,
                Mapping,
                mapping,
                lambda m, t: self.run(
                    "Checking the catalog...",
                    lambda: normalize(t, m),
                    lambda c: self._review_import(supplier, path, m, t, c),
                ),
            )

        self.dialog = ReviewDialog(
            self.root,
            f"{path.name} for {supplier.name}",
            f"{len(catalog.records):,} rows with prices in {mapping.currency}.",
            catalog.issues,
            ("Import", save),
            change,
        )

    def _map_columns(self, path, saved, done) -> None:
        """Use the saved mapping if it fits the file; otherwise ask."""

        def ask() -> None:
            self.dialog = MappingDialog(self.root, self.run, path, Mapping, saved, done)

        if saved is None:
            ask()
            return

        def work() -> SourceTable | None:
            try:
                table = read_table(path, saved)
                saved.resolve(table.headers)
                return table
            except CatalogError:
                return None  # the dialog reads the file again and shows what is wrong

        self.run("Reading the file...", work, lambda t: done(saved, t) if t else ask())

    # --- retail prices --------------------------------------------------------------------

    def choose_retail(self) -> None:
        if not self.supplier or not self.snapshots:
            messagebox.showinfo(APP_NAME, "Import a catalog first.", parent=self.root)
            return
        target = parse_target_margin(self.target.get())
        path = self._ask_file(f"Choose the file with your prices for {self.supplier.name} products")
        if not path:
            return
        supplier = self.supplier
        currency = self.snapshots[-1].currency
        settings = self.store.retail_settings(supplier)

        def done(mapping: RetailMapping, _: SourceTable) -> None:
            def work() -> None:
                # Refuse unusable prices or the wrong currency before remembering this file.
                read_retail_prices(path, mapping, supplier)
                if mapping.currency != currency:
                    raise CatalogError(
                        f"Your prices are in {mapping.currency} but the catalog is in {currency}, "
                        "so margins cannot be calculated."
                    )

            def save(_: object) -> None:
                new = RetailSettings(mapping, str(path), target)
                self.store.save_retail_settings(supplier, new)
                if self.supplier == supplier:
                    self.load()

            self.run("Checking your prices...", work, save)

        # Always shown, filled in from last time, so that a wrong choice can be corrected.
        saved = settings.mapping if settings else None
        self.dialog = MappingDialog(self.root, self.run, path, RetailMapping, saved, done)

    def apply_target(self) -> None:
        target = parse_target_margin(self.target.get())
        settings = self.store.retail_settings(self.supplier) if self.supplier else None
        if settings is None:
            messagebox.showinfo(
                APP_NAME, "Choose your retail prices to calculate margins.", parent=self.root
            )
            return
        self.store.save_retail_settings(self.supplier, replace(settings, target_margin=target))
        self.load()

    # --- results --------------------------------------------------------------------------

    def _show_results(self, results: Results | None, rows: list[Row] | None = None) -> None:
        self.results, self.rows = results, rows or []
        view = self.filter_view
        view.delete(*view.get_children())
        if results:
            changes, margins = build_filters(self.rows, results)
            for title, filters in (("Catalog changes", changes), ("Gross margin", margins)):
                if filters:
                    section = view.insert("", "end", text=title, open=True, tags="section")
                    for f in filters:
                        view.insert(section, "end", iid=f.key, text=f"{f.label}  ({f.count:,})")
            view.selection_set(self._filter if view.exists(self._filter) else ALL)
        self.show_rows()
        self._show_hint()
        self._update_controls()

    def _filter_chosen(self) -> None:
        if self.filter_view.selection():  # empty while results reload; keep the choice then
            self._filter = self.current_filter()
            self.show_rows()

    def current_filter(self) -> str:
        chosen = self.filter_view.selection()
        # Section titles are not filters.
        return chosen[0] if chosen and self.filter_view.parent(chosen[0]) else ALL

    def _search_changed(self, *_: object) -> None:
        if self._search_timer:
            self.root.after_cancel(self._search_timer)
        self._search_timer = self.root.after(250, self.show_rows)

    def visible(self) -> list[Row]:
        key, descending = self.sort
        return visible_rows(self.rows, self.current_filter(), self.search.get(), key, descending)

    def show_rows(self) -> None:
        key, descending = self.sort
        shown = self.visible()
        self.table.delete(*self.table.get_children())
        for row in shown:
            attention = "margin:below_target" in row.filters or "needs_review" in row.filters
            self.table.insert(
                "",
                "end",
                iid=str(row.key),
                values=[row.cells[c.key] for c in COLUMNS],
                tags=("attention",) if attention else (),
            )
        for c in COLUMNS:
            arrow = (" \u25bc" if descending else " \u25b2") if c.key == key else ""
            self.table.heading(c.key, text=c.heading + arrow)
        self.shown = len(shown)
        self._show_status()
        self._show_detail()

    def sort_by(self, key: str) -> None:
        current, descending = self.sort
        self.sort = (key, not descending if key == current else False)
        self.show_rows()

    def _show_detail(self) -> None:
        chosen = self.table.selection()
        self.detail.set(self.rows[int(chosen[0])].details if chosen else "")

    def _show_status(self) -> None:
        if self.pending:
            return
        if not self.results:
            self.status.set("")
            return
        problems = len(self.results.catalog_issues)
        if self.results.report:
            problems += len(self.results.report.retail.issues)
        self.problems_button.configure(text=f"Problems ({problems:,})")
        self.status.set(f"Showing {self.shown:,} of {len(self.rows):,} products")

    def _show_hint(self) -> None:
        if not self.suppliers:
            hint = "Start by adding a supplier."
        elif not self.snapshots:
            hint = f"Import a catalog from {self.supplier.name} (CSV or Excel) to begin."
        elif not self.results:
            hint = ""
        elif self.results.retail_problem:
            hint = f"Margins are not shown. {self.results.retail_problem}"
        elif not self.results.report:
            hint = "Choose your retail prices to see gross margins."
        else:
            retail = self.results.report.retail
            hint = f"Margins use your prices from {retail.source_name} ({retail.currency})."
            if self.results.comparison.old:
                hint += " Old margins use the same prices with the earlier cost."
        self.hint.set(hint)

    def show_problems(self) -> None:
        if not self.results:
            return
        new = self.results.comparison.new
        sections = [(f"Catalog: {new.source_name}", self.results.catalog_issues)]
        if self.results.report:
            retail = self.results.report.retail
            sections.append((f"Your prices: {retail.source_name}", retail.issues))
        self.dialog = ProblemsDialog(self.root, sections)

    def export(self) -> None:
        """Save the products the table is showing, in the same order."""
        results = self.results
        if not results:
            messagebox.showinfo(APP_NAME, "Import a catalog first.", parent=self.root)
            return
        skus = [row.cells["sku"] for row in self.visible()]
        if not skus:
            raise CatalogError("There are no products to export. Choose another filter or search.")
        filters = [f for group in build_filters(self.rows, results) for f in group]
        showing = next(f.label for f in filters if f.key == self.current_filter())
        if search := self.search.get().strip():
            showing += f', search "{search}"'
        supplier = results.comparison.new.supplier
        name = filedialog.asksaveasfilename(
            parent=self.root,
            title=f"Export {len(skus):,} products",
            initialfile=f"{supplier.code}-report-{datetime.now():%Y-%m-%d}.xlsx",
            defaultextension=".xlsx",
            filetypes=[("Excel workbook", "*.xlsx")],
        )
        if not name:
            return
        path = Path(name)
        settings = self.store.retail_settings(supplier)
        sources = [Path(settings.path)] if settings else []

        def done(_: object) -> None:
            question = f"Report with {len(skus):,} products saved to:\n{path}\n\nOpen it now?"
            if messagebox.askyesno(APP_NAME, question, parent=self.root):
                try:
                    os.startfile(path)
                except OSError as exc:
                    raise CatalogError(
                        "The report was saved, but Windows could not open it. Is there a program "
                        "for Excel files on this computer?"
                    ) from exc

        self.run(
            "Writing the report...",
            lambda: write_report(path, results, skus, showing, sources),
            done,
        )

    # --- other ----------------------------------------------------------------------------

    def _ask_file(self, title: str) -> Path | None:
        name = filedialog.askopenfilename(parent=self.root, title=title, filetypes=FILE_TYPES)
        return Path(name) if name else None

    def back_up(self) -> None:
        name = filedialog.asksaveasfilename(
            parent=self.root,
            title="Back up catalog history",
            initialfile=f"catalog-history-{datetime.now():%Y-%m-%d}.db",
            defaultextension=".db",
            filetypes=[("Catalog history", "*.db")],
        )
        if not name:
            return
        path = Path(name)

        def work() -> None:
            with Store(self.db_path) as store:
                store.backup(path)

        def done(_: object) -> None:
            messagebox.showinfo(APP_NAME, f"Backup saved to:\n{path}", parent=self.root)

        self.run("Backing up...", work, done)

    def explain_margins(self) -> None:
        messagebox.showinfo(
            APP_NAME,
            "Gross profit = your retail price - wholesale cost\n"
            "Gross margin = gross profit / your retail price\n\n"
            "Shipping, transaction fees, taxes, overhead and other expenses are not included, "
            "so this is not net profit.\n\n"
            "Old and new margins both use your current retail price. The difference shows only "
            "what the supplier's cost change does to your margin.\n\n"
            "'Price for target' is the lowest price that reaches your target margin.",
            parent=self.root,
        )

    def close(self) -> None:
        self.root.after_cancel(self._poll_timer)
        self._worker.shutdown(wait=True)  # let an import in progress finish saving
        gc.enable()
        self.store.close()
        self.root.destroy()


def _snapshot_label(snapshot: Snapshot) -> str:
    when = datetime.fromisoformat(snapshot.imported_at).astimezone()
    return f"{snapshot.id}: {when:%Y-%m-%d} {snapshot.source_name}"


def default_db_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    folder = Path(base) / "CatalogIntel" if base else Path.home() / ".catalog-intel"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "catalogs.db"


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--db", type=Path, help="catalog history file")
    args = parser.parse_args()
    if sys.platform == "win32":
        import ctypes

        # Without this, Windows stretches the window and text looks blurry on scaled screens.
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    root.geometry("1280x760")
    root.minsize(960, 560)
    try:
        App(root, args.db or default_db_path())
    except (CatalogError, OSError) as exc:
        root.withdraw()
        messagebox.showerror(APP_NAME, str(exc))
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
