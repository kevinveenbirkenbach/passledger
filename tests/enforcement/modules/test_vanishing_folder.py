import shutil
from unittest import TestCase

from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
python-roots = {roots}
{base}
[[tool.passledger.suite]]
name = "unit"
tests = ["**/test_*.py"]
"""
BASE = 'base = "HEAD"\nbase-proof = "true"\n'
IMPORTLIB = "[pytest]\naddopts = --import-mode=importlib\n"
INNER = {"tests/pytest.ini": IMPORTLIB}
OUTER = {"pytest.ini": IMPORTLIB}
PACKAGE = {"app/__init__.py": "", "app/core.py": ""}
MOVED = {"src/app/__init__.py": ""}
TEST = "tests/unit/test_a.py"
VANISHING = (
    (TEST, "import unit.data", INNER, "tests/unit/data", ["."]),
    (TEST, "from unit import data", INNER, "tests/unit/data", ["."]),
    ("tests/http/test_a.py", "import http.data", INNER, "tests/http/data", ["."]),
    ("tests/app/test_a.py", "import app.data", INNER | PACKAGE, "tests/app/data", ["."]),
    ("app/tests/test_a.py", "import app.data", OUTER | MOVED, "app/data", ["src"]),
    ("app/tests/test_a.py", "import app.data", OUTER | MOVED, "app/data", [".", "src"]),
    ("tests/test_a.py", "import tests.data", OUTER | {"src/tests/__init__.py": ""}, "tests/data", ["src"]),
    ("tests/src/test_a.py", "from .app.data import more", INNER | MOVED | {"tests/conftest.py": "", "tests/src/app/data/more/a.json": ""}, "tests/src/app/data", [".", "src"]),
    (TEST, "import unit.data", {"tests/test_b.py": ""}, "tests/unit/data", ["."]),
    ("tests/test_a.py", "import fixtures.data", {"test_b.py": ""}, "fixtures/data", ["src"]),
    ("tests/test_a.py", "import app.data", PACKAGE, "tests/app/data", ["."]),
)


class VanishingFolderTest(TestCase):
    def repository(self, files, roots, base=""):
        repo = Repo({".gitignore": ".ledger/\n", **files}, CONFIG.format(roots=roots, base=base))
        self.addCleanup(repo.close)
        return repo

    def test_a_folder_of_data_that_an_import_names_selects_the_test_when_it_goes(self):
        for test, statement, files, folder, roots in VANISHING:
            with self.subTest(test, statement=statement, roots=roots):
                repo = self.repository(files | {test: f"{statement}\n", f"{folder}/a.json": ""}, roots)
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                shutil.rmtree(repo.root / folder)
                self.assertEqual(repo.select(), [test])

    def test_the_base_proves_no_test_whose_folder_is_gone_or_new(self):
        for statement, change in (("import unit.data", "tests/unit/data"), ("import unit.extras.fast", "tests/unit/extras")):
            with self.subTest(statement):
                repo = self.repository(INNER | {TEST: f"{statement}\n", "tests/unit/data/a.json": ""}, ["."], BASE)
                if (repo.root / change).exists():
                    shutil.rmtree(repo.root / change)
                else:
                    repo.write({f"{change}/notes.txt": ""})
                self.assertEqual(repo.select(), [TEST])

    def test_a_folder_beside_a_package_of_the_name_selects_the_test(self):
        for folder in ("app/new", "tests/app/new"):
            with self.subTest(folder):
                repo = self.repository(PACKAGE | {TEST: "from app.new import V\n", "tests/app/__init__.py": "", "tests/conftest.py": ""}, ["."])
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                repo.write({f"{folder}/notes.txt": ""})
                self.assertEqual(repo.select(), [TEST])
