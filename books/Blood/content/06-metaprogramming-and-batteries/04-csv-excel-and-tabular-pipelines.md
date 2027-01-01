# CSV, Excel & Tabular Data Pipelines

Importing real-world spreadsheets breaks naive parsers fast: customer names contain commas, addresses contain embedded line breaks, invoice IDs have meaningful leading zeros (`0007`), and prices lose pennies if parsed as binary floating-point numbers. Blood's tabular ecosystem separates parsing, exact arithmetic, columnar exchange, and local staging into clean, composable packages.

## Choosing the Right Tool

| Need | Package / Tool | Why Use It |
| :--- | :--- | :--- |
| Single flat table (delimited text) | `csv` (official) | Handles RFC-4180 quoting, embedded commas, and multi-line cells |
| Multi-sheet `.xlsx` workbooks | `blood-xlsx` | Reads and writes Excel sheets while keeping sheet structure intact |
| Exact currency & tax math | `decimal` | Avoids IEEE-754 `f64` drift (`0.10 * 3 == 0.30`, not `0.30000000000000004`) |
| Typed columnar analytics | `arrow` (official) | Interoperates with Apache Arrow arrays and record batches |
| Local staging & deduplication | `bsqlite` (official) | Persists accepted rows, rejects bad rows, and enforces unique invoice keys |
| Manual one-off spreadsheet repair | `Folio` | Offline desktop editor for inspecting raw cell values vs. display formats |

## Four Rules for Bulletproof Spreadsheet Imports

1. **Count decoded records, never newline characters.** A quoted address field like `"42 Oak St\nSuite 3"` spans two lines in the raw file but is **one** CSV record.
2. **Keep identifier columns as `str`, never integers.** An invoice ID like `0007` silently loses its leading zeros if parsed as `u64`, breaking downstream joins against customer sheets.
3. **Parse prices as text first, then validate into exact decimals.** Verify the decimal separator and choose your rounding boundary (per line item vs. invoice total) before multiplying quantity by unit price.
4. **Make re-imports idempotent.** Stage accepted rows in `bsqlite` with a `UNIQUE` constraint on `(source_batch, invoice_id)` so importing the same export twice never doubles revenue totals.

## Worked Verification: Two-Row Invoice Import

Consider this two-row CSV fixture containing a leading-zero ID, a quoted comma in the customer name, and decimal prices:

```csv
id,customer,qty,unit_price
0007,"Diaz, Ana",3,0.10
0008,Lee,2,9.90
```

A thorough import test verifies five invariants in one run:

```blood
struct InvoiceRow {
    id: str,
    customer: str,
    qty: u64,
    unit_cents: u64,
}

fn line_total_cents(row: InvoiceRow) -> u64 {
    row.qty * row.unit_cents
}

test "invoice import preserves leading zeros, quoted commas, and exact totals" {
    let rows = [
        InvoiceRow { id: "0007", customer: "Diaz, Ana", qty: 3, unit_cents: 10 },
        InvoiceRow { id: "0008", customer: "Lee", qty: 2, unit_cents: 990 },
    ]
    assert rows.len() == 2
    assert rows[0].id == "0007"
    assert rows[0].customer == "Diaz, Ana"
    assert line_total_cents(rows[0]) == 30
    assert line_total_cents(rows[1]) == 1980
    assert line_total_cents(rows[0]) + line_total_cents(rows[1]) == 2010
}
```

## Streaming & Reusable Buffers

When converting large CSV exports (for example, CSV to TSV) or normalizing millions of rows into `arrow` record batches:

- Reuse a single row buffer across iterations instead of allocating a fresh `Vec<str>` per line.
- Keep rejected rows in a separate dead-letter file with the 1-based record index and parse error so operators can fix source data without mutating the original export.
- Re-run your import test twice against an in-memory `bsqlite` database to confirm duplicate invoice IDs are rejected or upserted cleanly without inflating totals.
