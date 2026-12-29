"""Dialogs of the import flow: supplier, column mapping and problem review.

Dialogs report through callbacks instead of blocking, which keeps them testable.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from pathlib import Path
from tkinter import ttk

from ..describe import FIELD_LABELS
from ..ingest import SourceTable
from ..mapping import FileLayout, Mapping, RetailMapping
from ..model import CatalogError, Issue, Severity
from ..workflow import Preview, preview_file

NOT_USED = "(not used)"
CHOOSE = "(choose a column)"
LABELS = {
    "sku": "SKU / item number",
    "cost": "Wholesale cost",
    "retail_price": "Your selling price",
    **FIELD_LABELS,
}
SEPARATORS = {"Detect": None, "Comma  ,": ",", "Semicolon  ;": ";", "Tab": "\t", "Bar  |": "|"}
DECIMALS = {"1,234.56": ".", "1.234,56": ","}
CURRENCIES = ("USD", "CAD", "EUR", "GBP", "AUD", "NZD", "CHF", "SEK", "NOK", "DKK", "JPY")
PREVIEW_ROWS = 5


class Dialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, title: str) -> None:
        super().__init__(parent)
        self.title(title)
        self.transient(parent.winfo_toplevel())
        self.body = ttk.Frame(self, padding=16)
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda _: self.destroy())

    def show(self) -> None:
        self.update_idletasks()
        parent = self.master.winfo_toplevel()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_reqwidth()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_reqheight()) // 4)
        self.geometry(f"+{x}+{y}")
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
        return made


class SupplierDialog(Dialog):
    """Asks for a supplier's name. `add` may raise CatalogError to keep the dialog open."""

    def __init__(self, parent: tk.Misc, add: Callable[[str, str], None]) -> None:
        super().__init__(parent, "Add supplier")
        self._add = add
        self.name, self.code, self.message = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self._suggested = ""
        self.buttons(("Add supplier", self.submit), ("Cancel", self.destroy))
        for label, variable in (("Supplier name", self.name), ("Short code", self.code)):
            ttk.Label(self.body, text=label).pack(anchor="w")
            entry = ttk.Entry(self.body, textvariable=variable, width=42)
            entry.pack(fill="x", pady=(2, 10))
            if variable is self.name:
                entry.focus_set()
                first = entry
        ttk.Label(self.body, textvariable=self.message, style="Error.TLabel", wraplength=340).pack(
            anchor="w"
        )
        self.name.trace_add("write", self._suggest_code)
        self.bind("<Return>", lambda _: self.submit())
        self.show()
        first.focus_set()

    def _suggest_code(self, *_: object) -> None:
        if self.code.get() != self._suggested:
            return  # the user typed their own
        words = "".join(c if c.isascii() and c.isalnum() else " " for c in self.name.get().lower())
        self._suggested = "-".join(words.split())
        self.code.set(self._suggested)

    def submit(self) -> None:
        try:
            self._add(self.code.get(), self.name.get())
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
    ) -> None:
        super().__init__(parent, "Match columns")
        self._run, self._path, self._kind = run, path, kind
        self._done = done
        # Columns to select once they are found. They survive reading the wrong row or sheet.
        self._wanted = {f: c.strip() for f, c in initial.fields.items()} if initial else {}
        self._not_found = set(self._wanted)
        self.preview: Preview | None = None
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
        self.message = tk.StringVar()

        self.continue_button, _ = self.buttons(("Continue", self.submit), ("Cancel", self.destroy))
        ttk.Label(self.body, textvariable=self.message, style="Error.TLabel", wraplength=760).pack(
            side="bottom", anchor="w", pady=(10, 0)
        )

        what = "your price file" if kind is RetailMapping else "the supplier's file"
        ttk.Label(self.body, text=path.name, style="Heading.TLabel").pack(anchor="w")
        ttk.Label(self.body, text=f"Tell the app which column in {what} holds what.").pack(
            anchor="w", pady=(0, 10)
        )
        self._file_options()
        self.grid_view = ttk.Treeview(self.body, show="headings", height=PREVIEW_ROWS)
        scroll = ttk.Scrollbar(self.body, orient="horizontal", command=self.grid_view.xview)
        self.grid_view.configure(xscrollcommand=scroll.set)
        self.grid_view.pack(fill="x", pady=(10, 0))
        scroll.pack(fill="x", pady=(0, 12))
        self._fields()
        self.show()
        self.read_file()

    def _none(self, field: str) -> str:
        return CHOOSE if field in self._kind.REQUIRED else NOT_USED

    def _file_options(self) -> None:
        bar = ttk.Frame(self.body)
        bar.pack(fill="x")
        ttk.Label(bar, text="Column names are on row").pack(side="left")
        ttk.Spinbox(bar, from_=1, to=999, width=5, textvariable=self.header_row).pack(
            side="left", padx=(6, 16)
        )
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
        self.read_button = ttk.Button(bar, text="Read file again", command=self.read_file)
        self.read_button.pack(side="left")

    def _fields(self) -> None:
        grid = ttk.Frame(self.body)
        grid.pack(fill="x")
        self.boxes = {}
        # Required fields and amounts on the left, optional details on the right.
        required = list(self._kind.REQUIRED)
        optional = [f for f in self._kind.AVAILABLE if f not in required]
        for row, field in enumerate(required):
            self.boxes[field] = self._field(grid, row, 0, f"{LABELS[field]} *", self.columns[field])
        currency = self._field(grid, len(required), 0, "Currency *", self.currency)
        currency.configure(values=CURRENCIES, state="normal")
        decimals = self._field(grid, len(required) + 1, 0, "Amounts look like", self.decimals)
        decimals.configure(values=list(DECIMALS))
        for row, field in enumerate(optional):
            self.boxes[field] = self._field(grid, row, 2, LABELS[field], self.columns[field])
        ttk.Label(grid, text="* required").grid(row=9, column=0, sticky="w", pady=(6, 0))

    @staticmethod
    def _field(grid, row: int, column: int, label: str, variable: tk.StringVar) -> ttk.Combobox:
        ttk.Label(grid, text=label).grid(
            row=row, column=column, sticky="w", padx=(24 if column else 0, 8), pady=3
        )
        box = ttk.Combobox(grid, textvariable=variable, state="readonly", width=26)
        box.grid(row=row, column=column + 1, sticky="w")
        return box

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
        path = self._path  # the background task must not hold on to this window
        self._run("Reading the file...", lambda: preview_file(path, layout), self._loaded)

    def _loaded(self, preview: Preview) -> None:
        if not self.winfo_exists():
            return
        self.preview = preview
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
        problem = preview.problem or ""
        if problem and len(preview.sheets) > 1 and not self.sheet.get():
            problem = "This workbook has several sheets with data. Choose one above."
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
        view.configure(columns=[str(i) for i in range(len(headers))])
        for i, header in enumerate(headers):
            view.heading(str(i), text=header or "(no name)", anchor="w")
            view.column(str(i), width=130, minwidth=80, stretch=False)
        for row in preview.table.rows[:PREVIEW_ROWS] if preview.table else ():
            view.insert("", "end", values=[_one_line(c.text) for c in row.cells[: len(headers)]])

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
        layout = self.preview.layout
        mapping = self._kind(
            fields=fields,
            currency=self.currency.get().strip().upper(),
            decimal_separator=DECIMALS[self.decimals.get()],
            header_row=layout.header_row,
            sheet=layout.sheet,
            delimiter=layout.delimiter,
            encoding=layout.encoding,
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
            self.view.column(key, width=width, stretch=key == "message")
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
        ttk.Label(self.body, text=f"{summary} {describe_issues(issues)}", wraplength=740).pack(
            anchor="w", pady=(2, 10)
        )
        if issues:
            ttk.Label(
                self.body,
                text="Rows with problems are kept and marked for review. Nothing is guessed "
                "or left out. You can also fix the file and choose it again.",
                wraplength=740,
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


def _label(options: dict[str, str | None], value: str | None, default: str) -> str:
    return next((k for k, v in options.items() if v == value), default)


def _one_line(text: str) -> str:
    return " ".join(text.split())
