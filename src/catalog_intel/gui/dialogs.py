"""Dialogs: supplier, column mapping, problem review and catalog history.

Dialogs report through callbacks instead of blocking, which keeps them testable.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from tkinter import ttk

from .. import shopify
from ..describe import FIELD_LABELS
from ..ingest import SourceTable
from ..mapping import FileLayout, Mapping, RetailMapping
from ..model import UNITS, CatalogError, Issue, Severity, Snapshot
from ..workflow import Preview, preview_file
from .widgets import MUTED, scale

NOT_USED = "(not used)"
CHOOSE = "(choose a column)"
CHOOSE_VENDOR = "(choose a vendor)"
ALL_VENDORS = "(all vendors)"
LABELS = {
    "sku": "SKU / item number",
    "cost": "Wholesale cost",
    "retail_price": "Your selling price",
    "units": "Units per case",
    **FIELD_LABELS,
}
SEPARATORS = {"Detect": None, "Comma  ,": ",", "Semicolon  ;": ";", "Tab": "\t", "Bar  |": "|"}
DECIMALS = {"1,234.56": ".", "1.234,56": ","}
CURRENCIES = ("USD", "CAD", "EUR", "GBP", "AUD", "NZD", "CHF", "SEK", "NOK", "DKK", "JPY")
PREVIEW_HEIGHT = 7  # rows
MOST_COLUMNS = 200  # shown in the preview; any named column can still be chosen
UNITS_HELP = (
    "Units per case: choose this column only if the cost is for a whole case. The cost is then "
    "divided by it, so that it can be compared with what you charge for one."
)


class Dialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, title: str) -> None:
        super().__init__(parent)
        self.title(title)
        self.transient(parent.winfo_toplevel())
        self.body = ttk.Frame(self, padding=16)
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda _: self.destroy())

    def px(self, size: int) -> int:
        """A size in pixels, adjusted to the scaling of the screen."""
        return round(size * scale(self))

    def show(self) -> None:
        self.update_idletasks()
        parent = self.master.winfo_toplevel()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 4
        # Keep the buttons at the bottom on the screen, above the taskbar.
        y = min(y, self.winfo_screenheight() - height - self.px(90))
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.focus_set()
        if parent.winfo_viewable():
            self.wait_visibility()
            self.grab_set()

    def buttons(self, *specs: tuple[str, Callable[[], None]]) -> list[ttk.Button]:
        """The first button is the main action, on the right."""
        bar = ttk.Frame(self.body)
        bar.pack(side="bottom", fill="x", pady=(14, 0))
        made = []
        for text, command in specs:
            button = ttk.Button(bar, text=text, command=command)
            button.pack(side="right", padx=(8, 0))
            made.append(button)
        self.set_default(made[0])
        return made

    def set_default(self, default: ttk.Button | None) -> None:
        """Enter presses the button that has the focus, or else the default one, if any."""
        if default is not None:
            default.configure(default="active")

        def enter(event: tk.Event) -> None:
            button = event.widget if isinstance(event.widget, ttk.Button) else default
            if button is not None:
                button.invoke()

        self.bind("<Return>", enter)


class SupplierDialog(Dialog):
    """Asks for a supplier's name. `accept` may raise CatalogError to keep the dialog open."""

    def __init__(
        self, parent: tk.Misc, title: str, accept: Callable[[str], None], name: str = ""
    ) -> None:
        super().__init__(parent, title)
        self._accept = accept
        self.name, self.message = tk.StringVar(value=name), tk.StringVar()
        self.buttons((title, self.submit), ("Cancel", self.destroy))
        ttk.Label(self.body, text="Supplier name").pack(anchor="w")
        entry = ttk.Entry(self.body, textvariable=self.name, width=46)
        entry.pack(fill="x", pady=(2, 4))
        ttk.Label(
            self.body, text="The company that sends you the price list.", style="Muted.TLabel"
        ).pack(anchor="w")
        ttk.Label(
            self.body, textvariable=self.message, style="Error.TLabel", wraplength=self.px(340)
        ).pack(anchor="w", pady=(6, 0))
        self.show()
        entry.focus_set()
        entry.select_range(0, "end")

    def submit(self) -> None:
        try:
            self._accept(self.name.get())
        except CatalogError as exc:
            self.message.set(str(exc))
        else:
            self.destroy()


class MappingDialog(Dialog):
    """Lets the user match file columns to fields. Nothing is matched on their behalf."""

    def __init__(
        self,
        parent: tk.Misc,
        run: Callable,
        path: Path,
        kind: type[Mapping],
        initial: Mapping | None,
        done: Callable[[Mapping, SourceTable], None],
        supplier_name: str = "",
    ) -> None:
        super().__init__(parent, "Match columns")
        self._supplier_name = supplier_name
        self._run, self._path, self._kind = run, path, kind
        self._done = done
        # Columns to select once they are found. They survive reading the wrong row or sheet.
        self._wanted = {f: c.strip() for f, c in initial.fields.items()} if initial else {}
        self._not_found = set(self._wanted)
        self.preview: Preview | None = None
        self.known: Preview | None = None  # the last one, kept to avoid reading the file again
        layout = initial.layout if initial else FileLayout()
        self._encoding = layout.encoding

        self.sheet = tk.StringVar(value=layout.sheet or "")
        self.separator = tk.StringVar(value=_label(SEPARATORS, layout.delimiter, "Detect"))
        self.header_row = tk.StringVar(value=str(layout.header_row))
        self.currency = tk.StringVar(value=initial.currency if initial else "")
        self.decimals = tk.StringVar(
            value=_label(DECIMALS, initial.decimal_separator if initial else ".", "1,234.56")
        )
        self.columns = {f: tk.StringVar(value=self._none(f)) for f in kind.AVAILABLE}
        self.samples = {f: tk.StringVar() for f in kind.AVAILABLE}
        saved = isinstance(initial, RetailMapping)
        self.vendor = tk.StringVar(
            value=(initial.vendor or ALL_VENDORS) if saved else CHOOSE_VENDOR
        )
        self.vendors: tuple[str, ...] = ()
        self.message = tk.StringVar()

        self.continue_button, _ = self.buttons(("Continue", self.submit), ("Cancel", self.destroy))
        ttk.Label(
            self.body, textvariable=self.message, style="Error.TLabel", wraplength=self.px(800)
        ).pack(side="bottom", anchor="w", pady=(10, 0))

        what = "your price file" if kind is RetailMapping else "the supplier's file"
        ttk.Label(self.body, text=path.name, style="Heading.TLabel").pack(anchor="w")
        ttk.Label(
            self.body,
            text="Click the row that holds the column names. Then choose which column in "
            f"{what} holds what. You do this once: the app remembers your choices.",
            wraplength=self.px(800),
        ).pack(anchor="w", pady=(2, 10))
        self._file_options()
        self.preset = ttk.Frame(self.body)
        self.preset.pack(fill="x")
        # A fixed size, or a file with many columns would make the window wider than the screen.
        frame = ttk.Frame(self.body, width=self.px(900))
        self.grid_view = ttk.Treeview(
            frame, show="headings", height=PREVIEW_HEIGHT, selectmode="browse"
        )
        self.grid_view.tag_configure("above", foreground=MUTED)
        self.grid_view.bind("<<TreeviewSelect>>", self._row_chosen)
        scroll = ttk.Scrollbar(frame, orient="horizontal", command=self.grid_view.xview)
        down = ttk.Scrollbar(frame, orient="vertical", command=self.grid_view.yview)
        self.grid_view.configure(xscrollcommand=scroll.set, yscrollcommand=down.set)
        scroll.pack(side="bottom", fill="x")
        down.pack(side="right", fill="y")
        self.grid_view.pack(fill="both", expand=True)
        frame.configure(height=self.grid_view.winfo_reqheight() + scroll.winfo_reqheight())
        frame.pack_propagate(False)
        frame.pack(fill="x", pady=(10, 12))
        self._fields()
        for box in self.boxes.values():
            box.bind("<<ComboboxSelected>>", self._show_samples)
        self.show()
        self.read_file()

    def _none(self, field: str) -> str:
        return CHOOSE if field in self._kind.REQUIRED else NOT_USED

    def _file_options(self) -> None:
        bar = ttk.Frame(self.body)
        bar.pack(fill="x")
        ttk.Label(bar, text="Column names are on row").pack(side="left")
        ttk.Spinbox(
            bar, from_=1, to=999, width=5, textvariable=self.header_row, command=self.read_file
        ).pack(side="left", padx=(6, 16))
        self.sheet_box = None
        if self._path.suffix.lower() == ".xlsx":
            ttk.Label(bar, text="Sheet").pack(side="left")
            self.sheet_box = ttk.Combobox(bar, textvariable=self.sheet, state="readonly", width=24)
            self.sheet_box.bind("<<ComboboxSelected>>", lambda _: self.read_file())
            self.sheet_box.pack(side="left", padx=(6, 16))
        else:
            ttk.Label(bar, text="Columns separated by").pack(side="left")
            box = ttk.Combobox(
                bar,
                textvariable=self.separator,
                values=list(SEPARATORS),
                state="readonly",
                width=13,
            )
            box.bind("<<ComboboxSelected>>", lambda _: self.read_file())
            box.pack(side="left", padx=(6, 16))
        self.read_button = ttk.Button(bar, text="Read file again", command=self._read_anew)
        self.read_button.pack(side="left")

    def _fields(self) -> None:
        grid = ttk.Frame(self.body)
        grid.pack(fill="x")
        self.boxes = {}
        # Required fields and amounts on the left, optional details on the right.
        required = list(self._kind.REQUIRED)
        optional = [f for f in self._kind.AVAILABLE if f not in required]
        for row, field in enumerate(required):
            self.boxes[field] = self._field(
                grid, row, 0, f"{LABELS[field]} *", self.columns[field], self.samples[field]
            )
        currency = self._field(grid, len(required), 0, "Currency *", self.currency)
        currency.configure(values=CURRENCIES, state="normal")
        decimals = self._field(grid, len(required) + 1, 0, "Amounts look like", self.decimals)
        decimals.configure(values=list(DECIMALS))
        for row, field in enumerate(optional):
            self.boxes[field] = self._field(
                grid, row, 3, LABELS[field], self.columns[field], self.samples[field]
            )
        ttk.Label(grid, text="* required").grid(row=9, column=0, sticky="w", pady=(6, 0))
        if UNITS in self._kind.AVAILABLE:
            ttk.Label(grid, text=UNITS_HELP, style="Muted.TLabel", wraplength=self.px(420)).grid(
                row=len(required) + 2, column=0, columnspan=3, rowspan=3, sticky="nw", pady=6
            )

    @staticmethod
    def _field(
        grid,
        row: int,
        column: int,
        label: str,
        variable: tk.StringVar,
        sample: tk.StringVar | None = None,
    ) -> ttk.Combobox:
        ttk.Label(grid, text=label).grid(
            row=row, column=column, sticky="w", padx=(24 if column else 0, 8), pady=3
        )
        box = ttk.Combobox(grid, textvariable=variable, state="readonly", width=26)
        box.grid(row=row, column=column + 1, sticky="w")
        if sample is not None:
            ttk.Label(grid, textvariable=sample, style="Muted.TLabel", width=22).grid(
                row=row, column=column + 2, sticky="w", padx=(6, 0)
            )
        return box

    def _show_samples(self, *_: object) -> None:
        """An example value beside each chosen column, so that a wrong choice is easy to see."""
        table = self.preview.table if self.preview else None
        for field, variable in self.columns.items():
            text = ""
            if table and variable.get() in table.headers:
                index = table.headers.index(variable.get())
                values = (
                    _one_line(row.cells[index].text)
                    for row in table.rows[:50]
                    if index < len(row.cells)
                )
                text = next((v for v in values if v), "(empty)")
                text = f"e.g. {text if len(text) < 18 else text[:16] + '...'}"
            self.samples[field].set(text)

    def _offer_preset(self, headers: Sequence[str]) -> None:
        for child in self.preset.winfo_children():
            child.destroy()
        columns = shopify.price_columns(headers) if self._kind is RetailMapping else None
        self.vendors = self._find_vendors() if columns else ()
        if not columns:
            self.preset.configure(height=1)
            return

        def use() -> None:
            for field, column in columns.items():
                self.columns[field].set(column)
            self.decimals.set("1,234.56")
            self._show_samples()
            if not self.currency.get():
                self.message.set("Shopify's file does not say the currency. Choose your store's.")

        line = ttk.Frame(self.preset)
        line.pack(fill="x", pady=(10, 0))
        ttk.Label(line, text="This looks like a Shopify product export.").pack(side="left")
        self.preset_button = ttk.Button(line, text="Use Shopify columns", command=use)
        self.preset_button.pack(side="left", padx=10)
        if len(self.vendors) < 2:
            return
        if self.vendor.get() not in (CHOOSE_VENDOR, ALL_VENDORS, *self.vendors):
            self.vendor.set(CHOOSE_VENDOR)
        ttk.Label(line, text="Vendor *").pack(side="left", padx=(14, 6))
        self.vendor_box = ttk.Combobox(
            line,
            textvariable=self.vendor,
            values=(CHOOSE_VENDOR, *self.vendors, ALL_VENDORS),
            state="readonly",
            width=30,
        )
        self.vendor_box.pack(side="left")
        ttk.Label(
            self.preset,
            text=f"This file has {len(self.vendors)} vendors. Choose the one that is "
            f"{self._supplier_name}, so that the price of another supplier's product with the same "
            "SKU is never used. If you store brands as vendors, choose all vendors.",
            style="Muted.TLabel",
            wraplength=self.px(880),
        ).pack(anchor="w", pady=(6, 0))

    def _find_vendors(self) -> tuple[str, ...]:
        table = self.preview.table
        found = shopify.row_vendors(table.headers, [[c.text for c in r.cells] for r in table.rows])
        return tuple(sorted({v for v in found or () if v}, key=str.casefold))

    def _row_chosen(self, _: object) -> None:
        chosen = self.grid_view.selection()
        if self.preview and chosen and chosen[0] != str(self.preview.layout.header_row):
            self.header_row.set(chosen[0])
            self.read_file()

    def _read_anew(self) -> None:
        self.known = None
        self.read_file()

    def read_file(self) -> None:
        text = self.header_row.get().strip()
        if not (text.isascii() and text.isdigit() and int(text) >= 1):
            self.message.set("The row with the column names must be a number, 1 or greater.")
            return
        layout = FileLayout(
            int(text), self.sheet.get() or None, SEPARATORS[self.separator.get()], self._encoding
        )
        for field, variable in self.columns.items():
            if variable.get() != self._none(field):
                self._wanted[field] = variable.get()
            elif field not in self._not_found:
                self._wanted.pop(field, None)  # the user cleared it
        self.preview = None
        self.continue_button.state(["disabled"])
        self.message.set("")
        path, known = self._path, self.known  # the background task must not hold on to this window
        self._run("Reading the file...", lambda: preview_file(path, layout, known), self._loaded)

    def _loaded(self, preview: Preview) -> None:
        if not self.winfo_exists():
            return
        self.preview = self.known = preview
        self.continue_button.state(["!disabled"])
        if self.sheet_box is not None:
            self.sheet_box.configure(values=preview.sheets)
        headers = preview.table.headers if preview.table else ()
        usable = [h for h in dict.fromkeys(headers) if h]
        self._not_found = set()
        for field, variable in self.columns.items():
            self.boxes[field].configure(values=[self._none(field), *usable])
            wanted = self._wanted.get(field)
            variable.set(wanted if wanted in usable else self._none(field))
            if wanted and wanted not in usable:
                self._not_found.add(field)
        self._show_rows(preview)
        self._show_samples()
        self._offer_preset(headers)
        problem = preview.problem or ""
        if problem and len(preview.sheets) > 1 and not self.sheet.get():
            problem = "This workbook has several sheets with data. Choose one above."
        elif preview.rows and not preview.table:
            problem += " Click the row that holds the column names."
        if preview.table and self._not_found:
            lost = [
                f"'{self._wanted[f]}' ({LABELS[f]})" for f in self.columns if f in self._not_found
            ]
            problem = (
                f"Not found on row {preview.layout.header_row}: {', '.join(lost)}. "
                "Check the row with the column names, or choose the columns again."
            )
        self.message.set(problem)

    def _show_rows(self, preview: Preview) -> None:
        view = self.grid_view
        view.delete(*view.get_children())
        headers = preview.table.headers if preview.table else ()
        used = max(
            (i + 1 for r in preview.rows for i, c in enumerate(r.cells) if c.text), default=0
        )
        width = max(len(headers), min(used, MOST_COLUMNS))
        view.configure(columns=["row", *(str(i) for i in range(width))])
        view.heading("row", text="Row", anchor="e")
        view.column("row", width=self.px(40), minwidth=self.px(40), stretch=False, anchor="e")
        for i in range(width):
            header = headers[i] if i < len(headers) else ""
            view.heading(str(i), text=_one_line(header) or "(no name)", anchor="w")
            view.column(str(i), width=self.px(130), minwidth=self.px(80), stretch=False)
        chosen = preview.layout.header_row
        for row in preview.rows:
            view.insert(
                "",
                "end",
                iid=str(row.number),
                values=[row.number, *(_one_line(c.text) for c in row.cells[:width])],
                tags=("above",) if row.number < chosen else (),
            )
        if view.exists(str(chosen)):
            view.selection_set(str(chosen))
            # With the row before it on top, so that the first products are visible too.
            view.yview_moveto(max(0, view.index(str(chosen)) - 1) / len(preview.rows))

    def mapping(self) -> Mapping:
        """The chosen mapping, or CatalogError in the terms used on screen."""
        if self.preview is None or self.preview.table is None:
            problem = self.preview.problem if self.preview else None
            raise CatalogError(problem or "The file has not been read yet.")
        fields = {}
        for field, variable in self.columns.items():
            if variable.get() != self._none(field):
                fields[field] = variable.get()
            elif field in self._kind.REQUIRED:
                raise CatalogError(f"Choose the column for '{LABELS[field]}'.")
        if not self.currency.get().strip():
            raise CatalogError("Choose the currency of the prices in this file.")
        extra = {}
        if len(self.vendors) > 1:
            if self.vendor.get() == CHOOSE_VENDOR:
                raise CatalogError(
                    f"Choose the vendor that is {self._supplier_name}, or all vendors."
                )
            if self.vendor.get() != ALL_VENDORS:
                extra["vendor"] = self.vendor.get()
        layout = self.preview.layout
        mapping = self._kind(
            fields=fields,
            currency=self.currency.get().strip().upper(),
            decimal_separator=DECIMALS[self.decimals.get()],
            header_row=layout.header_row,
            sheet=layout.sheet,
            delimiter=layout.delimiter,
            encoding=layout.encoding,
            **extra,
        )
        mapping.resolve(self.preview.table.headers)
        return mapping

    def submit(self) -> None:
        if self.preview and self.header_row.get().strip() != str(self.preview.layout.header_row):
            self.read_file()  # the row was edited; show what it gives before continuing
            return
        try:
            mapping = self.mapping()
        except CatalogError as exc:
            self.message.set(str(exc))
            return
        table = self.preview.table
        self.destroy()
        self._done(mapping, table)


class IssueList(ttk.Frame):
    def __init__(self, parent: tk.Misc, issues: Sequence[Issue], height: int = 12) -> None:
        super().__init__(parent)
        self.view = ttk.Treeview(
            self, columns=("kind", "row", "message"), show="headings", height=height
        )
        for key, text, width in (("kind", "", 80), ("row", "Row", 60), ("message", "Problem", 600)):
            self.view.heading(key, text=text, anchor="w")
            self.view.column(key, width=round(width * scale(self)), stretch=key == "message")
        scroll = ttk.Scrollbar(self, command=self.view.yview)
        self.view.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.view.pack(fill="both", expand=True)
        for issue in sorted(issues, key=lambda i: i.severity is not Severity.ERROR):
            kind = "Error" if issue.severity is Severity.ERROR else "Check"
            self.view.insert("", "end", values=(kind, issue.row_number or "", issue.message))


def describe_issues(issues: Sequence[Issue]) -> str:
    if not issues:
        return "No problems found."
    errors = sum(i.severity is Severity.ERROR for i in issues)
    parts = []
    if errors:
        parts.append(f"{errors} problem{'s' if errors != 1 else ''} found")
    if warnings := len(issues) - errors:
        parts.append(f"{warnings} worth checking")
    return f"{' and '.join(parts)}."


class ReviewDialog(Dialog):
    """Shows what an import would save, before anything is saved."""

    def __init__(
        self,
        parent: tk.Misc,
        heading: str,
        summary: str,
        issues: Sequence[Issue],
        warnings: Sequence[str],
        accept: tuple[str, Callable[[], None]],
        change_columns: Callable[[], None],
    ) -> None:
        super().__init__(parent, "Review before importing")
        text, action = accept
        self.accept_button, self.change_button, _ = self.buttons(
            (text, lambda: self._finish(action)),
            ("Change columns...", lambda: self._finish(change_columns)),
            ("Cancel", self.destroy),
        )
        ttk.Label(self.body, text=heading, style="Heading.TLabel").pack(anchor="w")
        self.warnings = list(warnings)
        if warnings:
            self.accept_button.configure(default="normal")
            self.set_default(None)  # a doubtful import must be chosen deliberately
            ttk.Label(
                self.body,
                text="Please check before importing:\n" + "\n".join(warnings),
                style="Error.TLabel",
                wraplength=self.px(740),
            ).pack(anchor="w", pady=(8, 4))
        ttk.Label(
            self.body, text=f"{summary} {describe_issues(issues)}", wraplength=self.px(740)
        ).pack(anchor="w", pady=(2, 10))
        if issues:
            ttk.Label(
                self.body,
                text="Rows with problems are kept and marked for review. Nothing is guessed "
                "or left out. You can also fix the file and choose it again.",
                wraplength=self.px(740),
            ).pack(anchor="w", pady=(0, 10))
            self.issues = IssueList(self.body, issues)
            self.issues.pack(fill="both", expand=True)
        self.show()

    def _finish(self, action: Callable[[], None]) -> None:
        self.destroy()
        action()


class ProblemsDialog(Dialog):
    def __init__(self, parent: tk.Misc, sections: Sequence[tuple[str, Sequence[Issue]]]) -> None:
        super().__init__(parent, "Problems in the files")
        self.buttons(("Close", self.destroy))
        for title, issues in sections:
            ttk.Label(self.body, text=title, style="Heading.TLabel").pack(anchor="w")
            ttk.Label(self.body, text=describe_issues(issues)).pack(anchor="w", pady=(0, 6))
            if issues:
                IssueList(self.body, issues, height=8).pack(fill="both", expand=True, pady=(0, 12))
        self.show()


class HistoryDialog(Dialog):
    """Every catalog of a supplier, and a way to take a mistaken one out of the results."""

    def __init__(
        self,
        parent: tk.Misc,
        supplier_name: str,
        load: Callable[[], Sequence[Snapshot]],
        change: Callable[[Snapshot, tk.Misc], bool],
        move: Callable[[Snapshot, bool], None],
    ) -> None:
        super().__init__(parent, "Catalog history")
        self._load, self._change, self._move = load, change, move
        _, self.change_button, self.older_button, self.newer_button = self.buttons(
            ("Close", self.destroy),
            ("Archive...", self.change_chosen),
            ("Move down (older)", lambda: self.move_chosen(newer=False)),
            ("Move up (newer)", lambda: self.move_chosen(newer=True)),
        )
        ttk.Label(self.body, text=f"Catalogs from {supplier_name}", style="Heading.TLabel").pack(
            anchor="w"
        )
        ttk.Label(
            self.body,
            text="Imported a file for the wrong supplier, or the wrong file? Archive it. An "
            "archived catalog is left out of every comparison. It is not deleted, and you can "
            "bring it back here at any time.\n"
            "The newest is at the top. If you imported an older price list after a newer one, "
            "move it down, or cost increases will look like decreases.",
            wraplength=self.px(700),
        ).pack(anchor="w", pady=(2, 10))
        frame = ttk.Frame(self.body)
        frame.pack(fill="both", expand=True)
        columns = (
            ("id", "No.", 45),
            ("imported", "Imported", 130),
            ("file", "File", 300),
            ("rows", "Rows", 70),
            ("currency", "Currency", 75),
            ("status", "Status", 100),
        )
        self.view = ttk.Treeview(
            frame, columns=[c[0] for c in columns], show="headings", height=10, selectmode="browse"
        )
        for key, text, width in columns:
            anchor = "e" if key == "rows" else "w"
            self.view.heading(key, text=text, anchor=anchor)
            self.view.column(key, width=self.px(width), anchor=anchor, stretch=key == "file")
        self.view.tag_configure("archived", foreground="#6e7781")
        scroll = ttk.Scrollbar(frame, command=self.view.yview)
        self.view.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.view.pack(fill="both", expand=True)
        self.view.bind("<<TreeviewSelect>>", lambda _: self._chosen())
        self.refresh()
        self.show()

    def refresh(self) -> None:
        chosen = self.view.selection()
        self.snapshots = {str(s.id): s for s in self._load()}
        self.view.delete(*self.view.get_children())
        for key, s in reversed(self.snapshots.items()):  # newest first
            when = datetime.fromisoformat(s.imported_at).astimezone()
            status = "Archived" if s.archived_at else "In use"
            values = (s.id, f"{when:%Y-%m-%d %H:%M}", s.source_name, f"{s.record_count:,}")
            tags = ("archived",) if s.archived_at else ()
            self.view.insert("", "end", iid=key, values=(*values, s.currency, status), tags=tags)
        if chosen:
            self.view.selection_set(chosen)
        self._chosen()

    def _chosen(self) -> None:
        chosen = self.view.selection()
        self.change_button.state(["!disabled" if chosen else "disabled"])
        archived = bool(chosen) and self.snapshots[chosen[0]].archived_at
        self.change_button.configure(text="Bring back" if archived else "Archive...")
        places = self.view.get_children()
        place = places.index(chosen[0]) if chosen else None
        self.newer_button.state(["!disabled" if place else "disabled"])  # not the first
        can_go_down = place is not None and place < len(places) - 1
        self.older_button.state(["!disabled" if can_go_down else "disabled"])

    def move_chosen(self, newer: bool) -> None:
        self._move(self.snapshots[self.view.selection()[0]], newer)
        self.refresh()

    def change_chosen(self) -> None:
        if self._change(self.snapshots[self.view.selection()[0]], self):
            self.refresh()


def _label(options: dict[str, str | None], value: str | None, default: str) -> str:
    return next((k for k, v in options.items() if v == value), default)


def _one_line(text: str) -> str:
    return " ".join(text.split())
