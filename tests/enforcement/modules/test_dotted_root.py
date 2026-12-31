import os
import subprocess
import sys
import unittest
from pathlib import Path

from tests._repo import Repo

SOURCE = Path(__file__).resolve().parents[3] / "src"
CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]

[tool.pytest.ini_options]
pythonpath = ["lib", "lib/../src"]
"""
FILES = {
    "lib/tool.py": "",
    "src/shop/price.py": "from . import tax\n",
    "src/shop/tax.py": "from . import price\nRATE = 1\n",
    "tests/test_a.py": "import shop.price\n",
}
SECONDS = 20


class DottedRootTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)

    def test_select_ends_when_a_root_leads_through_the_folder_of_another(self):
        command = [sys.executable, "-m", "passledger", "-C", str(self.repo.root), "select", "--suite", "unit"]
        environment = {**os.environ, "PYTHONPATH": str(SOURCE)}
        done = subprocess.run(command, cwd=self.repo.root, env=environment, capture_output=True, text=True, timeout=SECONDS, check=True)
        self.assertEqual(done.stdout.split(), ["tests/test_a.py"])
        self.assertEqual(self.repo.select_after({"src/shop/tax.py": "from . import price\nRATE = 2\n"}), ["tests/test_a.py"])
