# ledger

Monthly invoice totals per supplier, from the exports that suppliers send us.

    python3 -m ledger 2026-03                 # totals for March, from data/
    python3 -m ledger 2026-03 --data DIR      # from another directory
    python3 -m pytest -q                      # tests

Each export is a CSV file with the columns `supplier,invoice,date,amount`. Suppliers may end a file with a trailer line, and they sometimes resend invoices that an earlier export already had.
