# Compatibility with real price lists

Checked on 30 and 31 December 2026 with files that suppliers, or their sales representatives, offer for
download on public pages. The files, their addresses and checksums are kept outside this repository.
Suppliers are described by trade only. None of them was contacted or endorses this application.

## Result

Fourteen price sheets from nine suppliers, with 20 to 67,833 products each. **All fourteen could be read
without changing them in Excel.** Each needed its columns chosen once. The files of a tenth supplier, two
order forms of a plant nursery, cannot be used.

| Trade, country | Products | What was unusual | Set up by hand | Result |
| --- | --- | --- | --- | --- |
| Door hardware, US | 67,833 | Size | Columns, sheet | Works. Takes about 5 s to open |
| Cabinet hardware, US | 5,647 | | Columns, sheet | Works |
| Kitchen sinks, US | 858 | Names on row 3; prices of two dates side by side; SKUs stored as numbers | Columns, row | Works. Choose the new price column each time |
| Bathtubs, US | 14,175 | A text instead of a price in 6,729 rows; 67 SKUs on two rows | Columns, sheet | Works for products with a price. The others are marked |
| Bathroom fittings, US | 7,651 | Errors such as `#N/A` among the barcodes; some SKUs twice | Columns, sheet | Works |
| The same, clearance | 20 | Names on row 3 | Columns, sheet, row | Works as a supplier of its own |
| Plumbing, US | 2,934 | Names on row 2; stray cells right of the table | Columns, sheet, row | Works |
| The same, parts | 960 | SKUs stored as numbers | Columns, sheet | Works as a supplier of its own |
| Organic food, UK, CSV | 5,871 | Price per case; 690 rows without a case size | Columns, units per case | Works. Rows without a case size have no cost |
| The same as XLSX | 5,871 | SKUs stored as numbers | Columns, units per case | Works |
| Cleaning refills, UK | 112 | Names on row 7; price per case, including VAT | Columns, sheet, row, units per case | Works |
| Electrical controls, DE | 516 | Names on row 8 | Columns, sheet, row | Works |
| Switches, AT, April | 14,897 | Names on row 8; legend rows in the table | Columns, sheet, row | Works |
| Switches, AT, July | 15,199 | Names on row 10; sheet and all columns renamed since April | Columns, sheet, row again | Works |
| Plant nursery, US | | Order form: no item numbers, colors as columns | | **Cannot be used.** There is no SKU |

**Immediately, without any choice:** none, by design. The application never guesses a column.

## Comparing two versions

- **Genuine:** the switch manufacturer's lists of April and July 2026. 302 products were new, 14,872
  unchanged and 25 legend rows needed review. Nothing was missing and no change was reported falsely.
  Prices are the same in both lists, so this says nothing about finding price changes.
- **Controlled copies, not historical files:** the sink list has the September and the November price of
  every product. Two files were made from it, one per date. With the right column chosen, 48 real cost
  decreases were found.
- No supplier was found that publishes two complete lists with different prices.

## Defects found and resolved

Each is rebuilt with made-up products in `tests/test_real_layouts.py` or `tests/test_gui.py`.

| Defect in 1.0.0rc2 | Seen with | Now |
| --- | --- | --- |
| **A case price was taken for a unit price.** 4,655 of 5,181 foods seemed to be sold below cost | Food, refills | An optional column for the units per case. A notice when most products seem to be sold below cost |
| **Old prices were read without a word** when the supplier added a column with new prices beside them | Sinks | The review names the new column and asks to check |
| A stray cell right of the table cost 11 products their price | Plumbing | In Excel files the price is kept and the stray cells are mentioned. In CSV files it stays an error, because the values may have moved |
| The same warning appeared thousands of times and hid the others | Sinks, food | One warning with the number of rows |
| For a shop that sells 150 of 14,108 products, 12,901 needed attention | Bathtubs | With your prices loaded, only products you sell count: 150, because every price in that test rose |
| It was hard to see which row holds the column names, and each attempt read the file again | Seven sheets | Click the row. The file is read once |
| Excel files without formulas were read twice | All | Read once. About 15,000 rows with many columns take 5 to 6 s instead of 8 to 10 s |

## Shopify files

- Shopify's sample `product_template.csv`: recognized; all 16 variants of 3 vendors read, no problems.
- One file of a real shop: a supplier publishes its own product export as an Excel sheet, with Shopify's
  older column names. It was recognized: 172 variants, 681 picture rows, one variant without a SKU.
  **The shop, or the supplier, had saved it again as Excel. A CSV file straight from a store's export has
  not been tried**, so this is not yet proof of compatibility with real stores.
- In that file one company is spelled as a vendor in four ways. You can choose one of them or all vendors,
  not several. Use all vendors in such a case.

## Limits that remain

- A case size such as "2 each" is not a number. The cost is then unknown, with the reason.
- A price list with separate sheets for separate ranges has to be added as several suppliers.
- Whether a price includes VAT has to be checked by the user. The application cannot see it.
- Order forms without item numbers and prices laid out by color or size across columns cannot be read.
