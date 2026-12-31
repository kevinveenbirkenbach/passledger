import unittest

from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py"]
"""

FILES = {
    ".gitignore": ".ledger/\nbuild/\ntests/conftest.py\nother/conftest.py\n",
    "tests/support.py": "",
    "tests/unit/test_a.py": "",
}


class IgnoredConftestTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)

    def test_an_ignored_conftest_that_appears_above_a_test_selects_it(self):
        self.repo.pass_selected()
        self.repo.write({"tests/conftest.py": "import os\n"})
        self.assertEqual(self.repo.select(), ["tests/unit/test_a.py"])

    def test_an_edit_of_an_ignored_conftest_above_a_test_selects_it(self):
        self.repo.write({"tests/conftest.py": ""})
        self.repo.pass_selected()
        self.assertEqual(self.repo.select(), [])
        self.repo.write({"tests/conftest.py": "import os\n"})
        self.assertEqual(self.repo.select(), ["tests/unit/test_a.py"])

    def test_an_edit_of_a_module_beside_an_ignored_conftest_that_imports_it_selects_the_test(self):
        self.repo.write({"tests/conftest.py": "import support\n"})
        self.repo.pass_selected()
        self.repo.write({"tests/support.py": "X = 1\n"})
        self.assertEqual(self.repo.select(), ["tests/unit/test_a.py"])

    def test_a_module_beside_an_ignored_conftest_counts_for_a_test_below_that_imports_it(self):
        self.repo.write({"tests/conftest.py": "", "tests/unit/test_a.py": "import support\n"})
        self.assertEqual(self.repo.select_after({"tests/support.py": "X = 1\n"}), ["tests/unit/test_a.py"])

    def test_an_ignored_conftest_beside_the_tests_selects_nothing(self):
        self.repo.pass_selected()
        self.repo.write({"other/conftest.py": "import os\n"})
        self.assertEqual(self.repo.select(), [])
