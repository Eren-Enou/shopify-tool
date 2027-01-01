# Project plan

**Goal:** a sellable Windows release within 14 days of 2026-12-25 (by 2027-01-07), aiming for
$200–500 in monthly sales. Users are independent retailers, catalog managers and small agencies.

**Hypothesis to validate with customers at an expected price of $39–49:** persistent supplier history
and clear cost-change insight are worth paying for, compared with a spreadsheet or a one-off
converter.

## Where we stand (2026-12-31)

**Technical readiness: good enough to show to prospective customers.** Checked on one Windows 11 computer.

| Verified | How |
| --- | --- |
| Real price lists can be read without cleaning them up | 14 published price sheets from nine suppliers, up to 67,833 products. See [compatibility.md](docs/launch/compatibility.md) |
| Comparison, margins, Excel report | Automated tests and synthetic merchant scenarios; one genuine pair of lists, whose prices were equal |
| Shopify prices | Shopify's sample file, and one real product export that had been saved again as Excel |
| Results agree with an independent calculation | [workflow-comparison.md](docs/launch/workflow-comparison.md) |
| Histories of all earlier versions open | Databases in `tests/data` |
| The packaged application runs with Python removed from the search path | Self-test of the build |

Release candidate 1.0.0rc3 was built from commit `8a41e34`; a separate clone gave identical files. The packaged
application passed its self-test and opened histories of 1.0.0rc2 and two earlier formats unchanged.

| File in `dist` (not published) | SHA-256 |
| --- | --- |
| `SupplierCatalogIntelligence-1.0.0rc3-evaluation.zip` | `9c59432ec907614359d1ed159f37b2185107ebf00edfa765084a5a7512c7c818` |
| `SupplierCatalogIntelligence-1.0.0rc3-windows-x64.zip` | `3b8f116a62250fae15b6c0da2e8b2b85d8d81084ae8dd3a56bb9a13c58d33f9c` |

**Commercial viability: unproven, and harder than assumed.** Nobody outside the project has used the
application, and no one has been asked to pay.

- Since August 2026 several tools for the same problem have appeared, some free. At least one Shopify app
  compares supplier lists, applies a margin floor and suggests prices, with a free plan for one supplier. Its
  store page showed no reviews on 2026-12-31, so demand is unproven for them too.
- What sets this application apart: one payment, any number of suppliers, no access to the store, usable
  without Shopify, local history, prices per case, and doubtful rows explained. Whether anyone pays $39–49
  for that is the question to answer next.
- For a practiced spreadsheet user with one supplier it is not clearly less work than formulas.

**Further development is not justified before customers have tried it.** The next step is the evaluation in
[docs/launch/beta-plan.md](docs/launch/beta-plan.md).

## Milestones

| Days | Milestone | Status |
| --- | --- | --- |
| 1–2 | Foundation, data model, CSV/XLSX import | Done |
| 3–4 | Mapping, normalization and saved supplier profiles | Done |
| 5–6 | Snapshots and comparison | Done |
| 7–8 | Retail price import, margins, target margin | Done |
| 9–10 | Desktop interface | Done |
| 11 | Comparison report | Done as an Excel workbook |
| 12 | Reliability, archiving, backup and restore | Done; also tried with published real price lists |
| 13 | Shopify product CSV as a price source | Done; not tried with a CSV file straight from a store |
| 13 | Windows packaging | Release candidate 1.0.0rc3, portable ZIP; clean-machine test is still missing |
| 14 | Demonstration, user guide | Done |
| 14 | Acceptance audit, evaluation package for external testers | Done; no tester has received it yet |
| 14 | Real-world compatibility | Done: seven defects resolved |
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

Criteria 2–4 are met with synthetic files, and as far as they allow with real price lists. Criterion 1 works in tests, but no nontechnical user has tried
it yet. Criterion 5 is only shown on the development machine, with
Python removed from the search path.

## Release blockers outside the code

| Blocker | Who |
| --- | --- |
| Run the ZIP on a Windows PC that has never had this project or Python | Owner, or a tester |
| Try one CSV file exported straight from a real Shopify store | Owner, or a tester with a store |
| Open an exported report in Microsoft Excel; so far only LibreOffice was used | Owner |
| Decide on code signing or the Microsoft Store; see below | Owner |
| Decide the product name, price, sales channel, license terms for buyers and support contact | Owner |
| Approve publishing the binary | Owner |

The repository stays public (owner's decision, 2026-12-29). It has no open-source license, and adding
one needs the owner's approval.

## Distribution: installer or ZIP (assessed 2026-12-31)

**Recommendation: keep the ZIP for the evaluation, and do not build an installer now.** The barrier is the
missing signature, not the ZIP. An unsigned installer gets the same warning, and needs the same maintenance.
What an installer would add is a Start menu entry and removal through Windows settings.

| Way | Cost | Effect on the warning, according to Microsoft |
| --- | --- | --- |
| Unsigned, as now | None | "Windows protected your PC", again for each version. Smart App Control can block it entirely |
| Signed with a purchased certificate (OV) | About $150–300 a year | The publisher's name is shown. The warning stays until enough people have downloaded it, often several weeks. An EV certificate no longer helps |
| Azure Artifact Signing | From about $10 a month; individuals only in the US and Canada | The same |
| Microsoft Store, as an MSIX package | No fee for individuals | Microsoft signs it, and there is no warning |

The Store looks like the best way to remove this barrier for $0, but needs an account, a review and a new kind
of package. Whether the history and the file dialogs work in such a package is untested. Decide after the first
testers: if they stop at the warning, this comes before any feature. Sources:
[signing options](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options),
[SmartScreen](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation).

Not available here, so not tested: a second Windows computer, a virtual machine, Windows 10, Microsoft Excel.

## Known limits of the release candidate

- No installer and no automatic updates: users extract a ZIP and choose the new folder.
- Shopify's documentation shows its current and older column names, but does not say which of them
  an export uses. Both are recognized.
- A SKU that two suppliers share is told apart by the Shopify vendor, or left without a margin. This
  cannot work for a supplier that is not in the history.
- A list counts as possibly incomplete when it lacks at least a quarter of the products, and at least
  five. Smaller gaps are listed as "Not in latest file" without a warning.
- A change of unit is only noticed when most costs at least doubled or halved, or when most products seem to be
  sold below cost.
- One price sheet per supplier, and one vendor spelling per Shopify file. Order forms without item numbers
  cannot be read.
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
