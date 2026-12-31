import os
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from tests._repo import ALL, CONFIG, FILES, Repo


class LedgerPathTest(TestCase):
    def setUp(self):
        self.outside = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def select(self, stored, config, environ):
        repo = Repo(FILES, config)
        self.addCleanup(repo.close)
        (repo.root / "build").symlink_to(self.outside)
        if stored:
            repo.commit("link")
        with mock.patch.dict(os.environ, environ):
            return repo.run("select", "--suite", "unit", "--all")

    def test_a_ledger_behind_a_link_git_stores_is_refused_and_not_created(self):
        configured = CONFIG.replace(".ledger/ledger.sqlite3", "build/ledger.sqlite3")
        for config, environ in ((CONFIG, {"PASSLEDGER_DB": "build/new/ledger.sqlite3"}), (configured, {})):
            with self.subTest(environ):
                code, out, err = self.select(True, config, environ)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("a link git stores", err)
                self.assertEqual(list(self.outside.iterdir()), [])

    def test_a_ledger_behind_a_link_git_does_not_store_opens(self):
        self.assertEqual(self.select(False, CONFIG, {"PASSLEDGER_DB": "build/ledger.sqlite3"})[1].split(), ALL)
        self.assertTrue((self.outside / "ledger.sqlite3").is_file())
