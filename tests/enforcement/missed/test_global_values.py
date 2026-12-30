import unittest

from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
global = ["tests/utils/**", "pyproject.toml", "re:^ci/.*\\\\.sh$"]

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""
FILES = {"tests/utils/seed.txt": "1\n", "ci/run.sh": "true\n", "tests/test_a.py": "VALUE = 1\n"}


class GlobalValuesTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)

    def test_values_that_match_files_pass(self):
        self.assertEqual(self.repo.run("lint"), (0, "", ""))

    def test_a_value_left_behind_by_a_rename_fails(self):
        self.repo.git("mv", "tests/utils", "tests/helpers")
        self.repo.pass_selected()
        self.repo.write({"tests/helpers/seed.txt": "2\n"})
        self.assertEqual(self.repo.select(), [])
        expected = "pyproject.toml: global value tests/utils/** matches no file; fix or drop the value\n"
        self.assertEqual(self.repo.run("lint"), (1, expected, ""))

    def test_an_expression_that_matches_nothing_fails(self):
        self.repo.git("rm", "-q", "ci/run.sh")
        expected = "pyproject.toml: global value re:^ci/.*\\.sh$ matches no file; fix or drop the value\n"
        self.assertEqual(self.repo.run("lint"), (1, expected, ""))
