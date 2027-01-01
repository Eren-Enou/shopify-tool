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
| `shopify.py` | Recognizes Shopify's product CSV as a retail price file |
| `describe.py` | Plain wording for results, and what needs attention and why |
| `workflow.py` | Steps shared by the command line and the desktop interface |
| `export_report.py` | Excel report |
| `demo.py` | The demonstration history, made from `examples/demo` |
| `cli.py` | Command line. Presentation only |
| `gui/` | Tkinter interface. Presentation only: `app.py`, `dialogs.py`, `widgets.py`, and `table.py` without Tk. `selftest.py` checks a packaged build |

`packaging/release.py` builds the release. The version is in `src/catalog_intel/__init__.py`.

`docs/evaluation` goes to external testers with the build; `docs/launch` is for the owner. Screenshots
come from the running application and show only made-up products. State only what was
tested, and keep testers' answers out of the repository.

Each export has its own `export_*.py`. Keep Shopify details out of the other modules.

## Rules

- Money is `Decimal`, stored as text. Never use `float` arithmetic for it.
- Identifiers are text. Keep leading zeros. SKUs are only unique within a supplier.
- Never drop a row, choose between duplicates, or guess a mapping. Record an `Issue` instead.
- Snapshots are immutable, enforced by database triggers. Never write to source files.
- A mistaken snapshot is archived, never deleted. Anything that replaces the history keeps a copy of
  it first and asks for confirmation.
- "Missing" is not "discontinued". When a large part of a catalog is absent, the file may be incomplete:
  say so, and do not present its gaps as findings (`Comparison.latest_incomplete`).
- A price that could belong to another supplier's product gives no margin.
- Exported supplier text must stay text: it must never become an Excel formula.
- A cost is for one unit. Divide a case price only by a units column the user chose, and never read units out of
  a text such as "2 each".
- Real price lists, prospects and customer answers belong in `private/`, which Git ignores. A defect found with
  them gets a test with made-up products that have the same layout.
- Raise `CatalogError` with a message a shop owner understands for anything the user can fix.
- Unknown is not zero. When a cost or retail price is missing or ambiguous, return `None` with a
  reason and an `unknown` or `needs_review` status.
- Comparison status and margin status are separate. Say "gross margin", never "net profit".
- In `gui/`, slow work goes through `App.run`. The background function must not refer to widgets:
  freeing a Tk object off the main thread can freeze the application.
- Sizes in pixels go through `px()`, so that they follow the scaling of the screen.
- A schema change needs a new `SCHEMA_VERSION` and a new step in `MIGRATIONS`; never edit a released
  step. The files in `tests/data/` are real databases of earlier versions: keep them, and add one per
  released version.
- No network access, accounts, paid APIs or telemetry. New dependencies need a permissive license.
- Shopify column names come from its documentation. Do not add any that are not documented there.
- Only synthetic catalogs may be committed, and only in `examples/`.
- Do not add an open-source license without the owner's approval.

## Before committing

Run `pytest`, `ruff check .` and `ruff format --check .`. Use conventional commit messages. Do not
force-push or rewrite history.
