import json
import unittest

from passledger.fingerprint import ALWAYS
from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
python-roots = ["src"]

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py"]
"""

FILES = {
    ".gitignore": ".ledger/\nbuild/\n__init__.py\n",
    "tests/helper.py": "",
    "tests/unit/test_a.py": "import helper\n",
}


class IgnoredInitializerTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)

    def test_an_import_resolves_from_above_a_test_directory_whose_initializer_git_ignores(self):
        self.repo.write({"tests/unit/__init__.py": ""})
        self.repo.pass_selected()
        self.assertEqual(self.repo.select(), [])
        self.repo.write({"tests/helper.py": "X = 1\n"})
        self.assertEqual(self.repo.select(), ["tests/unit/test_a.py"])

    def test_an_import_still_resolves_beside_that_test(self):
        self.repo.write({"tests/unit/__init__.py": "", "tests/unit/helper.py": ""})
        self.repo.pass_selected()
        self.repo.write({"tests/unit/helper.py": "X = 1\n"})
        self.assertEqual(self.repo.select(), ["tests/unit/test_a.py"])

    def test_without_that_initializer_the_module_above_is_no_input(self):
        self.repo.pass_selected()
        self.repo.write({"tests/helper.py": "X = 1\n"})
        self.assertEqual(self.repo.select(), [])

    def test_ignored_initializers_up_to_the_root_leave_the_test_always_run(self):
        self.repo.write({"__init__.py": "", "tests/__init__.py": "", "tests/unit/__init__.py": ""})
        plan = self.repo.root / "build" / "plan.json"
        self.repo.select("--plan", str(plan))
        self.assertTrue(json.loads(plan.read_text(encoding="utf-8"))["tests/unit/test_a.py"].startswith(ALWAYS))
