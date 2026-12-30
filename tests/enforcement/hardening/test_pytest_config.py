import unittest

from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py", "tests/**/*Test.php"]
"""

FILES = {
    "tests/unit/test_a.py": "",
    "tests/unit/ATest.php": "<?php\n",
    "tests/unit/pytest.ini": "[pytest]\n",
    "tests/tox.ini": "[pytest]\n",
    "tests/unit/deeper/setup.cfg": "[tool:pytest]\n",
    "other/pytest.ini": "[pytest]\n",
}


class PytestConfigurationTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)
        self.repo.pass_selected()

    def selected_after_editing(self, path):
        self.repo.write({path: FILES[path] + "addopts = -q\n"})
        try:
            return self.repo.select()
        finally:
            self.repo.write({path: FILES[path]})

    def test_a_pytest_configuration_in_or_above_its_directory_selects_a_python_test(self):
        for path in ("tests/unit/pytest.ini", "tests/tox.ini"):
            with self.subTest(path):
                self.assertEqual(self.selected_after_editing(path), ["tests/unit/test_a.py"])

    def test_a_pytest_configuration_beside_or_below_it_selects_nothing(self):
        for path in ("other/pytest.ini", "tests/unit/deeper/setup.cfg"):
            with self.subTest(path):
                self.assertEqual(self.selected_after_editing(path), [])
