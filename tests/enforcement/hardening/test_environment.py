import contextlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from passledger.config import load
from passledger.plan import current
from tests.repo import Repo

MAKEFILE = Path(__file__).resolve().parents[3] / "Makefile"
PATH_TEST = (
    "import os\nimport unittest\n\n\nclass PathTest(unittest.TestCase):\n"
    "    def test_src(self):\n        self.assertEqual(os.environ['PYTHONPATH'], os.path.abspath('src'))\n"
)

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

    def test_a_looping_link_outside_the_repository_beside_that_entry_is_skipped(self):
        loop = Path(self.enterContext(tempfile.TemporaryDirectory())) / "loop"
        loop.symlink_to("loop")
        entries = os.pathsep.join([str(loop), str(self.repo.root / "lib")])
        self.assertEqual(self.selected_after_editing_the_helper(PYTHONPATH=entries), ["tests/test_a.py"])


class MakefileTest(unittest.TestCase):
    def test_make_test_runs_in_a_checkout_whose_path_holds_a_space(self):
        checkout = Path(self.enterContext(tempfile.TemporaryDirectory())) / "a b"
        (checkout / "tests").mkdir(parents=True)
        shutil.copy(MAKEFILE, checkout)
        (checkout / "tests" / "__init__.py").write_text("", encoding="utf-8")
        (checkout / "tests" / "test_path.py").write_text(PATH_TEST, encoding="utf-8")
        done = subprocess.run(["make", "-C", str(checkout), "test"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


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
