# Supplier Catalog Intelligence

Keeps a local history of supplier product catalogs (CSV and XLSX) and shows what changed between
two versions: new and missing products, cost changes, changed product information, and rows that
need attention. With your own retail prices it also shows which products fall below a target gross
margin. It works offline, needs no account, and never modifies imported files.

**Status:** 1.0.0 release candidate 3, for evaluation. The Windows build is portable and not signed.
Open points are in [PROJECT_PLAN.md](PROJECT_PLAN.md). For using the application, including a
five-minute tour, see the [user guide](docs/user-guide/user-guide.html) (open it from a local copy;
GitHub shows its source). `docs/evaluation` holds what external testers get, and `docs/launch` the
demonstration script, draft product page, evaluation plan and the
[results with real price lists](docs/launch/compatibility.md).

## Install

Needs Python 3.12 or later. In PowerShell, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

With [uv](https://docs.astral.sh/uv/), `uv sync --extra dev` does the same with locked versions.

## Desktop application

```powershell
.venv\Scripts\catalog-intel-gui
```

The [user guide](docs/user-guide/user-guide.html) explains the workflow. *Help > Open the
demonstration* leads through a finished comparison of the synthetic files in `examples/demo`, in a
separate history file.

- History is kept in `%LOCALAPPDATA%\CatalogIntel\catalogs.db`; `--db PATH` selects another file.
- A catalog imported by mistake is archived: it stays in the history but is left out of comparisons.
- The catalog imported last counts as the newest. *Catalog history* can move one up or down.
- Restoring a backup checks it first and keeps a copy of the history it replaces, named
  `catalogs-before-restore-*.db`. Before a new version changes the database format, a copy is kept as
  `catalogs-before-upgrade-from-v*.db`.

### Build the Windows application

```powershell
uv sync --extra dev --extra build --locked
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

This creates a versioned ZIP and its SHA-256 checksum in `dist`. It contains the application, user
guide, demonstration files and third-party licenses, and runs without Python. A second ZIP, ending in
`-evaluation`, holds the first one and the documents for external testers. The build needs a
clean commit; `--allow-uncommitted` lifts that for a trial. Building the same commit twice with the
locked dependencies gives an identical ZIP.

To check a build from the inside, give it a new folder. It runs the main steps in the real window and
writes `result.txt` there; the exit code is 0 when everything passed:

```powershell
Start-Process dist\CatalogIntel\CatalogIntel.exe -ArgumentList "--self-test", "$env:TEMP\catalog-check" -Wait -PassThru
```

## Try the example on the command line

The files in `examples/` are synthetic. The database is created in the current folder.

```powershell
.venv\Scripts\catalog-intel add-supplier northwind "Northwind Home"
.venv\Scripts\catalog-intel save-mapping --supplier northwind --mapping examples\mapping.json
.venv\Scripts\catalog-intel import examples\northwind_2026-01.csv --supplier northwind
.venv\Scripts\catalog-intel import examples\northwind_2026-02.xlsx --supplier northwind
.venv\Scripts\catalog-intel analyze --supplier northwind --retail examples\retail_prices.csv --retail-mapping examples\retail_mapping.json --target-margin 40 --json analysis.json
```

Other commands: `compare` (without margins), `snapshots`, `archive`, `unarchive`, `issues`,
`show-mapping`, and
`import --check`, which reports mapping and data problems without saving.
Add `--help` to any command. `--db PATH`, placed before the command, selects another history file.

## Column mapping

A JSON file states which supplier column holds each field; nothing is guessed. See
[examples/mapping.json](examples/mapping.json).

| Option | Meaning |
| --- | --- |
| `fields` | `sku` and `cost` are required. Optional: `name`, `barcode`, `brand`, `category`, `description`, `msrp`, and `units`: the units per case, when `cost` is for a whole case |
| `currency` | Required three-letter code. Catalogs in different currencies are not compared |
| `decimal_separator` | `.` (default) or `,` for text such as `1.234,56` |
| `header_row` | Row holding the column names, default 1 |
| `sheet` | Needed when several sheets contain data |
| `delimiter`, `encoding` | CSV only, for files where detection is not enough |

The saved mapping is used for every import unless `--mapping` names another file. When a supplier
changes its layout, write the mapping out with `show-mapping --output FILE`, edit it, and save it
again. Snapshots keep the mapping they were imported with.

## Margin analysis

`analyze` needs a CSV or XLSX file with your own selling prices and a mapping with two fields, `sku`
and `retail_price` (see [examples/retail_mapping.json](examples/retail_mapping.json)). The file is
read for each analysis and its prices are not stored.

- Gross profit = retail price − wholesale cost. Gross margin = gross profit ÷ retail price.
- Minimum price for the target = wholesale cost ÷ (1 − target margin), rounded up to the currency's
  smallest unit.
- **Previous and current margins both use the retail price you supply**, so the difference shows
  only the effect of the cost change. The previous margin is not a record of past earnings.
- This is gross margin, not net profit. Shipping, transaction fees, taxes, overhead and other
  expenses are excluded. Use prices without sales tax or VAT if your costs exclude it.
- The supplier's list price (MSRP) is never used as your price.
- A supplier's first catalog shows margins too, without changes or an old margin.
- A Shopify product CSV export works as the price file. Map `sku` and `retail_price` to `SKU` and
  `Price`, or `Variant SKU` and `Variant Price` in older files. The desktop application offers this
  by itself. Rows that only add a picture are skipped and counted.
- SKUs must match exactly. Two suppliers can use the same SKU, so the price file should cover only the
  chosen supplier's products. For a Shopify file, choose the vendor (`vendor` in the retail mapping).
  Otherwise no margin is shown for a SKU that another stored supplier also has in its latest catalog,
  if the price file covers both. A supplier that is not stored cannot be noticed.
- A missing or zero retail price, or a missing cost, gives `unknown`. A duplicated SKU or a zero cost
  gives `needs_review`. No margin is calculated for either.
- Displayed percentages are rounded to two decimals, but the comparison with the target is exact.

## How problems are handled

- Every non-blank row is stored with its original values, even if its SKU or cost is unusable.
- Duplicate SKUs are reported and not compared; no row is picked over the others.
- "Missing" means absent from the latest file, not discontinued. If at least a quarter of the products,
  and at least five, are absent from one of the files, the results say that it may be incomplete.
- With `units`, the cost is the case price divided by the units, kept to six decimals. Without a usable number
  of units the cost is unknown.
- A new column with numbers, while the cost still comes from the old one, is pointed out before saving.
- Values to the right of the last column name are an error in a CSV file, where they may mean that the values
  have moved. In an Excel file they are only mentioned.
- A cost of zero needs review and is not counted as a decrease.
- An import where most costs doubled or halved is pointed out: the price may now be per case.
- An import that looks like another supplier's file is pointed out before it is saved.
- A SKU that seems to have lost its leading zeros is pointed out but not merged.
- A file is refused as a whole if its quoting is broken, its columns do not fit the mapping, or
  every SKU or every cost is unusable.

## Tests

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
```

`tests/test_gui.py` opens real windows and takes about 90 seconds; the rest takes about 10.
