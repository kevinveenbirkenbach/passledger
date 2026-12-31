import contextlib
import sqlite3
from pathlib import Path
from unittest import TestCase

from passledger.ledger import SQL
from tests._repo import CONFIG, FILES, Repo

FAILURES_VIEW = Path(__file__).with_name("failures_view.sql")


class ForeignLedgerTest(TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)
        self.path = self.repo.root / ".ledger" / "ledger.sqlite3"
        self.path.parent.mkdir()

    def durations_over(self, *statements):
        self.path.unlink(missing_ok=True)
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            for statement in statements:
                db.execute(statement)
        before = self.path.read_bytes()
        code, _, err = self.repo.run("durations", "tests/test_calc.py")
        return code, err, self.path.read_bytes() == before

    def test_a_database_that_is_no_ledger_exits_2_and_gets_no_table(self):
        view = FAILURES_VIEW.read_text(encoding="utf-8")
        for statements in ([SQL["failures_table"]], [SQL["passes_table"], view], [SQL["passes_table"], view.replace("failures", "FAILURES")]):
            with self.subTest(statements):
                code, err, same = self.durations_over(*statements)
                self.assertEqual((code, same), (2, True))
                self.assertIn("no ledger of passledger", err)

    def test_an_empty_file_and_a_ledger_of_passes_alone_open(self):
        for statements in ([], [SQL["passes_table"]], [SQL["passes_table"].replace("passes", "PASSES")]):
            with self.subTest(statements):
                self.assertEqual(self.durations_over(*statements)[0], 0)
