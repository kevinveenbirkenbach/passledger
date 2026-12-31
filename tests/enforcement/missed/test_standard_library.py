import unittest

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
    ".gitignore": ".ledger/\nbuild/\ntests/queue.py\n",
    "src/app.py": "",
    "tests/dates.py": "",
    "tests/test_a.py": "from http.cookiejar import CookieJar\n",
}
SELECTED = ["tests/test_a.py"]


class StandardLibraryTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)

    def test_a_new_module_hiding_a_standard_one_selects_the_test(self):
        for path in ("tests/calendar.py", "src/calendar.py", "tests/calendar/__init__.py", "tests/queue.py", "src/calendar.pyw"):
            with self.subTest(path):
                self.repo.pass_selected()
                self.repo.write({path: ""})
                self.assertEqual(self.repo.select(), SELECTED)
                (self.repo.root / path).unlink()

    def test_an_edit_of_it_or_of_a_module_it_imports_selects_the_test(self):
        self.repo.write({"tests/calendar.py": "import dates\n"})
        for path in ("tests/calendar.py", "tests/dates.py"):
            with self.subTest(path):
                self.repo.pass_selected()
                self.assertEqual(self.repo.select(), [])
                self.repo.write({path: "import dates\nX = 1\n"})
                self.assertEqual(self.repo.select(), SELECTED)

    def test_a_module_beneath_a_package_of_such_a_name_selects_the_test(self):
        self.repo.write({"tests/http/__init__.py": "", "tests/http/client.py": "", "tests/http/deep/part.py": ""})
        for path in ("tests/http/client.py", "tests/http/deep/part.py"):
            with self.subTest(path):
                self.repo.pass_selected()
                self.assertEqual(self.repo.select(), [])
                self.repo.write({path: "X = 1\n"})
                self.assertEqual(self.repo.select(), SELECTED)

    def test_a_source_of_such_a_name_no_import_loads_leaves_the_pass_standing(self):
        self.repo.write(dict.fromkeys(("src/signal.c", "tests/time.cpp", "src/statistics.ipynb", "tests/profile.pyx"), ""))
        self.repo.git("update-index", "--add", "--cacheinfo", f"160000,{self.repo.git('rev-parse', 'HEAD')},src/zlib")
        self.repo.pass_selected()
        self.assertEqual(self.repo.select(), [])

    def test_a_module_of_that_name_beneath_a_package_or_off_the_import_path_selects_nothing(self):
        self.repo.pass_selected()
        self.repo.write({"src/pkg/__init__.py": "", "src/pkg/calendar.py": "", "tools/calendar.py": "", "tests/other.py": ""})
        self.assertEqual(self.repo.select(), [])
