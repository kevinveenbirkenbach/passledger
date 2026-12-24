import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.repo import CONFIG, Repo

BASE = CONFIG.replace("python-roots", 'base = "main"\nbase-proof = "true"\npython-roots')
FILES = {"conftest.py": "", "tests/test_a.py": "# covers: vendor/**\n"}


class SubmoduleTest(unittest.TestCase):
    def repository(self, config):
        library = Repo({"s.txt": "one\n"}, CONFIG)
        self.addCleanup(library.close)
        repo = Repo(FILES, config)
        self.addCleanup(repo.close)
        repo.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(library.root), "vendor/library")
        repo.commit("submodule")
        return repo

    def test_a_submodule_no_longer_checked_out_selects_its_test(self):
        repo = self.repository(CONFIG)
        repo.pass_selected()
        repo.git("submodule", "deinit", "-f", "vendor/library")
        self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_a_second_worktree_without_the_submodule_selects_its_test(self):
        repo = self.repository(CONFIG)
        second = Path(self.enterContext(tempfile.TemporaryDirectory())) / "second"
        with mock.patch.dict("os.environ", PASSLEDGER_DB=str(repo.root / ".ledger" / "shared.sqlite3")):
            repo.pass_selected()
            repo.git("worktree", "add", "-q", "--detach", str(second))
            self.addCleanup(shutil.rmtree, second)
            _, out, _ = repo.run("-C", str(second), "select", "--suite", "unit")
        self.assertEqual(out.split(), ["tests/test_a.py"])

    def test_the_base_never_proves_a_test_whose_submodule_is_not_checked_out(self):
        repo = self.repository(BASE)
        self.assertEqual(repo.select(), [])
        repo.git("submodule", "deinit", "-f", "vendor/library")
        self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_a_pass_without_the_submodule_stands_until_it_is_checked_out(self):
        repo = self.repository(CONFIG)
        repo.git("submodule", "deinit", "-f", "vendor/library")
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.git("-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init")
        self.assertEqual(repo.select(), ["tests/test_a.py"])
