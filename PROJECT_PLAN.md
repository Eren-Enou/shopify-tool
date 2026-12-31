# Project plan

**Goal:** a sellable Windows release within 14 days of 2026-12-25 (by 2027-01-07), aiming for
$200–500 in monthly sales. Users are independent retailers, catalog managers and small agencies.

**Hypothesis to validate with customers at an expected price of $39–49:** persistent supplier history
and clear cost-change insight are worth paying for, compared with a spreadsheet or a one-off
converter.

## Where we stand (2026-12-30)

**Technical readiness: verified with synthetic files on one Windows 11 computer.**

| Verified | How |
| --- | --- |
| Import, saved mappings, comparison, margins, Excel report | Automated tests and seven synthetic merchant scenarios in `tests/test_scenarios.py`, up to 10,000 products; 20,000 in a separate timing run |
| Incomplete lists and shared SKUs do not give confident wrong results | Scenarios; the limits of these checks are listed below |
| Histories of all earlier versions open | Databases in `tests/data` |
| The packaged application runs with Python removed from the search path | Self-test of the build |

Release candidate 1.0.0rc2 was built from commit `80dc3df`; a separate clone gave identical files.

| File in `dist` (not published) | SHA-256 |
| --- | --- |
| `SupplierCatalogIntelligence-1.0.0rc2-evaluation.zip` | `0c281cda18ca0b5033b6cfc68134553e45c58df77672e559b4aefd6b81a0beb8` |
| `SupplierCatalogIntelligence-1.0.0rc2-windows-x64.zip` | `b0d1d8af2180c5ac780ae6fac355d783daf90dea153e7930d831a67ef1a8c6f8` |

**Commercial demand: unverified.** Nobody outside the project has used the application, and no one has
been asked to pay. Not known: whether retailers have this problem often enough, whether their lists come
as Excel or CSV files, and whether $39–49 is acceptable. The synthetic scenarios are not external
validation. The next step is the evaluation in [docs/launch/beta-plan.md](docs/launch/beta-plan.md), not
more features.

## Milestones

| Days | Milestone | Status |
| --- | --- | --- |
| 1–2 | Foundation, data model, CSV/XLSX import | Done |
| 3–4 | Mapping, normalization and saved supplier profiles | Done |
| 5–6 | Snapshots and comparison | Done |
| 7–8 | Retail price import, margins, target margin | Done |
| 9–10 | Desktop interface | Done |
| 11 | Comparison report | Done as an Excel workbook |
| 12 | Reliability, archiving, backup and restore | Done with synthetic files; real supplier files are still missing |
| 13 | Shopify product CSV as a price source | Done from the documentation; not tried with a real export |
| 13 | Windows packaging | Release candidate 1.0.0rc2, portable ZIP; clean-machine test is still missing |
| 14 | Demonstration, user guide | Done |
| 14 | Acceptance audit, evaluation package for external testers | Done; no tester has received it yet |
| After release | Shopify new-product export | Needs an authorized development store to prove it correct |

## Acceptance criteria for the release

1. A nontechnical user can import, map, compare and export without the command line.
2. A saved mapping profile makes the second import from a supplier need no mapping work.
3. Products below a configurable gross margin are listed; products without a retail price are
   shown as unknown, not as zero margin.
4. No row is dropped silently, no snapshot is altered, and no source file is modified.
5. The application runs on a Windows machine without Python.
6. The Shopify new-product export is not part of the first release (decided 2026-12-29), because it
   could not be tested in a development store.

Criteria 2–4 are met with synthetic files. Criterion 1 works in tests, but no nontechnical user has tried
it yet. Criterion 5 is only shown on the development machine, with
Python removed from the search path.

## Release blockers outside the code

| Blocker | Who |
| --- | --- |
| Run the ZIP on a Windows PC that has never had this project or Python | Owner, or a tester |
| Import at least two real price lists from two suppliers, and one real Shopify export | Owner |
| Open an exported report in Microsoft Excel; so far only LibreOffice was used | Owner |
| Decide on code signing. Unsigned, Windows warns every buyer | Owner |
| Decide the product name, price, sales channel, license terms for buyers and support contact | Owner |
| Approve publishing the binary | Owner |

The repository stays public (owner's decision, 2026-12-29). It has no open-source license, and adding
one needs the owner's approval.

## Known limits of the release candidate

- No installer and no automatic updates: users extract a ZIP and choose the new folder.
- Shopify's documentation shows its current and older column names, but does not say which of them
  an export uses. Both are recognized.
- A SKU that two suppliers share is told apart by the Shopify vendor, or left without a margin. This
  cannot work for a supplier that is not in the history.
- A list counts as possibly incomplete when it lacks at least a quarter of the products, and at least
  five. Smaller gaps are listed as "Not in latest file" without a warning.
- A change of unit is only noticed when most costs at least doubled or halved.
- Backups are only made when the user asks, apart from the copies before an upgrade or a restore.
- Exporting 20,000 products takes about 14 seconds in the background. Showing them freezes the window
  for one to two seconds.
- The history is not encrypted.

## Technology decision (2026-12-25)

**Python 3.12, `openpyxl` (MIT) and the standard library's SQLite, `csv` and `decimal`.**

Rattle, the preferred default, was assessed from its
[official repository](https://github.com/anthropics/rattle) and rejected for this product. It is an
unmaintained research preview whose README asks people not to use it in production, it targets only
x86-64 Linux, and it has no package registry. We would have to write or port the spreadsheet,
database, interface and packaging parts ourselves. Revisit if a maintained, Windows-capable
release appears.

**Desktop interface: Tkinter** (2026-12-26). It ships with Python under a permissive license and keeps
the download near 10 MB. PySide6 looks more modern but is LGPL, which adds obligations to
a commercial release. **Packaging: PyInstaller**, whose license allows commercial applications.
