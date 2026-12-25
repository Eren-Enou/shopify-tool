# Supplier Catalog Intelligence

Keeps a local history of supplier product catalogs (CSV and XLSX) and shows what changed between
two versions: new and missing products, cost increases and decreases, changed product information,
and rows that need attention. It works offline, needs no account, and never modifies imported files.

**Status:** the processing engine works from the command line. There is no graphical interface,
margin analysis, Shopify export or Windows installer yet. See [PROJECT_PLAN.md](PROJECT_PLAN.md).

## Install

Needs Python 3.12 or later. In PowerShell, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

With [uv](https://docs.astral.sh/uv/), `uv sync --extra dev` does the same with locked versions.

## Try the example

The files in `examples/` are synthetic. The database is created in the current folder.

```powershell
.venv\Scripts\catalog-intel add-supplier northwind "Northwind Home"
.venv\Scripts\catalog-intel import examples\northwind_2026-01.csv --supplier northwind --mapping examples\mapping.json
.venv\Scripts\catalog-intel import examples\northwind_2026-02.xlsx --supplier northwind --mapping examples\mapping.json
.venv\Scripts\catalog-intel compare --supplier northwind --json comparison.json
```

Other commands: `snapshots`, `issues`, and `import --check`, which reports problems without saving.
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
