import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from passledger.config import load
from tests.repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""
TABLES = {"[tool.pytest.ini_options]": "'{path}'", "[tool.pytest]": "['{path}']"}


class AbsolutePythonPathTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo({"src/app.py": "", "tests/test_a.py": "import app\n"}, CONFIG)
        self.addCleanup(self.repo.close)

    def configure(self, table, path):
        self.repo.write({"pyproject.toml": f"{CONFIG}\n{table}\npythonpath = {TABLES[table].format(path=path)}\n"})

    def test_an_absolute_entry_inside_the_repository_is_an_import_base(self):
        alias = Path(self.enterContext(tempfile.TemporaryDirectory())) / "alias"
        alias.symlink_to(self.repo.root)
        for table in TABLES:
            for root in (self.repo.root, alias):
                with self.subTest(table=table, root=root):
                    self.configure(table, root / "src")
                    self.repo.write({"src/app.py": ""})
                    self.repo.pass_selected()
                    self.repo.write({"src/app.py": "X = 1\n"})
                    self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_an_absolute_entry_follows_links_as_a_relative_one_does(self):
        alias = Path(self.enterContext(tempfile.TemporaryDirectory())) / "alias"
        alias.symlink_to(self.repo.root)
        self.repo.write({"lib/src/app.py": "", "lib/v1/app.py": ""})
        (self.repo.root / "link").symlink_to("lib/v1")
        cases = (
            (f"{self.repo.root}/link/../src", "link/../src", "src"),
            (f"{alias}/link", "link", "link"),
            (f"{self.repo.root}/../{self.repo.root.name}/src", "src", "src"),
        )
        for entry, root, variable in cases:
            with self.subTest(entry):
                self.configure("[tool.pytest]", entry)
                self.assertEqual(load(self.repo.root).python_roots, (".", root))
                with mock.patch.dict(os.environ, {"PYTHONPATH": entry}):
                    self.assertEqual(load(self.repo.root).relative_env[0], ("PYTHONPATH", variable))

    def test_two_dots_behind_a_link_in_pythonpath_drop_the_link_as_python_does(self):
        self.repo.write({"lib/src/app.py": "", "lib/v1/app.py": ""})
        (self.repo.root / "link").symlink_to("lib/v1")
        with mock.patch.dict(os.environ, {"PYTHONPATH": f"{self.repo.root}/link/../src"}):
            self.repo.pass_selected()
            self.repo.write({"src/app.py": "X = 1\n"})
            self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_the_base_proves_no_entry_through_a_link_that_led_elsewhere(self):
        proven = CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "main"\nbase-proof = "true"\n', 1)
        files = {"src/app.py": "", "lib/a.txt": "", "old/src/app.py": "", "old/deep/a.txt": "", "tests/test_a.py": "import app\n"}
        cases = ((True, "self/src", "old", "."), (False, "self/src", "old", "."), (False, "self/../src", "old/deep", "lib"))
        for variable, entry, before, after in cases:
            with self.subTest(variable=variable, entry=entry):
                repo = Repo(files, proven)
                self.addCleanup(repo.close)
                path, link = f"{repo.root}/{entry}", repo.root / "self"
                repo.write({"pyproject.toml": proven if variable else f"{proven}\n[tool.pytest]\npythonpath = ['{path}']\n"})
                link.symlink_to(before)
                repo.commit("link")
                with mock.patch.dict(os.environ, {"PYTHONPATH": path} if variable else {}):
                    self.assertEqual(repo.select(), [])
                    link.unlink()
                    link.symlink_to(after)
                    self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_an_absolute_entry_outside_the_repository_is_none(self):
        for entry in (os.path.dirname(self.repo.root), f"{self.repo.root}/../elsewhere"):
            with self.subTest(entry):
                self.configure("[tool.pytest]", entry)
                self.assertEqual(load(self.repo.root).python_roots, (".",))
