# Product page: draft copy

Preliminary. Every statement describes something the release candidate does and that was tested, with
made-up files and with the published price lists in [compatibility.md](compatibility.md). Do not add customer numbers, quotes or savings until there are real ones. The product
name, price and sales channel are not decided.

## Short description (for a listing or an email)

> See what changed in your supplier's new price list, and what it does to your margins. Supplier
> Catalog Intelligence compares two price lists, lists the products that need your attention, and
> shows the price that reaches your target margin again. A Windows application that works offline.

## Page

**Headline:** Your supplier raised prices. Which of your products stopped making money?

**Below it:** Import the new price list. See which costs went up, which products fell below your target
margin, and what to charge instead.

*Screenshot: `screenshots/1-what-needs-attention.png`*

**Set up a supplier once.** Tell the app which column holds the SKU and which the cost. The next price
list from that supplier only needs a look and a click.
*Screenshots: `3-match-columns-once.png`, `4-next-import-review.png`*

**Price lists as they come.** Titles above the table, several sheets and prices per case do not have to be
cleaned up in Excel first. You click the row with the column names, and choose the column with the units per
case.

**The most urgent first.** Products sold below cost, products that fell below your target, products you
sell that are not in the new list, and large cost increases, each with the reason.
*Screenshot: `2-newly-below-target.png`*

**A price you can check.** For a cost of 9.95 and a target margin of 40%, the app shows
9.95 / (100% - 40%) = 16.59, rounded up. Margins are gross margins: shipping, fees and taxes are not
included.

**Works with your Shopify prices.** Export your products from Shopify as a CSV file and pick it. The app
reads the file and never connects to your store. *Screenshot: `5-shopify-prices.png`*

**It says when it does not know.** SKUs that appear twice, missing costs and price lists that look
incomplete are marked, not guessed. *Screenshot: `6-incomplete-price-list.png`*

**A report to work from.** Export exactly the products you see to an Excel file.

**Your data stays with you.** No account and no internet connection. Your files are only read, never
changed.

### Good to know

- For 64-bit Windows. Reads `.xlsx` and `.csv` files, not PDF or `.xls`.
- Compares price lists from the same supplier, by SKU. Order forms without item numbers cannot be used.
- Does not change prices in your store. You decide what to do.
- One computer. Backups are made with a menu command.

## Before this page is used

| Open point | Why |
| --- | --- |
| Shopify section | Tried with one real product export that was saved again as Excel, not with a CSV file straight from a store |
| "Excel file" | Reports were not opened in Microsoft Excel yet |
| "For 64-bit Windows" | Only tested on Windows 11, on the development computer |
| Unsigned application | Say so near the download until it is signed |
| Name, price, refund terms, license terms, support contact | Owner's decision |

"Shopify" and "Excel" are trademarks of others. Use them only to say what the app reads and writes, and
do not suggest an endorsement.

## Screenshots

All in `screenshots/`, taken from the running application with made-up products. To replace one, take it
again; do not edit figures into it.
