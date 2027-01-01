import os
import shutil
import tempfile
from itertools import product
from pathlib import Path
from unittest import TestCase, mock

from tests._repo import ALL, CONFIG, FILES, Repo
from tests.enforcement.checkout._spelling import also_found_as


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

    def test_a_ledger_git_stores_under_another_spelling_is_refused(self):
        for suffix in ("", "-wal", "-shm", "-journal"):
            with self.subTest(suffix):
                repo = Repo(FILES, CONFIG)
                self.addCleanup(repo.close)
                repo.pass_selected()
                stored, found = (repo.root / ".ledger" / f"{name}.sqlite3{suffix}" for name in ("Ledger", "ledger"))
                found.touch()
                found.rename(stored)
                repo.git("add", "-f", str(stored))
                repo.commit("ledger")
                also_found_as(stored, found)
                code, out, err = repo.run("select", "--suite", "unit")
                self.assertEqual((code, out), (2, ""))
                self.assertIn("must be a path git ignores", err)

    def test_a_ledger_a_nested_repository_stores_is_refused(self):
        for folder, stored in product((".ledger", ".Ledger"), ("ledger.sqlite3", "ledger.sqlite3-wal")):
            with self.subTest(folder=folder, stored=stored):
                repo, inner = Repo(FILES, CONFIG), Repo({}, CONFIG)
                self.addCleanup(repo.close)
                self.addCleanup(inner.close)
                repo.pass_selected()
                (repo.root / ".ledger/ledger.sqlite3").rename(inner.root / stored)
                inner.commit("ledger")
                shutil.rmtree(repo.root / ".ledger")
                repo.git("clone", "-q", "--separate-git-dir", "build/inner", str(inner.root), folder)
                (repo.root / ".ledger").mkdir(exist_ok=True)
                for name in (".git", stored):
                    also_found_as(repo.root / folder / name, repo.root / ".ledger" / name)
                code, out, err = repo.run("select", "--suite", "unit")
                self.assertEqual((code, out), (2, ""))
                self.assertIn("must be a path git ignores", err)

    def test_a_ledger_behind_a_link_git_does_not_store_opens(self):
        self.assertEqual(self.select(False, CONFIG, {"PASSLEDGER_DB": "build/ledger.sqlite3"})[1].split(), ALL)
        self.assertTrue((self.outside / "ledger.sqlite3").is_file())
