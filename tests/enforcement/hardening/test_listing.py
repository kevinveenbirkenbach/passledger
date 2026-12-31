import json
import os
import unittest

from passledger.fingerprint import ALWAYS
from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""

FILES = {
    ".gitignore": ".ledger/\nbuild/\n*.so\n",
    "pkg/__init__.py": "",
    "pkg/mod.py": "",
    "tests/test_a.py": "import pkg.mod\n",
}


class BrokenLinkInListingTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)
        os.symlink("loop.py", self.repo.root / "pkg/loop.py")
        os.symlink("mod.py/x", self.repo.root / "pkg/bad.py")

    def plan(self):
        path = self.repo.root / "build" / "plan.json"
        code, _, err = self.repo.run("select", "--suite", "unit", "--plan", str(path))
        self.assertEqual(code, 0, err)
        return json.loads(path.read_text(encoding="utf-8"))

    def test_a_looping_or_unreadable_link_beside_a_module_is_skipped(self):
        self.assertFalse(self.plan()["tests/test_a.py"].startswith(ALWAYS))

    def test_the_other_entries_of_that_directory_still_count(self):
        (self.repo.root / "pkg/mod.cpython-312-x86_64-linux-gnu.so").write_bytes(b"\x7fELF")
        self.assertTrue(self.plan()["tests/test_a.py"].startswith(ALWAYS))
