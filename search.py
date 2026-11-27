#!/usr/bin/env python3
"""Instant search over a folder of Markdown fact sheets and project files (SQLite FTS5, BM25).

Built for LLM agents: they call it before answering any factual question, so answers come
from files with a date and a source, not from the model's memory.

  python3 search.py "day rate"                 # search now; refresh in the background if stale
  python3 search.py --refresh "day rate"       # refresh the index first (slower)
  python3 search.py --index                    # refresh the index only
  python3 search.py --add knowledge/x.md       # index these files right now (after writing a sheet)
  python3 search.py --miss "the question"      # the search did not give the answer: logged
  python3 search.py --report                   # misses, repeated questions without a sheet, stale sheets
  python3 search.py --measure questions.tsv    # replay a question set (query <TAB> expected path parts)
  python3 search.py --stats

Fact sheets (the `knowledge/` folder inside a root) rank before everything else.
Money questions print a FIGURES banner first and put the money reference sheet on top.

Environment:
  SEARCH_ROOTS     folders to index, separated by ":" (default: current directory)
  SEARCH_EXCLUDE   extra folder names to skip, separated by ","
  SEARCH_DB        local index (default ~/.cache/sauce-please/index.db)
  SEARCH_SHARED    shared copy of the index, e.g. on a mount every agent sees (default: none)
  SEARCH_PUBLISH_SCRIPT=1  also publish this script and its synonym table next to the shared
                   index, so an agent without this repository can run the same search.
                   Only if every writer of that folder is trusted.
  SEARCH_LOG       search log (default: log.tsv next to the shared index, else next to the local one)
  SEARCH_SYNONYMS  synonym table (default: synonyms.tsv next to this script)
  SEARCH_MONEY     path of the money reference sheet, relative to a root
                   (default knowledge/company/money.md)
"""

import argparse
import fcntl   # Unix only
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

TEXT = {".md", ".txt", ".py", ".sh", ".js", ".ts", ".json", ".toml", ".yml", ".yaml",
        ".html", ".css", ".sql", ".tsv", ".csv"}
SKIPPED_DIRS = {".git", "node_modules", "dist", "build", ".venv", "venv", "__pycache__", ".cache"}
SKIPPED_FILES = {"INDEX.md", "questions.tsv", "synonyms.tsv"}   # generated or part of the tooling
STOP_WORDS = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "was",
              "what", "which", "who", "how", "do", "does", "did", "my", "our", "we", "i", "with"}
FRESHNESS = 15 * 60        # older than this: a search starts a background refresh
MAX_SIZE = 400_000         # bigger text files are probably generated
KNOWLEDGE = "/knowledge/"
UP_TO_DATE = re.compile(r"Up to date as of\s*:\s*(\d{4}-\d{2}-\d{2})")
# Old versions kept for history must never outrank the current file.
OLD_VERSION = re.compile(r"\.before-|\.old\.|-\d{8}T\d{6}\.\w+$")
MONEY_WORDS = re.compile(
    r"[€$£]|\b(how much|amounts?|paid|pay|payments?|invoic\w*|received|revenue|income|balance|"
    r"cash|quotes?|quoted|deposit|money|price[sd]?|pricing|rates?|budget|vat|tax(es)?|owes?|debt|"
    r"figures?|monthly)\b", re.IGNORECASE)


def roots():
    value = os.environ.get("SEARCH_ROOTS")
    # Absolute paths: the same file must have one path whatever the current directory.
    return [Path(os.path.abspath(p)) for p in value.split(":") if p] if value else [Path.cwd()]


def excluded():
    return {n.strip() for n in os.environ.get("SEARCH_EXCLUDE", "").split(",") if n.strip()}


def db_path():
    return Path(os.environ.get("SEARCH_DB", Path.home() / ".cache/sauce-please/index.db"))


def shared_path():
    value = os.environ.get("SEARCH_SHARED")
    return Path(value) if value else None


def log_path():
    if "SEARCH_LOG" in os.environ:
        return Path(os.environ["SEARCH_LOG"])
    return (shared_path() or db_path()).with_name("log.tsv")


def log(question, count, first=""):
    """One line per search: date, question, result count (-1 = reported miss), first path."""
    try:
        log_path().parent.mkdir(parents=True, exist_ok=True)
        with log_path().open("a") as stream:
            clean = " ".join(question.split())
            stream.write(f"{time.strftime('%Y-%m-%dT%H:%M')}\t{clean}\t{count}\t{first}\n")
    except OSError:
        pass


# --- index -------------------------------------------------------------------------------------

class Busy(Exception):
    """Another index refresh is already running."""


class lock:
    """One index writer at a time on this machine (avoids "database is locked")."""

    def __init__(self, db, wait=True):
        self.path, self.wait = Path(db).with_suffix(".lock"), wait

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open("w")
        try:
            fcntl.flock(self.stream, fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB))
        except BlockingIOError:
            self.stream.close()
            raise Busy() from None
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.stream, fcntl.LOCK_UN)
        self.stream.close()


def connect(db):
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db, timeout=120)
    con.execute("create table if not exists files(path text primary key, size int, mtime real, hash text)")
    con.execute("create table if not exists state(key text primary key, value real)")
    con.execute("create virtual table if not exists doc using fts5(path, body, "
                "tokenize='unicode61 remove_diacritics 2')")
    return con


def walk(root_list, skipped):
    for root in root_list:
        for folder, subfolders, names in os.walk(root):
            subfolders[:] = [s for s in subfolders if s not in SKIPPED_DIRS and s not in skipped]
            subfolders[:] = [s for s in subfolders if not s.startswith(".")]
            for name in names:
                if name in SKIPPED_FILES or OLD_VERSION.search(name) or name.startswith("."):
                    continue          # dotfiles (.env…) often hold secrets: never indexed
                path = Path(folder) / name
                if path.suffix.lower() in TEXT and not path.is_symlink():
                    yield path


def index_file(con, path, known=None):
    """Index one file if it changed. Returns None (skipped), "same", "added" or "changed"."""
    try:
        stat = path.stat()
    except OSError:
        return None
    if stat.st_size > MAX_SIZE:
        return None
    if known and known[0] == stat.st_size and known[1] == stat.st_mtime:
        return "same"
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    digest = hashlib.sha1(raw).hexdigest()
    if known and known[2] == digest:
        con.execute("update files set mtime=? where path=?", (stat.st_mtime, str(path)))
        return "same"
    con.execute("delete from doc where path=?", (str(path),))
    con.execute("insert into doc(path, body) values(?, ?)", (str(path), raw.decode("utf-8", "ignore")))
    con.execute("insert or replace into files values(?, ?, ?, ?)",
                (str(path), stat.st_size, stat.st_mtime, digest))
    return "changed" if known else "added"


def known_files(con):
    return {p: (s, m, h) for p, s, m, h in con.execute("select path, size, mtime, hash from files")}


def add(con, files):
    known, done = known_files(con), []
    for name in files:
        path = Path(os.path.abspath(name))
        if not path.is_file():
            raise SystemExit(f"file not found: {name}")
        if index_file(con, path, known.get(str(path))) is None:
            raise SystemExit(f"file cannot be indexed (type or size): {name}")
        done.append(str(path))
    con.commit()
    return done


def refresh(con, root_list, verbose=False):
    start, known = time.time(), known_files(con)
    seen, added, changed = set(), 0, 0
    for path in walk(root_list, excluded()):
        state = index_file(con, path, known.get(str(path)))
        if state is None:
            continue
        seen.add(str(path))
        added += state == "added"
        changed += state == "changed"
    removed = [p for p in known if p not in seen]
    for path in removed:
        con.execute("delete from doc where path=?", (path,))
        con.execute("delete from files where path=?", (path,))
    con.execute("insert or replace into state values('refreshed', ?)", (time.time(),))
    con.commit()
    if len(removed) > 100:      # big clean-up: give the space back, the shared copy travels
        con.execute("insert into doc(doc) values('optimize')")
        con.commit()
        con.execute("vacuum")
    if verbose:
        print(f"index: {added} added, {changed} changed, {len(removed)} removed, "
              f"{len(seen)} files, {time.time() - start:.1f} s", file=sys.stderr)


def fetch(local, shared):
    """Copy the shared index if it is newer than the local copy."""
    if shared and shared.exists():
        if not local.exists() or shared.stat().st_mtime > local.stat().st_mtime + 1:
            local.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(shared, local)


def publish(local, shared):
    """Publish the index to the shared folder (copy, then rename). With SEARCH_PUBLISH_SCRIPT=1,
    also publish this script and its synonym table, so an agent without the repository can run
    the same search. Only do that if every writer of the shared folder is trusted: whoever can
    write there can change what the other agents execute."""
    if not shared:
        return
    shared.parent.mkdir(parents=True, exist_ok=True)
    here = Path(__file__).resolve()
    pairs = [(local, shared)]
    if os.environ.get("SEARCH_PUBLISH_SCRIPT") == "1" and here.parent != shared.parent.resolve():
        pairs += [(f, shared.with_name(f.name)) for f in (here, here.with_name("synonyms.tsv")) if f.is_file()]
    for source, target in pairs:
        temporary = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        shutil.copy2(source, temporary)
        os.replace(temporary, target)


# --- query -------------------------------------------------------------------------------------

def normalize(text):
    """Lowercase without accents, like the index tokenizer."""
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def words(text):
    return re.findall(r"\w+", normalize(text))


_SYNONYMS = {}


def synonyms():
    """{(word, …): [form, …]} from the synonym table.
    `a|b|c`: each form searches the others. `right <- wrong|wrong`: a wrong form (dictation or
    spelling mistake) also searches the right one; the right form never searches the wrong ones."""
    path = Path(os.environ.get("SEARCH_SYNONYMS", Path(__file__).with_name("synonyms.tsv")))
    if path not in _SYNONYMS:
        table = {}
        if path.is_file():
            for line in path.read_text(errors="ignore").splitlines():
                if not line.strip() or line.startswith("#"):
                    continue
                right, _, wrong = line.partition("<-")
                right = [tuple(words(f)) for f in right.split("|") if words(f)]
                wrong = [tuple(words(f)) for f in wrong.split("|") if words(f)]
                for form in right + wrong:
                    target = table.setdefault(form, [form])
                    target += [f for f in right if f not in target]
        _SYNONYMS[path] = table
    return _SYNONYMS[path]


def fts_term(form):
    return f'"{" ".join(form)}"' + ("*" if len(form[-1]) > 3 else "")


def fts_query(text, raw=True):
    """A free question becomes an FTS5 query: each word (or known multi-word form) becomes a group
    "form OR synonym…"; groups are joined by AND, with an OR version as a fallback."""
    if raw and re.search(r'\b(AND|OR|NOT|NEAR)\b|"|\*', text):
        return text, text          # the caller wrote FTS5 syntax
    table, tokens = synonyms(), words(text)
    longest = max((len(f) for f in table), default=1)
    groups, i = [], 0
    while i < len(tokens):
        for n in range(min(longest, len(tokens) - i), 0, -1):
            form = tuple(tokens[i:i + n])
            if form in table:
                groups.append(table[form])
                i += n
                break
        else:
            if len(tokens[i]) > 1 and tokens[i] not in STOP_WORDS:
                groups.append([(tokens[i],)])
            i += 1
    if not groups:
        return None, None
    terms = [" OR ".join(fts_term(f) for f in g) for g in groups]
    strict = " AND ".join(f"({t})" if len(g) > 1 else t for t, g in zip(terms, groups))
    return strict, " OR ".join(terms)


def search(con, text, limit=8):
    strict, loose = fts_query(text)
    if not strict:
        return []
    # Read wider, then drop duplicates (same content under two paths) to keep `limit` distinct sources.
    sql = ("select doc.path, snippet(doc, 1, '«', '»', '…', 14), bm25(doc, 8.0, 1.0) as score, f.hash "
           "from doc left join files f on f.path = doc.path "
           "where doc match ? order by (instr(doc.path, ?) > 0) desc, score limit ?")

    def distinct(query):
        seen, kept = set(), []
        for path, extract, score, digest in con.execute(sql, (query, KNOWLEDGE, limit * 4 + 8)):
            if (digest or path) in seen:
                continue
            seen.add(digest or path)
            kept.append((path, extract, score))
            if len(kept) == limit:
                break
        return kept

    try:
        return distinct(strict) or (distinct(loose) if loose != strict else [])
    except sqlite3.OperationalError:
        # Not valid FTS5 syntax after all ("cash OR"): search the plain words.
        strict, loose = fts_query(re.sub(r"\b(AND|OR|NOT|NEAR)\b", " ", text), raw=False)
        return (distinct(strict) or distinct(loose)) if strict else []


# --- money questions ---------------------------------------------------------------------------

def is_money_question(text):
    return bool(MONEY_WORDS.search(text))


def day(date):
    """Timestamp of a YYYY-MM-DD date, or None if it is not a real date."""
    try:
        return time.mktime(time.strptime(date, "%Y-%m-%d"))
    except (TypeError, ValueError):
        return None


def money_sheet():
    """Path of the money reference sheet and its "Up to date as of" date, if it exists."""
    relative = os.environ.get("SEARCH_MONEY", "knowledge/company/money.md")
    for root in roots():
        path = root / relative
        if path.is_file():
            date = UP_TO_DATE.search(path.read_text(errors="ignore"))
            return path, date.group(1) if date else None
    return None, None


def money_banner(path, date, today=None):
    today = today or time.strftime("%Y-%m-%d")
    if date == today:
        age = "checked today"
    elif day(date):
        age = f"up to date as of {date}, {int((day(today) - day(date)) // 86400)} d ago: NOT checked today"
    else:
        age = 'no valid "Up to date as of" date: check it'
    return (f"FIGURES · reference {path} ({age}). Every amount needs its status (received, invoiced, "
            "signed, quoted), its date and its source; re-read the bank today before quoting a balance "
            "or a payment; a quoted amount is never money.")


# --- self-improvement --------------------------------------------------------------------------

def knowledge_dirs():
    return [r / "knowledge" for r in roots() if (r / "knowledge").is_dir()]


def modified(path):
    """Last commit date if git tracks the file (a fresh clone has recent mtimes), else its mtime."""
    out = subprocess.run(["git", "-C", str(path.parent), "log", "-1", "--format=%ct", "--", path.name],
                         capture_output=True, text=True)
    if out.returncode == 0 and out.stdout.strip():
        return float(out.stdout.strip())
    return path.stat().st_mtime


def stale_sheets():
    """Sheets without a date, or with a source modified after their "Up to date as of" date."""
    found = []
    for folder in knowledge_dirs():
        for sheet in sorted(folder.rglob("*.md")):
            if sheet.name in ("README.md", "INDEX.md"):
                continue
            text = sheet.read_text(errors="ignore")
            date = UP_TO_DATE.search(text)
            if not date or not day(date.group(1)):
                found.append((sheet, 'no "Up to date as of" date'))
                continue
            limit = day(date.group(1)) + 86400
            sources = text.split("## Sources", 1)[-1].split("## ", 1)[0]
            for name in re.findall(r"`([^`\s]+)`", sources):
                candidates = [Path(name)] if name.startswith("/") else [r / name for r in roots()]
                for candidate in candidates:
                    if candidate.is_file() and modified(candidate) > limit:
                        found.append((sheet, f"source changed since: {candidate}"))
                        break
    return found


def write_table_of_contents(folder):
    """knowledge/INDEX.md: every sheet by section, with its title and date. Agents read it first."""
    lines = ["# Fact sheets", "", "Generated by `search.py` on every `--index` or `--add`. Do not edit.", ""]
    groups = {}
    for sheet in sorted(folder.rglob("*.md")):
        if sheet.name in ("README.md", "INDEX.md"):
            continue
        relative = sheet.relative_to(folder)
        section = relative.parts[0] if len(relative.parts) > 1 else "general"
        text = sheet.read_text(errors="ignore")
        title = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), sheet.stem)
        date = UP_TO_DATE.search(text)
        groups.setdefault(section, []).append(
            f"- [{title}]({relative.as_posix()})" + (f" · as of {date.group(1)}" if date else ""))
    for section in sorted(groups):
        lines += [f"## {section}", ""] + groups[section] + [""]
    content, target = "\n".join(lines), folder / "INDEX.md"
    if not target.exists() or target.read_text(errors="ignore") != content:
        target.write_text(content)


def report():
    """What to improve: misses, questions asked twice with no sheet on top, stale sheets."""
    entries = []
    if log_path().exists():
        for line in log_path().read_text(errors="ignore").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and re.fullmatch(r"-?\d+", parts[2]):
                entries.append((parts[1].lower(), int(parts[2]), parts[3] if len(parts) > 3 else ""))
    misses, no_sheet = {}, {}
    for question, count, first in entries:
        if count <= 0:
            misses[question] = misses.get(question, 0) + 1
        elif KNOWLEDGE not in first:
            no_sheet[question] = no_sheet.get(question, 0) + 1
    print(f"{len(entries)} searches in the log ({log_path()})")
    print("\nMisses (no result, or reported with --miss): write a sheet or add a test question")
    for question, n in sorted(misses.items(), key=lambda x: -x[1]) or [("none", 0)]:
        print(f"  {n}×  {question}" if n else "  none")
    print("\nAsked at least twice with no fact sheet on top: write the sheet")
    repeated = sorted(((q, n) for q, n in no_sheet.items() if n >= 2), key=lambda x: -x[1])
    for question, n in repeated or [("none", 0)]:
        print(f"  {n}×  {question}" if n else "  none")
    print("\nSheets to review")
    for sheet, reason in stale_sheets() or [("none", "")]:
        print(f"  {sheet}  {reason}".rstrip())
    return 0


def measure(con, file, top=3):
    """One question per line: query <TAB> expected1|expected2 (parts of a path)."""
    passed, total, start = 0, 0, time.time()
    for line in Path(file).read_text(errors="ignore").splitlines():
        if not line.strip() or line.startswith("#") or "\t" not in line:
            continue
        query, expected = line.split("\t")[:2]
        found = [p for p, _, _ in search(con, query, top)]
        ok = any(e in p for p in found for e in expected.split("|"))
        passed += ok
        total += 1
        if not ok:
            print(f"MISS  {query}  →  {[Path(p).name for p in found]}")
    print(f"{passed}/{total} questions with the right source in the top {top}, "
          f"{(time.time() - start) * 1000 / max(total, 1):.0f} ms per question")
    return 0 if passed == total else 1


# --- command line ------------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description="Instant search over fact sheets and project files.")
    parser.add_argument("question", nargs="*")
    parser.add_argument("--index", action="store_true", help="refresh the index only")
    parser.add_argument("--refresh", action="store_true", help="refresh the index, then search")
    parser.add_argument("--no-refresh", action="store_true", help="never start a background refresh")
    parser.add_argument("--add", nargs="+", metavar="FILE", help="index these files now and publish")
    parser.add_argument("--if-free", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("-n", type=int, default=8, help="number of results")
    parser.add_argument("--miss", action="store_true", help="report that the search did not answer")
    parser.add_argument("--report", action="store_true", help="misses, missing sheets, stale sheets")
    parser.add_argument("--measure", metavar="TSV", help="replay a question set")
    parser.add_argument("--stats", action="store_true")
    args = parser.parse_args(argv)

    local, shared = db_path(), shared_path()
    fetch(local, shared)
    con = connect(local)
    if args.report:
        return report()
    if args.miss:
        log(" ".join(args.question), -1)
        print("miss logged: it will show in the next --report")
        return 0
    if args.stats:
        count = con.execute("select count(*) from files").fetchone()[0]
        print(f"{count} files, {local.stat().st_size // 1000} kB, index {local}")
        return 0
    if args.add:
        with lock(local):
            for folder in knowledge_dirs():
                write_table_of_contents(folder)
            done = add(con, args.add)
            con.close()
            publish(local, shared)
        print(f"{len(done)} file(s) indexed: " + ", ".join(done))
        return 0
    if args.index or args.refresh:
        try:
            with lock(local, wait=not args.if_free):
                for folder in knowledge_dirs():
                    write_table_of_contents(folder)
                refresh(con, roots(), verbose=True)
                con.close()
                publish(local, shared)
        except Busy:
            return 0
        con = connect(local)
        if args.index:
            return 0
    elif not args.no_refresh:
        row = con.execute("select value from state where key='refreshed'").fetchone()
        if not row or time.time() - row[0] > FRESHNESS:
            # Answer now with what we have; refresh on the side.
            subprocess.Popen([sys.executable, __file__, "--index", "--if-free"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    if args.measure:
        return measure(con, args.measure)
    question = " ".join(args.question)
    if not question:
        parser.error("missing question")
    start = time.time()
    results = search(con, question, args.n)
    if is_money_question(question):
        sheet, date = money_sheet()
        if sheet:
            print(money_banner(sheet, date))
            if not (results and results[0][0] == str(sheet)):
                results = [(str(sheet), "money reference sheet (status, date, source)", 0.0)] + \
                          [r for r in results if r[0] != str(sheet)][:max(args.n - 1, 0)]
    log(question, len(results), results[0][0] if results else "")
    for path, extract, _ in results:
        print(f"{path}\n    {' '.join(extract.split())}")
    print(f"({len(results)} results, {(time.time() - start) * 1000:.0f} ms)", file=sys.stderr)
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
