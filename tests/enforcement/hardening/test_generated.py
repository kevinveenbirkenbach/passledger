import unittest

from tests.repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""

FILES = {
    ".gitignore": ".ledger/\nbuild/\n_version.py\n",
    "pkg/__init__.py": "from pkg._version import VERSION\n",
    "pkg/helper.py": "",
    "tests/test_a.py": "import pkg\n",
}
GENERATED = "import pkg.helper\nVERSION = '1'\n"


class GeneratedSourceTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)
        self.repo.write({"pkg/_version.py": GENERATED})
        self.repo.pass_selected()

    def test_a_pass_stands_while_the_ignored_source_is_unchanged(self):
        self.assertEqual(self.repo.select(), [])

    def test_an_edit_of_the_ignored_source_selects_the_test(self):
        self.repo.write({"pkg/_version.py": GENERATED.replace("'1'", "'2'")})
        self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_an_edit_of_a_module_only_the_ignored_source_imports_selects_the_test(self):
        self.repo.write({"pkg/helper.py": "X = 1\n"})
        self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_an_ignored_source_python_cannot_parse_still_always_runs(self):
        self.repo.write({"pkg/_version.py": "def broken(:\n"})
        self.repo.pass_selected()
        self.assertEqual(self.repo.select(), ["tests/test_a.py"])
