"""Checks a packaged build from the inside: CatalogIntel.exe --self-test FOLDER

Runs the main steps in the real window with the demonstration files, and writes the outcome to
result.txt in a new folder. It never opens the merchant's own history.
"""

from __future__ import annotations

import time
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox

from .. import __version__, demo
from ..ingest import read_table
from ..mapping import FileLayout
from .app import App, guide_path


def run(folder: Path) -> int:
    folder.mkdir(parents=True)  # must be new, so that nothing of the user's is replaced
    lines = [f"Supplier Catalog Intelligence {__version__}"]
    try:
        _steps(folder, lines)
        lines.append("PASSED")
        return 0
    except BaseException as exc:
        lines += ["FAILED", *traceback.format_exception(exc)]
        return 1
    finally:
        (folder / "result.txt").write_text("\n".join(lines), encoding="utf-8")


def _steps(folder: Path, lines: list[str]) -> None:
    messages: list[str] = []
    for kind in ("showinfo", "showerror"):
        setattr(messagebox, kind, lambda _title, text, **_: messages.append(text))
    messagebox.askyesno = lambda _title, text, **_: "Open it now" not in text

    def pick(path: Path) -> None:
        filedialog.askopenfilename = filedialog.asksaveasfilename = lambda **_: str(path)

    root = tk.Tk()
    app = App(root, folder / "history.db")

    def settle() -> None:
        deadline = time.monotonic() + 60
        root.update()
        while app.pending:
            if time.monotonic() > deadline:
                raise TimeoutError("A step did not finish.")
            root.update()
            time.sleep(0.01)
        root.update()

    def check(what: str, passed: bool) -> None:
        lines.append(f"{'ok  ' if passed else 'FAIL'}  {what}")
        if not passed:
            raise AssertionError(f"{what}. Messages: {messages}")

    source = demo.demo_folder()
    before = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    app.add_supplier()
    app.dialog.name.set(demo.SUPPLIER)
    app.dialog.submit()
    for number, name in enumerate(demo.CATALOGS):
        pick(source / name)
        app.import_catalog()
        settle()
        if number == 0:
            for field, column in demo.FIELDS.items():
                app.dialog.columns[field].set(column)
            app.dialog.currency.set("USD")
            app.dialog.submit()
            settle()
        app.dialog.accept_button.invoke()
        settle()
    check("import a CSV and an Excel file", len(app.snapshots) == 2 and len(app.rows) == 37)

    pick(source / demo.PRICES)
    app.choose_retail()
    settle()
    app.dialog.preset_button.invoke()
    app.dialog.vendor.set(demo.VENDOR)
    app.dialog.currency.set("USD")
    app.dialog.submit()
    settle()
    check("read Shopify prices and calculate margins", app.results.report is not None)
    app.choose_filter("margin:newly_below_target")
    root.update()
    check("filter the products newly below target", app.shown == 6)

    pick(folder / "report.xlsx")
    app.export()
    settle()
    table = read_table(folder / "report.xlsx", FileLayout(sheet="Products"))
    check("export those products to Excel", len(table.rows) == 6)

    pick(folder / "backup.db")
    app.back_up()
    settle()
    app.store.archive_snapshot(2)
    app.refresh_snapshots()
    settle()
    check("archive a catalog", len(app.snapshots) == 1)
    app.restore()
    settle()
    check("restore a backup", len(app.snapshots) == 2)

    app.open_demo()
    settle()
    check("open the demonstration", len(app.rows) == 37)
    pick(source / demo.NEXT_CATALOG)
    app.import_catalog()
    settle()
    app.dialog.accept_button.invoke()
    settle()
    check("import the next catalog with the saved columns", len(app.snapshots) == 3)
    app.close_demo()
    settle()
    check("find the user guide", guide_path().is_file())
    after = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    check("leave the source files unchanged", before == after)
    check("show no errors", all("saved to" in m or "was restored" in m for m in messages))
    app.close()
