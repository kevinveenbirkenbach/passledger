import contextlib
import os
import unittest
from unittest import mock

from passledger.config import load
from passledger.plan import current
from tests.repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""

FILES = {"lib/helper.py": "", "tests/test_a.py": "import helper\n"}


@contextlib.contextmanager
def environment(**values):
    with mock.patch.dict(os.environ):
        for name in ("PYTHONPATH", "PYTEST_ADDOPTS"):
            os.environ.pop(name, None)
        os.environ.update(values)
        yield


class PythonPathTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)

    def selected_after_editing_the_helper(self, **values):
        with environment(**values):
            self.repo.pass_selected()
            self.repo.write({"lib/helper.py": "X = 1\n"})
            return self.repo.select()

    def test_an_in_repository_pythonpath_entry_is_an_import_base(self):
        self.assertEqual(self.selected_after_editing_the_helper(PYTHONPATH=str(self.repo.root / "lib")), ["tests/test_a.py"])

    def test_without_that_entry_the_module_is_no_input(self):
        self.assertEqual(self.selected_after_editing_the_helper(), [])


class RelativeEnvironmentSaltTest(unittest.TestCase):
    def setUp(self):
        self.first, self.second = Repo(FILES, CONFIG), Repo(FILES, CONFIG)
        self.addCleanup(self.first.close)
        self.addCleanup(self.second.close)

    def fingerprints(self, repo, **values):
        with environment(**values):
            return current(load(repo.root), "unit", [])

    def relative(self, repo):
        return {"PYTHONPATH": f"{repo.root}/lib", "PYTEST_ADDOPTS": f"--rootdir={repo.root} -o pythonpath={repo.root}/lib"}

    def test_checkouts_with_the_same_repository_relative_values_share_fingerprints(self):
        self.assertEqual(self.fingerprints(self.first, **self.relative(self.first)), self.fingerprints(self.second, **self.relative(self.second)))

    def test_another_value_of_either_variable_changes_them(self):
        values = self.relative(self.first)
        changed = [{**values, "PYTEST_ADDOPTS": values["PYTEST_ADDOPTS"] + " -x"}, {**values, "PYTHONPATH": values["PYTHONPATH"] + os.pathsep + "/elsewhere"}]
        for value in changed:
            with self.subTest(value):
                self.assertNotEqual(self.fingerprints(self.first, **values), self.fingerprints(self.first, **value))
