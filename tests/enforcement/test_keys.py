import unittest

from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
global = ["conftest.py"]
salt-env = ["RUNNER"]
python-roots = ["."]
base = "origin/main"
base-proof = "true"
exempt = 'nocheck:\\s*mirrored-unit-test'
baseline = "baseline.txt"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py"]
runner-args = ["-q"]
require-covers = false

[[tool.passledger.mirror]]
source = '^src/(?P<stem>[^/]+)\\.py$'
test = "tests/test_{stem}.py"

[[tool.passledger.default]]
test = '^tests/'
inputs = ["**"]
"""


class KeysTest(unittest.TestCase):
    def lint(self, config):
        repo = Repo({"conftest.py": "", "baseline.txt": ""}, config)
        self.addCleanup(repo.close)
        code, _, err = repo.run("lint")
        return code, err

    def test_every_known_key_passes(self):
        self.assertEqual(self.lint(CONFIG), (0, ""))

    def test_an_unknown_key_of_the_table_exits_2_and_is_named(self):
        code, err = self.lint(CONFIG.replace("salt-env", "salt-envs"))
        self.assertEqual(code, 2)
        self.assertIn("salt-envs", err)

    def test_an_unknown_key_of_a_suite_exits_2_and_is_named(self):
        code, err = self.lint(CONFIG.replace("require-covers", "require_covers"))
        self.assertEqual(code, 2)
        self.assertIn("require_covers", err)

    def test_require_covers_that_is_no_boolean_exits_2(self):
        self.assertEqual(self.lint(CONFIG.replace("require-covers = false", 'require-covers = "yes"'))[0], 2)
