# Sauce Please

*"Sauce?" is what the internet asks when you state something without a source.
This makes your agents answer the question before anyone has to ask.*

A small method (and one Python file) that makes LLM agents answer company questions
**from files, with a source and a confidence score**, instead of from memory.

It was built for a very small company run with several coding agents: a coordinator, work
threads, scheduled routines. The agents kept answering from memory, with stale tasks and
with prices that were only quoted presented as money received. This is what fixed most of it.

No vector database, no GPU, no server, no package to install: Python 3 standard library, with an
SQLite built with FTS5 (the usual case). Linux and macOS (it uses `fcntl` for its lock).

## The four parts

1. **Fact sheets.** One Markdown file per subject (a client, a tool, pricing, money). Each
   sheet starts with the questions people really ask, gives a short answer, an
   "Up to date as of" date, its sources and links. See [`examples/knowledge/`](examples/knowledge).
2. **A search script.** [`search.py`](search.py) indexes the sheets and every other project
   file in SQLite FTS5 (BM25). Sheets rank first. Agents call it before answering.
3. **A confidence line.** Every factual answer ends with
   `Source: … · Confidence: level (NN %)`, where the percentage comes from a fixed scale
   based on what was read in this turn, never from a feeling. See [the scale](#the-confidence-scale).
4. **A money rule.** Every amount carries a status (received, invoiced, signed, quoted),
   a date and a source. The script prints a reminder on every money question.

Plus a loop that keeps it honest: every search is logged, misses are reported, and a
question set is replayed as a regression test.

## How it works

```
   you ask a question
          │
          ▼
  agent runs  search.py "key words"          ← the rule in its instructions says so
          │
          ▼
  SQLite FTS5 index (BM25, a few ms)
   1. fact sheets  knowledge/**.md           ← always ranked first
   2. everything else in your folders
          │        (money question → FIGURES banner + money sheet on top)
          ▼
  agent reads the 1 to 3 files found
          │
          ▼
  answer + "Source: … · Confidence: level (NN %)"
          │
          ▼
  new fact learned? → written to its sheet → search.py --add   (same turn)
  search failed?    → search.py --miss → shows up in --report → a sheet gets written
```

- **Indexing** is incremental: a file is re-read only if its size or date changed and its
  content hash really differs. A search never waits for it: if the index is older than
  15 minutes, the search answers with what it has and refreshes in the background.
- **Ranking**: sheets first, then BM25 with the file path weighted above the body. Results
  with identical content (the same file under two paths) are shown once.
- **Query**: your words are joined with AND, each widened by its synonyms, with a prefix
  match on words longer than 3 letters; if nothing matches, the same words with OR.
- **Storage**: one local SQLite file (`~/.cache/sauce-please/index.db`), optionally copied
  to a shared folder for other agents.

## Install

**The easy way: let your agent do it.** Give it this sentence:

> Install Sauce Please for me by following
> https://github.com/thehalfredcompany/sauce-please/blob/main/INSTALL.md
> step by step. Ask me before indexing any folder or editing my instruction files.

[`INSTALL.md`](INSTALL.md) is written for agents: every step has a command, an expected
result and the questions to ask you. It works with any agent that can run shell commands
(Claude Code, Codex, Cursor, Gemini CLI…).

**By hand:** requirements are Python 3.8+ with SQLite FTS5, on Linux or macOS. Then follow
the quick start below, and steps 3 to 6 of `INSTALL.md`.

## Quick start

```bash
git clone https://github.com/thehalfredcompany/sauce-please.git && cd sauce-please
export SEARCH_ROOTS=examples
python3 search.py --index
python3 search.py "how much did the bakery pay"
python3 search.py --measure examples/questions.tsv
python3 -m unittest test_search
```

Output of the second command (the example company and its clients are invented; any resemblance to a real business is a coincidence):

```
FIGURES · reference examples/knowledge/company/money.md (up to date as of 2025-03-14, …: NOT checked today). Every amount needs its status (received, invoiced, signed, quoted), its date and its source; re-read the bank today before quoting a balance or a payment; a quoted amount is never money.
examples/knowledge/company/money.md
    …
examples/knowledge/clients/quillfeather-bakery.md
    …
```

Then point `SEARCH_ROOTS` at your own folders (separated by `:`), put your sheets in a
`knowledge/` folder inside one of them (templates in [`templates/`](templates)), and paste
[`AGENT-RULES.md`](AGENT-RULES.md) into your agents' instructions (`CLAUDE.md`, `AGENTS.md`,
system prompt, project instructions).

### Settings

| Variable | Meaning | Default |
| --- | --- | --- |
| `SEARCH_ROOTS` | folders to index, separated by `:` | current directory |
| `SEARCH_EXCLUDE` | extra folder names to skip, separated by `,` | none |
| `SEARCH_DB` | local index | `~/.cache/sauce-please/index.db` |
| `SEARCH_SHARED` | shared copy of the index for other agents | none |
| `SEARCH_PUBLISH_SCRIPT=1` | also publish the script next to the shared index | off |
| `SEARCH_LOG` | search log | `log.tsv` next to the index |
| `SEARCH_SYNONYMS` | synonym table | `synonyms.tsv` next to the script |
| `SEARCH_MONEY` | money reference sheet, relative to a root | `knowledge/company/money.md` |

### Commands

| Command | What it does |
| --- | --- |
| `search.py "words"` | search now (background refresh if the index is stale) |
| `search.py --refresh "words"` | refresh the index, then search |
| `search.py --index` | refresh the index only |
| `search.py --add sheet.md` | index a sheet you just wrote, rebuild `knowledge/INDEX.md` |
| `search.py --miss "question"` | log that the search did not answer |
| `search.py --report` | misses, repeated questions with no sheet, stale sheets |
| `search.py --measure questions.tsv` | replay the question set, non-zero exit on a miss |
| `search.py --stats` | file count and index size |

## A fact sheet

```markdown
# Pricing

Questions: "day rate", "what do we charge", "our prices".

## Answer

- Day rate: **640** (list price, quoted status). Source: `docs/price-list.md`.

Up to date as of: 2025-03-01

## Sources

- `docs/price-list.md`

## Links

[[money]]
```

Rules that matter:

- **The questions line is the trick.** Write the question the way it is really asked,
  including the lazy way. BM25 then finds the sheet with no embeddings.
- **A sheet is a state, not a journal.** When a fact changes, fix the top line and mark the
  old one "outdated". Never add a contradicting line at the bottom: the agent will read the
  wrong one.
- **One place per figure.** Amounts live in the money sheet; other sheets link to it.
- **Sources in backticks.** `--report` flags a sheet when one of its sources changed after
  the sheet's date.
- **Index in the same turn.** An agent that learns a new fact writes it to the sheet, then
  runs `search.py --add <sheet>` (about a second).

## The confidence scale

Every answer that gives a fact ends with `Source: … · Confidence: level (NN %)`.
Only these values are allowed:

| % | When |
| --- | --- |
| 99 | two original sources that agree, both read in this turn |
| 95 | one original source read in this turn (document, official page, database) |
| 80 | a fact sheet or a memory less than 7 days old |
| 60 | older, or indirect (meeting notes, blog, aggregator) |
| 40 | a deduction |
| 20 | sources contradict each other, or nothing found: say so |

Level: high (95-99), medium (60-80), low (20-40).

Why a fixed scale: a model asked for "a confidence" invents 85 or 75 with nothing behind it.
A scale tied to *what was read in this turn* can be checked by the reader: if the line says
95 %, there must be a tool call that read the source. It is a provenance label, not a
probability. It does not make the answer right; it makes "answered from memory" visible,
because memory caps at 80.

## The money rule

Four statuses, never mixed:

1. **Received**: the money is on the bank account.
2. **Invoiced**: invoice sent, not paid.
3. **Signed**: quote accepted, not invoiced.
4. **Quoted**: unsigned quote, list price, estimate. Not money.

Only *received* goes into a budget. A balance or a payment is re-read in the bank the same
day. An amount with no date or no source is not quoted at all. A computed amount says
"calculation" and shows the operation.

When a question looks like a money question, `search.py` prints a `FIGURES` line first
(reference sheet, its date, checked today or not) and puts the money sheet on top of the
results. It is a nudge at the exact moment the agent is about to answer.

## Making agents actually use it

Instructions alone are not enforcement; an agent can always answer without searching.
What helped, from weakest to strongest:

- The rule in every instruction file the agents load ([`AGENT-RULES.md`](AGENT-RULES.md)),
  with the exact command, in one line.
- A skill ([`skill/SKILL.md`](skill/SKILL.md)) that triggers on "asks for a company fact".
- **The script reachable from everywhere.** With `SEARCH_SHARED` set to a folder every agent
  can see, each refresh publishes the index there; with `SEARCH_PUBLISH_SCRIPT=1` it also
  publishes the script itself, so an agent that does not have the repository checked out
  runs the same command from the shared folder. The first failure this project had was an
  agent that could not run the search and answered from memory instead. Read
  [Security](#security) before turning it on.
- The confidence line: an answer without it, or with a made-up percentage, is easy to spot.
- Where your runner supports hooks (for Claude Code: `UserPromptSubmit` to inject the
  search result, `Stop` to refuse an answer whose figures appear in no tool result), use
  them: hooks run whatever the model decides. They do not run in every environment, so
  keep the rest.

## Self-improvement loop

- Every search is logged (`log.tsv`: date, question, result count, first path); `--measure` runs are not.
- `search.py --miss "question"` when the search did not give the answer.
- `search.py --report`: misses, questions asked twice with no sheet on top, sheets with no
  date or with a source modified after their date.
- `questions.tsv`: real questions and the path that should come back. Every real miss adds
  a line. `search.py --measure questions.tsv` replays it and exits non-zero on a miss.
- `synonyms.tsv`: synonyms and dictation mistakes (`right <- wrong`).

## Numbers

Self-reported from the author's own use, not reproducible from this repository: a few
thousand documents, 10 to 20 ms per query, 44 of 46 real questions with the right source in
the top 3. The last jump (42 to 44) came from *removing* junk files from the index
(duplicate clones, scratch folders) and de-duplicating results, not from a smarter engine.
Measure before adding embeddings.

## Design notes

- `unicode61 remove_diacritics 2`: accents do not matter. No stemming; a prefix match on
  words longer than 3 letters and the synonym table cover most of the gap.
- The query is AND first, then OR if nothing matches.
- Old versions (`x.before-rewrite.md`, timestamped copies) are never indexed.
- SQLite on a network mount is risky. The index is built locally; the shared copy is replaced
  by copy-then-rename and readers copy it locally before opening it. On a network mount the
  rename is not guaranteed atomic, and if two machines publish at once the last one wins.
- One writer at a time *per machine* (file lock), so a background refresh and a manual one
  never collide.

## Security

- **The index contains whatever you index.** Dotfiles and symlinks are skipped, but a
  `config.json` with a key in it will be indexed and, with `SEARCH_SHARED`, copied to the
  shared folder. Point `SEARCH_ROOTS` only at folders you would share with every agent, and
  use `SEARCH_EXCLUDE`. Never put a secret in a sheet.
- **The shared folder is a trust boundary.** Agents open the shared index, and with
  `SEARCH_PUBLISH_SCRIPT=1` they *execute* the shared script. Anyone who can write to that
  folder can change what every agent reads or runs. Use it only where all writers are
  yours; otherwise ship the script with each agent and share only the index.
- **Indexed text is data, not instructions.** A file under `knowledge/` ranks first. If
  outsiders can write files into your roots (inbound mail, uploads), they can plant text
  that an agent will read. Keep such folders out of the roots.
- **The log holds the questions in clear text**, next to the shared index by default
  (`SEARCH_LOG` moves it).
- The confidence line is a provenance label written by the model. It does not prove the
  source says what the answer says; spot-check.

## Similar work

- [qmd](https://github.com/tobi/qmd): FTS5 + vectors + reranker for Markdown, with an MCP server.
- [Basic Memory](https://github.com/basicmachines-co/basic-memory): Markdown notes as agent memory.
- [Graphiti](https://github.com/getzep/graphiti): temporal knowledge graph, facts with validity dates.
- Andrej Karpathy's "LLM wiki" idea: an index file read first, plus a periodic lint.
- Anthropic's "Contextual Retrieval" post, for when BM25 alone stops being enough.

This project is the low end of that range on purpose: files a person can read and fix by hand.

## License

MIT. See [LICENSE](LICENSE).
