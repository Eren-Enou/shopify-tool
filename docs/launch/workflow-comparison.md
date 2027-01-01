# The application compared with spreadsheet formulas

Measured on 31 December 2026 with `python docs/launch/workflow_comparison.py`, on one Windows 11
computer. All products are made up and come from a fixed seed, so anyone can repeat it.

**What this does not show:** how long a person takes. Nobody was timed. It gives no basis for a claim
about hours or money saved.

## Task

A supplier's old and new price list, 2,000 products each, prices per case, column names on row 4. A shop
sells 400 of them. Find the products that fell below a 40% gross margin, the price that restores it, the
products that are gone, and the rows that cannot be trusted. The right answers come from the changes that
were put into the files, not from either method.

The formulas are what a practiced user would write: cost per unit, an exact `VLOOKUP` into both lists, two
margins, a comparison with the target, and `ROUNDUP`. LibreOffice calculated them. Microsoft Excel was not
available.

## Accuracy

| To find | Application | Formulas |
| --- | --- | --- |
| 24 products newly below the target | 24, none wrong | 24, none wrong |
| 24 prices that restore the margin | 24 right | 24 right |
| 7 products that are gone | 7 | 7, as `#N/A` |
| 14 rows that cannot be trusted | 14 | 10, as errors. **Missed 4 SKUs listed twice with different prices:** `VLOOKUP` takes the first |

Someone who also counts duplicates, with `COUNTIF` for example, would find those four as well.

## Work

An action is one click, choice, entry, formula or paste. Counted from the steps, not observed.

| | Application | Formulas |
| --- | --- | --- |
| First time: both lists, prices, result, report | 25 actions, no formulas | About 18 actions, 8 of them formulas to write correctly |
| Every later list | 6: import, pick, confirm; filter, export, save | About 7: move the new list to the old sheet, paste the next one, extend two ranges, filter, save |
| Computing, to the result | 0.3 s | Not comparable |
| Computing, to the report | 0.3 s more | |
| Questions or errors to resolve by hand | 14 rows, each with a reason | 10 errors to interpret, 4 doubtful rows not shown |

## What follows

- For a practiced spreadsheet user with one tidy supplier, the application is **not** clearly less work.
- It can help where the formulas depend on care: duplicates, lists that are incomplete, changed columns,
  lost leading zeros, case prices, and a history of earlier lists.
- It should be most useful to people who do not write lookups, or who have many suppliers. That is an
  assumption to test with real users, not a result.
