---
name: find-company-fact
description: When the user asks for a company fact or figure (price, client, tool, decision, contact, document, amount), and whenever an agent learns a new fact to record. Fact sheets first, then the search index, then anything else.
---

# Find a fact, and record every new one

Goal: answer as fast as from memory, with the same answer a full dig would give, and make
sure whatever an agent learns is found next time.

## Search: stop as soon as the answer is there

1. The table of contents of the sheets: `knowledge/INDEX.md`, then the sheet.
2. The index (milliseconds): `python3 search.py -n 5 "key words"`. Short, precise words
   (names, numbers, trade words). Read the first one to three files. Nothing: one synonym,
   once.
3. Anything slower (chat history, mailboxes) only if 1 and 2 gave nothing; say so, then
   `python3 search.py --miss "the question"` and write the sheet.

## Answer

- The answer first, in one to three lines, then `Source: … · Confidence: level (NN %)`
  (fixed scale, see README).
- Money question: the output starts with a `FIGURES` line. Give each amount with its status,
  date and source; check the bank the same day for a balance or a payment.
- Sheet and source disagree: the source wins; fix the sheet in the same turn.

## Record

1. Every new fact goes into the sheet of its subject in the same turn, with date and source.
2. No sheet: create it (title, Questions, Answer, Up to date as of, Sources, Links).
3. `python3 search.py --add <sheet>`.
4. Never a secret in a sheet.

## Safety net

`python3 search.py --report`: misses, repeated questions with no sheet, stale sheets.
`python3 search.py --measure questions.tsv`: the regression test.
