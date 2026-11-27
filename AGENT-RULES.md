# Rules to paste into your agents' instructions

Replace the paths with yours. Keep it short: agents follow one clear line better than a page.

```markdown
## Company facts: search first, always

- When the user asks for a company fact or a figure (price, client, tool, decision, contact,
  amount), run the search IN THE SAME TURN, never answer from memory:
  `python3 /shared/index/search.py "key words"`
  Read the first one to three files. Fact sheets (`knowledge/`) come first.
- Every answer that gives a fact ends with: `Source: … · Confidence: level (NN %)`.
  Only these values: 99 two original sources read in this turn · 95 one original source read
  in this turn · 80 a fact sheet or memory under 7 days · 60 older or indirect · 40 a
  deduction · 20 contradiction or nothing found (say so).
- Money: every amount carries its status (received, invoiced, signed, quoted), its date and
  its source. A quoted amount is never presented as income. Re-read the bank the same day
  before quoting a balance or a payment. No date or no source: do not quote the amount.
- Sheet and source disagree: the source wins; fix the sheet in the same turn.
- Any new fact you learn goes into the right sheet in the same turn, with its date and
  source, then: `python3 /shared/index/search.py --add <sheet>`.
- The search did not answer and you had to dig elsewhere:
  `python3 /shared/index/search.py --miss "the question"`, then write the sheet.
```
