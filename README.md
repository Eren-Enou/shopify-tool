# Supplier Catalog Intelligence

Keeps a local history of supplier product catalogs (CSV and XLSX) and shows what changed between
two versions: new and missing products, cost changes, changed product information, and rows that
need attention. With your own retail prices it also shows which products fall below a target gross
margin. It works offline, needs no account, and never modifies imported files.

**Status:** the desktop interface covers import, comparison, margins and an Excel report, and an
early Windows build can be made. There is no Shopify export and no installer yet. See [PROJECT_PLAN.md](PROJECT_PLAN.md).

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

1. **Add supplier**, then **Import catalog** and match the file's columns once. Later files from that
   supplier use the same columns and go straight to the review.
2. Review any problems, then import. Nothing is saved before that.
3. **Your retail prices** adds gross margins. The app remembers the file's location, its columns and
   the target margin for each supplier, and reads the file again each time.
4. **Export to Excel** saves the products the table is showing, in the same order. The workbook also
   has a summary of the whole comparison and a list of problems in the files. Unknown figures are
   left empty. The app never replaces the files the results came from.

History is kept in `%LOCALAPPDATA%\CatalogIntel\catalogs.db`; `--db PATH` selects another file. Use
*File > Back up history* for a copy. To restore one, close the application and put the copy in place
of that file.

### Build the Windows application

```powershell
.venv\Scripts\python -m pip install -e ".[build]"
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

This creates `dist\CatalogIntel`, which runs without Python. Copy the whole folder, not only the
`.exe`. The build is not signed, so Windows may warn about it.

## Try the example on the command line

The files in `examples/` are synthetic. The database is created in the current folder.

```powershell
.venv\Scripts\catalog-intel add-supplier northwind "Northwind Home"
.venv\Scripts\catalog-intel save-mapping --supplier northwind --mapping examples\mapping.json
.venv\Scripts\catalog-intel import examples\northwind_2026-01.csv --supplier northwind
.venv\Scripts\catalog-intel import examples\northwind_2026-02.xlsx --supplier northwind
.venv\Scripts\catalog-intel analyze --supplier northwind --retail examples\retail_prices.csv --retail-mapping examples\retail_mapping.json --target-margin 40 --json analysis.json
```

Other commands: `compare` (without margins), `snapshots`, `issues`, `show-mapping`, and
`import --check`, which reports mapping and data problems without saving.
Add `--help` to any command. `--db PATH`, placed before the command, selects another history file.

## Column mapping

A JSON file states which supplier column holds each field; nothing is guessed. See
[examples/mapping.json](examples/mapping.json).

| Option | Meaning |
| --- | --- |
| `fields` | `sku` and `cost` are required. Optional: `name`, `barcode`, `brand`, `category`, `description`, `msrp` |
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
- SKUs must match exactly. The price file should cover only the chosen supplier's products: another
  supplier's product with an identical SKU cannot be told apart.
- A missing or zero retail price, or a missing cost, gives `unknown`. A duplicated SKU or a zero cost
  gives `needs_review`. No margin is calculated for either.
- Displayed percentages are rounded to two decimals, but the comparison with the target is exact.

## How problems are handled

- Every non-blank row is stored with its original values, even if its SKU or cost is unusable.
- Duplicate SKUs are reported and not compared; no row is picked over the others.
- "Missing" means absent from the latest file, not discontinued.
- A SKU that seems to have lost its leading zeros is pointed out but not merged.
- A file is refused as a whole if its quoting is broken, its columns do not fit the mapping, or
  every SKU or every cost is unusable.

## Tests

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
```
