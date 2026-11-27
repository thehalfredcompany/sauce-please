# Money: what came in, what is owed, what is only quoted

Questions: "how much did we receive", "who owes us", "balance", "cash", "monthly income", "revenue this month", "budget".

**Reference sheet for every money figure.** Other sheets link here instead of repeating amounts.

## Rule

Every amount carries **its status, its date and its source**. Four statuses, never mixed:

1. **Received**: the money is on the bank account.
2. **Invoiced**: invoice sent, not paid.
3. **Signed**: quote accepted, not invoiced yet.
4. **Quoted**: unsigned quote, list price, estimate. This is not money.

Only *received* goes into a budget. Before any money plan: re-read the bank the same day.

## Answer (state as of 2025-03-14, read from the bank export)

### Balance

- **4,210.50** on the main account as of 2025-03-14 (source: `docs/bank-export-2025-03.csv`).

### Received

| Date | Client | Invoice | Amount | Source |
| --- | --- | --- | --- | --- |
| 2025-03-03 | Quillfeather Bakery | INV-2025-004 | 1,800.00 | bank export, line 3 |
| 2025-02-11 | Mossgate Dental | INV-2025-002 | 950.00 | bank export, line 2 |

### Invoiced, not paid

| Sent | Client | Invoice | Amount | Due | Source |
| --- | --- | --- | --- | --- | --- |
| 2025-03-10 | Mossgate Dental | INV-2025-005 | 950.00 | 2025-04-09 | `docs/invoices.md` |

### Signed, not invoiced

- Quillfeather Bakery, online ordering: **6,000.00** signed 2025-02-20 (quote Q-2025-007). Deposit of 30 % already received: 1,800.00 (calculation: 6,000 × 30 %, invoice INV-2025-004). Still to invoice: 4,200.00 (calculation).

### Quoted (not money)

- Pebblewick Kayaks, booking site: **3,900.00** quoted 2025-03-12 (quote Q-2025-009), no answer yet.
- ~~Mossgate Dental, monthly care 180.00~~ **outdated**, replaced on 2025-02-01 by 150.00/month (see [[mossgate-dental]]).

Up to date as of: 2025-03-14

## Sources

- `docs/bank-export-2025-03.csv`
- `docs/invoices.md`

## Links

[[quillfeather-bakery]] [[mossgate-dental]] [[pricing]]
