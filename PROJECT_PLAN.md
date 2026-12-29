# Project plan

**Goal:** a sellable Windows release within 14 days of 2026-12-25 (by 2027-01-07), aiming for
$200–500 in monthly sales. Users are independent retailers, catalog managers and small agencies.

**Hypothesis to validate with customers at an expected price of $39–49:** persistent supplier history and clear cost-change
insight are worth paying for, compared with a spreadsheet or a one-off converter.

## Milestones

| Days | Milestone | Status |
| --- | --- | --- |
| 1–2 | Foundation, data model, CSV/XLSX import | Done |
| 3–4 | Mapping, normalization and saved supplier profiles | Done |
| 5–6 | Snapshots and comparison | Done |
| 7–8 | Retail price import, margins, target margin | Done |
| 9–10 | Desktop interface | Done, with an early packaged build |
| 11 | Comparison report | Done as an Excel workbook |
| 11 | Shopify new-product export | Waiting for a development store to test in; otherwise cut |
| 12 | Reliability, including real supplier files | Next |
| 13 | Windows packaging and clean-machine test | |
| 14 | Release preparation and demonstration | |

## Acceptance criteria for the release

1. A nontechnical user can import, map, compare and export without the command line.
2. A saved mapping profile makes the second import from a supplier need no mapping work.
3. Products below a configurable gross margin are listed; products without a retail price are
   shown as unknown, not as zero margin.
4. No row is dropped silently, no snapshot is altered, and no source file is modified.
5. The application installs and runs on a Windows machine without Python.
6. The Shopify export has been imported successfully into a Shopify development store. If that
   cannot be tested in time, the export is cut from the first release.

## First things to cut if time runs short

Shopify export, then report formats beyond one, then comparing snapshots other than the last two.

## Known gaps after the desktop milestone

- An imported catalog cannot be removed. A file imported for the wrong supplier can only be avoided
  by choosing other catalogs to compare.
- Restoring a backup is a manual file copy.
- Exporting 20,000 products takes about 10 seconds. It runs in the background.
- The Excel report has been checked in LibreOffice, not in Microsoft Excel.
- The packaged build has only run on the development machine.
- A release must include the license notices of Python, Tcl/Tk and `openpyxl`.

## Technology decision (2026-12-25)

**Python 3.12, `openpyxl` (MIT) and the standard library's SQLite, `csv` and `decimal`.**

Rattle, the preferred default, was assessed from its
[official repository](https://github.com/anthropics/rattle) and rejected for this product. It is an
unmaintained research preview whose README asks people not to use it in production, it targets only
x86-64 Linux, and it has no package registry. We would have to write or port the spreadsheet,
database, interface and packaging parts ourselves. Revisit if a maintained, Windows-capable
release appears.

**Desktop interface: Tkinter** (2026-12-26). It ships with Python under a permissive license and keeps
the packaged application near 36 MB. PySide6 looks more modern but is LGPL, which adds obligations to
a commercial release. **Packaging: PyInstaller**, whose license allows commercial applications.

## Open decisions for the owner

- Whether the repository should stay public. It currently is, with no license granted.
- Product name, final price and sales channel.
- Code-signing certificate: unsigned Windows applications trigger SmartScreen warnings.
