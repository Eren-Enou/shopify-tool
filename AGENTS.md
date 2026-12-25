# Development conventions

Read `PROJECT_PLAN.md` for scope and status. Setup and commands are in `README.md`.

## Layout

`src/catalog_intel/`, in dependency order:

| Module | Responsibility |
| --- | --- |
| `model.py` | Shared data types and `CatalogError` |
| `mapping.py` | Validated column mapping |
| `ingest.py` | CSV/XLSX file to rows of cells |
| `normalize.py` | Rows to canonical records plus issues |
| `store.py` | SQLite suppliers, saved mappings, snapshots and schema migrations |
| `compare.py` | Two snapshots to a structured result |
| `retail.py` | Merchant price file to retail prices plus issues |
| `pricing.py` | Comparison and retail prices to gross margin analysis |
| `cli.py` | Presentation only; the desktop interface will sit beside it |

Exports go in `export_*.py` when they are built. Keep Shopify details
out of the other modules.

## Rules

- Money is `Decimal`, stored as text. Never use `float` arithmetic for it.
- Identifiers are text. Keep leading zeros. SKUs are only unique within a supplier.
- Never drop a row, choose between duplicates, or guess a mapping. Record an `Issue` instead.
- Snapshots are immutable, enforced by database triggers. Never write to source files.
- "Missing" is not "discontinued".
- Raise `CatalogError` with a message a shop owner understands for anything the user can fix.
- Unknown is not zero. When a cost or retail price is missing or ambiguous, return `None` with a
  reason and an `unknown` or `needs_review` status.
- Comparison status and margin status are separate. Say "gross margin", never "net profit".
- A schema change needs a new `SCHEMA_VERSION` and a new step in `MIGRATIONS`; never edit a released
  step. `tests/data/schema_v1.sql` is a real version 1 database: keep it, and add one per version.
- No network access, accounts, paid APIs or telemetry. New dependencies need a permissive license.
- Only synthetic catalogs may be committed, and only in `examples/`.
- Do not add an open-source license without the owner's approval.

## Before committing

Run `pytest`, `ruff check .` and `ruff format --check .`. Use conventional commit messages. Do not
force-push or rewrite history.
