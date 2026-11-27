#!/usr/bin/env python3
"""Checks of search.py on the invented example company. Run: python3 -m unittest test_search"""

import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import search

HERE = Path(__file__).resolve().parent


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name) / "examples"
        shutil.copytree(HERE / "examples", self.root)
        os.environ.update(SEARCH_ROOTS=str(self.root), SEARCH_DB=str(Path(self.folder.name) / "i.db"),
                          SEARCH_SHARED=str(Path(self.folder.name) / "shared/index.db"),
                          SEARCH_SYNONYMS=str(HERE / "synonyms.tsv"), SEARCH_PUBLISH_SCRIPT="1")

    def tearDown(self):
        for key in ("SEARCH_ROOTS", "SEARCH_DB", "SEARCH_SHARED", "SEARCH_SYNONYMS", "SEARCH_PUBLISH_SCRIPT"):
            os.environ.pop(key, None)
        self.folder.cleanup()

    def run_search(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = search.main(["--refresh", *args])
        return code, [line for line in out.getvalue().splitlines() if not line.startswith(" ")]

    def test_question_set(self):
        code, lines = self.run_search("--measure", str(self.root / "questions.tsv"))
        self.assertEqual(code, 0, lines)

    def test_sheet_before_source(self):
        _, lines = self.run_search("monthly care plan")
        self.assertIn("/knowledge/", lines[0])

    def test_dictation_mistake(self):
        _, lines = self.run_search("Moss gate contact")
        self.assertTrue(lines[0].endswith("mossgate-dental.md"))
        strict, _ = search.fts_query("Mossgate")
        self.assertNotIn("moss gate", strict)

    def test_money_banner_and_reference_first(self):
        _, lines = self.run_search("how much did the bakery pay")
        self.assertTrue(lines[0].startswith("FIGURES"))
        self.assertIn("NOT checked today", lines[0])
        self.assertTrue(lines[1].endswith("company/money.md"))
        _, lines = self.run_search("steps before going live")
        self.assertFalse(lines[0].startswith("FIGURES"))
        self.assertIn("checked today", search.money_banner("x", "2025-03-14", "2025-03-14"))

    def test_duplicates_and_old_versions(self):
        sheet = self.root / "knowledge/tools/deploy-checklist.md"
        (self.root / "docs/copy.md").write_text(sheet.read_text())
        (self.root / "docs/deploy.before-rewrite.md").write_text("steps before going live, old\n")
        _, lines = self.run_search("steps before going live")
        self.assertEqual(len(lines), 1)

    def test_add_then_removed_file(self):
        new = self.root / "knowledge/tools/printer.md"
        new.write_text("# Printer\nThe label printer lives in the back office.\nUp to date as of: 2025-03-01\n")
        out = io.StringIO()
        with redirect_stdout(out):
            search.main(["--add", str(new)])
        _, lines = self.run_search("label printer")
        self.assertTrue(lines[0].endswith("printer.md"))
        self.assertIn("Printer", (self.root / "knowledge/INDEX.md").read_text())
        new.unlink()
        code, lines = self.run_search("printer")
        self.assertEqual((code, lines), (1, []))

    def test_script_published_next_to_shared_index(self):
        self.run_search("day rate")
        shared = Path(self.folder.name) / "shared"
        self.assertTrue((shared / "index.db").is_file())
        self.assertEqual((shared / "search.py").read_text(), (HERE / "search.py").read_text())

    def test_edge_cases_do_not_crash(self):
        (self.root / ".env").write_text("TOKEN=zeppelin\n")
        (self.root / "knowledge/company/pricing.md").write_text("# Pricing\nDay rate 640.\nUp to date as of: 2025-13-45\n")
        code, lines = self.run_search("cash OR")
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.run_search("zeppelin")[0], 1)       # the dotfile is not indexed
        self.assertIn("no valid", search.money_banner("x", "2025-13-45"))
        out = io.StringIO()
        with redirect_stdout(out):
            search.main(["--report"])
        self.assertIn("pricing.md", out.getvalue())

    def test_report(self):
        self.run_search("zeppelin hangar")
        os.environ.pop("SEARCH_LOG", None)
        (self.root / "knowledge/tools/deploy-checklist.md").write_text("# Deploy\nNo date here.\n")
        out = io.StringIO()
        with redirect_stdout(out):
            search.main(["--report"])
        self.assertIn("zeppelin hangar", out.getvalue())
        self.assertIn('no "Up to date as of" date', out.getvalue())


if __name__ == "__main__":
    unittest.main()
