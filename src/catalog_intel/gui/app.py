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

from .. import __version__, demo
from ..describe import LARGE_COST_INCREASE, UNIT_COST_NOTE, cautions
from ..export_report import write_report
from ..ingest import SourceTable, read_table
from ..mapping import Mapping, RetailMapping
from ..model import UNITS, CatalogError, NormalizedCatalog, Snapshot, Supplier
from ..normalize import normalize
from ..pricing import parse_target_margin
from ..retail import read_retail_prices
from ..store import HistorySummary, RetailSettings, Store, UnusableHistory
from ..workflow import Results, import_warnings, load_results, supplier_code
from .dialogs import HistoryDialog, MappingDialog, ProblemsDialog, ReviewDialog, SupplierDialog
from .table import (
    ALL,
    ATTENTION,
    COLUMNS,
    URGENT,
    Row,
    build_filters,
    build_rows,
    highlights,
    visible_rows,
)
from .widgets import (
    ACCENT,
    CAUTION_BACKGROUND,
    CAUTION_TEXT,
    MUTED,
    REVIEW_COLOR,
    URGENT_COLOR,
    Card,
    Guide,
    scale,
)

APP_NAME = "Supplier Catalog Intelligence"
FILE_TYPES = [("Excel and CSV files", "*.xlsx *.csv"), ("All files", "*.*")]
BACKUP_TYPES = [("Catalog history", "*.db")]
CARDS = 6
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
        self._filter = self._shown_filter = ALL
        self._load_number = 0
        self._search_timer: str | None = None

        self.suppliers: list[Supplier] = []
        self.supplier: Supplier | None = None
        self.snapshots: list[Snapshot] = []
        self.results: Results | None = None
        self.rows: list[Row] = []
        # What needs attention first, then the rest by SKU.
        self.sort: tuple[str, bool] = (ATTENTION, False)
        self._own_db: Path | None = None  # the merchant's history, while the demo is open

        self.supplier_name, self.old_label, self.new_label = (tk.StringVar() for _ in range(3))
        self.target, self.search = tk.StringVar(value=DEFAULT_TARGET), tk.StringVar()
        self.hint, self.status, self.detail = (tk.StringVar() for _ in range(3))

        self.scale = scale(root)
        root.title(APP_NAME)
        if sys.platform == "win32":
            root.iconbitmap(default=str(Path(__file__).with_name("icon.ico")))
        root.report_callback_exception = lambda _type, exc, _tb: self.report(exc)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._styles()
        self._menu()
        self._demo_banner()
        self._toolbar()
        self._status_bar()
        self.guide = Guide(root)
        self.results_view = ttk.Frame(root)
        self._comparison_bar(self.results_view)
        self._cards(self.results_view)
        self._results_area(self.results_view)
        self._shortcuts()
        self.search.trace_add("write", self._search_changed)
        self._poll()
        self.refresh_suppliers()

    # --- construction ---------------------------------------------------------------------

    def px(self, size: int) -> int:
        """A size in pixels, adjusted to the scaling of the screen."""
        return round(size * self.scale)

    def _styles(self) -> None:
        style = ttk.Style(self.root)
        style.configure("TButton", padding=(8, 3))
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Heading.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("Error.TLabel", foreground=URGENT_COLOR)
        style.configure("Muted.TLabel", foreground=MUTED)
        line = tk.font.nametofont("TkDefaultFont").metrics("linespace")
        style.configure("Treeview", rowheight=line + self.px(8))

    def _menu(self) -> None:
        self.root.option_add("*tearOff", False)
        bar = tk.Menu(self.root)
        # Entries that need a finished state: (menu, position, condition).
        self._entries: list[tuple[tk.Menu, int, Callable[[], bool]]] = []

        def menu(title: str) -> Callable[..., None]:
            made = tk.Menu(bar)
            bar.add_cascade(label=title, menu=made)

            def add(label=None, command=None, when=None, key="") -> None:
                if label is None:
                    made.add_separator()
                    return
                made.add_command(label=label, command=command, accelerator=key)
                if when:
                    self._entries.append((made, made.index("end"), when))

            return add

        def supplier() -> bool:
            return self.supplier is not None

        def mine() -> bool:
            return self._own_db is None

        add = menu("File")
        add("Import catalog...", self.import_catalog, supplier, "Ctrl+I")
        add("Your retail prices...", self.choose_retail, lambda: bool(self.snapshots))
        add("Export to Excel...", self.export, lambda: self.results is not None, "Ctrl+E")
        add()
        add("Back up all history...", self.back_up, mine)
        add("Restore from a backup...", self.restore, mine)
        add("Open the data folder", self.open_data_folder)
        add()
        add("Exit", self.close)
        add = menu("Supplier")
        add("Add supplier...", self.add_supplier, lambda: True)
        add("Rename supplier...", self.rename_supplier, supplier)
        add("Catalog history...", self.show_history, supplier)
        add = menu("Help")
        add("User guide", self.open_guide, key="F1")
        add("Open the demonstration", self.open_demo, mine)
        add("Close the demonstration", self.close_demo, lambda: not mine())
        add()
        add("What needs attention?", self.explain_attention)
        add("How margins are calculated", self.explain_margins)
        add()
        add("About", self.about)
        self.root.configure(menu=bar)

    def _shortcuts(self) -> None:
        def when_ready(action: Callable[[], None], ready: Callable[[], object]) -> Callable:
            return lambda _: action() if ready() and not self.pending else None

        bind = self.root.bind
        bind("<Control-i>", when_ready(self.import_catalog, lambda: self.supplier))
        bind("<Control-e>", when_ready(self.export, lambda: self.results))
        bind("<Control-f>", lambda _: self.search_entry.focus_set())
        bind("<F1>", lambda _: self.open_guide())

    def _demo_banner(self) -> None:
        """What to look at, step by step. It stays visible while the viewer tries each step."""
        self.banner = tk.Frame(self.root, background=ACCENT)
        self.leave_demo_button = ttk.Button(
            self.banner, text="Close the demonstration", command=self.close_demo
        )
        self.leave_demo_button.pack(side="right", padx=self.px(12), pady=self.px(8))
        self.next_tip_button = ttk.Button(
            self.banner, text="Next", command=lambda: self.show_tip(self.tip + 1), width=8
        )
        self.next_tip_button.pack(side="right", pady=self.px(8))
        self.last_tip_button = ttk.Button(
            self.banner, text="Back", command=lambda: self.show_tip(self.tip - 1), width=8
        )
        self.last_tip_button.pack(side="right", padx=self.px(8), pady=self.px(8))
        words = tk.Frame(self.banner, background=ACCENT)
        words.pack(side="left", fill="x", expand=True, padx=self.px(12), pady=self.px(6))
        self.tip = 0
        self.tip_title, self.tip_text = tk.StringVar(), tk.StringVar()
        colors = {"background": ACCENT, "foreground": "white", "anchor": "w", "justify": "left"}
        title = tk.Label(words, textvariable=self.tip_title, font=("Segoe UI", 9, "bold"), **colors)
        title.pack(fill="x")
        # Always two lines high, so that nothing moves from one step to the next.
        text = tk.Label(words, textvariable=self.tip_text, height=2, **{**colors, "anchor": "nw"})
        text.pack(fill="x")
        text.bind("<Configure>", lambda e: text.configure(wraplength=e.width - self.px(8)))

    def show_tip(self, number: int) -> None:
        self.tip = number
        self.tip_title.set(
            f"Demonstration with made-up products, step {number + 1} of {len(demo.TIPS)}"
        )
        self.tip_text.set(demo.TIPS[number])
        self.last_tip_button.state(["!disabled" if number else "disabled"])
        last = number == len(demo.TIPS) - 1
        self.next_tip_button.state(["disabled" if last else "!disabled"])

    def _toolbar(self) -> None:
        bar = self.toolbar = ttk.Frame(self.root, padding=(12, 10, 12, 4))
        bar.pack(fill="x")
        ttk.Label(bar, text="Supplier").pack(side="left")
        self.supplier_box = ttk.Combobox(
            bar, textvariable=self.supplier_name, state="readonly", width=28
        )
        self.supplier_box.bind("<<ComboboxSelected>>", lambda _: self._supplier_chosen())
        self.supplier_box.pack(side="left", padx=6)

        def button(text: str, command: Callable[[], None]) -> ttk.Button:
            made = ttk.Button(bar, text=text, command=command)
            made.pack(side="left", padx=(0, 6))
            return made

        self.add_button = button("Add supplier...", self.add_supplier)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=(6, 12))
        self.import_button = button("Import catalog...", self.import_catalog)
        self.retail_button = button("Your retail prices...", self.choose_retail)
        self.history_button = button("Catalog history...", self.show_history)
        self.export_button = ttk.Button(bar, text="Export to Excel...", command=self.export)
        self.export_button.pack(side="right")

    def _comparison_bar(self, parent: ttk.Frame) -> None:
        bar = ttk.Frame(parent, padding=(12, 4, 12, 6))
        bar.pack(fill="x")
        ttk.Label(bar, text="Compare").pack(side="left")
        self.old_box = ttk.Combobox(bar, textvariable=self.old_label, state="readonly", width=38)
        self.old_box.pack(side="left", padx=6)
        ttk.Label(bar, text="with").pack(side="left")
        self.new_box = ttk.Combobox(bar, textvariable=self.new_label, state="readonly", width=38)
        self.new_box.pack(side="left", padx=6)
        for box in (self.old_box, self.new_box):
            box.bind("<<ComboboxSelected>>", lambda _: self._snapshots_chosen())
        self.target_button = ttk.Button(bar, text="Apply", command=self.apply_target, width=7)
        self.target_button.pack(side="right")
        ttk.Label(bar, text="%").pack(side="right", padx=(2, 6))
        self.target_entry = ttk.Entry(bar, textvariable=self.target, width=6, justify="right")
        self.target_entry.bind("<Return>", lambda _: self.apply_target())
        self.target_entry.pack(side="right")
        ttk.Label(bar, text="Target gross margin").pack(side="right", padx=6)
        self.hint_text = ttk.Label(parent, textvariable=self.hint, padding=(12, 0, 12, 8))
        self.hint_text.pack(fill="x")
        # What could make the results as a whole misleading. Only shown when there is something.
        self.caution = tk.Label(
            parent,
            background=CAUTION_BACKGROUND,
            foreground=CAUTION_TEXT,
            justify="left",
            anchor="w",
            padx=self.px(10),
            pady=self.px(7),
        )
        self.caution.bind(
            "<Configure>",
            lambda event: self.caution.configure(wraplength=event.width - self.px(24)),
        )

    def _cards(self, parent: ttk.Frame) -> None:
        bar = self.cards_bar = ttk.Frame(parent, padding=(12, 0, 12, 10))
        bar.pack(fill="x")
        self.cards = []
        for column in range(CARDS):
            bar.columnconfigure(column, weight=1, uniform="card")
            card = Card(bar, self.choose_filter)
            card.grid(row=0, column=column, sticky="ew", padx=(0 if not column else 8, 0))
            self.cards.append(card)

    def _status_bar(self) -> None:
        bar = ttk.Frame(self.root, padding=(12, 6))
        bar.pack(side="bottom", fill="x")
        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=self.px(120))
        self.status_text = ttk.Label(bar, textvariable=self.status)
        self.status_text.pack(side="left")
        self.problems_button = ttk.Button(
            bar, text="Problems in the files", command=self.show_problems
        )
        self.problems_button.pack(side="right")

    def _results_area(self, parent: ttk.Frame) -> None:
        # A fixed height, so that the table does not move when another product is selected.
        below = ttk.Frame(parent, padding=(12, 8, 12, 0))
        below.pack(side="bottom", fill="x")
        detail = tk.Text(
            below,
            height=7,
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
        area = ttk.Frame(parent, padding=(12, 0))
        area.pack(fill="both", expand=True)

        self.filter_view = ttk.Treeview(area, show="tree", selectmode="browse")
        self.filter_view.column("#0", width=self.px(185), stretch=False)
        self.filter_view.tag_configure("section", font=("Segoe UI", 9, "bold"))
        self.filter_view.bind("<<TreeviewSelect>>", lambda _: self._filter_chosen())
        self.filter_view.pack(side="left", fill="y", padx=(0, 10))

        frame = ttk.Frame(area)
        frame.pack(side="left", fill="both", expand=True)
        frame.rowconfigure(1, weight=1)
        frame.columnconfigure(0, weight=1)
        above = ttk.Frame(frame)
        above.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.table_title = tk.StringVar()
        ttk.Label(above, textvariable=self.table_title, style="Heading.TLabel").pack(side="left")
        self.clear_button = ttk.Button(above, text="Show all", command=self.show_all)
        self.clear_button.pack(side="right", padx=(6, 0))
        self.search_entry = ttk.Entry(above, textvariable=self.search, width=26)
        self.search_entry.pack(side="right")
        ttk.Label(above, text="Search SKU or product").pack(side="right", padx=6)

        self.table = ttk.Treeview(
            frame, columns=[c.key for c in COLUMNS], show="headings", selectmode="browse"
        )
        vertical = ttk.Scrollbar(frame, command=self.table.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.table.grid(row=1, column=0, sticky="nsew")
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal.grid(row=2, column=0, sticky="ew")
        for c in COLUMNS:
            anchor = "e" if c.numeric else "w"
            self.table.heading(
                c.key, text=c.heading, anchor=anchor, command=lambda key=c.key: self.sort_by(key)
            )
            self.table.column(
                c.key,
                width=self.px(c.width),
                minwidth=self.px(50),
                anchor=anchor,
                stretch=False,
            )
        self.table.bind("<Configure>", lambda event: self._fit_columns(event.width))
        self.table.tag_configure(URGENT, foreground=URGENT_COLOR)
        self.table.tag_configure(ATTENTION, foreground=REVIEW_COLOR)
        self.table.bind("<<TreeviewSelect>>", lambda _: self._show_detail())
        self.nothing = ttk.Label(
            self.table, text="No products match.", background="white", style="Muted.TLabel"
        )

    def _fit_columns(self, width: int) -> None:
        """Let the two text columns take what is left, so that the margins stay in view."""
        spare = width - self.px(sum(c.width for c in COLUMNS)) - self.px(4)
        for c in COLUMNS:
            if c.narrowest:
                share = c.width / sum(o.width for o in COLUMNS if o.narrowest)
                wanted = self.px(c.width) + int(spare * share)
                self.table.column(c.key, width=max(self.px(c.narrowest), wanted))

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
        self.progress.pack(side="left", padx=(0, 8), before=self.status_text)
        self.progress.start(15)
        self.root.configure(cursor="watch")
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
                    self.progress.stop()
                    self.progress.pack_forget()
                    self.root.configure(cursor="")
                    self._show_status()
                self._update_controls()
                try:
                    if error is not None:
                        raise error
                    done(result)
                except Exception as exc:
                    self.report(exc)
                self._reveal_results()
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
            "The catalog history could not be read or written. If this keeps happening, close "
            "other windows of this application, or use File > Restore from a backup."
            if isinstance(exc, sqlite3.Error)
            else "Something unexpected went wrong. Your history and files were not changed by "
            "the step that failed. Try it again, or restart the application."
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
        enable(self.history_button, chosen)
        enable(self.leave_demo_button, idle)
        for menu, position, condition in self._entries:
            state = "normal" if idle and condition() else "disabled"
            menu.entryconfigure(position, state=state)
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
        # Catalogs in different currencies cannot be compared, so the latest stands alone then.
        comparable = len(labels) > 1 and self.snapshots[-1].currency == self.snapshots[-2].currency
        self.old_label.set(labels[-2] if comparable else NO_EARLIER if labels else "")
        self._show_guide()
        self.load()

    def _reveal_results(self) -> None:
        """Drawing the results takes a moment, so they are only shown when they are filled in."""
        if self.snapshots and not self.pending and not self.results_view.winfo_manager():
            self.results_view.pack(fill="both", expand=True)

    def _show_guide(self) -> None:
        """What to do next, in place of the results, until there are any."""
        if self.snapshots:
            self.guide.pack_forget()  # the results appear once they are loaded
            return
        self.results_view.pack_forget()
        self.guide.pack(fill="both", expand=True)
        if self.supplier is None:
            self.guide.show(
                "See what changed in your supplier's price list",
                [
                    "1.  Add a supplier.",
                    "2.  Import their price list, as an Excel or CSV file. Import the previous one "
                    "first if you still have it, so that there is something to compare with.",
                    "3.  Choose the file with your own prices. A Shopify product export works.",
                    "You then see which costs went up, which products no longer reach your target "
                    "margin, and what to charge instead.",
                    "Everything stays on this computer. Your files are only read, never changed.",
                ],
                [
                    ("Add your first supplier", self.add_supplier),
                    ("Try it with made-up products", self.open_demo),
                ],
            )
            return
        name = self.supplier.name
        archived = self.store.snapshots(self.supplier, archived=True)
        lines = [
            f"Choose a price list you received from {name}, as an Excel (.xlsx) or CSV file.",
            "If you have several, start with the oldest. Each one you add is kept, and the latest "
            "two are compared.",
            "You can check everything before it is saved.",
        ]
        actions = [("Import catalog...", self.import_catalog)]
        if archived:
            lines.append(f"Archived catalogs from {name}: {len(archived)}.")
            actions.append(("Catalog history...", self.show_history))
        self.guide.show(f"Import the first catalog from {name}", lines, actions)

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
        def add(name: str) -> None:
            self._refuse_known_name(name)
            code = supplier_code(name, {s.code for s in self.suppliers})
            self.refresh_suppliers(self.store.add_supplier(code, name))

        self.dialog = SupplierDialog(self.root, "Add supplier", add)

    def rename_supplier(self) -> None:
        supplier = self.supplier
        if supplier is None:
            return

        def rename(name: str) -> None:
            self._refuse_known_name(name, supplier)
            self.refresh_suppliers(self.store.rename_supplier(supplier, name))

        self.dialog = SupplierDialog(self.root, "Rename supplier", rename, supplier.name)

    def _refuse_known_name(self, name: str, but: Supplier | None = None) -> None:
        known = {s.name.casefold() for s in self.suppliers if s != but}
        if name.strip().casefold() in known:
            raise CatalogError(f"A supplier named '{name.strip()}' already exists.")

    def show_history(self) -> None:
        supplier = self.supplier
        if supplier is None:
            return

        def change(snapshot: Snapshot, window: tk.Misc) -> bool:
            if snapshot.archived_at:
                self.store.unarchive_snapshot(snapshot.id)
            else:
                question = (
                    f"Archive '{snapshot.source_name}' ({snapshot.record_count:,} rows)?\n\n"
                    f"It will be left out of every comparison for {supplier.name}. Nothing is "
                    "deleted: you can bring it back here."
                )
                if not self._confirm(question, window):
                    return False
                self.store.archive_snapshot(snapshot.id)
            self.refresh_snapshots()
            return True

        def move(snapshot: Snapshot, newer: bool) -> None:
            self.store.move_snapshot(snapshot.id, newer=newer)
            self.refresh_snapshots()

        self.dialog = HistoryDialog(
            self.root,
            supplier.name,
            lambda: self.store.snapshots(supplier, archived=True),
            change,
            move,
        )

    def _confirm(self, question: str, window: tk.Misc | None = None) -> bool:
        """Ask before something consequential. Pressing Enter means no."""
        return messagebox.askyesno(
            APP_NAME, question, parent=window or self.root, icon="warning", default="no"
        )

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
            database = self.db_path

            def check() -> tuple[NormalizedCatalog, list[str]]:
                catalog = normalize(table, mapping)
                with Store(database) as store:
                    warnings = import_warnings(store, supplier, table.sha256, mapping, catalog)
                return catalog, warnings

            self.run(
                "Checking the catalog...",
                check,
                lambda found: self._review_import(supplier, path, mapping, table, review, *found),
            )

        self._map_columns(path, saved, review)

    def _review_import(self, supplier, path, mapping, table, review, catalog, warnings) -> None:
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
            self.dialog = MappingDialog(self.root, self.run, path, Mapping, mapping, review)

        summary = f"{len(catalog.records):,} rows with prices in {mapping.currency}."
        if earlier := self.store.snapshots(supplier):
            summary += (
                f" It becomes the latest catalog, after {earlier[-1].source_name}. If it is older, "
                "import it and then change the order in the catalog history."
            )
        self.dialog = ReviewDialog(
            self.root,
            f"{path.name} for {supplier.name}",
            summary,
            catalog.issues,
            warnings,
            ("Import anyway" if warnings else "Import", save),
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
        self.dialog = MappingDialog(
            self.root, self.run, path, RetailMapping, saved, done, supplier.name
        )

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
        self._labels = {}
        if results:
            changes, margins = build_filters(self.rows, results)
            self._labels = {f.key: f.label for f in (*changes, *margins)}
            self._show_cards(highlights([*changes, *margins]))
            for title, filters in (("Catalog changes", changes), ("Gross margin", margins)):
                if filters:
                    section = view.insert("", "end", text=title, open=True, tags="section")
                    for f in filters:
                        view.insert(section, "end", iid=f.key, text=f"{f.label}  ({f.count:,})")
            view.selection_set(self._filter if view.exists(self._filter) else ALL)
        self.show_rows()
        self._show_hint()
        self._update_controls()

    def _show_cards(self, filters) -> None:
        for card, f in zip(self.cards, filters, strict=False):
            urgent = f.key.startswith("margin:") or f.key == ATTENTION
            color = URGENT_COLOR if urgent else REVIEW_COLOR if "increase" in f.key else ACCENT
            card.show(f.key, f.label, f.count, color)
        for number, card in enumerate(self.cards):
            if number < len(filters):
                card.grid()
            else:
                card.grid_remove()

    def choose_filter(self, key: str) -> None:
        """Show the products of one filter. Choosing it again shows all of them."""
        if self.filter_view.exists(key):
            self.filter_view.selection_set(ALL if key == self.current_filter() else key)

    def show_all(self) -> None:
        self.search.set("")
        if self.filter_view.exists(ALL):
            self.filter_view.selection_set(ALL)

    def _filter_chosen(self) -> None:
        if self.filter_view.selection():  # empty while results reload; keep the choice then
            self._filter = self.current_filter()
            if self._filter != self._shown_filter:  # new results already show their rows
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
            tag = next((t for t in (URGENT, ATTENTION) if t in row.filters), None)
            self.table.insert(
                "",
                "end",
                iid=str(row.key),
                values=[row.cells[c.key] for c in COLUMNS],
                tags=(tag,) if tag else (),
            )
        for c in COLUMNS:
            arrow = (" \u25bc" if descending else " \u25b2") if c.key == key else ""
            self.table.heading(c.key, text=c.heading + arrow)
        self.shown = len(shown)
        chosen = self._shown_filter = self.current_filter()
        for card in self.cards:
            card.mark(card.key == chosen)
        self.table_title.set(self._labels.get(chosen, ""))
        filtered = chosen != ALL or bool(self.search.get().strip())
        self.clear_button.state(["!disabled" if filtered else "disabled"])
        if shown or not self.results:
            self.nothing.place_forget()
        else:
            self.nothing.place(relx=0.5, rely=0.4, anchor="center")
        self._show_status()
        self._show_detail()

    def sort_by(self, key: str) -> None:
        current, descending = self.sort
        self.sort = (key, not descending if key == current else False)
        self.show_rows()

    def _show_detail(self) -> None:
        chosen = self.table.selection()
        text = "Choose a product to see why it is listed and what changed." if self.rows else ""
        self.detail.set(self.rows[int(chosen[0])].details if chosen else text)

    def _show_status(self) -> None:
        if self.pending:
            return
        if not self.results:
            self.status.set("")
            return
        problems = len(self.results.catalog_issues)
        if self.results.report:
            problems += len(self.results.report.retail.issues)
        self.problems_button.configure(text=f"Problems in the files ({problems:,})")
        self.status.set(f"Showing {self.shown:,} of {len(self.rows):,} products")

    def _show_hint(self) -> None:
        results, style = self.results, "TLabel"
        if not results:
            hint = ""
        elif results.retail_problem:
            hint, style = f"Margins are not shown. {results.retail_problem}", "Error.TLabel"
        elif not results.report:
            hint = "Choose your retail prices to see gross margins. A Shopify product export works."
        else:
            retail = results.report.retail
            priced = sum(p.in_retail_file for p in results.report.products)
            if priced:
                hint = (
                    f"Margins use your prices from {retail.source_name} ({retail.currency}), which "
                    f"has {priced:,} of these {len(self.rows):,} products."
                )
                if retail.vendor:
                    hint += f" Only the vendor {retail.vendor} is used."
                if results.comparison.old:
                    hint += " Old margins use the same prices with the earlier cost."
            else:
                style = "Error.TLabel"
                hint = (
                    f"None of the SKUs in {retail.source_name} match this supplier's products. "
                    "Check that it is the right file and SKU column."
                )
        if results and UNITS in results.comparison.new.mapped_fields:
            hint += f" Cost: {UNIT_COST_NOTE[0].lower()}{UNIT_COST_NOTE[1:]}"
        found = cautions(results.comparison, results.report) if results else []
        self.caution.configure(text="\n".join(found))
        if found:
            self.caution.pack(
                fill="x", padx=self.px(12), pady=(0, self.px(10)), before=self.cards_bar
            )
        else:
            self.caution.pack_forget()
        self.hint.set(hint)
        self.hint_text.configure(style=style)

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
        # Windows remembers the last folder by itself. The demonstration starts at its own files.
        start = {"initialdir": demo.demo_folder()} if self._own_db else {}
        name = filedialog.askopenfilename(
            parent=self.root, title=title, filetypes=FILE_TYPES, **start
        )
        return Path(name) if name else None

    def back_up(self) -> None:
        name = filedialog.asksaveasfilename(
            parent=self.root,
            title="Back up catalog history",
            initialfile=f"catalog-history-{datetime.now():%Y-%m-%d}.db",
            defaultextension=".db",
            filetypes=BACKUP_TYPES,
        )
        if not name:
            return
        path, database = Path(name), self.db_path

        def work() -> None:
            with Store(database) as store:
                store.backup(path)
            Store.open_backup(path).close()  # only report a backup that can be restored

        def done(_: object) -> None:
            messagebox.showinfo(APP_NAME, f"Backup saved to:\n{path}", parent=self.root)

        self.run("Backing up...", work, done)

    def restore(self) -> None:
        name = filedialog.askopenfilename(
            parent=self.root, title="Choose a backup to restore", filetypes=BACKUP_TYPES
        )
        if not name:
            return
        path, database = Path(name), self.db_path

        def check() -> HistorySummary:
            with Store.open_backup(path) as backup:
                return backup.summary()

        def replace_history() -> Path:
            with Store.open_backup(path) as backup, Store(database) as store:
                return store.restore(backup)

        def ask(found: HistorySummary) -> None:
            question = (
                f"Replace your current history with this backup?\n\n"
                f"In the backup: {_describe_history(found)}\n"
                f"Now: {_describe_history(self.store.summary())}\n\n"
                "Catalogs imported after the backup was made will no longer be shown. A copy of "
                "your current history is kept in the data folder first."
            )
            if self._confirm(question):
                self.run("Restoring the backup...", replace_history, done)

        def done(copy: Path) -> None:
            self.refresh_suppliers()
            messagebox.showinfo(
                APP_NAME,
                f"The backup was restored.\n\nThe history it replaced was saved as:\n{copy}",
                parent=self.root,
            )

        self.run("Checking the backup...", check, ask)

    def open_data_folder(self) -> None:
        self._open(self.db_path.parent)

    # --- demonstration --------------------------------------------------------------------

    def open_demo(self) -> None:
        if self.pending or self._own_db:
            return
        path = self.db_path.with_name("demonstration.db")

        def done(_: object) -> None:
            self._own_db = self.db_path
            self._use(path)
            self.show_tip(0)
            self.banner.pack(fill="x", before=self.toolbar)

        self.run("Preparing the demonstration...", lambda: demo.create(path), done)

    def close_demo(self) -> None:
        if self.pending or not self._own_db:
            return
        own, self._own_db = self._own_db, None
        self.banner.pack_forget()
        self._use(own)

    def _use(self, path: Path) -> None:
        store = Store(path)
        self.store.close()
        self.store, self.db_path = store, path
        self._filter = ALL
        self.search.set("")
        self.refresh_suppliers()

    # --- help -----------------------------------------------------------------------------

    def _open(self, path: Path) -> None:
        try:
            os.startfile(path)
        except OSError as exc:
            raise CatalogError(f"Windows could not open '{path}'.") from exc

    def open_guide(self) -> None:
        self._open(guide_path())

    def about(self) -> None:
        folder = "the 'Licenses' folder next to this application"
        messagebox.showinfo(
            APP_NAME,
            f"{APP_NAME} {__version__}\n\n"
            "Works offline. Your catalogs and prices stay on this computer.\n\n"
            f"Your history:\n{self.db_path}\n\n"
            f"Uses Python, Tcl/Tk, SQLite and openpyxl. Their licenses are in {folder}.",
            parent=self.root,
        )

    def explain_attention(self) -> None:
        messagebox.showinfo(
            APP_NAME,
            "A product needs attention when, most urgent first:\n\n"
            "1. It sells below cost.\n"
            "2. It fell below your target margin because the cost went up.\n"
            "3. It was already below your target margin.\n"
            "4. You sell it, but it is not in the supplier's latest file. That does not prove it "
            "is discontinued: ask the supplier. If the whole file looks incomplete, a note above "
            "the results says so instead.\n"
            f"5. Its cost went up by {LARGE_COST_INCREASE}% or more, even if the margin holds.\n"
            "6. Its data has to be checked, for example because the SKU appears twice or the cost "
            "is not a number. Nothing is calculated from such data.\n\n"
            "Once you have added your prices, only products in your price file count.\n\n"
            "Choose a product in the table to see the details.",
            parent=self.root,
        )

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
        if self._search_timer:
            self.root.after_cancel(self._search_timer)
        self._worker.shutdown(wait=True)  # let an import in progress finish saving
        gc.enable()
        self.store.close()
        self.root.destroy()


def _snapshot_label(snapshot: Snapshot) -> str:
    when = datetime.fromisoformat(snapshot.imported_at).astimezone()
    return f"{snapshot.id}: {when:%Y-%m-%d} {snapshot.source_name}"


def _describe_history(found: HistorySummary) -> str:
    if not found.catalogs:
        return "no catalogs"
    last = datetime.fromisoformat(found.last_import).astimezone()
    names = ", ".join(found.suppliers[:3])
    if len(found.suppliers) > 3:
        names += f" and {len(found.suppliers) - 3} more"
    return f"{found.catalogs:,} catalogs from {names}, last import {last:%Y-%m-%d}"


def guide_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "User guide" / "user-guide.html"
    return Path(__file__).parents[3] / "docs" / "user-guide" / "user-guide.html"


def default_db_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    folder = Path(base) / "CatalogIntel" if base else Path.home() / ".catalog-intel"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "catalogs.db"


def _open_app(root: tk.Tk, path: Path) -> bool:
    """Open the history. If it is damaged, offer to put a backup in its place."""
    try:
        App(root, path)
        return True
    except UnusableHistory as exc:
        root.withdraw()
        question = f"{exc}\n\nDo you want to restore a backup? The file is kept under another name."
        if not messagebox.askyesno(APP_NAME, question, icon="error"):
            return False
    name = filedialog.askopenfilename(
        title="Choose a backup to restore", initialdir=path.parent, filetypes=BACKUP_TYPES
    )
    if not name:
        return False
    aside = replace_damaged(path, Path(name))
    messagebox.showinfo(APP_NAME, f"The backup was restored.\n\nThe damaged file is now:\n{aside}")
    for child in root.winfo_children():
        child.destroy()
    root.deiconify()
    App(root, path)
    return True


def replace_damaged(path: Path, backup: Path) -> Path:
    with Store.open_backup(backup) as good:
        aside = path.with_name(f"{path.stem}-damaged-{datetime.now():%Y-%m-%d-%H%M%S}.db")
        path.replace(aside)
        good.backup(path)
    return aside


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--db", type=Path, help="catalog history file")
    parser.add_argument("--self-test", type=Path, help="check this build in a new folder")
    args = parser.parse_args()
    if sys.platform == "win32":
        import ctypes

        # Without this, Windows stretches the window and text looks blurry on scaled screens.
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    if args.self_test:
        from .selftest import run

        return run(args.self_test)
    root = tk.Tk()
    factor = scale(root)
    width = min(round(1340 * factor), root.winfo_screenwidth() - 40)
    height = min(round(800 * factor), root.winfo_screenheight() - 100)
    root.geometry(f"{width}x{height}")
    root.minsize(min(round(1080 * factor), width), min(round(620 * factor), height))
    path = None
    try:
        path = args.db or default_db_path()
        if not _open_app(root, path):
            return 1
    except (CatalogError, OSError) as exc:
        root.withdraw()
        messagebox.showerror(APP_NAME, str(exc))
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
